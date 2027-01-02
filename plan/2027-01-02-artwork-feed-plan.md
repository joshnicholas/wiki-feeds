# Artwork feed (paintings & drawings) - tag discovery + PageRank + keyword weighting

Rewrite of the same-day artwork-feed plan, after two real constraints changed the scoring
design: no new live-request volume anywhere (PageRank only - it's already built, free, and
local), and a concrete way to make landscapes, streetscapes, watercolours, and plein air
work show up more often than plain importance-ranking would give them. Still scoped to
paintings and drawings only, still one combined `artwork` feed.

## Goal & assumptions

- Discovery stays a single Wikidata SPARQL query (unchanged from the first draft, still the
  right fit - see that plan's Prior art section, not repeated here). Scoring changes: **global
  PageRank only**, no sitelinks, no pageviews - zero new live requests for the importance
  signal itself, since the graph cache is already built and sitting on disk.
- On top of PageRank, a **keyword/category weighting** layer lets specific tastes (landscapes,
  streetscapes, watercolours, plein air) get boosted without needing a second live-request-
  heavy signal - mostly free, with one real, honestly-flagged exception (plein air) where no
  clean structured signal exists at all.
- New: a **per-topic minimum word count of 200-300 words** at daily-pick time, lower than the
  existing 500-word default every other topic uses - painting/drawing articles run much
  shorter than biography/history articles on average (confirmed live, see below), and 500
  would reject far too many real, substantial-enough picks.
- Same infrastructure as every other topic: local hand-run snapshot builder → committed
  parquet → `scripts/generate_feeds.py` picks one unseen candidate per scheduled run (already
  twice daily, 4am/3pm Brisbane, per `crontab.example` - not a new cadence, just confirming
  the existing one already gives two fresh artwork picks a day once this feed exists).

## Prior art & research

Everything from the first draft's Prior art section still holds (the SPARQL-vs-category-crawl
comparison, the `exlimit=1` full-extract gotcha, the archived Wikidata-occupation precedent)
and isn't repeated here. New research for this rewrite, all checked live against the real
~11,790-row candidate pool the discovery query actually returns (not a 6-title illustrative
sample this time):

**The real PageRank distribution, and why "running out of famous artworks" is a smaller risk
than it sounds, but a real one for *specific tastes*.** Looked up the real global PageRank for
every one of the 11,790 SPARQL candidates directly in the already-built `build/graph_cache/`
(11,712 matched - the rest are redirects/recent titles not in the cached dump, dropped). The
real distribution:

| Percentile | Global PageRank |
|---|---|
| min | 7.7e-9 |
| 10% | 1.2e-8 |
| 50% (median) | 5.0e-8 |
| 90% | 1.5e-7 |
| 99% | 3.4e-7 |
| max | 3.4e-6 |

`scripts/generate_feeds.py` already samples with `sqrt(score)` weighting (damping fame, not
ranking by it directly) - checked what that damping actually does on this real pool: **the top
1% of candidates (117 of 11,712) hold only 3.1% of total sampling weight; the top 10% hold
19.9%; the top 25% hold 41.4%.** So literally running out of distinct artworks isn't the real
risk - sampling is already spread widely across the whole 11,712-item pool, not concentrated
on a handful of masterpieces. **The real risk is different and more specific:** looked at
which artworks actually have the *highest* raw PageRank, and **none of the top 8 are
landscapes, streetscapes, or watercolours** - they're almost all famous American history
paintings (`Declaration of Independence (painting)`, `Washington at Princeton`, `Surrender of
Lord Cornwallis`, etc.) plus the Mona Lisa. PageRank rewards being linked from lots of *other*
Wikipedia articles, and history-subject paintings get linked from history articles far more
than landscapes get linked from anywhere - a structural bias in the signal itself, not a pool-
size problem. This is the real, concrete case for the keyword/category weighting below - it's
solving a bias-in-the-signal problem, not a scarcity problem.

**Wikidata's genre (`P136`) and material-used (`P186`) claims can be pulled for free, in the
same single discovery query, with real (if uneven) coverage.** Extended the existing discovery
SPARQL query with two `OPTIONAL` clauses - confirmed live, no timeout, no second request:

```sparql
SELECT ?enwikiTitle
       (GROUP_CONCAT(DISTINCT ?genre; separator="|") AS ?genres)
       (GROUP_CONCAT(DISTINCT ?material; separator="|") AS ?materials) WHERE {
  VALUES ?artClass { wd:Q3305213 wd:Q93184 wd:Q15727816 }  # painting, drawing, painting series
  ?item wdt:P31 ?artClass .
  ?enwiki schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?enwikiTitle .
  OPTIONAL { ?item wdt:P136 ?genre . }     # genre, e.g. landscape painting, cityscape
  OPTIONAL { ?item wdt:P186 ?material . }  # material used, e.g. watercolor paint
}
GROUP BY ?enwikiTitle
```

Real counts within the actual 11,790-row pool, checked live: **772 candidates tagged
`Q191163` (landscape painting)**, **106 tagged `Q1935974` (cityscape - the real Wikidata item
used for streetscapes, confirmed via `Paris Street; Rainy Day`'s real claims)**, **54 tagged
`Q3374389` (watercolor paint as material)**. Watercolour coverage via this claim is genuinely
thin - cross-checked against Wikipedia's own `Category:Watercolor paintings` (143 direct
members, American spelling - `Category:Watercolour paintings`, British spelling, exists as an
empty/redirect category, a real, concrete gotcha worth flagging: only one spelling variant is
actually populated) and found real watercolours with **no** `P186` claim at all (e.g. `Funeral
of Sir Thomas Lawrence`, a genuine Turner watercolour, has zero `P136`/`P186`/`P135` claims on
Wikidata) - so Wikidata's claim coverage and Wikipedia's category coverage don't fully overlap,
and neither alone is complete.

**Plein air specifically has no usable structured signal at all - checked and confirmed, not
assumed.** Wikidata's `P135` (movement) has a real "en plein air" item (`Q829298`) - but only
**10 items in the whole of Wikidata** use it, confirmed via a direct `COUNT` query. Wikipedia's
own category namespace has no "Plein air paintings" category at all - confirmed via a direct
search returning zero results. This is an honest gap, not a design choice: neither of this
project's two existing structured-data sources (Wikidata claims, Wikipedia categories) can
reliably flag plein air works. See Approach below for the only real option (a text-keyword
check), flagged with its real limitation.

**Real article-length variance confirms the 200-300-word gate is the right range, not the
existing 500-word one.** From the first draft's live checks: `The Starry Night` 4,462 words,
`Almond Blossoms` 1,327, a real Toulouse-Lautrec painting 780 - but a real minor van Gogh
painting (`Avenue of Poplars at Sunset`) only 70 words, and `Triptych of the Sedano family`
426. At the existing 500-word gate, several genuinely substantial, real individual-painting
articles (400-450 words - a full provenance/composition/reception paragraph, just not a long
one) would be rejected and endlessly resampled. 200-300 words is long enough to rule out a
bare one-line stub but short enough to admit a real, complete short article about one specific
work - this is a deliberately different bar from the biography/history topics, not an
oversight.

## Approach

**Discovery: unchanged from the first draft** - the single Wikidata SPARQL query above,
returning title + genre + material for the whole ~11,790-candidate pool in one request.

**Scoring: global PageRank only, looked up locally, zero new requests:**

```python
import numpy as np
import pandas as pd

titles_df = pd.read_parquet('build/graph_cache/titles.parquet')
global_pagerank = np.load('build/graph_cache/global_pagerank.npy')
title_to_index = dict(zip(titles_df['title'], titles_df.index))

candidates['pagerank'] = candidates['title'].map(
    lambda t: global_pagerank[title_to_index[t]] if t in title_to_index else np.nan
)
candidates = candidates.dropna(subset=['pagerank'])  # titles not in the cached dump graph
```

This is the exact mechanism `README.md`'s PageRank section already documents in depth (see
that file rather than re-deriving the math here) - just a plain lookup, no personalized-
PageRank step, since there's no topic-specific seed list to personalize against here.

**Keyword/category weighting on top of PageRank - the actual mechanism for "more landscapes,
streetscapes, watercolours, plein air":**

```python
BOOSTS = {
    'landscape': 2.5,    # genre == Q191163
    'cityscape': 2.5,    # genre == Q1935974 (streetscapes/townscapes)
    'watercolor': 2.5,   # material == Q3374389, OR in Category:Watercolor paintings (+subcats)
    'plein_air': 2.0,    # keyword match only - see caveat below
}

def tag_multiplier(row):
    multiplier = 1.0
    if 'Q191163' in row['genres']:
        multiplier *= BOOSTS['landscape']
    if 'Q1935974' in row['genres']:
        multiplier *= BOOSTS['cityscape']
    if 'Q3374389' in row['materials'] or row['in_watercolor_category']:
        multiplier *= BOOSTS['watercolor']
    if row['plein_air_keyword_match']:
        multiplier *= BOOSTS['plein_air']
    return multiplier

candidates['score'] = np.sqrt(candidates['pagerank'].clip(lower=1e-12)) * candidates.apply(tag_multiplier, axis=1)
```

Multiplicative, not a normalized blend - deliberately simpler than the first draft's min-max
blend, and easier to reason about/tune: "2.5x more likely, all else equal" is a plain,
checkable statement; a normalized weighted-average score isn't. Multipliers stack for a work
that matches more than one tag (a watercolour landscape gets boosted twice), which is the
right behaviour here, not an accident.

**Plein air - the one tag with no structured signal, honestly flagged:** the only real option
is a keyword check against each candidate's already-needed intro text (`exintro=1`, batched -
the same call the stub/length filter already makes, so this is genuinely free, not a new
request) for "plein air" / "en plein air" / "painted outdoors" / "open air" - recall will be
incomplete (an article that never uses those words but is still a plein air piece won't match)
and this is being upfront about that rather than pretending a keyword check is equivalent to a
real classification.

## Mechanism depth - the boost, worked on real candidates from the real pool

Pulled two real candidates from the actual 11,712-row scored pool at comparable raw PageRank,
one landscape-tagged and one not:

| Title | Raw PageRank | Landscape-tagged? | `sqrt(PageRank)` | × boost | Final weight |
|---|---|---|---|---|---|
| Mountain Landscape with Rainbow | 4.219e-8 | yes | 2.054e-4 | × 2.5 | **5.135e-4** |
| La Bella Principessa | 4.799e-8 | no | 2.191e-4 | × 1.0 | **2.191e-4** |

Before the boost, these two score almost identically (both near the pool's median PageRank -
`La Bella Principessa` even scores marginally *higher* on raw PageRank alone). After the
landscape boost, `Mountain Landscape with Rainbow` is **~2.3x more likely to be sampled** than
the otherwise-comparable non-landscape work - a direct, checkable answer to "make landscapes
more common."

Worth being honest about scale too: Mona Lisa's raw `sqrt(PageRank)` is 1.470e-3 - even
`Mountain Landscape with Rainbow`'s *boosted* weight (5.135e-4) is still about 2.9x smaller
than that. A 2.5x boost meaningfully tilts the odds toward a genre the user wants more of; it
doesn't (and isn't meant to) make a minor landscape out-sample the single most famous painting
in the pool. If that's not tilted enough in practice once real picks start coming through,
the boost constant is the one number to raise - it's a tuning knob, not a fixed design
decision.

## Schematic

```
         ┌─────────────────────────────────────────────┐
         │  Wikidata SPARQL (1 live call)                │
         │  P31 in {painting, drawing, painting series}  │
         │  + has enwiki page                            │
         │  + OPTIONAL genre (P136), material (P186)     │
         └───────────────────┬───────────────────────────┘
                              │ ~11,790 candidates, titles + tags
                              ▼
         ┌─────────────────────────────────────────────┐
         │  look up each title's global PageRank in      │
         │  build/graph_cache/ (0 live calls, local)      │
         └───────────────────┬───────────────────────────┘
                              ▼
         ┌─────────────────────────────────────────────┐
         │  score = sqrt(PageRank) × tag multiplier       │
         │  (landscape/cityscape/watercolor/plein-air)    │
         │  drop list/lists titles                        │
         └───────────────────┬───────────────────────────┘
                              │ e.g. top N by score
                              ▼
         ┌─────────────────────────────────────────────┐
         │  batched prop=info byte-length stub filter     │
         │  (~40 calls at 50/batch, capped top N)          │
         └───────────────────┬───────────────────────────┘
                              ▼
         input/<date>-artworkCandidates.parquet
         (title, pagerank, genres, materials, score)
                              │
                              ▼
     scripts/generate_feeds.py - new TOPICS entry,
     min_word_count=250 (not the shared 500 default)
                              ▼
                   output/artwork.xml
```

**One small, real code change needed in `scripts/generate_feeds.py`** - `MIN_WORD_COUNT` is
currently one constant shared by all four topics; this adds a per-topic override, defaulting
to the existing 500 so nothing changes for the other three:

```python
MIN_WORD_COUNT = 500  # unchanged default for every topic that doesn't override it

TOPICS = [
    # ...existing three topics, unchanged, no 'min_word_count' key...
    {
        'slug': 'artwork',
        # ...
        'min_word_count': 250,  # paintings/drawings run much shorter - see Prior art
    },
]

# in pick_article():
min_word_count = topic.get('min_word_count', MIN_WORD_COUNT)
if count >= min_word_count:
    ...
```

## I/O & display contract

**Inputs:**
- Wikidata SPARQL - exactly 1 live call, now also returning genre/material, still 1 call
  total (confirmed live).
- `build/graph_cache/` - local, already-built, 0 live calls.
- Optional Tier-2 enrichment (not required for v1): a handful of targeted Wikipedia category
  crawls (`Category:Watercolor paintings` + its 2 subcats, `Category:Landscape paintings` +
  its 23 subcats, `Category:Cityscapes` + its 11 subcats) to catch real works Wikidata's claims
  miss (confirmed above - real watercolours exist with zero Wikidata claims) - on the order of
  10-20 extra calls, one-time, local, well within the existing per-topic budget norm.
- MediaWiki `prop=info` (byte length) - batched, capped to the top-scoring N candidates, same
  pattern as every other topic.
- `scripts/wiki_feed_lib.py`'s existing `fetch_article` (daily picker) - unchanged, already
  includes the artwork's own image via `piprop=original`.

**Outputs:**
- `input/<date>-artworkCandidates.parquet` - title, pagerank, genres, materials, score.
- `input/<date>-artworkSeen.csv`, `input/<date>-artworkTooShort.csv`.
- `output/artwork.xml`.
- One new `TOPICS` entry + the small `min_word_count` override in `scripts/generate_feeds.py`.

**Display:** RSS only, same as every other topic - no UI, no charts.

## Styling/CSS choices

Not applicable - RSS/XML only.

## Alternatives considered, with real tradeoffs

1. **PageRank + multiplicative tag boost (this plan).** Pros: zero new live requests for
   scoring itself (PageRank is free/local); the boost is a single, explainable number per tag,
   easy to tune without touching the rest of the pipeline. Cons: plein air has no real
   structured signal, so that one tag's boost relies on a best-effort keyword match, not a
   clean classification - an honest limitation, not a hidden one.
2. **Normalized multi-signal blend (the first draft's approach, dropped).** Pros: a principled
   single score. Cons: needed sitelinks (a live request per build, however cheap) for no longer-
   stated benefit once the user confirmed PageRank-only scoring is the actual goal here
   (minimizing requests) - replaced rather than kept as an unused option.
3. **Drop PageRank, rank purely by tag match.** Pros: simplest possible scoring - every
   landscape equally likely. Cons: throws away the one genuinely free, already-built importance
   signal this project has - would surface completely obscure, possibly low-quality landscape
   stub articles exactly as often as well-documented ones, with nothing to distinguish them.
4. **Wikipedia categories as the only tag source, no Wikidata claims.** Pros: catches the real
   watercolours Wikidata's `P186` claim misses. Cons: costs real extra requests for the *whole*
   11,790-candidate pool (not just a trimmed shortlist), since category membership can't be
   pulled in the same single SPARQL call the way genre/material can - promoted to an optional
   Tier-2 enrichment (scoped, cheap) rather than the primary source, for exactly this reason.

## Open questions

1. **Filename convention** - same open question as the first draft, unresolved: `AGENTS.md`'s
   date-prefixed camelCase rule vs. matching the four existing sibling builders'
   `build_<topic>_snapshot.py` pattern.
2. **Exact boost constants** (2.5x for landscape/cityscape/watercolor, 2.0x for plein air,
   above) are starting guesses, explicitly flagged as a tuning pass once real picks exist to
   judge against - raise or lower per tag once the feed's actually been read for a while.
3. **Tier-2 category enrichment** - worth doing from the start (catches real watercolours
   Wikidata's claims miss), or only if the claims-only version feels like it's under-serving
   watercolours in practice once real output exists?
4. **Plein air's keyword match** - worth keeping despite the real recall gap, or drop this one
   tag for now and revisit only if a better structured source turns up later (e.g. if Wikidata
   editors start using `P135`/`Q829298` more - only 10 uses today)?
5. **"Painting series" class inclusion** and the filename/naming tension are both unchanged
   from the first draft - see that version's Open Questions #1 and #2 for the detail, not
   repeated here.
