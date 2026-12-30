December 30, 2026

Added a namesake-disambiguation filter to `build/wikipedia_graph_lib.py`
(`_is_namesake_disambiguation()`, called from `build_topic_snapshot()`)
per `plan/2026-12-30-namesake-disambiguation-filter-plan.md`'s Schematic.
A seed with a common name (George Lambert, Fred Williams, John Glover)
was pulling in Wikipedia's unrelated namesakes - cricketers, Viscounts, a
VC recipient - because the text-relevance filter's TF-IDF score sees a
shared name as content overlap. Drops any non-seed candidate whose title
starts with `<seed> (` or `<seed>, `, matching Wikipedia's own
disambiguation-suffix convention. Re-filtered the three already-saved
candidate parquets directly (no rebuild needed - pure title-string
matching against data already in hand) rather than re-running the full
build: artist 6,074 -> 5,913 (161 dropped), art_history 4,477 -> 4,404
(73 dropped), melbourne 7,835 -> 7,746 (89 dropped). Known cost: the same
punctuation also covers genuine sub-topics about a seed, not just
different people - e.g. `Las Meninas (Picasso)` and `Girl with a Pearl
Earring (novel)`/`(film)` got dropped along with the real noise. Net
effect confirmed clearly positive on the real data either way.

---

December 30, 2026

Added a persistent "too short" rejection cache to the daily picker
(`scripts/generate_feeds.py`). Previously, if the picker sampled a
candidate whose article came in under `MIN_WORD_COUNT`, it resampled but
threw that result away - so the same short article could get re-fetched
and re-rejected forever, every time it was randomly sampled again on a
later day. Each topic now gets a `<topic>_too_short.csv` file (reusing
the existing `load_seen`/`record_seen` helpers from
`scripts/wiki_feed_lib.py`, which already did exactly this shape of
work for the "already shown" list) - a title only ever gets fetched and
checked once. Generalised `record_seen`'s hardcoded `shown_on` column
name into an optional `date_column` parameter so this second list's
column can be honestly called `rejected_on` instead.

---

December 30, 2026

Rebuilt all three topic snapshots (artist, art_history, melbourne) with
Josh's much larger seed lists, `TOP_K` raised from 5000 to 10000, and
`min_article_bytes` lowered from the 3000 default to 2000 (proportional
to the picker's word-count gate having dropped to 500). Also flipped
`wikipedia_artist`'s `exclude_seeds_from_sampling` to `False` in
`scripts/generate_feeds.py`, matching art_history and melbourne - all
three topics now let their own seeds come up as the actual daily pick,
not just use them to shape discovery. Results: artist 6,074 candidates
(409 seeds / 5,665 discoveries), art_history 4,477 (168 / 4,309),
melbourne 7,835 (470 / 7,365).

---

December 30, 2026

Found and fixed a second, more serious bug in the dump-based graph
builder: `_iter_table_rows`/`_iter_pagelinks_rows` in
`build/wikipedia_graph_lib.py` decoded the dump files as `latin-1`
instead of their actual `utf-8` encoding. Latin-1 never raises a decode
error on any byte, which is exactly why this went unnoticed - it silently
turned every multi-byte UTF-8 character into 2+ wrong ones ('Albrecht
DÃ¼rer' instead of 'Albrecht Dürer') rather than erroring where it could
be noticed. Found by noticing nearly all of the newly-added art-history
seeds still reported as "not found" shared one pattern: a diacritic.
Verified the fix directly against the cached data (`'...DÃ¼rer'.encode
('latin-1').decode('utf-8')` recovers `'...Dürer'`) before trusting it.
Patched the already-built `build/graph_cache/titles.parquet` in place
(1.56 million of its 19.4 million titles were affected) rather than
re-running the ~1 hour graph build, since the adjacency matrix and
PageRank are purely integer-indexed and were never affected by this -
only the title strings were wrong. Changed the source to `utf-8` with
`errors='replace'` so a future from-scratch rebuild doesn't reintroduce
it.

---

December 30, 2026

Ran the real Wikipedia dump download (~11.3GB) and graph build for the
first time, and it broke immediately: `mwsql` (a real, purpose-built
dump-parsing package, verified to exist before depending on it) crashed
with an opaque `IndexError` on the actual files. Root cause, found by
decompressing and inspecting the real dumps directly rather than guessing:
Wikipedia's current dumps write one tuple per line (a bare
`INSERT INTO ... VALUES` header, then one row per line), not the
single-line-per-INSERT format `mwsql` assumes - a genuine library/data
mismatch, not corruption (verified the downloaded files' sizes and gzip
integrity matched exactly before looking further). Dropped `mwsql` and
wrote a direct parser against the confirmed real format. Benchmarked a
generic CSV-safe row parser against a fast comma-split path for
`pagelinks` specifically (its three columns are all plain NOT NULL
integers, no quoting possible) - 2.5M rows/sec on real data - before
committing to a multi-hour run on the slow path.

The real graph turned out far bigger than the "~30 seconds" / "~160M
links" figures quoted online: `pagelinks.sql.gz` alone had 1.68 *billion*
rows (866M from namespace-0 articles, correctly filtered from the rest -
confirmed directly after "edges kept" went suspiciously flat for 800M+
consecutive rows, rather than assuming that was fine). Final graph: 19.4M
nodes, 733.6M edges, built in roughly an hour total. Corrected the "~30
seconds" claim in the library's docstring and README once the real timing
was known, rather than leaving an inaccurate comment in place.

---

December 30, 2026

Removed the GitHub Actions workflow and moved scheduling to a Raspberry Pi
Zero 2 W cron job instead (the same Pi `pings` already runs on) - `run.py`
is the one entry point the crontab calls, and it now commits/pushes itself
rather than relying on a hosted runner. Consolidated the three separate
`generate_<topic>_feed.py` daily-picker scripts into one
(`scripts/generate_feeds.py`, a `TOPICS` list plus one shared pick/publish
function) - folded the artist feed onto the same shared library the other
two already used, rather than keeping its own independent copy. Moved
scripts into `build/` (run on Josh's own machine only) and `scripts/` (run
on the Pi) subfolders, with the superseded live-API approach preserved in
`archive/` rather than deleted.

Replaced the live-API multi-signal discovery + induced-subgraph PageRank
approach for all three feeds (artist, art history, Melbourne) with
Personalized/global PageRank ratio scoring over a locally-parsed copy of
Wikipedia's full link graph (`build/wikipedia_graph_lib.py`), per
`plan/20261230-wikipedia_dump_pagerank_plan.md`. Verified `mwsql` as a
real, purpose-built dump parser before depending on it, and checked the
actual current `page`/`redirect`/`pagelinks`/`linktarget` schema directly
against the live dump files (confirming the 2024+ `linktarget`
normalization) before writing the parser against guessed column names.
Verified the PageRank power-iteration math against small synthetic graphs
(a symmetric cycle converges to uniform ranks, a dangling node doesn't
lose its rank mass, personalization actually biases toward seeds) before
trusting it against real data. Dropped pseudo-relevance-feedback
bootstrapping entirely - no longer needed once discovery runs over the
real, complete graph rather than whatever a live-API crawl happened to
find. Kept the TF-IDF text-relevance filter as a sanity check on the
ratio-ranked candidates, per Josh's explicit call. Artist feed gained a
genuine multi-dimensional seed list for the first time (it previously had
none - discovery was pure Wikidata-occupation-query, not seed-based at
all); lost its WikiArt-gallery-link enrichment in the consolidation
(flagging this as a deliberately dropped feature, not an oversight).

Rewrote README.md in full - Pi setup/operation instructions moved to the
top, and a detailed, close-to-line-by-line walkthrough of how the graph
gets built, how PageRank and the ratio score actually work, and how the
daily picker samples, added underneath - the explicit point of the file is
now understanding the process, not just how to invoke it.

Revised the news-companion plan (`plan/20261230-news_companion_plan.md`)
twice after further discussion: first replacing hand-curated topic
clusters with local NER + embedding-similarity models once Josh said he
can't maintain hand-defined clusters, then replacing *that* with a fully
deterministic approach (regex-based entity detection + TF-IDF word-overlap
similarity, no model running anywhere, local or remote) once the hardware
was confirmed as the same 512MB Pi Zero 2 W and Josh chose zero model risk
over the semantic-matching quality a model would have added. The real,
accepted limitation - word-overlap only, won't catch same-subject stories
that don't share vocabulary - is stated plainly in the plan rather than
glossed over.

Changed changelog entries to date-only timestamps (no time-of-day) per
Josh's request - multiple same-day entries stay separate, not merged.

---

December 29, 2026

Wrote and wired in the art-history daily-picker script
(`20261229-generate_art_history_feed.py`) and its GitHub Actions workflow
(`.github/workflows/art_history_feed.yml`, same 4am/3pm Brisbane schedule as
the artist feed) - the previously-missing "fast, scheduled" half of this
topic. Samples weighted by `sqrt(score)`, explicitly excluding hand-picked
seeds from the sampling pool (Josh already knows about those; the point is
surfacing what the discovery process found on its own).

Also, since the last entry: finished wiring Personalized PageRank into
`wiki_snapshot_lib.py` (60% TF-IDF / 40% PageRank blend, scoped only to
candidates that already cleared the TF-IDF threshold - it re-weights within
the topic, it doesn't get a vote on membership - and runs on every local
build, not as a separate pass). Loosened the category-crawl exclude patterns
after drawing a clearer line: exclude genuine meta-works (journals, books
about X, encyclopedias, TV series about X) and real fan-out/off-topic risks,
but stop excluding people (painters, collectors, historians) and real
content that isn't actually "meta" (lost works, manifestos, controversies,
materials/pigments). Added roughly 50 more hand-picked seeds across two
rounds, including ~30 specific landmark paintings (The Starry Night,
Guernica, Primavera, The Great Wave off Kanagawa, etc.) and - after
confirming there's no clean per-medium Wikipedia category for J. M. W.
Turner specifically - 5 of his works whose lead text actually says
"watercolour", plus `Category:Watercolor paintings` and `Category:Paintings
by J. M. W. Turner` added directly as category-crawl roots. Raised
`max_categories_visited` to 400 and `max_candidates` to 10000 to reach
further into `Category:Paintings by artist`. The threshold moved from 0.15
(758 candidates - the real bottleneck, most of the ~4200 scored candidates
were being discarded by the cutoff, not by discovery) down to 0.08 (3926
candidates - genuinely into "thousands," though with some out-of-scope tail
noise like bronze casts and archaeological dating methods) and back up to
0.10 as a middle ground.

---

December 29, 2026

Added this README and CHANGELOG, since the project now has real, running
infrastructure rather than template scaffolding. Fixed a missing dependency
(`scikit-learn`, used by the local snapshot builder but absent from
`requirements.txt`) by splitting it into a new `requirements-local.txt`
rather than adding it to the daily pickers' install. Added a
score-distribution diagnostic to `wiki_snapshot_lib.py` so the next
threshold-tuning pass can be based on real numbers instead of another
guess-and-rerun cycle.

---

December 29, 2026

Wrote a plan (in `plan/PLAN.md`) for a second importance-ranking signal -
Personalized PageRank over the link graph between discovered candidates,
seeded from the hand-picked exemplars - to sit alongside the existing
TF-IDF relevance score. Not built yet at this point. Came out of checking
whether an existing package already solves "thematically linked pages with
importance ranking"; the answer is no single package does both halves, but
Personalized PageRank via `networkx` is the established answer to the
importance half, and the snapshot builder already fetches most of the data
it needs.

---

December 29, 2026

Iteratively tuned the art-history snapshot builder against real output from
several local runs:

- Dropped `Category:Painting` and `Category:Illustration` as category-crawl
  seeds after both pulled in off-topic content - generic paint
  products/activities (paint rollers, paint mixing) via Painting's direct
  members, and children's-book-illustrator biographies (which then
  cross-linked to unrelated people, including a stray historical caricature
  article and an unrelated John Oliver TV segment) via Illustration. Added
  `Category:Paintings` instead, scoped to its movement/period/subject
  branches, specifically to surface more individual artworks.
- Added roughly 30 more hand-picked seed exemplars across regional art
  traditions, specific landmark artworks, and more techniques/materials.
- Added one round of pseudo-relevance-feedback bootstrapping: the
  highest-scoring genuine discoveries get promoted into the seed set, then
  re-expanded from, so discovery isn't limited to what we thought to seed
  by hand.
- Fixed a bug where the candidate pool was capped at 200 by raw discovery
  order *before* scoring, silently discarding most of what the category
  crawl found (thousands of articles never got scored at all). Raised the
  cap substantially.
- Added 429 backoff/retry and a Wikimedia-policy-compliant `User-Agent`
  (with a contact URL) after a real run got rate-limited by Wikipedia.
- Added automatic backup of the previous snapshot file before each
  overwrite, so a rerun can never silently destroy the prior version.

---

December 29, 2026

Built the first version of the shared library split - `wiki_feed_lib.py`
for the fast, scheduled daily-picker half, `wiki_snapshot_lib.py` for the
slow, local discovery/scoring half - and the first art-history snapshot
builder, implementing the hybrid multi-signal discovery plus TF-IDF ranking
approach from the plan.

---

December 29, 2026

Wrote `plan/PLAN.md` for a framework to generate topic-scoped Wikipedia RSS
feeds, starting with Australian history, Sri Lankan history, and art
history. Revised its methodology from a pure category-tree crawl to a
hybrid discovery-plus-ranking approach (seed/negative exemplars, multi-signal
discovery, TF-IDF scoring) after identifying that category tags alone miss
notable topics that aren't filed under an obvious category.

---

December 29, 2026

Migrated the Wikipedia-artist-biography RSS feed (generator script,
Wikidata-snapshot builder, candidate database, seen-log, and GitHub Actions
workflow) from the `2026-art-feed` repo into this one, and removed it from
that repo - consolidating all Wikipedia-feed work here.
