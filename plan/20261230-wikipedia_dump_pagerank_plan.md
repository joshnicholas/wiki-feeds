# Local Wikipedia-dump PageRank: finding interesting, non-obvious articles

Plan for a new discovery/ranking mechanism to replace the live-API-based
multi-signal discovery + induced-subgraph PageRank currently in
`build/wiki_snapshot_lib.py`. Written up for review before building, per
the plan-before-build rule - this is a real new mechanism and a real new
dependency (local SQL dumps), not a parameter tweak.

## The goal

Given a topic's seed exemplars, surface genuinely interesting, landmark
Wikipedia articles Josh hasn't already heard of - not just the most
*globally famous* pages reachable from those seeds. For Melbourne
specifically: reading the feed should turn up sports figures, architecture,
suburbs, plants, and mythology, not just "Melbourne," "Victoria (state),"
and whichever country/state articles happen to be heavily linked from
everything.

This replaces the live MediaWiki-API-based discovery (category crawl,
search, seed-link expansion) with Personalized PageRank computed directly
over Wikipedia's full link graph, parsed once from local SQL dumps - no
live API calls for discovery at all, and (per the research below) a
principled way to separate "important to this topic" from "important,
full stop."

## Research

This is a known, named problem, not something to improvise from scratch.

**The core failure mode.** Topic-Sensitive PageRank (Haveliwala, 2002/2003
- the same technique already in use for the induced-subgraph version of
this project) biases a random walk to restart at topic seeds, which does
help - but it only partially solves the problem. A page that's extremely
well-linked in general (a country, a major war, a common year) will still
rank highly in a topic-sensitive walk simply because *everything* links to
it, seeds included. Haveliwala's own paper identifies this directly: pages
tend to point to other pages on the same broad topic, but a small number of
universally-linked hub pages still distort rankings regardless of topic.

**The established fix: rank by the ratio of personalized to global
PageRank, not personalized PageRank alone.** This is directly analogous to
TF-IDF's term-frequency/inverse-document-frequency structure, and shows up
in entity-ranking literature as exactly that: the ratio of an entity's
personalized score to its global score reflects *how topic-specific* that
entity is, independent of its overall fame. Concretely:

1. Compute **global PageRank** once over the whole graph (uniform restart,
   no personalization) - this is the standard PageRank Wikipedia-wide
   fame score, and it's reusable across every topic since it doesn't depend
   on seeds at all.
2. Compute **personalized PageRank** per topic, restart-biased to that
   topic's seed set.
3. Score each candidate by `personalized_score / (global_score + epsilon)`
   rather than `personalized_score` alone.

A country article or a world war will have both scores high, so the ratio
stays modest. A suburb, a local architect, or a plant genus that's
disproportionately connected to Melbourne's seed neighbourhood - without
being independently Wikipedia-famous - will have a high ratio. That ratio
*is* the "interesting but not obvious" signal.

**Complementary techniques worth keeping:**

- **A lightweight text-relevance sanity filter on top of the ratio
  ranking**, not instead of it. Pure graph structure can still occasionally
  surface something structurally well-connected but thematically wrong.
  This project's existing TF-IDF-vs-seeds check already does this job for
  the current system; the cheapest way to keep it here is to only fetch
  intro text (batched, live API, same as today) for the top few hundred
  ratio-ranked candidates per topic - a small, bounded number of requests,
  not the discovery mechanism itself.
- **Excluding extreme-degree hub nodes outright** as an extra safety net
  (e.g. the top 0.01% of Wikipedia by in-degree - country articles, "World
  War II," common years) - blunter than the ratio but cheap to compute
  alongside it, and catches anything the ratio doesn't fully suppress.
- **Keep sampling the final pool with damping (`sqrt(score)`), not
  always the top result.** Recommender-systems research treats *novelty*
  (not already known) and *serendipity* (surprising but relevant) as
  related but distinct goals from raw relevance ranking - the daily
  picker's existing damped-weight sampling is already a legitimate
  technique for this, not just an arbitrary choice, and should carry over
  unchanged.

**Explicitly not recommended: betweenness centrality / bridge-node
detection.** Theoretically the most direct way to find "interesting
connector" articles, but computationally infeasible at Wikipedia's scale
(millions of nodes) even with sparse-matrix tricks - this is why the ratio
approach above is the practical substitute, not a compromise.

Sources consulted: [Haveliwala's Topic-Sensitive PageRank](https://www.ccs.neu.edu/home/vip/teach/IRcourse/4_webgraph/lecture_notes/topic-sensitive-pagerank-tkde.pdf), [entity-ranking discussion of personalized/global PageRank ratios](https://ceur-ws.org/Vol-2482/paper6.pdf), general novelty-vs-serendipity recommender-systems literature.

## Style / format

One Python script (local, run by Josh on his own machine only - never the
Pi, same as the existing builders), parameterized by seeds/negatives/
threshold the same way `build_snapshot()` is today. Internally it has two
phases, but they're exposed as one entry point with caching, per Josh's
"just one script" framing:

1. **Graph build (expensive, cached, rarely re-run):** if a cached parsed
   graph isn't already on disk, download and parse the SQL dumps into it.
   If the cache exists, skip straight to step 2.
2. **Per-topic rank (cheap, re-run per topic/per tuning pass):** load the
   cached graph, run personalized PageRank from that topic's seeds, divide
   by the (also cached) global PageRank, optionally apply the text-relevance
   sanity filter on the top-N, write the topic's candidate parquet -
   exactly the same output contract `build_snapshot()` has today.

## Inputs, outputs, and display

**New inputs - downloaded once, locally, gitignored:**

All four files are real and currently available at
`https://dumps.wikimedia.org/enwiki/latest/` (checked directly - sizes
below are the live `Content-Length`, not estimates):

| file | URL | compressed size |
|---|---|---|
| `enwiki-latest-page.sql.gz` | `https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-page.sql.gz` | ~2.45 GB |
| `enwiki-latest-redirect.sql.gz` | `https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-redirect.sql.gz` | ~189 MB |
| `enwiki-latest-pagelinks.sql.gz` | `https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-pagelinks.sql.gz` | ~7.21 GB |
| `enwiki-latest-linktarget.sql.gz` | `https://dumps.wikimedia.org/enwiki/latest/enwiki-latest-linktarget.sql.gz` | ~1.46 GB |

~11.3 GB compressed total, download it once by hand (not from inside the
script - a one-time `curl`/browser download, same spirit as "run the
builder by hand"). `linktarget` exists because Wikipedia's current schema
(2024+) normalizes link targets through a separate id, rather than storing
the raw target title directly in `pagelinks` - both tables are needed
together to resolve `pl_from -> target title`.

**New local, gitignored artifacts:**

- The four raw `.sql.gz` files themselves (~11.3 GB) - too large and too
  frequently-refreshable to ever commit.
- A cached parsed graph - a `scipy.sparse` adjacency matrix plus a
  page-id/title lookup (with redirects already resolved), saved once so
  per-topic reruns don't re-parse ~11 GB of SQL every time. Format to be
  decided at build time (likely `.npz` for the matrix, parquet for the
  lookup table).
- A cached global PageRank vector (depends only on the graph, not on any
  topic's seeds - computed once, reused by every topic).

**Outputs:** unchanged - still a per-topic candidate parquet under
`input/`, same columns/contract the daily pickers already read.

**Display:** unchanged - still RSS only.

## Proposed approach

1. Josh downloads the four dump files by hand into a local, gitignored
   directory (e.g. `build/dumps/`).
2. First run of the (one) script: parses `page.sql.gz` into a page-id →
   title map (flagging redirects), parses `redirect.sql.gz` to resolve
   redirect chains, parses `linktarget.sql.gz` + `pagelinks.sql.gz` into a
   `scipy.sparse` directed adjacency matrix over resolved page ids. Saves
   the cache.
3. Computes global PageRank once over that matrix (`scipy.sparse.csgraph`
   or a hand-rolled power-iteration - exact method TBD at implementation
   time), caches it.
4. For a given topic's seeds: maps seed titles to page ids, builds a
   personalized restart vector from them, runs personalized PageRank,
   divides by the cached global PageRank (+ small epsilon) to get the
   ratio score from the Research section above.
5. Takes the top-K candidates by ratio score (K to be tuned, likely in the
   thousands given this project's "we need thousands" lesson from the
   live-API version), optionally fetches intro text for them (batched, live
   API, small and bounded) and applies the existing TF-IDF-vs-negatives
   filter as a final sanity check, then writes the candidate parquet.
6. Bootstrap-style seed expansion (pseudo-relevance feedback) may no longer
   be needed - personalized PageRank over the *real, complete* link graph
   already does what bootstrapping was a workaround for (reaching things
   the hand-picked seeds didn't directly name) - but this should be
   confirmed empirically once real output exists, not assumed.

## Styling & CSS choices

Not applicable - no UI surface, same as the rest of this project.

## Alternative methodologies

1. **Personalized/global PageRank ratio over a locally-parsed full graph
   (recommended, above).** Pros: zero live-API load for discovery, a
   principled fix for the "just surfaces famous hubs" failure mode, reusable
   graph/global-PageRank cache across every topic. Cons: a real new
   subsystem (SQL-dump parsing, redirect resolution, sparse-matrix caching)
   - meaningfully more to build and maintain than the live-API version;
   ~11.3 GB one-time download; dump staleness (refreshed roughly twice a
   month by Wikimedia, fine for link-structure purposes, just not live).
2. **Keep the current live-API multi-signal approach, tune further.**
   Pros: already built, already working, no new dependency. Cons: this is
   exactly what Josh is asking to move away from - still bounded by what
   category/search/seed-link discovery happens to find, and still subject
   to Wikipedia's live rate limits for every tuning iteration.
3. **Raw personalized PageRank only, no global-PageRank ratio.** Pros:
   simpler, one PageRank computation instead of two. Cons: this is the
   literal failure mode described in the Research section - would still
   flood results with generically-famous hub pages rather than
   topic-specific, non-obvious ones, defeating the actual goal of this plan.
4. **Betweenness centrality / bridge-node detection instead of PageRank.**
   Pros: theoretically the most direct measure of "interesting connector"
   articles. Cons: not computationally feasible at Wikipedia's scale -
   not a real option, included here only because it's the first thing
   graph-theory literature suggests and worth explicitly ruling out.

## Assumptions

- This replaces live-API discovery entirely for topics that adopt it, but
  a small, bounded number of live API calls (intro-text fetch for the
  top-K ratio-ranked candidates) likely still happens as a final
  text-relevance sanity filter - "rather than the current API approach"
  is read as replacing the *discovery* mechanism, not necessarily
  eliminating every live request.
- Seeds for any topic built this way still need to be genuinely
  multi-dimensional (the Melbourne build's existing seed list - Indigenous
  history, colonisation, cars, sport, coffee, architecture, migrant
  stories, music, animals, plants, and more - is the model to keep
  following, not a one-off for that topic).
- The graph-build phase (downloading, parsing, caching) runs on Josh's own
  machine only, never the Pi - consistent with every other builder in this
  project.
- Dump files and the parsed cache are large enough that they're gitignored
  outright, never committed - re-downloading/re-parsing after a fresh
  clone is an accepted cost of using this approach locally.
- Exact sparse-matrix library choices, the PageRank computation method
  (power iteration vs. a library call), and the SQL-dump parsing approach
  (hand-rolled vs. an existing parser library) are implementation details
  to resolve when building, not decided here.

## Open questions

1. How many candidates (K) should the ratio ranking keep per topic before
   the text-relevance sanity filter runs? Needs the same kind of empirical
   tuning the TF-IDF threshold needed in the live-API version.
2. Keep the text-relevance sanity filter at all, or trust the ratio score
   alone once it's been tuned? Recommend keeping it, at least initially,
   given how much drift-chasing the live-API version needed.
3. Is bootstrapping (pseudo-relevance feedback) still needed once discovery
   runs over the real, complete graph rather than live-API-discovered
   candidates? My guess is no, but this should be checked against real
   output rather than assumed away.
4. Should this fully replace `build/wiki_snapshot_lib.py` for every topic,
   or run as a second code path Josh can choose per topic while the
   live-API version keeps running for topics already tuned against it
   (art history, Melbourne)?
