# Did You Know feed - live digest in the morning, recency-biased archive pick in the afternoon

A new topic, structurally different from every other feed in this repo: Wikipedia's own "Did
you know..." (DYK) program on the Main Page is a human-curated, already-reviewed stream of
interesting facts - no importance ranking needs inventing here, because DYK's own review
process already is that filter (an uninvolved editor has to judge each hook "interesting," not
just true, before it runs). This plan is about two different things: pulling the *current*
live hook set cleanly each morning, and building one real, bulk-accessible archive of every
DYK hook that's ever run, to sample from (with a recency bias) each afternoon.

This directly resolves an open question from `plan/2026-12-31-snapshot-discovery-alternatives-
plan.md`'s "Method 4 - Did You Know / story-hook mining," which flagged bulk archive access as
real but unconfirmed ("bulk access would need more investigation... a real open question, not
assumed solved"). It's now confirmed solved - see Prior art below.

## Goal & assumptions

- Two distinct behaviours from one topic, gated by time of day, not two separate topics:
  - **Morning run** (4am Brisbane, per the existing cron): show *every* hook currently live on
    the Main Page's DYK template, each linking to its article - a digest, not a single pick.
  - **Afternoon run** (3pm Brisbane): pick *one* article from the full historical archive,
    biased toward more recent hooks, shown in this repo's normal single-article format (full
    text, image, Kagi link - identical shape to every other topic's daily pick).
- "Capture it in continuity" (the actual question asked) - resolved below: the archive is
  fully, cleanly bulk-accessible (523 real archive pages, confirmed live), so this isn't a
  continuity/tracking problem at all for the morning side (there's nothing to track - the
  template always shows "whatever's currently live," fetched fresh each run) and is a one-time
  bulk-crawl problem for the afternoon side (crawl the whole archive once, locally, same shape
  as every other topic's snapshot builder, then sample from the committed result going
  forward).
- No PageRank/importance signal needed for this topic specifically - a first for this project.
  Every hook already passed a human "is this genuinely interesting" review before ever
  appearing on the Main Page; the open design question here is recency bias, not importance
  ranking.
- Time-of-day branching happens by checking the local wall-clock hour at runtime, not a CLI
  flag or a second cron line - `run.py`'s own existing assumption ("the Pi's own timezone is
  set to Australia/Brisbane") already makes a plain local-hour check safe, and this avoids
  adding any new scheduling infrastructure.

## Prior art & research

**The live Main Page hook set is cleanly fetchable, confirmed live, not assumed.**
`action=parse` on `Template:Did you know` (the literal template transcluded onto the live Main
Page right now) returns clean wikitext, one bullet per hook, each with its bolded subject
link(s) already inline:

```
* ... that '''[[Haru Kazashiro]]''' ''(pictured)'' became one half of the [[Princess Tag Team Championship|Princess Tag Team Champions]] at age 18?
* ... that the '''[[history of Paraguay]]''' has seen the country at war with every one of its neighbors?
...
```

Real, live result when checked: **9 hooks currently on the template**, each with exactly one
bolded subject (confirmed - no hook in this live check had two bolded subjects, though the
archive data below shows that can happen). This needs zero continuity tracking - whatever's
live when the morning cron fires *is* that morning's digest, by definition.

**The full historical archive is real, bulk-accessible, and large - confirmed via
`Category:Wikipedia Did you know archives`, not assumed from the earlier plan's "needs
investigation" flag.** That category lists **523 real archive pages**, checked live via a full
paginated `categorymembers` call (not just the first page of results). Two real naming/format
eras exist within it, both checked directly:

- **Numbered legacy pages** (`Wikipedia:Did you know archive 1`, `...48`, etc. - the earliest
  ones, circa the program's 2004 start) use `*...that` (no space) and have **no per-hook date
  at all** within the page - just the page's own position in the sequence.
- **Monthly dated pages** (`Wikipedia:Did you know archive/2026/December`, the current format)
  use `* ... that` (with spaces) and are **sub-divided by real date headers**
  (`===2 January 2027===`) that give an exact day for every hook under them.

This is a real, concrete parsing inconsistency, not a hypothetical edge case - confirmed by
fetching one page from each era directly. Any bulk-crawl parser needs to handle both bullet
spacings, and needs a fallback date source for the undated legacy pages (the page's own first-
revision timestamp, via `prop=revisions&rvdir=newer&rvlimit=1`, is a real, fetchable proxy for
"hooks on this page ran around this time" - not exact, but the best available for that era).

**Real scale, checked on one real month rather than assumed:**
`Wikipedia:Did you know archive/2026/December` alone contains **322 hooks** in 57.5KB of
wikitext. Extrapolating loosely (not asserted as exact) across 523 pages spanning roughly two
decades, the full archive is almost certainly tens of thousands of hooks - a real, substantial,
but entirely reasonable one-time local crawl (523 page fetches, not 523,000).

**Why this doesn't need PageRank, and what that changes about this topic's shape compared to
every other one in this repo.** Every other topic's scoring step exists to separate "important"
from "merely present" within a pool that was discovered by a *structural* or *tag-based* rule
(a link graph, a Wikidata class) with no inherent quality filter. DYK hooks don't have that
problem - getting a hook onto the Main Page already requires a human reviewer to judge it
genuinely interesting (confirmed via DYK's own published criteria, already cited in the
snapshot-discovery-alternatives plan). So membership in the archive *is* the quality bar here;
the only real design question left is how to weight the archive's tens of thousands of already-
interesting hooks against each other, and "bias toward recency" (the actual request) is a
different, simpler kind of weighting than PageRank - see Approach.

## Approach

**Morning: parse the live template, build a multi-item digest, no state to track.**

```python
import re
import requests

def fetch_live_hooks() -> list[dict]:
    response = requests.get('https://en.wikipedia.org/w/api.php', params={
        'action': 'parse', 'page': 'Template:Did you know', 'prop': 'wikitext',
        'format': 'json', 'formatversion': '2',
    }, headers={'User-Agent': USER_AGENT}, timeout=30)
    response.raise_for_status()
    wikitext = response.json()['parse']['wikitext']
    hooks = []
    for line in wikitext.split('\n'):
        if not re.match(r'^\*\s*\.\.\.\s*that', line):
            continue
        subjects = re.findall(r"'''\[\[([^\]|]+)(?:\|[^\]]+)?\]\]'''", line)
        hook_text = re.sub(r"'''|''|\[\[[^\]|]+\|([^\]]+)\]\]|\[\[([^\]]+)\]\]",
                            lambda m: m.group(1) or m.group(2) or '', line)
        hooks.append({'subjects': subjects, 'text': hook_text.lstrip('* ').strip()})
    return hooks
```

One RSS item per hook (subject title as the item title, hook text as the description, linking
to the subject's Wikipedia article) - `write_feed`'s existing multi-article support
(`articles: list[dict]`, already iterated over in `build_rss_item`) already handles multiple
items per feed; this is the first topic that actually uses more than one.

**One-time bulk archive crawl (local, hand-run, same pattern as every other topic's snapshot
builder) - the "capture it in continuity" answer:**

```python
for page_title in all_523_archive_pages:  # from Category:Wikipedia Did you know archives
    wikitext = fetch_wikitext(page_title)
    current_date = None
    for line in wikitext.split('\n'):
        date_match = re.match(r'^===(.+)===$', line)
        if date_match:
            current_date = parse_date(date_match.group(1))  # e.g. "2 January 2027"
            continue
        if re.match(r'^\*\s*\.\.\.\s*that', line):
            # extract subjects + hook text, same regex as the morning parser
            # current_date is None on undated legacy pages - fall back to the
            # page's first-revision timestamp, fetched once per page
            archive.append({'date': current_date, 'subjects': subjects, 'text': hook_text})
```

Saved once to `input/<date>-dykArchiveCandidates.parquet` (date, subjects, text) - committed,
re-crawled only occasionally (e.g. monthly, to pick up new hooks), exactly like every other
topic's snapshot.

**Afternoon: recency-biased sampling from the committed archive, then the normal single-
article pipeline, unchanged:**

```python
import numpy as np

HALF_LIFE_DAYS = 180  # tuning knob - see Mechanism depth for what this number actually does

def pick_archive_hook(archive, seen_titles):
    unseen = archive[~archive['subject'].isin(seen_titles)]
    age_days = (pd.Timestamp.now() - unseen['date']).dt.days
    weights = 0.5 ** (age_days / HALF_LIFE_DAYS)  # exponential recency decay
    return unseen.sample(n=1, weights=weights).iloc[0]
```

The picked hook's subject article then goes through the *exact* existing `fetch_article` /
`write_feed` pipeline every other topic already uses - no new code needed for that half, this
is deliberately the one part of this topic that looks like all the others.

## Mechanism depth - what the recency half-life actually does, worked on real numbers

`weight = 0.5 ** (age_days / HALF_LIFE_DAYS)` is standard exponential decay: at
`age_days == HALF_LIFE_DAYS`, weight is exactly half of a brand-new hook's; at
`2 × HALF_LIFE_DAYS`, a quarter; and so on. Worked at the proposed starting value
(`HALF_LIFE_DAYS = 180`, i.e. roughly six months) against real dates from this session's own
research - a hook from `Wikipedia:Did you know archive/2026/December` (about 1 month old
relative to this plan's date) versus one from the real `archive 1` page (the program's ~2004
start, so roughly two decades / ~7,300 days old):

| Hook age | Weight (`0.5 ** (age/180)`) |
|---|---|
| 30 days (December 2026 hook) | 0.887 |
| 1 year (365 days) | 0.250 |
| 5 years | 0.00098 |
| ~20 years (a 2004-era hook) | ~6e-21 (effectively zero) |

This is a real, checkable design implication worth being upfront about: at a 180-day half-life,
the oldest era of the archive (the numbered legacy pages, which also happen to be the ones with
no exact date - see Prior art) will be sampled so rarely it's close to never. If the actual goal
is "mostly recent, but still a real chance of a 2008 hook turning up," `HALF_LIFE_DAYS` needs to
be much larger (e.g. 1000+) or the decay needs a floor (a minimum weight so nothing's ever
*fully* excluded) - a real tuning question, not a bug, flagged in Open Questions rather than
guessed at here.

## Schematic

```
  MORNING (local hour check)                    AFTERNOON (local hour check)
  ┌──────────────────────────┐                  ┌──────────────────────────────┐
  │ parse Template:Did you    │                  │ load input/<date>-             │
  │ know (1 live call)         │                  │ dykArchiveCandidates.parquet    │
  │ → every live hook          │                  │ (built once, bulk, local)       │
  └──────────────┬─────────────┘                  └──────────────┬───────────────┘
                 ▼                                                ▼
  one RSS item per hook                           recency-weighted sample,
  (title=subject, desc=hook                       drop already-seen titles
  text, link=subject article)                                    ▼
                 ▼                               fetch_article (existing) + write_feed
      output/dyk-latest.xml                       output/dyk-archive.xml (1 item,
                                                    normal single-article format)
```

| File | Role | New or reused |
|---|---|---|
| `build/<date>-buildDykArchiveSnapshot.py` | one-time bulk crawl of all 523 archive pages | new |
| `input/<date>-dykArchiveCandidates.parquet` | committed hook archive | new |
| `scripts/generate_feeds.py` | new topic entry with time-of-day branching in `pick_article` | edited |
| `scripts/wiki_feed_lib.py` | `fetch_article`, `write_feed` (multi-item path) | reused, unchanged |
| `output/dyk-latest.xml` | morning digest (multi-item) | new |
| `output/dyk-archive.xml` | afternoon single pick (normal format) | new |

## I/O & display contract

**Inputs:**
- Morning: 1 live `action=parse` call on `Template:Did you know` per run.
- One-time bulk build: ~523 live `action=parse` calls (one per archive page), plus a handful
  more for legacy pages' first-revision timestamps - a real, bigger one-time ask than other
  topics' builds, but local, hand-run, occasional, same justification this project already
  applies to the 11GB dump download.
- Afternoon: 0 live calls for selection (local parquet sample); 1 `fetch_article` call for the
  chosen hook's subject, identical to every other topic's daily pick.

**Outputs:**
- `output/dyk-latest.xml` - multi-item RSS, regenerated every morning run.
- `output/dyk-archive.xml` - single-item RSS, regenerated every afternoon run.
- `input/<date>-dykArchiveCandidates.parquet`, `input/<date>-dykArchiveSeen.csv`.

**Display:** RSS only. The morning digest is the first *multi-item* feed this project
produces - worth a quick check against whatever feed reader this is actually read in, to
confirm multi-item digests render the way a single-pick feed reader habit expects.

## Styling/CSS choices

Not applicable - RSS/XML only.

## Alternatives considered, with real tradeoffs

1. **Time-of-day branching in one script (this plan).** Pros: no new cron line, no new
   scheduling mechanism, fits the existing single-shared-cron-job architecture exactly. Cons:
   couples this topic's behaviour to wall-clock time in a way no other topic does - a real,
   new kind of coupling worth naming, not hiding.
2. **Two separate topics/scripts, one truly only-runs-in-the-morning, one only-in-the-
   afternoon.** Pros: no time-of-day branching logic inside the picker itself. Cons: would need
   either two new cron lines (a real infrastructure change `run.py`'s current single-entry-
   point design doesn't have) or the same hour-check logic just moved up a level - no real
   simplification, just relocated.
3. **Exponential recency decay (this plan) vs. a tiered bucket (e.g. "70% chance from the last
   year, 30% from everything else").** Pros of the tiered version: easier to reason about in
   plain language, no half-life constant to tune. Cons: a harder edge at the bucket boundary
   (a hook from 366 days ago and one from 364 days ago get treated completely differently)
   where exponential decay degrades smoothly - kept exponential decay as the default, flagged
   the tiered version as a simpler fallback if the half-life tuning proves fiddly in practice.
4. **Always regenerate both digest and archive pick on every run, ignore time of day.** Pros:
   simplest possible code, no branching at all. Cons: doesn't match what was actually asked
   ("show all links... in the morning... show just one... in the afternoon") - rejected for
   that reason specifically, not a technical one.

## Open questions

1. **The half-life value (180 days above) is a starting guess, not a considered answer** - see
   Mechanism depth's worked table: at 180 days, the entire ~2004-2010 era of the archive is
   effectively unreachable. Worth deciding explicitly: a much longer half-life, a decay floor,
   or accepting that the oldest hooks are rare by design?
2. **Legacy-page dating via first-revision timestamp is a real approximation, not confirmed
   accurate** - a numbered archive page could have been created well after (or, less likely,
   edited to add hooks well after) the hooks on it actually ran on the Main Page. Worth a
   spot-check against a few real pages' edit histories before trusting this for every
   undated hook, or flagging those hooks as "approximate era only" rather than a precise date.
3. **Multi-subject hooks** (the archive sample above shows at least one era can bold more than
   one article in a single hook, though the live 9-hook check happened not to) - pick one
   subject per hook (which one?), or treat a two-subject hook as two separate archive rows?
   Not yet resolved.
4. **Does the afternoon pick need the existing word-count/resample safety net?** Reusing
   `fetch_article`/`write_feed` means yes, structurally, but DYK-eligible articles are
   "new or recently expanded" by definition (DYK's own real eligibility rule) - worth checking
   whether the existing 500-word default is still the right gate for this topic, or whether
   (like the artwork feed) it needs its own, different `min_word_count`.
5. **Naming** - `output/dyk-latest.xml` / `output/dyk-archive.xml` and slug `did_you_know` are
   placeholders, not confirmed.
