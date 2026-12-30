# Six alternative snapshot-discovery methods

A comparison/survey plan, not a build commitment - no code changes yet. Six different mechanisms
for discovering interesting, substantial, story-worthy Wikipedia articles scoped to a theme,
point, location, person, etc., as alternatives or complements to the current dump-based
personalized-PageRank-ratio approach (`build/wikipedia_graph_lib.py`). The brief: one method must
be spatial (drop a pin, surface interesting nearby things - not the nearest stub about a public
high school), one must have an auto-chosen-but-genuinely-interesting seed/topic (with granularity
control, so it doesn't drill into something absurdly niche), one must be a materially different
ranking algorithm than PageRank, and three are open - prioritising stories over bare facts, and
surfacing articles a reader would otherwise be unlikely to encounter.

## Goal & assumptions

Produce six real, individually-evaluable method write-ups to choose from (or combine) for
what actually gets prototyped next - not six fully-coded pipelines. Assumes:
- Nothing here is committed/built yet - this is the "Plan doc... stop and wait for approval"
  gate, for a new phase of the project, not an incremental tweak to an existing topic.
- The existing graph cache (`build/graph_cache/`, 19.4M nodes, 733.6M edges) and the live
  MediaWiki API remain the two real data sources available locally - any method needing something
  beyond those is flagged as a new dependency/data source, not assumed free.
- "Substantial" keeps meaning 500+ words at daily-pick time (`MIN_WORD_COUNT` in
  `scripts/generate_feeds.py`) - these methods only change *discovery/ranking*, not the
  word-count gate.
- Same request-budget discipline as the existing framework: batched calls, a bounded live-request
  footprint per build, nothing that could look like sustained/scheduled hammering (see
  `plan/PLAN.md`'s Request Budget section - still the standing constraint).

## Prior art & research

Checked directly against primary sources/live systems rather than assumed, per the research gate:

- **Geosearch (Method 1).** Live-tested `list=geosearch` against the real MediaWiki API (a pin at
  Flinders Street Station, Melbourne, 2km radius): confirmed real landmarks surface
  (`Flinders Street railway station` 36m, `Federation Square` 152m, `Ian Potter Centre: NGV
  Australia` 152m) - but so does a lot of noise that happens to share those exact coordinates:
  `Antenna Awards`, `Thai Culture and Food Festival`, `Melbourne Writers Festival`, `Anglican
  Diocese of Melbourne`, `Australian industrial relations legislation national day of protest,
  2005` - events/organisations geotagged at a venue, not physical landmarks "in the vicinity" at
  all. Also confirmed the real radius limit directly: `gsradius` must be 10-10,000m (an API call
  with 10001 returns a hard `outofrange` error) - a single geosearch call cannot cover more than a
  10km radius, a real constraint any design has to work within. This single live test already
  confirms the core risk with a naive spatial approach: raw proximity is not the same as
  "interesting nearby landmark."
- **A materially different ranking algorithm (Method 3).** Checked what's actually been developed
  since Haveliwala's topic-sensitive PageRank (2002, which is what the current `compute_ratio_scores`
  already implements) rather than guessing:
  - Burt's **structural holes** theory (1992 book; formalised via the **constraint** measure,
    *Structural Holes and Good Ideas*, American Journal of Sociology, 2004) - nodes that bridge
    otherwise-separate clusters, rather than nodes central *within* one cluster, are the
    "interesting" ones. A genuinely different notion of importance than PageRank's (PageRank
    rewards being well-linked; constraint rewards being a rare bridge between worlds that aren't
    otherwise connected - much closer to what actually makes a *story*: the scientist who was also
    a spy, the recipe with a smuggling history).
  - `networkx.algorithms.structuralholes.constraint` is a real, already-implemented function for
    exactly this measure - confirmed via its own docs/source. Crucially, `networkx` was explicitly
    ruled out earlier in this project for the *global* 19.4M-node graph (too slow - see
    `README.md`'s "How PageRank actually gets computed"), but that objection doesn't apply here:
    this method would only run `constraint()` on the small *induced subgraph* of already-
    thresholded candidates (hundreds to low thousands of nodes - the same scale the project's own
    archived live-API approach already used `networkx.pagerank` on successfully, per
    `plan/PLAN.md`'s "Feature: graph-based importance ranking" section).
  - **Community detection** to actually find the "separate clusters" a node might bridge: the
    **Leiden algorithm** (Traag et al., an explicit fix for a disconnected-community flaw in the
    earlier **Louvain method**, Blondel et al. 2008) is the current standard, with a real,
    maintained Python package (`leidenalg`, built on `igraph`, confirmed scales to millions of
    nodes - comfortably enough for a candidate-subgraph-sized job).
  - Considered and **not** chosen: **SimRank** (Jeh & Widom, 2002 - "similar if pointed to by
    similar nodes," structural-context similarity) is a real, well-cited alternative, but its
    naive computation is expensive (the exact reason a whole line of later papers exists just on
    speeding it up) for comparatively unclear benefit over the constraint-based approach here.
    **Adamic-Adar** (2003; validated by Liben-Nowell & Kleinberg, 2007, as the strongest of nine
    link predictors they tested) rewards sharing *rare* neighbours - a genuinely different,
    well-grounded idea, but it's a link-*prediction* measure (is there probably a missing edge
    here), not a node-*importance* measure, so it answers a different question than "what to
    surface" - better suited to a future "related articles you'd expect to be linked but aren't"
    feature than to replacing the ranking signal outright.
- **Granularity-controlled random topic sampling (Method 2).** Checked real research on Wikipedia
  category-tree granularity rather than guessing a depth cutoff: category granularity is
  concretely defined in the literature as a function of shortest-path distance from a root
  category, and empirical work on sampling/crawling found **a tree depth of 3-4 levels is the
  recommended band** - beyond 4, "loosely related categories" start getting pulled in. This gives
  a real, citable number for the granularity control this method needs, not an arbitrary guess.
- **Human-curated "interesting" signal (Method 4).** Wikipedia's own **Did You Know (DYK)** process
  is a real, long-running, human-reviewed mechanism for exactly "is this fact interesting" -
  confirmed its actual published criteria: hooks must be about new/expanded articles, reviewed by
  an uninvolved editor, and editors are explicitly told to prefer hooks that are "interesting," not
  just original. Important limitation confirmed too: DYK is fundamentally about *recently
  created/expanded* articles, not the whole encyclopaedia's backlog - the archive
  (`Wikipedia:Recent additions`) exists back to 2004, but it's spread across hundreds of numbered/
  monthly archive pages, not one bulk dataset - bulk access would need more investigation (a real
  open question, not assumed solved) before this method could actually be built.
- **Six Degrees of Wikipedia (Method 6).** A real, existing public tool/concept (e.g.
  `github.com/jwngr/sdow`) - bidirectional search for the shortest click-path between any two
  articles, famously almost always ≤6 hops. Confirmed a genuinely fun, real, citable fact from the
  same research: with list-type articles excluded, **`United Kingdom` is empirically the "most
  central" English Wikipedia article** (average 3.67 clicks to reach any other article) - a good
  illustration of why a pure "most central" approach (and, really, PageRank itself) tends to
  converge on a handful of unsurprising hub articles rather than surfacing genuine stories, which
  is exactly why this method's value is in the *path*, not in re-deriving centrality.

## Approach - the six methods

### Method 1 (spatial, required) - Geo-anchored landmark discovery

**Mechanism:** Given a lat/lon pin, call `list=geosearch` (radius up to the real 10,000m API
ceiling confirmed above) to get every geotagged page nearby, sorted by distance. Raw geosearch
output is *not* the snapshot - per the live test above, it's full of noise. Filter/rank it the
same way the existing framework already separates "important" from "merely present": fetch each
candidate's **global PageRank** (already cached, zero new computation - `build/graph_cache/
global_pagerank.npy`) and article length, and keep only candidates clearing a global-importance
floor, ranked by a blend of (inverse distance) and (global PageRank) rather than distance alone.
This directly answers "not the closest public high school" - a stub-length suburban school page
would have to be both the literal closest thing *and* independently important to rank, and it
almost never will be the latter.

**Granularity control:** The 10km ceiling is a hard API limit, not a design choice - for a city-
scale "what's interesting near this pin" query that's already a sensible outer bound. If too few
candidates clear the importance floor within range, widen the radius (up to 10km); if far too many
do (central Rome, say), tighten the floor rather than returning 50 landmarks at once.

**Why story- not fact-shaped:** Ranking by global importance, not just presence, biases toward
landmarks and events with real written history (galleries, named buildings, notable incidents)
over the generic "nearest primary school" / "nearest postcode" class of geotagged stub.

**Real/new dependency:** None - `requests` (already used), the already-cached global PageRank. No
new package.

### Method 2 (auto-chosen-but-interesting seed, required) - Depth-bounded random topic sampling

**Mechanism:** Rather than hand-curating a seed list per topic (today's model), randomly pick
a Wikipedia category at a controlled depth in the category tree, then feed its direct member
articles into the *existing* `build_topic_snapshot` pipeline unchanged as that run's seeds - this
method only changes *where the seed list comes from*, not the ranking mechanism downstream.

**Granularity control (the real design problem here):** Sample only from categories at
**depth 3-4 from a root category** (`Category:Science`, `Category:Politics`,
`Category:Mathematics`, a specific country, etc.), per the real research cited above - shallower
than that and the category is too broad to mean anything as a "topic" (depth 1-2 is still basically
"Science"); deeper than that and it risks a single, absurdly narrow leaf ("a subset of science"
means depth 3-4 under `Category:Science`, not depth 8). Add a **minimum member-count floor**
(e.g. ≥20 direct articles) so a category that's narrow *in practice*, not just by tree position,
still gets rejected and re-rolled.

**Why story- not fact-shaped, and "interesting" not "literally random":** Pure uniform random
category choice would surface plenty of dead-boring administrative categories (`Category:Lists of
political parties by country`). A second filter - reject categories whose name matches obvious
meta/admin patterns (`Lists of`, `by year`, `by decade`, stub categories - the same exclude-pattern
discipline `plan/PLAN.md`'s Melbourne section already uses for category seeding) - keeps the
*auto-selection* itself from degenerating into noise, before the downstream ranking even runs.

**Real/new dependency:** `list=categorymembers` and category-tree traversal (`prop=categories`),
both already-used MediaWiki API calls, no new package.

### Method 3 (different algorithm than PageRank, required) - Community-bridging / structural-holes ranking

**Mechanism, concretely, on the already-thresholded `members` set** (same scope the archived
induced-subgraph PageRank already used, per the Prior art section above):

```python
import networkx as nx
import leidenalg
import igraph as ig

# subgraph: edges only between already-thresholded members, same restriction
# the project's archived induced-subgraph PageRank approach already used
g_ig = ig.Graph.TupleList(member_edges, directed=True)
partition = leidenalg.find_partition(g_ig, leidenalg.ModularityVertexPartition)
# each node's community label is now partition.membership[node_index]

g_nx = nx.DiGraph(member_edges)
constraint = nx.algorithms.structuralholes.constraint(g_nx)
# low constraint(v) = v spans structural holes - bridges communities a PageRank-style
# "well-linked within one neighbourhood" score would never reward
```

A candidate scores highly here if it (a) sits in a genuinely different Leiden community than most
of the seeds, while (b) still having real edges back into the seed neighbourhood, and (c) has low
Burt constraint - i.e. it's a genuine bridge, not just incidentally connected. This is a
structurally different notion of "interesting" than the ratio score `personalized/global`: PageRank-
style ratio rewards *disproportionate centrality within the topic*; constraint/bridging rewards
*connecting the topic to something it doesn't usually touch* - much closer to "this is secretly
also about something else entirely," which is a story, not a fact.

**Concrete worked expectation** (not yet run - this needs the `members` subgraph's real edges
fetched first, a new per-member `prop=links` batch, same batching style as the existing intro-text
fetch): for `art_history`, a plausible bridging candidate would be an artist who also has a
substantial unrelated-field connection - a painter who was also a spy, or a scientist, or fought in
a specific battle - scoring low on `constraint()` because their links split across the art-history
cluster and a wholly separate one, not because they're obscure. This needs to be verified against
real output once built, not asserted - flagged honestly as a prediction, not a result.

**Real/new dependency:** `networkx` (already a project dependency per the archived approach) +
`leidenalg`/`igraph` (new - confirmed real, actively maintained, scales well past this method's
actual subgraph size).

### Method 4 - Did You Know / story-hook mining

**Mechanism:** Use Wikipedia's own human-curated "is this interesting" judgement (DYK, confirmed
real criteria above) as a filter or a training signal, cross-referenced against a theme/location
via the hook text itself. A candidate that has *already* been through DYK review and judged
"interesting" by an uninvolved editor is about as strong an "interesting, not just a fact" signal
as exists without building any NLP.

**Granularity control:** Not really this method's problem - DYK review already enforces a
reasonable bar (not too trivial, not too obscure, cited, new/expanded) as a side effect of its own
process.

**Honest limitation (confirmed above, not glossed over):** DYK only covers articles that were new
or substantially expanded *at the time they ran* - it is not a complete map of "every interesting
Wikipedia fact," and bulk historical access to the full archive (spread across hundreds of
monthly/numbered pages since 2004, not one dataset) needs real investigation before this is
buildable - flagged as an open question, not assumed solved.

### Method 5 - Lexical narrative-marker scoring

**Mechanism:** A purely textual heuristic, no graph at all: score each candidate's intro text
(already fetched for the text-relevance filter - no new request) for the presence/density of
narrative-signalling language - "disappeared," "scandal," "rediscovered," "forgotten,"
"assassinated," "feud," "hoax," "only known surviving," "mystery" - as a feature blended into or
layered on top of the existing TF-IDF relevance score, explicitly rewarding story-shaped prose over
list/fact-shaped prose (an article that's mostly a table of statistics vs. one that's a narrative).

**Honest caveat:** this is a hand-built lexical heuristic, not backed by a specific published
algorithm the way Methods 1-4 and 6 are - closer in spirit to well-established lexical-marker
content classification generally (the same basic technique family used in clickbait/headline
analysis) than to a single citable paper. Cheapest method of the six to prototype (zero new
requests, zero new dependency, pure post-processing on text already in hand), but the weakest prior
art, worth being upfront about rather than dressing it up as more rigorous than it is.

### Method 6 - Six-degrees connective chaining

**Mechanism:** Pick two seeds - either both specified (a location and a person; two themes) or one
fixed and one drawn from Method 2's sampler - and find the real shortest path between them through
the cached link graph (`scipy.sparse.csgraph.shortest_path` or a bidirectional BFS over the already-
cached adjacency matrix - no new dependency, same graph cache every other method uses). The output
*is* the path itself: a chain of 3-6 articles that connects two seemingly unrelated things, each
one a real link in a real chain, not a ranked list.

**Why this is structurally different from every other method here:** Methods 1-5 all answer "what's
the single best article near/about X" - this one answers "how does X actually connect to Y," which
is inherently story-shaped (a connective narrative) rather than a ranked pick. It's also the one
method whose *output format* doesn't fit the existing single-article RSS item contract cleanly -
flagged explicitly in I/O & display contract below, not glossed over.

**Granularity control:** Not applicable in the same sense as Methods 1-2 - the failure mode here is
a path that's *too short/obvious* (two seeds that are already directly linked, which is boring) or
*degenerate* (routes through an extremely high-degree hub article like a year or a country, which
technically connects everything to everything and says nothing interesting) - the real design
question is excluding ultra-high-degree hub nodes from the path search, not depth/size bounds.

## Cross-cutting: granularity control

Granularity risk applies most directly to Methods 2 and 6 (explicitly addressed in each above),
but the underlying principle - don't let an auto-selection mechanism wander into something too
narrow to be meaningful, or too broad to be a "topic" at all - is worth stating once: every method that
involves any kind of *automatic* scope selection (2, 6; arguably 1's radius-widening) needs an
explicit, checkable bound (a depth range, a member-count floor, a hub-exclusion list), not just "it
'll probably be fine" - same discipline the existing framework already applies via `TOP_K`,
`MIN_ARTICLE_BYTES`, and per-topic thresholds.

## I/O & display contract

Methods 1-5 fit the existing contract unchanged: one substantial article, one RSS item, same shape
as every topic today. **Method 6 does not** - its natural output is a short ordered list of
articles (the path), which doesn't fit "one article per feed item" without either (a) picking one
article *from* the path (losing the connective story, the whole point of the method) or (b)
writing a new RSS item format whose body is the chain itself (a real, flagged design change, not
assumed away) - this needs a decision before Method 6 could be built, not just at prototype time.

## Styling/CSS

Not applicable - all six methods stay within the existing RSS/XML-only output; no UI, no visual
surface, nothing to confirm against the visual bans.

## Comparison table

| Method | Core idea | New dependency | Granularity risk | Output fits today's RSS contract? |
|---|---|---|---|---|
| 1. Geo-anchored landmark discovery | proximity + global importance | none | radius too wide/narrow | yes |
| 2. Depth-bounded random topic | auto-pick a seed category, feed existing pipeline | none | category too broad/narrow | yes |
| 3. Community-bridging / structural holes | Leiden communities + Burt constraint | `leidenalg`/`igraph` | low (bounded to `members` subgraph) | yes |
| 4. DYK / story-hook mining | human-curated "interesting" signal | none (but bulk access unresolved) | low | yes |
| 5. Lexical narrative-marker scoring | text heuristic on existing intro fetch | none | low | yes |
| 6. Six-degrees connective chaining | shortest path between two seeds | none | hub-node degeneracy | **no - needs a format decision** |

## Alternatives considered and not promoted to the final six

- **Wikipedia pageview counts as the importance signal** (already flagged as a future option in
  `plan/PLAN.md`'s PageRank feature section) - a real, easy-to-fetch "real-world interest" signal,
  but measures general fame, not topicality or story-shape; folded into Method 1's landmark filter
  as a possible second signal alongside global PageRank rather than given its own method.
- **SimRank and Adamic-Adar as the primary ranking signal** - both real and well-cited (see Prior
  art), but SimRank's cost and Adamic-Adar's link-*prediction* framing (rather than node-importance
  framing) made the Leiden/constraint combination in Method 3 the stronger single pick; noted as
  directions for a future "related, maybe-missing-link" feature rather than discarded outright.
- **Graph embeddings (node2vec/DeepWalk) for similarity-based discovery** - a real, heavier
  dependency (needs training a model, even a lightweight one) for a local/occasional build script;
  same objection `plan/PLAN.md` already raised against embeddings replacing TF-IDF - not
  reconsidered here without a concrete case TF-IDF/PageRank-ratio is actually failing on.
- **Wikidata SPARQL class/property sampling for Method 2's seed selection** (e.g. sample a random
  subclass via `P279`) - a real, structured alternative to category-tree depth sampling, with its
  own granularity question (Wikidata's class hierarchy has a different, less human-curated depth
  structure than Wikipedia's category tree) - not chosen over category-tree sampling only because
  the depth-3-4 research above is specifically about *categories*, not Wikidata classes; worth
  revisiting if category-tree sampling's granularity turns out messier in practice than the
  research suggests.

## Open questions

1. Which, if any, of these six should actually get prototyped first? Method 3 (structural
   holes/Leiden) is the most directly comparable apples-to-apples replacement for the existing
   ranking signal (same `members` set, same downstream contract) - cheapest to evaluate against
   real already-built snapshots (e.g. rerun on `art_history`'s existing members) without a full
   rebuild. Method 1 (spatial) is the most novel feature-wise, but needs a product decision first:
   is "drop a pin" a one-off manual tool, or a new kind of feed (and if so, on what schedule, with
   what pin)?
2. Method 4 (DYK mining) needs real investigation into bulk archive access before it's even
   buildable at low effort - worth a short, separate research spike, or shelved until that's
   solved?
3. Method 6's output-format problem (flagged in I/O & display contract) needs an actual decision -
   pick one article from the chain, or build a new "chain" RSS item shape - before this method
   could move past being an idea.
4. Should Method 5's lexical narrative-marker score be its own standalone method, or folded into
   the *existing* `text_relevance_scores` function as an additional blended term (same place
   `compute_ratio_scores`'s blend already lives) - it's the one method here that doesn't need its
   own snapshot-builder pass at all, just a scoring change to the current one.
5. Several of these (1, 3, 6) want link data this project doesn't currently fetch in bulk (Method 1
   wants geocoordinates + global PageRank for arbitrary pins, not pre-selected topics; Method 3
   wants per-member outbound links; Method 6 wants full-graph shortest paths) - worth checking
   actual response-time/memory feasibility against the real 19.4M-node cached graph before
   committing to any one, rather than assuming the existing cache trivially supports all three.

## References

Every link below was actually checked this session (via live search or a direct API call), not
assumed - primary sources/official docs preferred over secondary write-ups where both turned up.

**Foundational ranking algorithms:**
- Brin, S. & Page, L. (1998). *The Anatomy of a Large-Scale Hypertextual Web Search Engine* - the
  original PageRank paper. [PDF](https://www.site.uottawa.ca/~stan/csi5389/readings/google.pdf)
- Haveliwala, T. (2002). *Topic-Sensitive PageRank* - the personalized-PageRank mechanism
  `compute_pagerank`/`compute_ratio_scores` already implement. [Official WWW2002 proceedings](https://archives.iw3c2.org/www2002/CDROM/refereed/127.html) ·
  [ACM DOI](https://www.doi.org/10.1145/511446.511513)

**Method 3 - structural holes / community bridging:**
- Burt, R. (2004). *Structural Holes and Good Ideas*, American Journal of Sociology - the paper
  behind the `constraint()` measure. [PDF](https://snap.stanford.edu/class/cs224w-readings/Burt04StructureHole.pdf)
- [Ronald Stuart Burt - overview](https://en.wikipedia.org/wiki/Ronald_Stuart_Burt)
- `networkx`'s own implementation of Burt's constraint measure: [source/docs](https://networkx.org/documentation/latest/_modules/networkx/algorithms/structuralholes.html)
- Traag, V. et al. *From Louvain to Leiden: guaranteeing well-connected communities* - the paper
  fixing Louvain's disconnected-community flaw. [arXiv:1810.08473](https://arxiv.org/pdf/1810.08473)
- [Leiden algorithm - overview](https://en.wikipedia.org/wiki/Leiden_algorithm)
- `leidenalg` (the actual Python package this method would use): [GitHub](https://github.com/vtraag/leidenalg) ·
  [docs](https://leidenalg.readthedocs.io/en/latest/intro.html)

**Considered for Method 3, not chosen:**
- Jeh, G. & Widom, J. (2002). *SimRank: a measure of structural-context similarity*. [Paper page](https://pubs.dbs.uni-leipzig.de/dc/node/694) ·
  [a later paper on speeding up the expensive naive computation](https://arxiv.org/pdf/1411.7228)
- [Adamic-Adar index - overview](https://en.wikipedia.org/wiki/Adamic%E2%80%93Adar_index) (Adamic &
  Adar, 2003) - a link-*prediction* measure, not a node-importance one; see also this general
  [survey of link prediction algorithms](https://arxiv.org/pdf/2306.12970)

**Method 2 - category-tree granularity:**
- [Evolution of Wikipedia's Category Structure](https://arxiv.org/pdf/1203.0788) - empirical
  research behind the depth-3-4 granularity band cited above
- [Wikimedia Research: Long Tail Topic Ontology](https://meta.wikimedia.org/wiki/Research:Long_Tail_Topic_Ontology)
- [AAAI paper on category coverage/depth](https://cdn.aaai.org/ojs/14697/14697-28-18215-1-2-20201228.pdf)

**Method 1 - spatial:**
- Official MediaWiki Geosearch API documentation (the actual module `list=geosearch` calls into):
  [mediawiki.org/wiki/API:Geosearch](https://www.mediawiki.org/wiki/API:Geosearch)

**Method 4 - human-curated interestingness:**
- [Wikimedia meta: more about DYK](https://meta.wikimedia.org/wiki/Meta:Training/For_students/More_about_DYK)

**Method 6 - six-degrees chaining:**
- [sdow - Six Degrees of Wikipedia](https://github.com/jwngr/sdow) - the real implementation (
  bidirectional search) this method's mechanism is modelled on
- [Wikipedia:Six degrees of Wikipedia - background and the "United Kingdom is the most central
  article" result](https://www.gwern.net/wiki/Wikipedia:6)

**General - surfacing information from unstructured text/data, beyond this project's specific
graph-based approach:**
- Sarawagi, S. (2007). *Information Extraction*, Foundations and Trends in Databases - a
  two-decade survey of the broader field (entity/relation extraction, taxonomy of techniques).
  [Paper](https://repository.ias.ac.in/128387)
- [IBM: What is information extraction?](https://www.ibm.com/think/topics/information-extraction) -
  a more accessible overview of the same field for context
