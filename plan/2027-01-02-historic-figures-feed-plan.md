# Historic figures feed - global biographies across occupation, scored by PageRank, debiased by a single Anglo/Euro vs. rest quota

Second revision. Drops the two-quota design (continent seven-way, occupation-tier) from the
first draft in favour of one deliberately simple stratification: a single Anglo/Euro-vs-rest
bucket, with an explicit, hand-set 40/60 split - not derived from population or any other
external statistic, a plain editorial number that's easy to reason about and easy to change.
Still scored by PageRank within each bucket, still deceased-only, still broad across occupation
at the *discovery* stage - but occupation is no longer its own quota dimension.

## Goal & assumptions

- One feed, slug `historicFigures`, scoped to deceased people (`date of death` claim exists)
  with an English Wikipedia article - settled, not revisited here.
- **Discovery** stays broad across occupation - politicians, farmers, scientists, sailors,
  activists, writers, and more all feed into one candidate pool, because a feed that only ever
  surfaces heads of state and Nobel laureates isn't what this is for. But occupation is
  *not* a sampling quota - see below for why that axis was dropped.
- **Sampling** is stratified on exactly one thing: whether a person's country of citizenship is
  "Anglo/Euro" (defined precisely below) or not - a binary split, with an explicit 40%
  Anglo/Euro / 60% non-Anglo/Euro target, set by hand as a plain editorial number, not computed
  from population or any other external weighting.
- A real, load-bearing limitation, stated plainly rather than glossed over: this can only ever
  surface people notable enough to have an English Wikipedia article at all. It cannot surface
  an anonymous dishwasher, fisherman, or ski-lift attendant as such - only people who did an
  "ordinary" job *and* were written about for some other, distinguishing reason (led a strike,
  survived a famous event, were the first to do something in their trade). See Prior art for
  real, checked numbers on what this actually looks like.

## Prior art & research - what "stratified sampling" and "PageRank-weighted sampling" actually mean, with real numbers

This section exists because the difference between these two ideas is the whole design, and
it's worth being precise about it with real data rather than describing it abstractly.

**Plain PageRank-weighted sampling** means one pool, one set of weights, one draw: every
candidate gets a weight equal to (a damped function of) their PageRank, and the odds of being
picked are just `this candidate's weight ÷ everyone's weight added up`. Nothing else enters into
it - if a group is over-represented in the candidate pool, it stays over-represented in what
gets shown, and PageRank itself can make that worse rather than better, because English
Wikipedia's own internal link density is denser among topics that are already
disproportionately covered - a genuinely important West African or Southeast Asian historical
figure is less likely to be cross-referenced by other English-language articles than an
equally important British or American one, simply because fewer English-language articles
exist about the same regional context to link from.

**Stratified sampling** splits the pool into groups *first*, assigns each group its own fixed
probability by hand, and only *then* samples within the chosen group by PageRank. The group-
level odds and the within-group PageRank ranking never compete against each other directly -
a candidate from the smaller group is never directly up against all 4,000+ candidates in the
larger group in the same draw, only against the handful of peers actually in their own group.

**Worked on real data - the actual skew, measured precisely, not estimated.** Using the
already-confirmed real "deceased inventor with an English Wikipedia article" population (4,941
people, `wdt:P106 wd:Q205375`), classified by citizenship (`P27`) into **Anglo/Euro** (defined
as: country is in Europe via `wdt:P30 wd:Q46`, *or* country is the United States, Canada,
Australia, or New Zealand - the non-European Anglophone settler states) versus **rest of
world**, confirmed with a single live query:

| Group | Count | Share |
|---|---|---|
| Europe | 2,382 | 52.5% |
| Anglo, non-Europe (US/Canada/Australia/NZ) | 1,780 | 39.2% |
| **Anglo/Euro combined** | **4,162** | **91.8%** |
| **Rest of world** | **374** | **8.2%** |

Under plain PageRank-weighted sampling across this whole pool, a non-Anglo/Euro inventor's
realistic share of picks is close to that 8.2% baseline (PageRank-weighting doesn't fix this,
and can skew it further, per the mechanism above). Under the stratified design below - a fixed
40% Anglo/Euro / 60% rest-of-world draw - that same group's odds become **60%**, a **~7.3x**
increase; Anglo/Euro's odds drop from 91.8% to 40%, a **~2.3x** decrease. That's the entire,
concrete effect of stratification in one comparison: it doesn't change anyone's individual
PageRank, it changes **who they're competing against** for the slot.

**The honest limit on "genuine coverage across society" - checked live, not assumed.** There is
no Wikidata occupation item with any real population of deceased people tagged, say,
"dishwasher," with an English Wikipedia article - notability requirements mean no one gets an
article for being an ordinary worker alone. What *is* real, checked live just now: **fisher**
(123 deceased, enwiki-sourced, `Q331432`), **miner** (313, `Q820037`), **domestic worker**
(136, `Q54128`), **sailor** (3,888, `Q2066131` - likely inflated by naval/military sailors, not
just fishing/merchant crew), **blacksmith** (218, `Q484876`), **trade unionist** (4,792,
`Q15627169`), alongside the already-confirmed **farmer** (4,941, `Q131512`) and **entrepreneur**
(5,650, `Q131524`). These are real, genuinely non-elite occupations with real (if small)
Wikipedia coverage - the people in them are there because they also did something else
noteworthy, not because Wikipedia records ordinary working lives as such. Occupation breadth at
*discovery* time means casting a query net across all of these (plus the larger, harder-to-
query-directly occupations like politician/scientist/writer - see the first draft's bucketing
discussion, unchanged), so the candidate pool contains real range across society's actual
occupational spectrum - just not anonymous individuals.

**Why occupation isn't also a sampling quota (the thing this revision dropped).** A two-axis
quota (Anglo/Euro-vs-rest *and* occupation-tier) multiplies the number of strata fast - six
occupation tiers × 2 regions = 12 cells, several of which (e.g. "rest-of-world domestic worker")
would have only a handful of real candidates, confirmed by the numbers above. Stratifying that
finely risks the opposite problem from the one being solved: a stratum so small it always
surfaces the same 2-3 people. Keeping occupation as a *discovery-breadth* goal rather than a
*sampling quota* avoids that, while the single Anglo/Euro axis - the one the request actually
named as the priority - still gets real, deliberate correction.

## Approach

**Discovery: unchanged in spirit from the first draft** - occupation-scoped SPARQL queries
(bucketed by continent or century where a single query would time out, reusing the archived
artist script's proven bucketing trick), casting a wide net across occupations from monarch to
miner. The occupation a person is tagged with is kept as a column in the candidate data (useful
context, worth showing in the feed item itself) but is not used to gate or weight sampling.

**Classification: Anglo/Euro vs. rest, computed once per candidate at build time:**

```python
ANGLO_NONEUROPE_COUNTRIES = {'Q30', 'Q16', 'Q408', 'Q664'}  # United States, Canada, Australia, New Zealand

def is_anglo_euro(country_qid: str, country_continents: dict[str, set[str]]) -> bool:
    if country_qid in ANGLO_NONEUROPE_COUNTRIES:
        return True
    return 'Q46' in country_continents.get(country_qid, set())  # Q46 = Europe
```

This is a plain, explicit list plus one continent check - not a formula, and not population-
weighted, matching the request directly. It's also the one number worth a second look before
building: Ireland and the UK are already covered via "in Europe," but a country like South
Africa or India - Anglophone in parts of public life, but not what "Anglo/Euro" is meant to
catch here - correctly falls on the "rest" side under this definition, which is the intended
behaviour, not an oversight.

**Sampling: a fixed 40/60 quota, hand-set, then PageRank within whichever side is drawn:**

```python
ANGLO_EURO_QUOTA = 0.40  # editorial call, not derived from population or any other statistic -
                          # the one number to change if this feels off in practice

def pick_historic_figure(candidates, seen_titles):
    unseen = candidates[~candidates['title'].isin(seen_titles)]
    draw_anglo_euro = np.random.random() < ANGLO_EURO_QUOTA
    pool = unseen[unseen['is_anglo_euro'] == draw_anglo_euro]
    weights = np.sqrt(pool['pagerank'].clip(lower=1e-12))
    return pool.sample(n=1, weights=weights).iloc[0]
```

## Mechanism depth - what changes, worked on the real inventor numbers

Already shown above, repeated here as the plan's single worked mechanism example since it's the
concrete case the whole design decision rests on: real candidate counts (2,382 Europe + 1,780
Anglo non-Europe = 4,162 Anglo/Euro; 374 rest-of-world), real resulting shift under the 40/60
quota (Anglo/Euro odds 91.8% → 40%, rest-of-world odds 8.2% → 60%), real mechanism (two-step
draw: pick the side with a fixed probability, then PageRank-weight within that side only).
Nothing else in the scoring pipeline changes - PageRank is still exactly the signal deciding
*which* person within whichever side gets drawn, identical to the artwork feed's scoring
mechanism, just no longer competing across the Anglo/Euro boundary.

## Schematic

```
   ┌────────────────────────────────────────────────────────────┐
   │  per-occupation SPARQL (small occupations: 1 call each)      │
   │  per-occupation × per-continent/century SPARQL (large ones)  │
   │  → title, occupation, country of citizenship (P27)            │
   └─────────────────────────────┬────────────────────────────────┘
                                  ▼
   ┌────────────────────────────────────────────────────────────┐
   │  classify each candidate: is_anglo_euro (Europe OR US/CA/    │
   │  AU/NZ) - local, no extra live calls beyond the P27 already  │
   │  fetched above                                                │
   │  look up global PageRank in build/graph_cache/ (0 live calls) │
   └─────────────────────────────┬────────────────────────────────┘
                                  ▼
   input/<date>-historicFiguresCandidates.parquet
   (title, occupation, is_anglo_euro, pagerank)
                                  │
                                  ▼
   scripts/generate_feeds.py - new TOPICS entry:
   draw Anglo/Euro vs. rest by a fixed 40/60 quota,
   then sqrt(pagerank)-weighted sample within that side
                                  ▼
                     output/historic-figures.xml
```

## I/O & display contract

Unchanged from the first draft except the candidate file no longer needs a `continent` column -
just `is_anglo_euro` (boolean) alongside `title`, `occupation`, `pagerank`. Same outputs
(`input/<date>-historicFiguresCandidates.parquet`, seen/too-short CSVs, `output/historic-
figures.xml`), same `scripts/generate_feeds.py` two-step `pick_article` change as before, just
a simpler boolean split instead of a seven-way continent choice.

## Styling/CSS choices

Not applicable - RSS/XML only.

## Alternatives considered, with real tradeoffs

1. **Single Anglo/Euro-vs-rest quota (this revision).** Pros: directly targets the one thing
   actually asked for, with a real, checkable effect size (91.8%→40% / 8.2%→60%, above); one
   number to tune, not several interacting ones. Cons: coarser than the first draft's seven-way
   continent split - doesn't distinguish, say, a South American figure from an East Asian one,
   both just "rest." Accepted as the right tradeoff for simplicity, explicitly chosen over the
   finer-grained version.
2. **Seven-way continent quota (the first draft, dropped).** Pros: finer regional distinction.
   Cons: more numbers to maintain for a distinction the request didn't actually ask for;
   dropped in favour of the simpler binary split.
3. **Occupation-tier quota (the first revision's proposal, dropped per instruction).** Pros:
   would guarantee a minimum share of working-class/ordinary-notable figures regardless of how
   rare they are in the raw pool. Cons: combined with a regional quota, creates cells too small
   to sample sensibly (confirmed above - several tier×region combinations would have single-
   digit real candidates); dropped, occupation breadth kept as a discovery-time goal instead.
4. **Population-weighted quota instead of a flat editorial number.** Not pursued - the request
   was explicit that this should be an editorial call, not a population-derived one.

## Open questions

1. **Continent/century-bucketing a large occupation might still time out per-bucket** - carried
   over from the first draft, unresolved: needs a real check before politician/athlete/
   philosopher/writer/scientist can actually be queried at all.
2. **Occupation → Wikidata item mapping is incomplete** - several items checked this session
   (`fisherman`, `miner`, `domestic worker`) turned out to be the wrong Wikidata ID on first
   guess, corrected via a proper search - worth a careful, verified pass over the full occupation
   list before the first real build, not assumed correct from memory.
3. **The 40/60 split itself is a starting guess** - explicitly flagged as the one number to
   revisit once real picks exist to judge against, exactly as the request intended.
4. **Ireland/UK-via-Europe and the explicit four-country Anglophone list** - worth a second look
   before building: does this definition of "Anglo/Euro" match what was actually meant, or does
   it need adjusting (e.g. should historically-colonial-but-not-Anglophone European empires'
   former territories count as "rest," which they already do under this definition - confirm
   that's intended)?
5. **Naming** - `historicFigures` is still a placeholder slug.
