# wiki-feeds

RSS feeds that surface one random, substantial Wikipedia article per run, scoped to a
topic. See `plan/PLAN.md` for the design (methodology, request-budget reasoning, and the
planned-but-not-yet-built PageRank feature).

## Running things

All three daily pickers run from one entry point: `run.py` sequences them (as separate
subprocesses, so each still works exactly like running it directly), and one GitHub
Actions workflow (`.github/workflows/daily_feeds.yml`, 4am/3pm Brisbane time) runs
`run.py` and commits whatever changed. There's no per-topic workflow file anymore.

**Install dependencies:**

```
pip install -r requirements.txt                              # daily pickers (fast, scheduled)
pip install -r requirements.txt -r requirements-local.txt     # local snapshot builders (adds scikit-learn)
```

**Wikipedia-artist-biography feed** (live, scheduled):

- Daily picker: `python3 20261229-generate_wikipedia_feed.py` — samples one unseen
  artist from `input/20261229-wikipedia_artists.parquet`, fetches their Wikipedia
  biography, writes `output/daily-artist.xml`, appends to
  `input/20261229-wikipedia_artists_seen.csv`. Runs automatically via `run.py` /
  `.github/workflows/daily_feeds.yml`.
- Snapshot builder (run by hand, occasionally, to refresh the candidate pool):
  `python3 20261229-wikipedia_artist_snapshot.py` — rebuilds
  `input/20261229-wikipedia_artists.parquet` from a Wikidata SPARQL query
  (painter/watercolourist occupations, born-year filter).

**Art-history topic feed** (built, not yet pushed/enabled - see Assumptions below):

- Snapshot builder (run by hand): `python3 20261229-build_art_history_snapshot.py` —
  discovers candidates via seed-link expansion, a depth-limited category crawl, Wikipedia
  full-text search, and one round of pseudo-relevance-feedback (promotes the
  highest-scoring genuine discoveries back into the seed set, then re-expands from
  those), scores everything by TF-IDF similarity to hand-picked seed/negative exemplars,
  re-ranks/re-weights the already-thresholded members by Personalized PageRank over their
  link subgraph (60% TF-IDF / 40% PageRank), and writes
  `input/art_history_candidates.parquet`. Backs up the previous version of that file
  (`input/art_history_candidates.backup-<timestamp>.parquet`) before overwriting it.
  Prints a score-distribution breakdown at the end for threshold tuning. Still under
  active tuning - seeds, category scope, and the score threshold have all changed across
  several reruns as real output got reviewed.
- Daily picker: `python3 20261229-generate_art_history_feed.py` — samples one unseen
  candidate weighted by `sqrt(score)`, **excluding hand-picked seeds from the sampling
  pool** (Josh already knows about those; the point is surfacing what the discovery
  process found on its own), fetches the full article, enforces the 800-word minimum
  (resampling on failure), writes `output/art-history.xml`, appends to
  `input/art_history_seen.csv`. Runs automatically via `run.py` /
  `.github/workflows/daily_feeds.yml`.

**Melbourne topic feed** (built, not yet pushed/enabled - see Assumptions below):

- Snapshot builder (run by hand): `python3 20261229-build_melbourne_snapshot.py` - same
  mechanism as art history (seed-link expansion, depth-limited category crawl, Wikipedia
  search, TF-IDF + PageRank scoring), but with `bootstrap_rounds=0` and a deliberately
  inclusive threshold (0.08) - this topic is explicitly about dimension *breadth*
  (Indigenous history, colonisation, weather, cars, sport, coffee, migrant stories, and
  dozens more - see `plan/PLAN.md`), so pseudo-relevance-feedback bootstrapping (which
  reinforces whatever's already strongest) and an aggressive threshold both work against
  the actual goal. Writes `input/melbourne_candidates.parquet`. First real run: 474
  requests, 2723 candidates kept out of 4185 scored. Surfaced a real false-positive
  pattern - sport category seeds cross-link to the *national* AFL competition structure,
  pulling in Sydney/Adelaide/Tasmania/Fremantle/Gold Coast club pages - fixed in the
  committed negatives/exclude patterns for future rebuilds, but ~39 already-saved rows
  from the first run haven't been removed from the snapshot yet (a file-overwrite action
  this session couldn't take on its own - see `plan/PLAN.md`'s Assumptions for the exact
  list, pending Josh's decision on whether to clean up now or at the next rebuild).
- Daily picker: `python3 20261229-generate_melbourne_feed.py` - samples one unseen
  candidate weighted by `sqrt(score)`, fetches the full article, enforces the 800-word
  minimum, writes `output/melbourne.xml`, appends to `input/melbourne_seen.csv`.
  **Unlike art history, hand-picked seeds are not excluded from sampling** - several
  dimensions only have 1-3 anchor seeds with no bootstrap round to grow discoveries
  around them, so excluding them would starve those dimensions in the actual feed.
  Runs automatically via `run.py` / `.github/workflows/daily_feeds.yml`.

## Architecture

Two shared library modules, imported by small per-topic scripts (no CLI flags - each
topic gets its own script, run in sequence by `run.py` under one shared GitHub Actions
workflow):

- **`wiki_snapshot_lib.py`** - the local, by-hand discovery/scoring half. Not used by any
  GitHub Action. Multi-signal candidate discovery (seed links/categories, category-tree
  crawl, Wikipedia search, optional Wikidata SPARQL) feeds one candidate pool, scored by
  TF-IDF cosine similarity to seed exemplars (minus similarity to negative exemplars,
  plus a small bonus for being found by more than one signal). Caches fetched article
  intro-text in a local SQLite file (`.snapshot_cache.sqlite`, gitignored) so repeated
  tuning runs don't refetch what they already have. All network calls go through one
  function that counts requests, sleeps between them, and backs off and retries on a 429
  rather than hammering Wikipedia or crashing.
- **`wiki_feed_lib.py`** - the fast, scheduled half. Fetches one article's full text,
  converts it to simple HTML, enforces a word-count minimum, builds and writes the RSS
  file, and reads/appends the per-topic "seen" log.

Each topic's snapshot (a parquet file under `input/`) is a static, hand-reviewed
candidate list that a topic's daily-picker script samples from - the picker itself makes
only a handful of requests per run (one sample, one article fetch, occasional resamples
if the word-count check fails).

## Assumptions

- Nothing in this repo has been committed or pushed yet this session - until that
  happens, none of the three feeds are actually running anywhere, regardless of whether
  their scripts/workflow exist locally.
- Candidate snapshots are rebuilt manually, by running a builder script by hand; nothing
  rebuilds them on a schedule.
- The art-history and Melbourne snapshots' score thresholds, seed lists, and category
  scope are all still being tuned against real output, not finalised. The Melbourne
  snapshot specifically still has ~39 confirmed interstate-sport false positives sitting
  in `input/melbourne_candidates.parquet` from its first run, not yet removed.
- All three topics share one GitHub Actions workflow (`daily_feeds.yml`) running one
  entry point (`run.py`), not a workflow per topic. If one topic's script fails, the
  others still get their turn in that same run - `run.py` catches each failure, keeps
  going, and exits non-zero at the end if anything failed, so the Action still shows up
  as needing attention.
- No automated tests exist for either feed.
- The daily picker's only retry logic is resampling (capped at 10 attempts) when a picked
  article's real word count comes in under the minimum - there are no retries for
  network failures in the daily picker itself (the snapshot builder's network calls do
  retry on a 429, with backoff).
