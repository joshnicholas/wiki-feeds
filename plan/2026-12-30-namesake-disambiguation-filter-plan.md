# Namesake-disambiguation filter

Small addition to the existing snapshot-builder pipeline (`build/wikipedia_graph_lib.py`),
written up because it changes scoring/membership behaviour, not because it's architecturally
big - this is a short filter function, not a new mechanism.

## The goal

Across all three rebuilt topics, a recurring false-positive pattern showed up: a seed with a
common name (e.g. "George Lambert", "John Glover", "Fred Williams") pulls in Wikipedia's other,
unrelated namesakes - a cricketer, a footballer, a catcher, a Viscount, a VC recipient - none of
which are actually about art or Melbourne. In the artist feed alone, Josh counted 10 different
"George Lambert"s in the saved candidates. These need to stop appearing as discoveries.

## Research

Checked directly against the real cached graph and the already-saved candidate parquet rather
than assuming a mechanism:

- **Not a direct disambiguation-page link.** Hypothesis was that the seed and its namesakes are
  one hop apart via a shared "George Lambert (disambiguation)" page. Checked the real adjacency
  matrix (`build/graph_cache/adjacency.npz`) directly: `George Lambert -> George Lambert
  (disambiguation)` and `George Lambert (disambiguation) -> George Lambert (cricketer)` are both
  **not** direct edges. The actual path through the graph is longer/indirect and wasn't worth
  fully tracing - it doesn't change the fix, since the fix operates on title text, not graph
  topology.
- **Confirmed driver: the text-relevance filter's title-overlap.** `George Lambert (cricketer)`
  scored `text_relevance = 0.74` against the art_history/artist seed exemplars - high enough to
  clear the `threshold = 0.1` gate easily - almost certainly because the TF-IDF vectoriser sees
  the literal tokens "George" and "Lambert" shared with the seed's own name, which the current
  `text_relevance_scores()` treats the same as any other shared vocabulary. A completely
  unrelated person's biography passes a content-similarity filter because of their name, not
  their content.
- This is the same failure mode already seen and intentionally left alone for "John Glover" /
  "Fred Williams" in art_history (see `CHANGELOG.md`, December 30, 2026) - Josh's call there was
  "leave it" for that one run; this plan is for the structural fix, done once, instead of
  continuing to patch `NEGATIVES` by hand every time a new common-named seed is added.

## The proposed approach

Add one function to `build/wikipedia_graph_lib.py`, applied after the text-relevance filter and
before saving the final `members` DataFrame:

```
def _is_namesake_disambiguation(candidateTitle, seedTitles):
    for seed in seedTitles:
        if candidateTitle.startswith(seed + ' (') or candidateTitle.startswith(seed + ', '):
            return True
    return False
```

Any non-seed candidate whose title starts with `<some seed's exact title> (` or `<seed>, ` gets
dropped from `members` - this matches Wikipedia's own disambiguation-suffix conventions
(`Name (occupation)`, `Name, Nth Viscount X`) directly, on data already in hand (the seed list,
the candidate titles) - no new fetch, no new dependency.

Because this only needs the seed list and the already-saved candidate titles, it does **not**
require re-running the live-API text-relevance fetch or the PageRank computation - it can run as
a direct post-filter on the three already-saved parquet files (`input/*_candidates.parquet` /
`input/20261229-wikipedia_artists.parquet`), reusing 100% of existing work, rather than
re-running `build_topic_snapshot` end to end.

## Schematic

| File | Change |
|---|---|
| `build/wikipedia_graph_lib.py` | Add `_is_namesake_disambiguation()`; call it inside `build_topic_snapshot()` right before the final `members` DataFrame is saved, dropping any non-seed candidate it flags. Print how many were dropped, same style as the existing stub-drop diagnostic line. |
| `input/20261229-wikipedia_artists.parquet`, `input/art_history_candidates.parquet`, `input/melbourne_candidates.parquet` | Re-filtered in place (one-off script using the same new function, not a full rebuild) to drop existing namesake rows immediately, without waiting for the next full rebuild. |

No new files, no new imports, no new topic config.

## Alternative methodologies

- **Keep hand-curating `NEGATIVES` per topic** (the status quo Josh already chose once for
  art_history). Zero code change, but doesn't scale - every new common-named seed needs its own
  round of manual whack-a-mole, and it only fixes what's already been *noticed*.
- **Use Wikipedia's actual disambiguation-page/category metadata** to detect siblings more
  robustly, instead of guessing from title punctuation. More principled (doesn't depend on every
  namesake using the `(occupation)` convention), but requires fetching and parsing disambiguation
  pages specifically - a real new piece of data the pipeline doesn't currently touch, for a
  problem the cheap string check already catches in every case observed so far.
- **Down-weight shared person-name tokens inside the TF-IDF vectoriser itself** (e.g. strip
  tokens that appear in the seed's own title before vectorising). Would generalise beyond the
  parenthetical-disambiguation pattern to a collision that doesn't use it, but is a more invasive
  change to `text_relevance_scores()`'s existing, already-verified behaviour, for a pattern not
  yet observed in practice.

Going with the plain title-prefix check: it's the cheapest fix that directly matches every real
case seen so far, and it's the easiest one for Josh to read and verify by eye.

## Assumptions

- Every observed namesake collision so far follows Wikipedia's standard disambiguation-suffix
  convention (`Name (X)` or `Name, Nth Y`). A collision that doesn't use either form (rare, not
  observed yet) would still slip through.
- This is a precision fix, not a recall one - it only removes rows, never adds any.
- Re-filtering the three saved parquets in place is a one-off correction; the function also goes
  into `build_topic_snapshot()` so the next real rebuild applies it automatically.

## Open questions

None - this was already talked through and approved in chat (the "yes" to the proposal with its
stated tradeoff); writing this doc up per the planning-doc habit for the record, not to gate a
decision that hasn't been made yet.
