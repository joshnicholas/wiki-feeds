"""Snapshot builder for the artwork feed (paintings & drawings) - run this by
hand, locally, not on the Pi - see README.md for the general pattern and
plan/2027-01-02-artwork-feed-plan.md for the design and live research behind
every choice below.

Discovery: one Wikidata SPARQL query for "instance of painting, drawing, or
painting series" with an English Wikipedia article, pulling genre (P136) and
material-used (P186) claims in the same call - confirmed live to return the
whole ~11,790-candidate pool in one request, no category-tree crawl needed.

Scoring: global PageRank, looked up directly in the already-built
build/graph_cache/ - zero new live requests for the importance signal
itself, since build_wikipedia_graph.py already computed this once for every
English Wikipedia article.

Weighting: a multiplicative boost for landscape/cityscape/watercolour/plein-
air works, stacked on top of PageRank - plain PageRank's top candidates are
almost all famous history paintings (Declaration of Independence, Washington
at Princeton, ...), none of them landscapes, which is the real, measured
reason this boost exists rather than a stylistic add-on."""

from pathlib import Path

import numpy as np
import pandas as pd
import requests

from wikipedia_graph_lib import fetch_candidate_info, _is_meta_list_article

SPARQL_ENDPOINT = 'https://query.wikidata.org/sparql'
SPARQL_USER_AGENT = 'wiki-feeds-artwork-snapshot/1.0 (https://github.com/joshnicholas/wiki-feeds; local, manual run)'

TITLES_CACHE_PATH = Path('build/graph_cache/titles.parquet')
GLOBAL_PAGERANK_CACHE_PATH = Path('build/graph_cache/global_pagerank.npy')

OUTPUT_PATH = Path('input/20270102-artworkCandidates.parquet')

# Wikidata items used to discover/tag candidates - each confirmed live against
# real paintings before use, see the plan doc's Prior art section.
ART_CLASSES = ['Q3305213', 'Q93184', 'Q15727816']  # painting, drawing, painting series
LANDSCAPE_GENRE = 'Q191163'
CITYSCAPE_GENRE = 'Q1935974'
WATERCOLOR_MATERIAL = 'Q3374389'

# Multiplicative sampling boosts - see the plan doc's Mechanism depth section
# for the worked example these numbers come from. Applied *squared* below,
# not at face value: scripts/generate_feeds.py's picker already takes
# sqrt(score) as its own damping step, shared by every topic - storing
# boost**2 here is what makes the *effective*, post-sqrt sampling boost equal
# the documented number (e.g. landscapes really do end up ~2.5x more likely),
# rather than accidentally halving it to sqrt(2.5)x by stacking two square
# roots without noticing.
LANDSCAPE_BOOST = 2.5
CITYSCAPE_BOOST = 2.5
WATERCOLOR_BOOST = 2.5
PLEIN_AIR_BOOST = 2.0

# Plein air has no usable structured signal on either Wikidata (only 10 items
# in the whole of Wikidata use the "en plein air" movement claim, confirmed
# live) or Wikipedia (no "Plein air paintings" category exists at all) - this
# keyword check against each candidate's intro text is the only real option,
# with a real, accepted recall gap: a genuine plein air piece whose article
# never uses one of these words won't match.
PLEIN_AIR_KEYWORDS = ['plein air', 'en plein air', 'painted outdoors', 'open air']

PRE_FILTER_TOP_N = 12000  # effectively the whole matched pool (~11,712) - raised from an initial
                           # 2,000, which left too few candidates (1,904) for repeat-free daily
                           # picking; the stub-filter rejection rate (~5%) doesn't justify capping
                           # this low, it was purely a leftover request-budget guess
MIN_ARTICLE_BYTES = 1500  # wikitext byte length floor - lower than other topics' 2000-4000,
                           # in proportion to this topic's own lower 250-word daily-pick gate


def run_discovery_query() -> pd.DataFrame:
    values_clause = ' '.join(f'wd:{qid}' for qid in ART_CLASSES)
    query = f'''
    SELECT ?enwikiTitle
           (GROUP_CONCAT(DISTINCT ?genre; separator="|") AS ?genres)
           (GROUP_CONCAT(DISTINCT ?material; separator="|") AS ?materials) WHERE {{
      VALUES ?artClass {{ {values_clause} }}
      ?item wdt:P31 ?artClass .
      ?enwiki schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?enwikiTitle .
      OPTIONAL {{ ?item wdt:P136 ?genre . }}
      OPTIONAL {{ ?item wdt:P186 ?material . }}
    }}
    GROUP BY ?enwikiTitle
    '''
    response = requests.get(
        SPARQL_ENDPOINT,
        params={'query': query, 'format': 'json'},
        headers={'User-Agent': SPARQL_USER_AGENT},
        timeout=120,
    )
    response.raise_for_status()
    rows = response.json()['results']['bindings']
    return pd.DataFrame([{
        'title': row['enwikiTitle']['value'],
        'genres': row.get('genres', {}).get('value', ''),
        'materials': row.get('materials', {}).get('value', ''),
    } for row in rows])


def tag_multiplier(is_landscape: bool, is_cityscape: bool, is_watercolor: bool, is_plein_air: bool = False) -> float:
    multiplier = 1.0
    if is_landscape:
        multiplier *= LANDSCAPE_BOOST
    if is_cityscape:
        multiplier *= CITYSCAPE_BOOST
    if is_watercolor:
        multiplier *= WATERCOLOR_BOOST
    if is_plein_air:
        multiplier *= PLEIN_AIR_BOOST
    return multiplier


print('=== building artwork snapshot ===')

print('running Wikidata discovery query (1 live call)...')
candidates = run_discovery_query()
print(f'  {len(candidates)} raw candidates')

before = len(candidates)
candidates = candidates[~candidates['title'].apply(_is_meta_list_article)].reset_index(drop=True)
print(f'  {before} -> {len(candidates)} after dropping list/lists meta-articles')

print('looking up global PageRank (local, 0 live calls)...')
titles_df = pd.read_parquet(TITLES_CACHE_PATH)
global_pagerank = np.load(GLOBAL_PAGERANK_CACHE_PATH)
title_to_index = dict(zip(titles_df['title'], titles_df.index))

candidates['pagerank'] = candidates['title'].map(
    lambda t: global_pagerank[title_to_index[t]] if t in title_to_index else np.nan)
before = len(candidates)
candidates = candidates.dropna(subset=['pagerank']).reset_index(drop=True)
print(f'  {before} -> {len(candidates)} after dropping titles not found in the graph cache')

candidates['is_landscape'] = candidates['genres'].str.contains(LANDSCAPE_GENRE, regex=False)
candidates['is_cityscape'] = candidates['genres'].str.contains(CITYSCAPE_GENRE, regex=False)
candidates['is_watercolor'] = candidates['materials'].str.contains(WATERCOLOR_MATERIAL, regex=False)

candidates['pre_filter_score'] = candidates['pagerank'] * candidates.apply(
    lambda row: tag_multiplier(row['is_landscape'], row['is_cityscape'], row['is_watercolor']), axis=1) ** 2

top_candidates = candidates.sort_values('pre_filter_score', ascending=False).head(PRE_FILTER_TOP_N).reset_index(drop=True)
print(f'  took top {len(top_candidates)} of {len(candidates)} by pre-filter score for the batched info call')
print(f"  of those, {top_candidates['is_landscape'].sum()} landscape-tagged, "
      f"{top_candidates['is_cityscape'].sum()} cityscape-tagged, "
      f"{top_candidates['is_watercolor'].sum()} watercolor-tagged (by Wikidata claim alone, before category enrichment below)")

print(f'fetching extract + categories + byte length for {len(top_candidates)} candidates '
      f'(~{-(-len(top_candidates) // 50)} batched calls)...')
info_by_title = fetch_candidate_info(top_candidates['title'].tolist())

top_candidates['length'] = top_candidates['title'].map(lambda t: info_by_title.get(t, {}).get('length', 0))
top_candidates['categories'] = top_candidates['title'].map(lambda t: info_by_title.get(t, {}).get('categories', []))
top_candidates['extract'] = top_candidates['title'].map(lambda t: info_by_title.get(t, {}).get('extract', ''))

before = len(top_candidates)
top_candidates = top_candidates[top_candidates['length'] >= MIN_ARTICLE_BYTES].reset_index(drop=True)
print(f'  {before} -> {len(top_candidates)} after dropping stubs under {MIN_ARTICLE_BYTES} bytes')

# Free enrichment reusing the same already-fetched batch, no extra request: real
# watercolours/landscapes exist on Wikipedia with no matching Wikidata genre/material
# claim at all (a genuine Turner watercolour, "Funeral of Sir Thomas Lawrence", has zero
# P136/P186/P135 claims - confirmed live, see the plan doc) - categories are a second,
# complementary source, OR'd in rather than trusted instead of Wikidata's claims.
top_candidates['is_landscape'] = top_candidates['is_landscape'] | top_candidates['categories'].apply(
    lambda cats: 'Landscape paintings' in cats)
top_candidates['is_cityscape'] = top_candidates['is_cityscape'] | top_candidates['categories'].apply(
    lambda cats: 'Cityscapes' in cats or 'Streets in art' in cats)
top_candidates['is_watercolor'] = top_candidates['is_watercolor'] | top_candidates['categories'].apply(
    lambda cats: 'Watercolor paintings' in cats or 'Watercolour paintings' in cats)
top_candidates['is_plein_air'] = top_candidates['extract'].str.lower().apply(
    lambda text: any(keyword in text for keyword in PLEIN_AIR_KEYWORDS))

top_candidates['score'] = top_candidates['pagerank'] * top_candidates.apply(
    lambda row: tag_multiplier(row['is_landscape'], row['is_cityscape'], row['is_watercolor'], row['is_plein_air']),
    axis=1,
) ** 2

snapshot = top_candidates[[
    'title', 'pagerank', 'is_landscape', 'is_cityscape', 'is_watercolor', 'is_plein_air', 'score',
]].sort_values('score', ascending=False).reset_index(drop=True)

print('\nfinal tag coverage (Wikidata claims + category enrichment + plein-air keyword match):')
print(f"  landscape: {snapshot['is_landscape'].sum()}, cityscape: {snapshot['is_cityscape'].sum()}, "
      f"watercolor: {snapshot['is_watercolor'].sum()}, plein air: {snapshot['is_plein_air'].sum()}")

print('\ntop 15 by final score:')
print(snapshot.head(15).to_string(index=False))

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
snapshot.to_parquet(OUTPUT_PATH, index=False)
print(f'\nsaved {len(snapshot)} candidates to {OUTPUT_PATH}')
