# wiki-feeds

RSS feeds that surface one random, substantial Wikipedia article per run, scoped to a
topic, picked to be interesting and important but not necessarily obvious. Three feeds
right now: a random artist biography, a random art-history article, a random Melbourne
article. See `plan/PLAN.md` and `plan/20261230-wikipedia_dump_pagerank_plan.md` for the
design history and reasoning - this file is about how to run things and how the pieces
actually work.

## Running things

### On the Raspberry Pi (the four scheduled feeds)

This is the same Pi Zero 2 W that already runs the `pings` repo's cron job.

**Connect:**

```bash
ssh <your-username>@<hostname>.local
```

**Run everything by hand, once:**

```bash
cd ~/wiki-feeds
source venv/bin/activate   # or just call venv/bin/python3 directly, see crontab.example
python3 run.py
```

**Edit the crontab:**

```bash
crontab -e
```

`crontab -l` shows what's installed. See `crontab.example` for the reference format -
paste it in and fix the home-directory path if your username isn't `pi`.

**Watch it run for real:**

```bash
tail -f ~/wiki-feeds/wiki-feeds.log
```

**Setup on a fresh clone:** see `pi-setup.md` (gitignored, not tracked in this repo).

### On your own machine (building/refreshing a topic's candidate database)

This never runs on the Pi - it's slow, needs ~11GB of downloaded data, and the Pi has
512MB of RAM to work with.

**One-time setup, or whenever you want to refresh against newer Wikipedia data:**

1. Download four files from `https://dumps.wikimedia.org/enwiki/latest/` into
   `build/dumps/` (create the folder, keep the original filenames):
   `enwiki-latest-page.sql.gz` (~2.45GB), `enwiki-latest-redirect.sql.gz` (~189MB),
   `enwiki-latest-pagelinks.sql.gz` (~7.21GB), `enwiki-latest-linktarget.sql.gz`
   (~1.46GB). ~11.3GB total - this is the slow part, budget real time for it.
2. Install the build-only dependencies: `pip install -r requirements.txt -r
   requirements-local.txt`
3. Build the graph cache (see "How the graph gets built" below for what this actually
   does): `python3 build/build_wikipedia_graph.py`. This is also slow - the real run
   this was built against took about an hour end to end (see that section for the real
   numbers: 19.4M nodes, 733.6M edges, parsed from a 1.68 billion-row pagelinks table).
   Only needs re-running when you want to refresh against newer dumps, not per topic.
4. Build or refresh a topic's candidates: `python3 build/build_artist_snapshot.py`,
   `python3 build/build_art_history_snapshot.py`, or `python3
   build/build_melbourne_snapshot.py`. Each reuses the already-built graph cache, so
   this step is fast - it's the personalized-PageRank-plus-text-filter part, not the
   slow parsing part.

## How the graph gets built - `build/wikipedia_graph_lib.py`

This is the part worth understanding in detail, since it's the actual mechanism behind
"interesting but not obvious" - see `plan/20261230-wikipedia_dump_pagerank_plan.md`'s
Research section for the theory; this is how it's actually implemented.

**Step 1 - parse the dump's own format directly, don't trust a library's assumptions
about it.** The first version of this used `mwsql`, a real, purpose-built package for
parsing exactly these dump tables - and it crashed on the real files with an opaque
`IndexError`. The actual cause, found by decompressing and inspecting the real files
directly rather than guessing: Wikipedia's current dumps write one tuple per line (a bare
`INSERT INTO `page` VALUES` header line, then one `(field,field,...),` line per row, the
last one ending `);` instead of `,`), not the single-line-per-INSERT format `mwsql`
assumes. `_iter_table_rows` reads this real format directly:

```python
for line in f:                               # gzip text mode, utf-8, errors='replace'
    line = line.strip()
    if not line.startswith('('):
        continue                             # header/comment/DROP TABLE/etc. lines
    if line.endswith(';') or line.endswith(','):
        line = line[:-1]
    inner = line[1:-1]                       # strip the outer ( and )
    yield next(csv.reader([inner], ...))      # csv.reader handles quoted/escaped titles
```

`utf-8`, not `latin-1` - the dumps are real UTF-8 text. An earlier version of this used
`latin-1` specifically because it never raises a decode error (it maps every byte 0-255
to a character 1:1), which seemed like the safe choice streaming through gigabytes of
someone else's data - but that was the actual bug, not a safety net: latin-1 decodes
every UTF-8 multi-byte sequence into 2+ *wrong* characters without ever complaining, so
every accented or non-Latin title came out mojibake'd ('Albrecht DÃ¼rer' instead of
'Albrecht Dürer') - silently, across 1.56 million of the graph's 19.4 million titles,
found only because most of a batch of newly-added seeds containing diacritics turned up
as "not found in the graph." `errors='replace'` keeps the same "never crash on bad
bytes" property for the rare genuinely-invalid byte, without paying for it on every
accented title in the dump.

**Step 2 - four tables, four jobs:**
- `_parse_page_table` reads `page.sql.gz`, keeps only namespace-0 (real article) rows,
  and returns `{page_id: title}` plus the set of page_ids that are themselves redirects
  (`page_is_redirect == 1`).
- `_parse_redirect_table` reads `redirect.sql.gz`: `{redirecting page_id: target title}`.
  A redirect row doesn't give you the target's page_id directly, just its title - you
  look that up in the page-table's title map afterward.
- `_parse_linktarget_table` reads `linktarget.sql.gz`: `{lt_id: title}`. This table exists
  because of a 2024+ schema change - `pagelinks` used to store the target title directly,
  now it stores a numeric `lt_id` that points into this table instead, presumably to
  deduplicate storage across the enormous number of repeated link targets.
- `_resolve_redirect` chases a redirect to its real target, capped at 3 hops as a safety
  net (Wikipedia itself disallows double redirects, but a dump is a frozen snapshot and
  could have a stale one) - resolved once for every redirect up front, not repeatedly
  during the big edge-building loop below.

**Step 3 - the actual edge-building loop, which is the slow part.** `pagelinks.sql.gz`
turned out to hold 1.68 *billion* rows in the real run this was built against - far past
the "~160M links" figure quoted online, which undersold the real graph's size. For every
row: skip it if the source isn't a namespace-0 article (866M of the 1.68B rows were -
the rest were Talk/User/etc. pages, confirmed directly rather than assumed once the
"edges kept" count went suspiciously flat partway through a real run); look up its
`pl_target_id` in the linktarget map to get a title; look up that title in the
page-table's title map to get a target page_id; if that target is itself a redirect,
follow it to its real target; record the edge. `_iter_pagelinks_rows` is a separate, faster
path from `_iter_table_rows` specifically for this table - its three columns
(`pl_from`, `pl_from_namespace`, `pl_target_id`) are all plain NOT NULL integers with no
possible quoting, so a bare `.split(',')` is correct and avoids paying for a `csv.reader`
object on every one of 1.68 billion rows (benchmarked at 2.5M rows/sec on real data vs.
the much slower generic path). Even so, the real run took about 45 minutes for this step
alone - there's no way around a plain Python loop being slow at this many rows, and that's
the honest reason the whole graph-build step takes roughly an hour, not the "~30 seconds"
figure floating around online (that figure is for the next step, once the graph already
exists as a matrix in memory - and even that ran several minutes at this graph's real
size, 19.4M nodes and 733.6M edges, not 30 seconds).

**Step 4 - build the sparse matrix.** Every kept edge becomes a `(source, target)` pair of
raw Wikipedia page_ids. Page_ids are large and sparse (not a clean 0..N range), so
`id_to_index` remaps every page_id to a dense index, and `scipy.sparse.coo_matrix` builds
the actual adjacency matrix from those remapped integer arrays - `coo_matrix` takes `(data,
(row_indices, col_indices))` directly, which is why the edge lists get converted to numpy
arrays via `np.fromiter` rather than stored as Python objects the whole way through
(a plain Python list of a few hundred million int pairs would use many times more memory
than numpy's packed integer arrays). `.tocsr()` converts to the format the PageRank power
iteration actually wants (fast row-slicing and matrix-vector multiplication).

**Step 5 - cache it.** `scipy.sparse.save_npz` for the matrix, parquet for the id/title
lookup, `.npy` for the global PageRank vector computed once right here. Everything lands
in `build/graph_cache/` (gitignored - it's derived data, regenerate it from the dumps
rather than versioning it).

## How PageRank actually gets computed - `compute_pagerank`

Plain power iteration, not a library call (`networkx.pagerank` isn't built for graphs
with millions of nodes and hundreds of millions of edges at reasonable speed; this uses
`scipy.sparse` matrix-vector multiplication directly, which is what's actually fast at
this scale). The whole function, unabridged:

```python
def compute_pagerank(adjacency, personalization, alpha=0.85, max_iter=100, tol=1e-8):
    n = adjacency.shape[0]
    out_degree = np.asarray(adjacency.sum(axis=1)).flatten()
    dangling = out_degree == 0
    inv_out_degree = np.divide(1.0, out_degree, out=np.zeros(n), where=out_degree > 0)
    transition = sp.diags(inv_out_degree) @ adjacency  # row-stochastic

    v = personalization if personalization is not None else np.full(n, 1.0 / n)
    r = v.copy()
    for _ in range(max_iter):
        dangling_mass = r[dangling].sum()
        r_next = alpha * (transition.T @ r) + alpha * dangling_mass * v + (1 - alpha) * v
        r_next /= r_next.sum()  # correct for floating-point drift each iteration
        if np.abs(r_next - r).sum() < tol:
            r = r_next
            break
        r = r_next
    return r
```

Walking through it piece by piece:

**Setup, before any iteration happens:**

```python
out_degree = np.asarray(adjacency.sum(axis=1)).flatten()
dangling = out_degree == 0
inv_out_degree = np.divide(1.0, out_degree, out=np.zeros(n), where=out_degree > 0)
transition = sp.diags(inv_out_degree) @ adjacency
```

`out_degree` is how many outbound links each page has - summing a sparse adjacency
matrix's rows. `dangling` marks pages with zero outbound links (a stub, or a page that
only ever gets linked *to*) - these have nothing to pass rank through, which matters
later. `inv_out_degree` is `1/out_degree`, computed with `where=out_degree > 0` so a
dangling page gets `0` instead of a divide-by-zero. `sp.diags(inv_out_degree) @
adjacency` multiplies every row of the adjacency matrix by that row's own `1/out_degree`
- the result is **row-stochastic** (every row sums to exactly 1, except dangling rows,
which stay all-zero). This is the "if you're standing on this page, you have an equal
chance of clicking any one of its outbound links" matrix - literally a transition matrix
for a random walk.

**The restart vector, `v` - this one argument is the entire difference between global
and personalized PageRank:**

```python
v = personalization if personalization is not None else np.full(n, 1.0 / n)
```

Pass `personalization=None` and `v` becomes uniform over all 19.4M pages - "teleport
anywhere, equally" - that's plain global PageRank, computed once for the whole graph in
`build_graph_cache`. Pass a vector concentrated on a topic's seed pages (which is exactly
what `build_topic_snapshot` does - see below) and `v` becomes "teleport back to one of
this topic's seeds" - every other line of this function is identical either way; `v` is
the only thing that makes the walk *personalized*.

**The iteration itself, run once per loop until the ranks stop moving:**

```python
dangling_mass = r[dangling].sum()
r_next = alpha * (transition.T @ r) + alpha * dangling_mass * v + (1 - alpha) * v
r_next /= r_next.sum()
```

- `transition.T @ r` - the core PageRank step. `r` is the current rank estimate for
  every page; multiplying by the transpose of the transition matrix computes, for every
  page, "how much rank flows in from every page that links to it." This is the sparse
  matrix-vector multiply that makes the whole thing fast - `scipy.sparse` only does work
  for the actual non-zero edges, not all 19.4M² possible page pairs.
- `dangling_mass * v` - without this, rank that lands on a dangling page (nothing to pass
  it onward) would simply vanish every iteration, and the total rank mass would leak away
  instead of staying conserved. `dangling_mass` is exactly how much rank mass is
  currently sitting on dangling pages; this line puts it back into circulation,
  distributed according to the restart vector `v` - the same place a random surfer who
  hit a dead end would teleport to.
- `(1 - alpha) * v` - the classic PageRank random-restart term: with probability
  `1 - alpha` (here, 15%) at every step, the random surfer ignores links entirely and
  teleports straight to `v` instead of clicking through. This is what keeps the walk from
  ever getting permanently trapped in one corner of the graph, and - combined with
  `dangling_mass * v` - is the second place `v` (global vs. personalized) shapes the
  result.
- `r_next /= r_next.sum()` - renormalizes back to summing to 1 each iteration, correcting
  the small floating-point drift that would otherwise accumulate over up to 100 iterations
  on a vector with 19.4M entries.

The loop exits early once `np.abs(r_next - r).sum() < tol` - the rank estimate has
converged and further iterations wouldn't meaningfully change it - or after `max_iter`
(100) iterations regardless, as a hard ceiling.

Verified against small synthetic graphs before this was trusted against the real 11GB of
data (a symmetric 3-page cycle converges to exactly uniform ranks; a page with no
outlinks doesn't silently lose its rank mass; a page linked from a seed outranks an
isolated page under personalization) - see the git history for those tests if you want to
rerun them.

## The actual ranking signal - `compute_ratio_scores`

```python
def compute_ratio_scores(personalized, global_, epsilon=1e-12):
    return personalized / (global_ + epsilon)
```

One line of real logic, but it's the answer to "how do you find important-but-not-obvious
articles" (see the plan doc's Research section for the citations). `personalized` and
`global_` are both full-graph PageRank vectors from the exact same `compute_pagerank`
function above - the only difference between them is which `v` was passed in.
`personalized` is run with `v` concentrated on this topic's seeds; `global_` is the one
PageRank run once, with a uniform `v`, and cached in `build/graph_cache/` for every topic
to reuse. `epsilon` just guards the divide for the (rare, near-zero-global-rank) case
where a page is essentially invisible globally.

A page that's both personally important to this topic's seeds *and* globally famous (a
country, a world war) scores modestly on this ratio, since both numbers are large and
roughly cancel out. A page that's disproportionately connected to this topic's seed
neighbourhood *without* being independently Wikipedia-famous scores highly - that's the
actual "interesting, not obvious" signal, not a heuristic bolted on afterward.

**A concrete example, from the real cached graph and the real `art_history` seed list**
(`build/build_art_history_snapshot.py`'s 243 seeds):

| Page | Personalized PageRank (art-history seeds) | Global PageRank | Ratio |
|---|---|---|---|
| `Glaze (painting technique)` | 7.240e-04 | 2.871e-07 | **2521.3** |
| `World War II` | 3.410e-04 | 3.105e-04 | 1.1 |

`World War II` is globally one of the most-linked-to pages on all of Wikipedia (global
rank 26 out of 19,399,458) - it's also linked from a handful of art-history seeds (artists
whose work responded to it), so its *personalized* rank is nontrivial too (3.410e-04 -
actually higher than Glaze's). But both numbers are huge and close together, so the ratio
stays modest at 1.1 - this page would never stand out as an art-history *discovery*,
because nothing about its prominence is specific to art history.

`Glaze (painting technique)` is the opposite shape: a real, specific painting technique
that's one or two hops from a large fraction of the painter/technique seeds (anyone
discussing oil painting technique links to it), so its personalized rank (7.240e-04) is
actually higher than World War II's - but almost nobody outside painting has any reason to
link to it, so its global rank is tiny: 2.871e-07, rank 500,301 out of 19,399,458 (merely
"somewhat obscure," not exotic). Dividing personalized by global is what turns that into a
2521x ratio - the score that actually surfaces it as a high-ranking discovery (`score ≈
2521` in the real `art_history_candidates.parquet`, not itself a seed) - exactly the
"important within this topic, not independently famous" article this whole mechanism
exists to find. For reference, the same two numbers for `Linear perspective` (a seed) -
global rank far lower still, personalized rank close to Glaze's - give a ratio of ~90,067:
the more genuinely topic-specific and globally obscure a page is, the more extreme this
number gets.

## The text-relevance filter - kept on purpose

Even with the ratio score, a handful of candidates can still be structurally
well-connected but thematically wrong. `build_topic_snapshot` takes the top `top_k`
candidates by ratio score, fetches their intro text (batched, live Wikipedia API calls -
the only live requests this whole process makes, and only for a bounded top-K, not for
discovery), and scores them by TF-IDF cosine similarity to the topic's seed exemplars
minus similarity to its negative exemplars. Only candidates clearing a `threshold` on
*that* score end up in the final snapshot - the ratio score decides the ranking/ordering
and the daily picker's sampling weight; the text filter decides membership.

## The namesake-disambiguation filter

A real gap the text-relevance filter doesn't catch on its own: a seed with a common name
(`George Lambert`, `Fred Williams`, `John Glover`) pulls in Wikipedia's *other* namesakes -
a cricketer, a Viscount, a VC recipient - because the TF-IDF similarity score sees the
literal shared name tokens as content overlap, not because their biographies are actually
related. Checked directly against the real cached graph before writing the fix (see
`plan/2026-12-30-namesake-disambiguation-filter-plan.md`'s Research section): they're
*not* one hop apart via a shared disambiguation page, so the exact graph mechanism wasn't
chased down further - the fix targets the title text, not the graph path, so it doesn't
need to know why the ratio score was inflated too.

`_is_namesake_disambiguation()` in `build/wikipedia_graph_lib.py` drops any non-seed
candidate whose title starts with `<some seed's exact title> (` or `<seed>, ` - matching
Wikipedia's own disambiguation-suffix conventions (`Name (occupation)`,
`Name, Nth Viscount X`). It's a blunt string check, not a semantic one, so it has a real
false-positive cost of its own: Wikipedia uses the *same* punctuation for sub-topics
genuinely about a seed, not just for disambiguating a different person - e.g.
`Las Meninas (Picasso)` (Picasso's own variations on the painting), `Girl with a Pearl
Earring (novel)`/`(film)` (adaptations of the seed painting), or `Eadweard Muybridge,
Zoopraxographer` (a work about the seed artist, caught by the comma pattern). Confirmed
on the real rebuilt data: dropped 161/6074 artist candidates, 73/4477 art_history, and
89/7835 melbourne - overwhelmingly real namesake noise (sports-people and politicians
sharing a painter's name), with a smaller number of these legitimate misses mixed in.

## The daily picker - `scripts/generate_feeds.py` + `scripts/wiki_feed_lib.py`

Runs on the Pi, reads whatever `build/build_<topic>_snapshot.py` last produced, and does,
per topic: drop already-seen titles (and hand-picked seeds, for topics configured that
way - see the `TOPICS` list's comments), sample one candidate weighted by
`sqrt(score)` (damped so it's not purely popularity-biased), fetch that one article's
full text live, check it's at least 800 words (resampling up to 10 times if not), convert
it to simple HTML (`wiki_feed_lib.extract_to_html` - one paragraph per newline-separated
line in Wikipedia's extract text, *not* per blank line; Wikipedia doesn't use blank lines
between paragraphs, which was a real bug here once), build the RSS XML, write it, and
record the pick as seen.

## File map

- `run.py` - the Pi cron entry point: runs `scripts/generate_feeds.py`, then commits and
  pushes whatever changed.
- `scripts/generate_feeds.py` - all four topics' daily picks, one process.
- `scripts/wiki_feed_lib.py` - shared helpers for the picker (fetch article, HTML,
  RSS-writing, seen-log).
- `build/build_wikipedia_graph.py` - one-time/occasional: parses the dumps, builds and
  caches the graph + global PageRank.
- `build/wikipedia_graph_lib.py` - shared helpers for the builders (graph parsing,
  PageRank, ratio scoring, the text-relevance filter).
- `build/build_artist_snapshot.py`, `build/build_art_history_snapshot.py`,
  `build/build_melbourne_snapshot.py`, `build/build_sri_lanka_snapshot.py` - per-topic
  seed/negative lists and parameters.
- `build/dumps/` - the raw downloaded SQL dumps (gitignored).
- `build/graph_cache/` - the parsed graph + global PageRank (gitignored, derived from
  the dumps).
- `archive/` - the previous, live-API-based approach (multi-signal discovery + induced-
  subgraph PageRank + bootstrapping), kept for reference, not run anymore.
- `plan/` - design docs (gitignored - see `.gitignore`, this is deliberate).

## Assumptions

- The Pi never runs anything in `build/` - no dump files, no graph cache, none of the
  build-only dependencies (`scikit-learn`, `scipy`, `mwsql`). It only ever reads the
  committed candidate parquet files under `input/`.
- Refreshing a topic's candidates is a manual, occasional action on the machine that runs
  the build scripts - nothing rebuilds them on a schedule.
- `build/build_wikipedia_graph.py` needs re-running (deleting `build/graph_cache/` or
  passing `force=True`) to pick up a newer Wikipedia dump; it won't do that on its own.
- No automated tests exist. The PageRank math was checked against small synthetic
  graphs by hand during development, not as a committed test suite.
- No per-topic GitHub Actions workflow exists anymore - everything scheduled runs from
  the Pi's own crontab, one shared entry point for all four feeds.
