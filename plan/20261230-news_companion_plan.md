# News companion: pertinent Wikipedia reading for today's top ABC stories

Plan for a second, structurally different script from the topic-RSS feeds
already in this repo. Written up for review before building, per the
plan-before-build rule.

## The goal

Twice a day, read today's top ABC News headlines and, for each one, surface
a Wikipedia page that teaches something about the story - not just "which
Wikipedia page is this headline literally about," but a genuinely
*pertinent* page chosen to help Josh learn. The hard part, in his own
framing: some subjects recur constantly (Australian-dollar stories are
common), and always mapping them to the same obvious page is boring and
teaches nothing new the second time. The system needs to actively rotate
through different angles on a recurring topic - history of sovereign
currencies, the Bretton Woods system, the gold standard, floating exchange
rates - rather than collapsing every "Aussie dollar" headline to the same
"Australian dollar" article. Named people/places in a headline are a
reasonable default link (often the best one, for a one-off mention), but a
chronically-recurring figure (the PM, say) can't get linked every single
day without becoming exactly the same kind of repetitive.

## Style / format

Structurally different from the existing topic feeds, which sample from a
pre-built static snapshot. This script reacts to *today's actual news*,
which is different every run - there's no fixed candidate pool to sample
from ahead of time. It runs twice daily (7am, 5pm), reads the live
headlines JSON, and for each top story:

1. **Infers** what the story is about - a regex-based heuristic pulls out
   likely named people/places/organisations, and TF-IDF word-overlap
   measures how similar this headline is to recently-shown ones (no
   hand-declared topic categories, and no model of any kind, local or
   remote - see Proposed approach for why and for the real limitation that
   comes with it).
2. **Picks a Wikipedia page** according to that inference and
   recent-repetition state (see Proposed approach).
3. Builds and writes an RSS feed the same way the existing daily pickers
   do (reusing `scripts/wiki_feed_lib.py`'s fetch/HTML/RSS-writing
   functions) - one item per top story, each linking back to the original
   ABC article as well as its paired Wikipedia page.

## Inputs, outputs, and display

**Input:** `https://raw.githubusercontent.com/joshnicholas/Archives/refs/heads/main/Archive/abc_top/latest.json`
- checked directly: an array of objects, each with `publication`,
  `scraped_datetime`, `Headline`, `Url`, `Rank`, and `Search_var` (a
  lowercased, punctuation-stripped version of the headline - no article
  body text, no pre-tagged entities or topics; this script has to do its
  own classification work, there's nothing to inherit). The snapshot
  tested had 6 stories; the live count may vary.

**New local state, under `input/`:**
- `news_companion_log.csv` - every (headline, headline embedding, chosen
  Wikipedia title, extracted entities, date) this script has ever
  produced. Does the job the other feeds' `*_seen.csv` files do (never
  literally repeat a page) *and* the similarity-lookback that replaces
  hand-curated clusters (see Proposed approach) - one file, two jobs,
  since both are really "what have we already shown, and how similar is
  it to right now."
- No model files, no downloads - entity detection and similarity are both
  pure Python/`scikit-learn` math (see Proposed approach), confirmed with
  Josh specifically: no model runs anywhere, local or remote.

**Output:** an RSS feed (`output/news-companion.xml` or similar), one item
per top story, each pairing the original ABC headline/link with the chosen
Wikipedia page.

**Display:** RSS only, same as everything else in this project.

## Proposed approach

**No hand-curated clusters, and confirmed directly with Josh: no model of
any kind, local or remote - not spaCy, not a sentence-embedding model, not
an API call to a hosted LLM.** Topics are inferred per-run from two plain,
deterministic techniques instead:

- **Named-entity detection via regex, not NER.** A simple heuristic over
  the original (non-lowercased) `Headline` text: runs of Capitalized Words
  not at the start of a sentence are treated as likely named
  people/places/organisations (e.g. "Jarman Impey", "Murray River"). No
  model, no download - just `re` from the standard library. Catches most
  proper nouns in ABC's house style; will miss stylised/lowercase entities
  and can false-positive on a capitalized common word - accepted, not
  treated as a bug to chase.
- **Similarity via TF-IDF word-overlap, not embeddings.** `scikit-learn`'s
  `TfidfVectorizer` + `cosine_similarity` (already a dependency elsewhere
  in this project, see `build/`) over each headline's text against recent
  log entries. Two headlines are "the same recurring subject" when they
  score above a threshold - discovered automatically from shared
  vocabulary, not a hand-declared category.

**The real, accepted limitation, stated plainly: this only catches
repetition when headlines share actual words.** "Perfect storm for Aussie
dollar hits travellers' pockets" and a future headline about "RBA cuts
interest rates" will *not* register as the same subject under TF-IDF
overlap, even though a human editor would recognise them as related -
there's no shared vocabulary to score on. Josh chose this trade-off
directly (over a remote API-call alternative that would have handled it)
in exchange for zero model risk, zero new dependency, and zero ongoing
cost. The practical effect: this system catches repetition well when the
*exact same* subject recurs in similar words, and simply won't notice
looser thematic recurrence - worth knowing going in, not discovering via a
surprise after a week of overly-similar links.

**How repetition actually gets avoided, with no pre-built cluster pools to
sample from:**
1. Compute the incoming headline's TF-IDF vector. Look back through
   `news_companion_log.csv` (date, headline, chosen Wikipedia title,
   extracted entities) for past entries above a similarity threshold
   within a recency window (exact numbers - Open Questions). That set *is*
   "stories about basically this same recurring subject," discovered from
   shared words rather than declared.
2. Collect which Wikipedia titles were already used for those similar past
   entries - this is the exclusion set for today.
3. Run a live Wikipedia search (`list=search`) against the headline text
   to generate a handful of candidate pages. If the top candidates are all
   in the exclusion set (a genuinely recurring subject, already covered
   from its obvious angles), widen the net - pull outbound links/categories
   from the top search result (the same "seed-link expansion" trick the
   topic-feed builders already use) to surface a related-but-different page
   instead of the same one again.
4. For a headline centred on a regex-detected named entity: check that
   specific entity's own recent-use count in the log. Low/no recent use ->
   their own Wikipedia page is a fine, often the best, choice. Already used
   recently -> fall back to step 3's search-based approach instead of
   relinking them.
5. If nothing clears a basic relevance bar, skip pairing that story with a
   link rather than force a weak one (same as before).

This keeps live API usage small and bounded (a search plus maybe one
link-expansion call per story, twice a day), runs entirely on plain Python
and a library already used elsewhere in this project, and needs no model
file, no download, and no on-device memory risk at all.

## Styling & CSS choices

Not applicable - RSS only, same as the rest of this project.

## Alternative methodologies

1. **Pure deterministic: regex-based entity detection + TF-IDF word-overlap
   similarity (recommended, above - chosen by Josh directly).** Pros: zero
   model files, zero downloads, zero on-device memory risk, zero ongoing
   cost, reuses a library (`scikit-learn`) already in this project. Cons:
   only catches repetition when headlines share actual vocabulary - a
   looser thematic recurrence (different words, same real-world subject)
   won't register. Accepted explicitly, not a gap to silently patch later.
2. **Local NER + local embedding similarity (an earlier version of this
   plan).** Pros: genuine semantic matching - would have caught the
   "Aussie dollar" vs "RBA interest rates" case the chosen approach misses.
   Cons: real on-device memory risk on a 512MB Pi Zero 2 W, a model
   download, more to get wrong. Set aside in favour of the simpler,
   zero-risk option once Josh weighed the trade-off directly.
3. **Offload inference to a remote API call (e.g. a small hosted LLM).**
   Pros: no local model risk at all, and better semantic understanding
   than either local-model or pure-deterministic options - could solve
   entity recognition, "have we basically covered this before," and
   suggesting a good angle in one request. Cons: a new dependency (an API
   key living on the Pi), a small ongoing per-call cost, reliance on an
   external service's uptime. Confirmed rejected - Josh wants no model
   running anywhere, local or remote, not just "nothing on the Pi
   specifically."
4. **Hand-curated topic clusters (the original version of this plan).**
   Pros: reuses the existing candidate-parquet/seen-log framework directly;
   classification is fully deterministic and debuggable, same as the
   chosen approach. Cons/rejected per Josh directly - real, open-ended,
   ongoing editorial work (every new kind of recurring story needs a human
   to notice it and write a seed list), which is what he explicitly can't
   take on.
5. **A small generative LLM on the Pi itself.** Not realistic on this
   hardware regardless of the no-models decision above - even the smallest
   commonly-used "small" LLMs (1-3B parameters) assume several GB of RAM
   even heavily quantized, against a 512MB total budget shared with the OS
   and `pings`. Included only to rule it out explicitly.
6. **No clustering/similarity logic at all - always live-search every
   headline.** Pros: simplest possible implementation. Cons: this is
   exactly the "Australian dollar" repetition problem Josh described from
   the start - search for "Aussie dollar" returns the same top result
   every time, with nothing at all to recognise "we've shown this before."
7. **Rely on the dump-based global/personalized PageRank ratio (from the
   other new plan) to pick a page per headline on the fly.** Pros: no
   per-headline live search needed if the graph's already built. Cons:
   that mechanism needs seed exemplars for a *topic*, and a single headline
   isn't a topic with seeds - would need the entity/similarity step first
   anyway to even establish what the "topic" is, so this is a possible
   *addition* on top of the chosen approach (once a topic is inferred,
   rank candidates via the graph instead of live search), not a
   replacement for it.

## Assumptions

- The headlines JSON has no body text or pre-tagged entities/topics -
  confirmed directly. All inference is this script's own work.
- Hardware is the same Raspberry Pi Zero 2 W already running `pings`
  (512MB RAM total) - no longer the binding constraint it was in the
  model-based version of this plan, since nothing here loads a model, but
  still the reason this approach was chosen over the alternatives that
  would have needed real on-device memory testing.
- **Confirmed directly with Josh: no model runs anywhere for this
  feature, local or remote** - not spaCy, not a sentence-embedding model,
  not an API call to a hosted LLM. This was an explicit trade-off against
  the real limitation named in Proposed approach (word-overlap only, no
  semantic matching), not an oversight.
- `news_companion_log.csv` is shared across all stories, not partitioned
  by inferred topic - the point is avoiding repetition in what Josh
  actually sees, which is a single feed.
- Runs twice daily (7am, 5pm) via the same Pi cron mechanism the other
  three feeds use (or will use, once that migration's done) - not a
  separate scheduling mechanism.
- A story with no good candidate (nothing clears a basic relevance bar,
  or everything plausible has already been used too recently) may simply
  not get a Wikipedia pairing that run, rather than forcing a weak one -
  "no link" is an acceptable outcome, not a bug to fix.

## Open questions

1. What similarity threshold and recency window count as "the same
   recurring subject"? Needs tuning against real headlines over time, the
   same way every other threshold in this project needed tuning against
   real output rather than a first guess.
2. What's the actual cooldown for a named entity before falling back to
   something else - a fixed number of days, a fixed number of
   times-per-month? Needs a concrete starting number.
3. Should a story with no good candidate just skip the Wikipedia pairing
   (the Assumptions section's guess), or always force a live-search
   fallback regardless of quality? Changes how often the feed has
   something to show at all.
