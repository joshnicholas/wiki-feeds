"""Snapshot builder for the historic-figures feed - run this by hand,
locally, not on the Pi - see plan/2027-01-02-historic-figures-feed-plan.md
for the design and live research behind every choice below.

Discovery: one Wikidata SPARQL query per occupation (deceased + has an
English Wikipedia article), cast across a deliberately broad range of
occupations - not just politicians/scientists, also farmers, sailors,
miners, domestic workers. Several large occupations (politician, athlete,
writer, scientist, philosopher) are left out of this build - confirmed live,
even repeatedly, that they time out on the public SPARQL endpoint, with or
without century-bucketing - see the plan doc's Open Questions. This is a
real, known gap, not an oversight; it's the first thing to revisit once a
bucketing scheme that actually stays under the timeout is found.

Classification: each candidate's country of citizenship (P27) is classified
"anglo_euro" (Europe, or the United States/Canada/Australia/New Zealand) or
"rest" in the same SPARQL query - no second lookup needed.

Scoring: global PageRank, looked up locally (same mechanism as the artwork
feed). The Anglo/Euro-vs-rest bias is baked into the 'score' column itself
at build time (see compute_score below), so the existing, unmodified daily-
picker sampling logic (sqrt(score)-weighted) already produces the intended
40/60 split with no special-cased sampling code."""

import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from wikipedia_graph_lib import _is_meta_list_article

SPARQL_ENDPOINT = 'https://query.wikidata.org/sparql'
SPARQL_USER_AGENT = 'wiki-feeds-historic-figures-snapshot/1.0 (https://github.com/joshnicholas/wiki-feeds; local, manual run)'

TITLES_CACHE_PATH = Path('build/graph_cache/titles.parquet')
GLOBAL_PAGERANK_CACHE_PATH = Path('build/graph_cache/global_pagerank.npy')

OUTPUT_PATH = Path('input/20270102-historicFiguresCandidates.parquet')

# Occupations confirmed live to return within the public SPARQL endpoint's
# timeout - see the plan doc's Prior art section for the real counts each
# one returned. Deliberately spans elite, trade, and working-class
# occupations, not just the traditional "great men of history" set.
OCCUPATIONS = {
    'inventor': 'Q205375',
    'farmer': 'Q131512',
    'entrepreneur': 'Q131524',
    'priest': 'Q42603',
    'activist': 'Q15253558',
    'sailor': 'Q45199',
    'trade_unionist': 'Q15627169',
    'blacksmith': 'Q1639825',
    'fisher': 'Q331432',
    'miner': 'Q820037',
    'domestic_worker': 'Q54128',
}

ANGLO_NONEUROPE_COUNTRIES = ['wd:Q30', 'wd:Q16', 'wd:Q408', 'wd:Q664']  # US, Canada, Australia, NZ
EUROPE_CONTINENT = 'wd:Q46'

ANGLO_EURO_QUOTA = 0.40  # editorial call, not derived from population - see the plan doc


def sparql_query_with_retry(query: str, attempts: int = 4) -> list[dict]:
    """The public SPARQL endpoint genuinely, intermittently times out on real
    queries this build makes - confirmed directly (not assumed) by a run
    that failed this way with nothing else running concurrently. Bounded,
    visible retry, same spirit as wikipedia_graph_lib.request_with_backoff's
    existing 429 handling - not a silent catch-all."""
    for attempt in range(attempts):
        try:
            response = requests.get(
                SPARQL_ENDPOINT,
                params={'query': query, 'format': 'json'},
                headers={'User-Agent': SPARQL_USER_AGENT},
                timeout=90,
            )
            response.raise_for_status()
            return response.json()['results']['bindings']
        except requests.exceptions.RequestException as e:
            print(f'    SPARQL request failed ({e.__class__.__name__}) - retrying (attempt {attempt + 1}/{attempts})')
            time.sleep(15 * (attempt + 1))
    raise RuntimeError(f'SPARQL query still failing after {attempts} attempts - stopping')


def fetch_occupation_candidates(occupation_label: str, occupation_qid: str) -> pd.DataFrame:
    anglo_values = ', '.join(ANGLO_NONEUROPE_COUNTRIES)
    query = f'''
    SELECT ?enwikiTitle ?group WHERE {{
      ?item wdt:P106 wd:{occupation_qid} ; wdt:P570 ?dod ; wdt:P27 ?country .
      ?enwiki schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?enwikiTitle .
      BIND(
        IF(?country IN ({anglo_values}), "anglo_euro",
          IF(EXISTS {{ ?country wdt:P30 {EUROPE_CONTINENT} }}, "anglo_euro", "rest")
        ) AS ?group
      )
    }}
    '''
    rows = sparql_query_with_retry(query)
    return pd.DataFrame([{
        'title': row['enwikiTitle']['value'],
        'occupation': occupation_label,
        'is_anglo_euro': row['group']['value'] == 'anglo_euro',
    } for row in rows])


def compute_score(candidates: pd.DataFrame) -> pd.Series:
    """Bakes the 40/60 Anglo/Euro-vs-rest quota directly into a per-row
    score, so the existing generic sqrt(score)-weighted daily-picker sampling
    (unchanged, shared by every topic) already produces that split with no
    special-cased sampling code. Within each side, candidates are still
    weighted by sqrt(pagerank) relative to each other - only the two sides'
    *total* mass is fixed, not any individual candidate's rank within its
    side. See the plan doc's Mechanism depth section for the worked numbers
    this is based on."""
    sqrt_pagerank = np.sqrt(candidates['pagerank'].clip(lower=1e-12))
    weight = pd.Series(0.0, index=candidates.index)
    for is_anglo_euro, quota in [(True, ANGLO_EURO_QUOTA), (False, 1 - ANGLO_EURO_QUOTA)]:
        mask = candidates['is_anglo_euro'] == is_anglo_euro
        side_mass = sqrt_pagerank[mask].sum()
        weight[mask] = sqrt_pagerank[mask] * (quota / side_mass)
    return weight ** 2  # squared so the picker's own sqrt(score) recovers `weight` exactly


print('=== building historic-figures snapshot ===')

all_candidates = []
for occupation_label, occupation_qid in OCCUPATIONS.items():
    print(f'querying occupation "{occupation_label}" ({occupation_qid})...')
    occupation_candidates = fetch_occupation_candidates(occupation_label, occupation_qid)
    print(f'  {len(occupation_candidates)} candidates')
    all_candidates.append(occupation_candidates)

candidates = pd.concat(all_candidates, ignore_index=True)
print(f'\n{len(candidates)} raw candidates across {len(OCCUPATIONS)} occupations')

before = len(candidates)
candidates = candidates.drop_duplicates(subset='title', keep='first').reset_index(drop=True)
print(f'{before} -> {len(candidates)} after dropping duplicate titles (a person tagged with more than one occupation)')

before = len(candidates)
candidates = candidates[~candidates['title'].apply(_is_meta_list_article)].reset_index(drop=True)
print(f'{before} -> {len(candidates)} after dropping list/lists meta-articles')

print('looking up global PageRank (local, 0 live calls)...')
titles_df = pd.read_parquet(TITLES_CACHE_PATH)
global_pagerank = np.load(GLOBAL_PAGERANK_CACHE_PATH)
title_to_index = dict(zip(titles_df['title'], titles_df.index))

candidates['pagerank'] = candidates['title'].map(
    lambda t: global_pagerank[title_to_index[t]] if t in title_to_index else np.nan)
before = len(candidates)
candidates = candidates.dropna(subset=['pagerank']).reset_index(drop=True)
print(f'{before} -> {len(candidates)} after dropping titles not found in the graph cache')

print(f"\nanglo_euro: {candidates['is_anglo_euro'].sum()}, rest: {(~candidates['is_anglo_euro']).sum()} "
      f"({candidates['is_anglo_euro'].mean() * 100:.1f}% anglo_euro by raw candidate count, before the quota is applied)")

candidates['score'] = compute_score(candidates)

snapshot = candidates[['title', 'is_anglo_euro', 'pagerank', 'score']] \
    .sort_values('score', ascending=False).reset_index(drop=True)

print('\ntop 10 by score (after the 40/60 quota is baked in):')
print(candidates[['title', 'occupation', 'is_anglo_euro', 'pagerank', 'score']]
      .sort_values('score', ascending=False).head(10).to_string(index=False))

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
snapshot.to_parquet(OUTPUT_PATH, index=False)
print(f'\nsaved {len(snapshot)} candidates to {OUTPUT_PATH}')
