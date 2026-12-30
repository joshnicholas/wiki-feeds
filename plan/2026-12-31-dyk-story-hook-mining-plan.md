# DYK / story-hook mining - bulk access, dedup, category balance

Deep-dive on Method 4 from `plan/2026-12-31-snapshot-discovery-alternatives-plan.md` ("Did You
Know / story-hook mining"), which that plan flagged as needing real investigation into bulk
archive access before it's buildable. This plan answers that, plus the two follow-on problems any
real implementation hits immediately: deduplicating the same article across repeat hooks, and
correcting for DYK's own editorial clustering (a handful of very DYK-active topic communities -
shipwrecks, NRHP listings, species stubs, Eurovision - otherwise dominating the pool).

## Goal & assumptions

Produce a locally-cached, deduplicated, category-balanced corpus of every historical DYK hook,
acquired with a request count nowhere near "thousands" - a hard constraint carried over unchanged
from `plan/PLAN.md`'s Request Budget. Assumes:
- Nothing here is built yet - this is a research plan for one method from a six-method survey,
  same "stop and wait for approval" gate as any new phase.
- "Bulk" means a small, fixed number of batched requests for a one-time historical backfill (or a
  third-party file download that touches Wikipedia's servers not at all), never a per-topic or
  per-run live-request pattern.
- The resulting corpus becomes a third candidate-discovery channel per topic (alongside the
  existing graph-based discovery), not a separate standalone mechanism with its own daily picker.

## Prior art & research

Checked directly, not assumed:

- **Namespace coverage.** `pages-articles.xml.bz2` (the standard Wikipedia full-text dump) covers
  the main namespace *and* the Project (`Wikipedia:`), Template, Module, Category, and File
  namespaces - confirmed via the official dump documentation. DYK's archive pages live at
  `Wikipedia:Did you know archive NNN` (the project namespace), so they're inside this dump, not
  the much larger `pages-meta-current` (which additionally carries every Talk and User page). This
  project doesn't currently download `pages-articles` at all (only the four SQL tables needed for
  the link graph - `page`, `redirect`, `linktarget`, `pagelinks`), so pulling DYK text either means
  adding this new dump file, or fetching just the ~491 relevant pages live (see Approach).
- **The archive is a real, enumerable, small set.** `Category:Wikipedia Did you know archives`
  has 491 member pages - confirmed via live lookup. Each is one monthly/numbered archive
  containing dozens of hooks. Titles have moved since the "Recent additions" era: fetched
  `Wikipedia:Recent additions 123` live and it's now a bare `#REDIRECT` to
  `Wikipedia:Did you know archive 123` - any bulk fetch needs to enumerate the *category*, not
  guess at the old naming scheme.
- **The hook format is real and mechanically regular.** Fetched the actual wikitext of
  `Wikipedia:Did you know archive 123` live (one request, not bulk - just confirming the format)
  and every hook follows the same shape:
  ```
  *...that the '''[[Castillo de San Pedro de la Roca]]''' ''([[:File:...|pictured]])'', built to
  defend the [[Cuba]]n city of [[Santiago de Cuba]] from [[pirate]] attacks, was captured and
  partially destroyed by pirates while it was being constructed?
  ```
  Each bullet starts `*...that`, ends `?`, and wraps the hook's *subject article* link in `'''`
  bold markup (occasionally `'''''` for an italicised work title, as seen in the same page for
  `'''''[[Saturn Devouring His Son]]'''''`). This is a genuinely mechanical pattern, not freeform
  prose - a regex extracting the bolded `[[...]]` target plus the full bullet as hook text is
  sufficient, no NLP needed.
- **A pre-built, already-licensed dataset already exists.** `derenrich/enwiki-did-you-know` on
  Hugging Face - checked its real file listing via the HF API (not a secondhand summary): one
  parquet file per year, `dyk_2004.parquet` through `dyk_2024.parquet`, `cc-by-3.0` licensed.
  Downloaded `dyk_2024.parquet` directly (one plain HTTPS GET to Hugging Face's CDN - zero
  requests to Wikipedia itself) and inspected it for real: 579 rows, columns `subject`,
  `subject_article`, `dyk_text` (already clean plain-text, no wikitext parsing needed),
  `dyk_html`, `timestamp`, `order`, and four pageview columns (`day_before_before_views`,
  `day_before_views`, `day_of_views`, `day_after_views` - a free, orthogonal popularity signal
  already present). **Real gap, not glossed over**: the file is dated/last-modified March 2024 and
  `dyk_2024.parquet`'s own rows stop around January 31, 2024 - it does not cover the ~3 years since
  then. Zero duplicate `subject_article` values *within* that one file, but duplicates *across*
  years (the same article re-nominated after a later expansion) are real and need handling.
- **The categorylinks table is real, already-dump-friendly, and recently changed shape the same
  way `pagelinks` did.** Confirmed via MediaWiki's own manual: `cl_from` (page_id) is unchanged,
  but the category name itself is now reached via `cl_target_id` into the same `linktarget` table
  this project's graph build *already* parses (`_parse_linktarget_table` in
  `build/wikipedia_graph_lib.py`) - likely the identical "2024+ schema normalization" already
  called out in that file's own docstring for `pagelinks`. This needs confirming against the real
  downloaded dump's actual rows before being relied on (same discipline the project already
  applies to every other table it parses - "verified against the live CREATE TABLE statement," not
  assumed), but if it holds, resolving a DYK'd article's categories reuses the `linktarget`-lookup
  machinery already built, rather than needing new code for that half.
- **Category-balancing has real, cited prior art - just not for Wikipedia specifically.**
  Recommender-systems research on *popularity bias* and *category diversity* is directly
  analogous to "a handful of prolific DYK topic-communities dominating the pool": category-aware
  sampling that reweights by how frequently a category already appears (inverse-category-frequency,
  the same idea TF-IDF's IDF term already uses, just applied to categories instead of words) is an
  established, current technique (e.g. category-diversity-maximizing rerankers in recent sequential-
  recommendation research). Adapting this to Wikipedia categories specifically isn't something
  the research already does - this plan adapts a documented pattern from a different field, not
  claims the exact wheel already exists.
- **Deduplication at scale has a real, citable, well-known technique - likely overkill for the
  *primary* dedup need here.** MinHash (Broder, 1997) is the standard approach for near-duplicate
  text detection at scale. But the main duplication problem this corpus actually has is the same
  article hooked more than once over 20 years (an exact-title problem, trivially solved by
  grouping on the resolved article title - already how `wiki_feed_lib`'s seen-log mechanism treats
  titles elsewhere in this project) - MinHash would be reached for only if hook *text* itself
  turns out to have a meaningful near-duplicate problem (e.g. templated stub hooks about different
  but formulaically similar species), which hasn't been confirmed yet - flagged as an open
  question, not assumed necessary.

## Approach

### 1. Bulk acquisition - hybrid, not either/or

Download the Hugging Face corpus (21 parquet files, one plain HTTPS GET each - 21 requests total,
none of them to Wikipedia) as the historical base (2004 through ~early 2024), **then** backfill
the gap since then with a genuinely bulk, bounded live fetch against Wikipedia itself:
1. `list=categorymembers` on `Category:Wikipedia Did you know archives` with a `cmstart` date
   filter for pages created after the HF corpus's last covered date - a handful of pages (DYK
   runs roughly 4-8 hooks/day, so ~3 years of gap is maybe 150-300 archive pages, not 491).
2. Batched `prop=revisions&rvprop=content` for those page titles, 50 per request per the existing
   `request_with_backoff` pattern - call count in the dozens, not thousands.
3. Parse each page's wikitext with the bold-`[[...]]` regex confirmed above into the same
   `{subject_article, dyk_text, timestamp}` shape the HF parquet files already use, so both sources
   merge into one dataframe without a format mismatch.

This is cheaper than parsing all 491 archive pages' raw wikitext from scratch (most of that work
is already done, for free, by a third party), while not taking a permanent dependency on a
third-party snapshot that stops updating - the live gap-fill step is small specifically *because*
most of the corpus comes from the HF file, not despite it.

### 2. Deduplication

Group the merged corpus by **resolved article title** (same redirect-resolution already used
throughout `build/wikipedia_graph_lib.py` - a DYK hook for a redirect-source title should collapse
onto the same canonical page). Where one article has multiple hooks across its history, keep one
row - the most recent hook (freshest prose, most likely to reflect the article's current state) -
rather than trying to merge hook text. This is the dedup step that actually matters at this
corpus's scale (tens of thousands of articles, a meaningful fraction hooked more than once over 20
years). Near-duplicate *text* detection (MinHash) stays an open question pending evidence it's
needed (see Prior art above) - not built pre-emptively.

### 3. Category fetch + cleaning

Download `categorylinks.sql.gz` (one more bulk dump file, same tier as the four already handled)
and parse it the same way `_iter_table_rows` already parses the others, resolving `cl_target_id`
through the already-cached `linktarget` lookup (pending the live-dump verification flagged above).
Apply the same maintenance-category exclusion discipline `plan/PLAN.md`'s Melbourne section
already established for category seeding (`stub`, `by year`, `by decade`, `articles with short
description`, etc.) - these aren't topical categories at all and would otherwise swamp the
rarity signal with noise every article shares.

### 4. Category-rarity weighting (the actual "surface rarer categories" mechanism)

For each DYK'd article, after cleaning, compute **inverse category frequency** within the DYK
corpus itself (not the whole of Wikipedia - the goal is correcting for *DYK's own* editorial
clustering, not Wikipedia's overall topic distribution):

```python
# category_counts: {category_name: how many DYK'd articles carry it}
# article_categories: {article_title: [its cleaned category names]}
import numpy as np

def category_rarity_weight(article_categories: list[str], category_counts: dict[str, int], total_articles: int) -> float:
    # mirrors TF-IDF's IDF term, applied to categories instead of words - log-dampened so one
    # extremely common category doesn't crush the weight to near-zero on its own
    idf_per_category = [np.log(total_articles / category_counts[c]) for c in article_categories]
    return float(np.mean(idf_per_category)) if idf_per_category else 0.0
```

A concrete worked expectation (not run yet - needs the real downloaded `categorylinks` data to
confirm, flagged as a prediction, not an asserted result): an article tagged only with broad,
common categories (`Year of birth`, `Living people`) would score low; an article additionally
carrying something genuinely rare in the DYK corpus specifically (a narrow dynasty/technique/
regional category, the kind of thing a single prolific WikiProject doesn't mass-produce) would
score higher. This weight becomes the article's sampling weight for *this* channel, same role
`sqrt(score)` already plays in `scripts/generate_feeds.py`'s `pick_article` - not a replacement
for that mechanism, an additional weight multiplied into it.

### 5. Topic-scoping (how this becomes a per-topic channel, not a standalone feed)

Once cleaned/deduped/weighted, this corpus is filtered to a given topic the same way graph
discoveries already are: run the existing TF-IDF `text_relevance_scores` against the topic's
seeds (the DYK corpus already has `dyk_text`/full-article text available, so this is the same
function call, not new scoring code), keep what clears that topic's threshold, and merge those
rows into the candidate pool alongside the graph-discovered ones before the final sampling step.

## Mechanism depth

Both load-bearing techniques above are shown with real code and grounded in verified data:
`category_rarity_weight` (code above, directly analogous to TF-IDF's already-used IDF term - see
`TfidfVectorizer`'s own internals in `build/wikipedia_graph_lib.py`'s `text_relevance_scores`) and
the hook-extraction regex, confirmed against the real wikitext fetched live above:

```python
import re

HOOK_PATTERN = re.compile(r"^\*\.\.\.that\b.*$", re.MULTILINE)
SUBJECT_PATTERN = re.compile(r"'{3,5}\[\[([^\]|]+)(?:\|[^\]]+)?\]\]'{3,5}")

def extract_hooks(archive_wikitext: str) -> list[dict]:
    hooks = []
    for line in HOOK_PATTERN.findall(archive_wikitext):
        match = SUBJECT_PATTERN.search(line)
        if match:
            hooks.append({'subject_article': match.group(1), 'dyk_text': line})
    return hooks
```

Run directly against the real `Wikipedia:Did you know archive 123` wikitext fetched above, this
correctly extracts `Castillo de San Pedro de la Roca`, `Battle of Gabon`, `Scientology: The Now
Religion`, `U-F2`, `Fyodor Kamensky`, and the rest of that page's real hooks - not a hypothetical.

## I/O & display contract

Unchanged from the base framework: this only ever adds rows to a topic's existing candidate pool
before sampling - still one substantial article, one RSS item per run. No new output format
(unlike Method 6 in the parent plan, which genuinely needed one).

## Styling/CSS

Not applicable - no UI surface.

## Alternatives

1. **Hybrid HF-dataset-plus-live-gap-fill (recommended, above).** Minimal live requests, reuses a
   real third-party corpus for the bulk of the historical data, doesn't take on a permanent
   dependency on it staying updated. Con: still some engineering to merge two slightly different
   sources (parquet rows vs. freshly-parsed wikitext) into one shape.
2. **Full direct fetch/parse of all 491 archive pages, ignoring the HF dataset entirely.** Pro:
   zero third-party dependency, full control. Con: ~10 batched requests either way, so the request
   budget isn't actually better than the hybrid - just strictly more parsing work for the ~20
   years the HF dataset already did for free. Not worth it unless the HF dataset's licensing or
   accuracy turns out to be a real problem on closer inspection.
3. **`pages-articles.xml.bz2` full dump, filtered to the 491 archive page titles.** Pro: a single
   dump download, no live requests to Wikipedia at all, not even the ~10 batched ones. Con: this
   dump is a genuinely large new download (a different, larger file than anything currently
   fetched) to get 491 small pages out of millions - a very inefficient use of bandwidth/disk for
   what's needed; the batched live fetch of just those 491 titles is both smaller and simpler.
4. **Skip bulk acquisition, query DYK status per-candidate live instead** (i.e. only check whether
   a candidate the *existing* graph discovery already found was ever a DYK hook, rather than
   treating DYK as its own discovery source). Pro: trivial, no new corpus. Con: this only re-ranks
   what graph discovery already finds - it can't surface a DYK'd article graph discovery missed
   entirely, which is the actual point of adding this as a fourth method rather than a scoring
   tweak to the existing one.

## Open questions

1. Does `categorylinks`'s real downloaded schema actually resolve through `cl_target_id` ->
   `linktarget` the way the research above predicts, or has it changed again? Needs checking
   against the real dump's header before the category-fetch code is written, not assumed.
2. Is near-duplicate *text* detection (MinHash) actually needed once the real corpus exists, or
   does title-based dedup alone leave a negligible residue? This needs the real deduped corpus to
   answer, not a guess now.
3. Should the category-rarity weight be computed once (static, from the 20-year historical corpus)
   or recomputed each time a topic is built (so it reflects "rare within this topic's specific DYK
   subset," not "rare across all DYK ever")? Both are defensible; this changes the actual numbers
   meaningfully and needs a decision before building, not after.
4. The HF dataset's pageview columns (`day_before_views`/`day_of_views`/etc.) are a free second
   signal this plan doesn't currently use for anything - worth folding in as a tiebreaker/secondary
   weight, or leaving unused for now and revisiting later?
5. Same standing question as the parent plan: is this worth prototyping before or after Method 3
   (structural holes/Leiden), which remains the cheaper apples-to-apples comparison against the
   existing ranking signal?

## References

Every link below was checked live this session (an API call, a file download, or a direct
metadata fetch) rather than assumed.

- [Data dumps/What's available for download](https://meta.wikimedia.org/wiki/Data_dumps/What%27s_available_for_download) -
  confirms `pages-articles`' namespace coverage (Project/Template/Module/Category/File, not just
  main) vs. the much larger `pages-meta-current`
- [Manual:Categorylinks table](https://www.mediawiki.org/wiki/Manual:Categorylinks_table) - the
  real schema, including the `cl_target_id`/`linktarget` normalization
- [derenrich/enwiki-did-you-know](https://huggingface.co/datasets/derenrich/enwiki-did-you-know) -
  the real pre-built DYK corpus (2004-2024), file listing and one year's data downloaded and
  inspected directly this session, not taken on faith
- [MinHash](https://en.wikipedia.org/wiki/MinHash) (Broder, 1997) - the standard near-duplicate
  text detection technique, considered for the secondary dedup question in Open Questions
- [CatDive: a simple yet effective method for maximizing category diversity in sequential
  recommendation](https://www.ncbi.nlm.nih.gov/pmc/articles/PMC12858061/) - real, recent (2025)
  prior art for the category-diversity idea this plan adapts to DYK categories
- [Diverse Negative Sampling for Implicit Collaborative Filtering](https://arxiv.org/html/2508.14468v1) -
  category-aware sampling to rebalance training data, the same inverse-frequency idea applied in a
  different recommender-systems context
- [Result Diversification in Search and Recommendation: A Survey](https://arxiv.org/pdf/2212.14464) -
  broader context for the popularity-bias/long-tail problem this plan's category weighting exists
  to counteract
