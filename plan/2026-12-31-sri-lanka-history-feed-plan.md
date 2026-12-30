# Sri Lankan history feed

A fifth topic feed on top of the already-running dump-based snapshot-builder architecture
(`build/wikipedia_graph_lib.py`), same shape as `art_history` and `melbourne`. This topic was
already named in `plan/PLAN.md`'s original three-feed launch list but never actually built -
only `wikipedia_artist`, `art_history`, and `melbourne` exist today.

## Goal

One random, substantial (500+ word) Wikipedia article about Sri Lankan history per run, weighted
toward pre-colonial history (pre-1505 Portuguese arrival, through the end of Kandyan sovereignty
in 1815) without excluding the colonial period entirely - the topic is "Sri Lankan history,
especially pre-colonial," not "pre-colonial Sri Lankan history only."

## Prior art & research

- Read `build/wikipedia_graph_lib.py` end to end: a candidate's score comes from personalized
  PageRank over the full 19.4M-node English Wikipedia link graph (cached once in
  `build/graph_cache/`, topic-agnostic, no rebuild needed for a new topic), restarted from this
  topic's seeds, ranked by the personalized/global PageRank ratio, then sanity-checked by a
  TF-IDF text-relevance filter against the seeds. Seeds define *where the walk restarts*, not a
  hard membership list - this is why a seed list far shorter than Melbourne's 697 is viable; it
  just needs to be a coherent, representative neighbourhood.
- Counted existing topics' seed lists directly: `art_history` 243, `wikipedia_artist` 528,
  `melbourne` 697. No fixed minimum - these grew through iteration, not because the mechanism
  requires it.
- The namesake-disambiguation filter (`_is_namesake_disambiguation`, added
  2026-12-30) already runs inside `build_topic_snapshot` for every topic automatically - a
  dedicated per-topic `NEGATIVES` whack-a-mole list for name collisions (the old art_history
  pattern) shouldn't be needed here.
- Verified candidate seed titles directly against the live Wikipedia API (`action=query`,
  `redirects=1`) rather than guessing: of 66 hand-curated titles, 60 resolved (6 didn't exist as
  typed, e.g. `Dutugemunu` doesn't exist - the real title is `Dutugamunu the Great`); used the
  API's own redirect resolution to get the canonical title Wikipedia and the graph will actually
  agree on (`Anuradhapura Kingdom` -> `Anuradhapura kingdom`, `Mahavamsa` -> `Mahāvaṃsa`, etc.).
- Crawled 6 real categories (`Category:Buddhism in Sri Lanka`, `Category:Archaeological sites in
  Sri Lanka`, `Category:Kingdom of Kandy`, `Category:Ancient Sri Lanka`, `Category:History of Sri
  Lanka`, `Category:Sri Lankan monarchs`) via `list=categorymembers` for 67 more candidates; 6
  other guessed category names (`Category:Sinhalese kingdoms`, `Category:Monarchs of Sri Lanka`,
  `Category:Jaffna Kingdom`, `Category:Anuradhapura Kingdom`, `Category:Polonnaruwa Kingdom`,
  `Category:Ancient peoples of Sri Lanka`) don't exist or are empty.
- Combined total: 127 verified candidate titles; 9 dropped as off-topic
  modern noise the category crawl pulled in (`Shraddha TV`, `Walk for Peace in Sri Lanka`, `The Buddhist`, `Mahamevnawa Buddhist Monastery`, `Buddhist and Pali
  University of Sri Lanka`, `Sinhalese Buddhist nationalism`, `Independence Memorial Hall`), plus
  `History of Sri Lanka` moved to `NEGATIVES` (it's the umbrella overview article, same role
  `Melbourne` plays in the Melbourne topic's own negatives) - leaving **118 seeds**.

## Approach

Same mechanism as `art_history`/`melbourne`, no new code in `wikipedia_graph_lib.py`:

1. New `build/build_sri_lanka_snapshot.py` - `SEEDS` (118, see Prior art above), `NEGATIVES =
   ['History of Sri Lanka', 'Sri Lanka']`, calling `build_topic_snapshot('sri_lanka', ...)`.
   Starting `THRESHOLD = 0.10` (closer to `art_history`'s tuned value than `melbourne`'s
   deliberately-inclusive 0.08 - this topic is a coherent historical period, not a
   deliberately-broad "everything about a place" topic), `TOP_K = 10000`, `MIN_ARTICLE_BYTES =
   2000` (matching both existing topics). Run locally by hand, output to
   `input/sri_lanka_candidates.parquet`.
2. New entry in `scripts/generate_feeds.py`'s `TOPICS` list: slug `sri_lanka`, candidates/seen/
   too-short paths following the existing per-topic naming pattern, `output_path =
   Path('output/sri-lanka.xml')`, `exclude_seeds_from_sampling: False` (matching all three
   existing topics - seeds are real, pickable articles, not just discovery scaffolding).
3. `run.py`'s `SEEN_FILES` list gets the two new seen/too-short paths added, so cron's `git add`
   picks them up (same reason the other six paths are already listed there).
4. No change to `build/wikipedia_graph_lib.py`, `scripts/wiki_feed_lib.py`, or `run.py`'s
   git/commit/push logic - this is a new config entry on an existing framework, not a new
   mechanism.

### How the ranking actually works, concretely

This topic reuses `build_topic_snapshot` unchanged, so the real mechanism is the same two
functions documented in depth in `README.md`'s "How the graph gets built" section - reproduced
here rather than just referenced, since it's the thing that actually decides what ends up in this
feed.

**`compute_pagerank`** - plain power iteration over the cached sparse adjacency matrix, not
`networkx` (too slow at 19.4M nodes / 733.6M edges):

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
        r_next /= r_next.sum()
        if np.abs(r_next - r).sum() < tol:
            r = r_next
            break
        r = r_next
    return r
```

For this topic, `v` (the restart vector) gets built from the 118 Sri Lanka seeds:
`personalization[seed_indices] = 1.0 / len(seed_indices)` - so the random walk, every time it
teleports instead of following a link, lands back on one of those 118 pages. Everything else about
the function - the transition matrix, the dangling-page handling, the restart-probability term - is
identical to every other topic's run; `v` is the only thing specific to Sri Lanka here.

**`compute_ratio_scores`** - the actual discovery signal:

```python
def compute_ratio_scores(personalized, global_, epsilon=1e-12):
    return personalized / (global_ + epsilon)
```

A concrete real-data example of why this matters, from the already-built `art_history` topic
(same mechanism, different seeds - this topic's own numbers will look structurally the same once
built):

| Page | Personalized PageRank (art-history seeds) | Global PageRank | Ratio |
|---|---|---|---|
| `Glaze (painting technique)` | 7.240e-04 | 2.871e-07 | **2521.3** |
| `World War II` | 3.410e-04 | 3.105e-04 | 1.1 |

`World War II` is globally one of the most-linked-to pages on all of Wikipedia (global rank 26 out
of 19,399,458); it's also linked from a handful of art-history seeds, so its personalized rank is
nontrivial too - but both numbers are large and close together, so the ratio stays modest at 1.1.
`Glaze (painting technique)` has a personalized rank *higher* than World War II's (it's one or two
hops from a large fraction of the painting-technique seeds), but almost nobody outside painting
links to it, so its global rank is tiny (rank 500,301 out of 19,399,458). Dividing the two turns
that into a 2521x ratio - the signal that actually surfaces it as a high-scoring discovery, not a
seed. The same shape is what's expected to surface the real "important within Sri Lankan history,
not independently Wikipedia-famous" articles once this topic's own candidates are scored - e.g. a
specific irrigation technique or a regional dynasty, not `Sri Lanka` or `British Empire` (both of
which score low on *this* ratio precisely because they're already globally prominent).

## Schematic

| File | Change |
|---|---|
| `build/build_sri_lanka_snapshot.py` | **New.** `SEEDS` (118), `NEGATIVES`, threshold/top_k/min_bytes constants, one call to `build_topic_snapshot`. Run locally by hand, not in cron. |
| `input/sri_lanka_candidates.parquet` | **New**, produced by the above. |
| `scripts/generate_feeds.py` | Add one dict to `TOPICS` (slug `sri_lanka`). No other change - `pick_article` already loops over `TOPICS` generically. |
| `input/sri_lanka_seen.csv`, `input/sri_lanka_too_short.csv` | **New**, created automatically on first run by `wiki_feed_lib.record_seen` (same as every other topic - not hand-created). |
| `output/sri-lanka.xml` | **New**, the RSS feed itself. |
| `run.py` | Add the two new seen/too-short paths to `SEEN_FILES`. |

Data flow (unchanged shape, new topic instance): `build_sri_lanka_snapshot.py` (local, by hand) ->
`sri_lanka_candidates.parquet` (committed) -> `generate_feeds.py`'s daily picker (cron, both
machines) -> `sri-lanka.xml` + `sri_lanka_seen.csv`/`sri_lanka_too_short.csv` (committed by
`run.py`).

## I/O & display contract

Same as every other topic: RSS only, read in a feed reader, no UI. One new feed file,
`output/sri-lanka.xml`, structurally identical to `output/art-history.xml`/`melbourne.xml`.

## Styling/CSS

Not applicable - RSS/XML output only, no HTML or visual surface, nothing to confirm against the
visual bans.

## Alternatives

1. **This approach (recommended).** Reuses the existing dump-based framework exactly as built for
   `art_history`/`melbourne` - zero new mechanism, zero new dependency, the graph cache is already
   topic-agnostic and built. Cons: none specific to this topic beyond the usual tuning pass every
   topic has needed.
2. **Narrower scope: pre-colonial only, drop the colonial-era seeds entirely.** Pros: a cleaner,
   single-period topic, closer to "pre-colonial Sri Lankan history" than "Sri Lankan history." Cons:
   doesn't match what was actually asked ("Sri Lankan history, and especially pre-colonial" implies
   the colonial period stays in scope, just under-weighted) - rejected, but flagged in Open
   Questions since it's a real, defensible alternative reading.
3. **Live multi-signal discovery (search + Wikidata + category crawl), per the original
   `plan/PLAN.md` framework.** This is what `plan/PLAN.md` originally specified before the
   2026-12-30 switch to the dump-based graph approach (`20261230-wikipedia_dump_pagerank_plan.md`).
   Superseded project-wide, not worth reintroducing for one topic - would mean two different
   snapshot-builder mechanisms live in the repo at once.

## Second seed pass - breadth across more dimensions

The first 118-seed draft (above) leans heavily on dynastic/political/religious-architecture
history; food, art, science/engineering, nature/plants, geography, philosophy/religion, and legal
systems are real dimensions of Sri Lankan history it under-covers. Same discipline as the first
pass: every title checked against the live API before being proposed, nothing guessed into the
list unverified.

Checked 43 candidates (plus a follow-up round of 8 alternate titles for ones that failed, e.g.
trying `Hopper (food)` after `Hoppers (food)` didn't resolve). **29 resolved cleanly and are
proposed as additions:**

| Dimension | Additions |
|---|---|
| Food | `Sri Lankan cuisine`, `Kottu`, `Pol sambol`, `Jaggery`, `Arrack`, `Betel`, `Appam`, `Idiyappam` |
| Art | `Sri Lankan art`, `Kandyan dance` |
| Science / engineering | `Giant's Tank`, `Sorabora Wewa` |
| Nature / plants | `Wildlife of Sri Lanka`, `Sri Lankan elephant`, `Cinnamomum verum`, `Gems of Sri Lanka`, `Ratnapura`, `Corypha umbraculifera`, `Palm-leaf manuscript` |
| Geography | `Rajarata`, `Mahaweli River`, `Adam's Bridge`, `Central Highlands of Sri Lanka` |
| Philosophy / religion | `Pali Canon`, `Visuddhimagga`, `Buddhaghosa`, `Theravada Abhidhamma` |
| Legal systems | `Thesavalamai`, `Roman-Dutch law` |

**Dropped, didn't resolve to anything real** (tried the obvious title, then at least one
alternate, before giving up - not just a single guess): `Hoppers (food)`/`Hopper (food)` (the
actual article is at `Appam`, used instead), `Sigiriya frescoes`, `Sri Lankan mask`/`Raksha mask`,
`Low country dance (Sri Lanka)`/`Low country dance`, `Ves (costume)`, `Kolam (dance-drama)`/`Kolam
(Sri Lankan dance)`/`Sri Lankan devil dance`, `Sinhalese calendar`/`Sinhala calendar` (resolved to
the generic `Month` article - not a real match, discarded), `Bisokotuwa`/`Bisokotu valve`,
`Ayurveda in Sri Lanka`/`Traditional medicine of Sri Lanka`, `Mukkuva law`/`Mukkuva Law`.

**Deliberately not proposed, even though they resolved:** `Hydraulic civilization` (resolved to
`Hydraulic empire` - a general political-theory article covering Egypt, the Khmer Empire, etc.,
not Sri-Lanka-specific; would dilute the personalization vector toward unrelated civilizations)
and `Ayurveda` (resolved, but it's the generic pan-Indian article, not a Sri-Lanka-specific one -
same dilution concern). `Rice and curry` also resolved, but only to a disambiguation page
(`Curry rice`) listing Sri Lankan, Japanese, and Indonesian dishes together - not a real article,
and `Sri Lankan cuisine` (already proposed above) already covers the dish by name in its own text.
`Pali` (the language) was considered for the philosophy/religion dimension but dropped for the same
dilution reason as `Hydraulic empire`/`Ayurveda` - `Pali Canon`, `Buddhaghosa`, and
`Theravada Abhidhamma` already anchor that dimension without pulling in pan-Theravada-Buddhist-world
linkage that has nothing to do with Sri Lanka specifically.

Not yet added to `build/build_sri_lanka_snapshot.py` or built - queued to go in together with
whatever the first 118-seed draft's review surfaces, rather than as a second, separate partial
rebuild.

## Assumptions

- The graph cache (`build/graph_cache/`) is already built and current (English Wikipedia, as of
  whenever the dump was last downloaded) - confirmed present, no rebuild needed for a new topic.
- 118 seeds, weighted toward pre-colonial (roughly 100 pre-colonial/cultural/religious/
  archaeological vs. ~7 explicitly colonial-era: `Portuguese Ceylon`, `Dutch Ceylon`, `British
  Ceylon`, `Anglo-Kandyan Wars`, `Great Rebellion of 1817-1818`, `Matale rebellion`, `Kandyan
  Convention`), is a reasonable starting point for "especially pre-colonial" - not asserted as
  final; expect a tuning pass once real ranked output exists, same as every other topic.
- `THRESHOLD = 0.10` is a starting guess, not a tuned value - same caveat the other two topics'
  plans carried.
- The modern-institution/noise titles pulled in by the category crawl (Open questions above) are
  excluded from `SEEDS` entirely, not added to `NEGATIVES` - they were never going to be discovered
  as false positives anyway (they only appeared because they were *fetched as candidate seeds*,
  not because they're close in the graph to the real seed neighbourhood).
- Daily picker does not exclude seeds from sampling (`exclude_seeds_from_sampling: False`),
  matching all three existing topics.
- Not committed/pushed until the first real build is run and reviewed (seed list, threshold,
  pre-colonial/colonial balance in the actual ranked output) - same sequencing every prior topic
  followed.

## Open questions

1. Is "roughly 100 pre-colonial seeds vs. ~7 colonial-era seeds" the right balance for "especially
   pre-colonial," or should the colonial-era seeds be trimmed further (alternative 2 above), or
   expanded slightly so the colonial period isn't a token presence in the final feed?
2. OK to treat the first scored snapshot as a draft for review (seed list, threshold,
   pre-colonial/colonial balance in the real ranked output) before `generate_feeds.py`/`run.py`
   get touched and any daily picker goes live - same as every prior topic?
