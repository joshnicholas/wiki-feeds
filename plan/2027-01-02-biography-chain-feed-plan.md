# Biography chain feed - a Markov walk through Wikipedia's link graph, starting from one person

A new, structurally different feed: instead of an independent random pick each run, this one
is a single, ongoing walk - start at one person (e.g. Gautama Buddha), and each run hop to
a *new* person linked from the current one, weighted by some rule, continuing indefinitely.
The next pick depends only on the current person (not the whole history before them) - the
actual definition of a Markov chain, not just a loose metaphor - and this plan is three real
options for what that transition rule should be, plus the one mechanical problem every version
of this shares: what to do when the walk hits a dead end.

## Goal & assumptions

- One new feed, a single continuing chain (not independent picks like every other topic) -
  state (the current person) persists between runs in a small new file, separate from the
  existing per-topic "seen" logs.
- Every hop must be a real step along an actual Wikipedia link from the current person's
  article to another person's article - not just "any interesting person," which would make
  this indistinguishable from the existing `historic_figures` feed. The walk's whole appeal is
  that each pick is *reachable* from the last one, and the feed can say so explicitly.
- The already-existing global "seen" log (`GLOBAL_SEEN_PATH`, shared across every topic) is
  reused here too - once a person has appeared anywhere, the chain shouldn't revisit them,
  which turns out to be the main design problem this plan has to solve (see the restart
  mechanism below), not an edge case.
- This doesn't replace or compete with `historic_figures` - that feed is about *breadth* across
  occupation and region; this one is about *connection* - the fact that two people are one
  real click apart on Wikipedia is the whole point, even if the mechanism underneath (a
  PageRank-style random walk with restart) is close kin to work this project has already done.

## Prior art & research

**The closest existing idea in this project is Method 6 ("six-degrees connective chaining")
from `plan/2026-12-31-snapshot-discovery-alternatives-plan.md` - genuinely related, but a
different shape, worth being precise about the difference.** Method 6 computes *one* shortest
path between two *fixed* endpoints, once, and the path itself is the output. This plan is
different: no fixed destination, no shortest-path computation - an open-ended walk that takes
one real step every time the feed runs and keeps going forever, with the *next* step chosen by
a weighted rule rather than by "what's the shortest route to Y." It fits this project's existing
single-article-per-run RSS contract cleanly (Method 6 explicitly didn't, per that plan's I/O
section) because each run still produces exactly one article, same shape as every other topic.

**This is mechanically the same process as `compute_pagerank`'s own random-surfer model,
already built and deeply documented in this repo - worth drawing the connection explicitly
rather than treating it as a new idea from scratch.** `README.md`'s PageRank section describes
exactly this: "a random surfer... with probability `1 - alpha` at every step... teleports
straight to `v` instead of clicking through." PageRank runs that process to convergence over
millions of steps to get a stable importance *ranking*. This plan runs the *same kind* of
process but samples one real, single trajectory, one step per feed run, and the output *is*
the trajectory, not a converged ranking - same walk-with-restart mechanic, different purpose.

**Real, live-checked feasibility - not assumed.** Fetching outbound links from a real starting
point: `Gautama Buddha` is itself a redirect to `The Buddha` (confirmed live - the exact same
redirect-resolution issue `build/wikipedia_graph_lib.py` already had to solve for the dump-
based graph, `redirects=1` on every link-fetching call handles it the same way here). `The
Buddha`'s article has at least 500 real outbound namespace-0 links (hit the API's per-call cap
- the real total is higher). Checked a real sample of the first 50 (alphabetically) against
Wikidata's `P31` (instance of) claim: **12 of 50 (24%) are classified as actual people** -
`Al-Biruni`, `Ajahn Chah`, `Ajatashatru`, `Al-Jahiz`, and others - a real, substantial, usable
fraction, not a handful of lucky hits. This confirms the core mechanism is viable even starting
from a ~2,500-year-old religious figure whose article is mostly about doctrine and places, not
people - a reasonable worst case, not a cherry-picked best one.

**Classification cost is trivial at this feed's scale, unlike the bulk-discovery builds
elsewhere in this project.** Every other topic's request-budget discussion is about bulk,
one-time *builds* processing thousands of candidates. This feed makes one hop per run - fetch
one page's links (1 call), classify up to ~500 candidate links as human-or-not via batched
Wikidata calls (~10 calls at 50/batch), done. Negligible, daily, nowhere near the concerns that
shaped e.g. the artwork feed's discovery design.

## Approach - three real options for the transition rule

All three share the same skeleton:

```python
def step(current_title: str, global_seen: set) -> dict:
    links = fetch_links(current_title)  # prop=links, redirects=1, paginated past 500 if needed
    candidates = classify_as_people(links)  # batched Wikidata P31=Q5 check, ~10 calls/50 links
    unseen_candidates = [c for c in candidates if c not in global_seen]
    if unseen_candidates:
        next_title = choose_next(unseen_candidates)  # <-- this is the one line that differs per option
        return {'title': next_title, 'restarted': False}
    # dead end - every linked person has already appeared somewhere in this project's feeds
    return {'title': restart_pick(global_seen), 'restarted': True}
```

**Option A - uniform random walk, PageRank-weighted restart.** `choose_next` picks uniformly at
random among the unseen linked people - every real link is an equally likely next hop, no
preference for "bigger" names. `restart_pick` (the dead-end case) draws from the broader
candidate pool (reusing `historic_figures`' own already-built, already-scored parquet) weighted
by `sqrt(pagerank)`, same convention as every other topic. This is the most literal analog to
real PageRank's random-surfer model: follow a real link each step, restart by importance only
when forced to.

**Option B - PageRank-weighted walk, same restart.** Identical skeleton, but `choose_next`
weights the *linked* candidates by their own `sqrt(pagerank)` too, not uniformly - so the walk
still only ever follows a real link, but leans toward whichever linked person is independently
more central/important, rather than treating an obscure contemporary and a towering historical
figure as equally likely next steps. Produces a noticeably different *feel*: Option A tends to
wander into whoever happens to be mentioned (a disciple, a translator, a minor contemporary
ruler); Option B tends to hop toward other major figures more often, at the cost of feeling less
like a genuine undirected wander and more like a greatest-hits tour connected by real links.

**Option C - shared-context walk (a genuinely different adjacency, not just a different
weighting).** Instead of "linked from the current page," `choose_next` draws from people who
share a Wikidata claim with the current person - same century of death, same occupation, same
religious/philosophical movement (`P135`/`P172`-style claims, the same property family already
used for the artwork feed's genre/material tagging) - rather than a direct hyperlink. This can
jump between people who never mention each other directly but are clearly connected by era or
role (e.g., from a 5th-century BCE Greek philosopher to a contemporary Indian one who's never
linked from the same article) - a real, different texture from A/B, at the cost of losing the
"literally one click apart" claim that makes the link-based versions easy to justify to a
reader in plain language.

## Mechanism depth - the dead-end problem, and why it's not an edge case

Worked on the real Buddha data above: of the ~500+ real outbound links, only ~24% (by the
sampled rate) are people at all, and every one of *those* gets permanently removed from future
availability the moment any feed in this project shows them (the shared global-seen design).
A chain that's been running for months will increasingly often find that every person linked
from its current position has already appeared somewhere - this isn't a rare failure case to
handle defensively, it's an **expected, recurring event** for any sufficiently long-running
chain, which is exactly why the restart mechanism is a first-class part of the design, not a
bolted-on error path. The real PageRank analogy holds here too: a dangling node (no outbound
mass to pass on) is a known, handled case in `compute_pagerank` already (`dangling_mass`
redistributed via the restart vector `v`) - a chain hitting an all-seen dead end is the same
shape of problem, solved the same way, just sampled once instead of computed as a continuous
probability mass.

## Schematic

```
  input/<date>-biographyChainState.json  (just: {"current": "The Buddha"})
                    │
                    ▼
  fetch current person's outbound links (1 call, redirects=1)
                    │
                    ▼
  batch-classify as human via Wikidata P31=Q5 (~10 calls/500 links)
                    │
                    ▼
  drop already-(globally-)seen people
                    │
          ┌─────────┴─────────┐
     some remain            none remain
          │                    │
   choose_next(...)      restart_pick(...)
   (Option A/B/C)         (PageRank-weighted draw
          │                from the historic_figures
          │                pool, same as every topic)
          └─────────┬─────────┘
                    ▼
     fetch_article + write_feed (existing, unchanged)
     - item text notes "linked from <previous person>"
     or "this chain restarted here" on a dead end
                    ▼
     update input/<date>-biographyChainState.json
     record in the global seen log
                    ▼
          output/biography-chain.xml
```

## I/O & display contract

**Inputs:** 1 live call to fetch the current person's links, ~10 batched Wikidata calls to
classify them, reuses `historic_figures`' already-built candidate parquet for the restart case
(0 extra calls there) - all small, all per-run, no bulk build step needed for this topic at all
(a first among the new feeds - no `build/` script, since there's nothing to discover in bulk,
just one step to take each time).

**Outputs:** `input/<date>-biographyChainState.json` (the one piece of new persistent state -
just the current person's title and, for narrative context, the previous one), 
`output/biography-chain.xml` (single item per run, same RSS shape as every other topic), and
the existing global seen log, updated same as always.

**Display:** RSS only. The one real, new display decision: each item's description should say
*why* this person was picked - "linked from [previous person]'s Wikipedia article" on a normal
hop, or an honest "every person linked from [previous person] has already appeared in one of
these feeds - restarting the chain here" on a dead end - the chain's whole value is legible only
if the reader can see the connection, not just the destination.

## Styling/CSS choices

Not applicable - RSS/XML only.

## Alternatives considered, with real tradeoffs

1. **Option A (uniform walk + PageRank restart).** Most literal analog to a "genuine undirected
   wander" - every real link equally likely. Real cost: can wander into very obscure,
   thinly-documented linked figures (a translator mentioned once, a minor regional ruler) just
   as readily as a major one, which could occasionally produce a weak pick even past the
   word-count gate.
2. **Option B (PageRank-weighted walk + same restart).** Leans toward more substantial figures
   at each hop without abandoning the "must be a real link" constraint. Real cost: the walk
   becomes less genuinely exploratory - two different starting points will tend to converge
   toward the same small set of "major" linked figures faster than Option A would, which cuts
   against the "discover a real, maybe-obscure connection" appeal.
3. **Option C (shared-context walk).** A genuinely different, possibly more intellectually
   interesting connective thread (era/movement rather than literal hyperlink). Real cost: loses
   the easily-stated, easily-verified "this person is one click away from that person" claim -
   a shared-century or shared-occupation link needs more explanation to feel earned, and is a
   real property-mapping effort (needs its own Wikidata property choices) rather than reusing
   plain `prop=links`.
4. **No restart at all - let the chain simply stop/fail when it hits a dead end.** Rejected -
   confirmed above this isn't a rare failure mode for a long-running chain under the shared
   global-seen constraint, it's a recurring, expected event; failing the feed outright every
   time would make this topic unreliable in a way no other topic is.

## Open questions

1. **Cadence** - the existing cron runs twice a day; does this chain advance one hop per run
   (two hops/day, matching every other topic's real cadence) or should it only take one step
   per *day* regardless of how many times the script runs? Not yet decided.
2. **Which option (A, B, or C) to start with** - no strong technical reason to prefer one; this
   is a genuine taste call about what kind of walk is more interesting to read, better answered
   by trying one against real output than by reasoning about it further here.
3. **Multiple simultaneous chains** - one chain from one seed (Gautama Buddha), or several
   independent chains from different seeds, interleaved or separate feeds? Only a single chain
   is assumed above; flagged as a real, separate scope decision, not assumed.
4. **Full link pagination** - the real check above only confirmed the first 500 links (the
   API's per-call cap); a person with a genuinely enormous article may have more, needing
   continuation (`plcontinue`) to see the full set before concluding no unseen person-link
   exists - not yet implemented, a real correctness gap if skipped.
5. **Should a restart announce itself honestly in the feed text** (as proposed in the I/O
   contract above), or would that read as the feed "admitting failure" in a way that undermines
   the chain concept's appeal? A real editorial-tone question, not a technical one.
