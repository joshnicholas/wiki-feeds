"""Shared library for the dump-based topic builders - see
plan/20261230-wikipedia_dump_pagerank_plan.md for the design and
plan/PLAN.md's Request Budget section for why this exists at all (it
replaces live-API discovery with a locally-parsed copy of Wikipedia's own
link graph, so discovery costs zero live requests).

Two genuinely different phases, both in this one file per the plan:

1. Graph build (`build_graph_cache`) - slow, I/O-bound, run rarely. Parses
   four raw SQL dumps (~11GB compressed) into a cached sparse adjacency
   matrix plus a title<->index lookup, and caches a global PageRank vector
   alongside it. The real link graph turned out much bigger than the
   "~30 seconds" / "~160M links" figures some online write-ups quote (those
   undersell both halves): this build's real pagelinks table had 1.68
   *billion* rows (866M of them from namespace-0 articles, the rest from
   Talk/User/etc. pages, correctly filtered out), producing a graph of
   19.4M nodes and 733.6M edges - and on that real graph, parsing took
   roughly 45 minutes and the PageRank power iteration itself took several
   minutes, not ~30 seconds. Only needs re-running when the dumps are
   refreshed, not per topic.
2. Per-topic rank (`build_topic_snapshot`) - fast, loads the cache,
   computes personalized PageRank from that topic's seeds, scores
   candidates by the personalized/global ratio (the actual "interesting
   but not obvious" signal - see the plan's Research section), and applies
   a text-relevance filter using a small number of live API calls (kept
   from the previous approach, not the discovery mechanism, just a final
   sanity check).
"""

import csv
import gzip
import re
import sqlite3
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import scipy.sparse as sp
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

DUMPS_DIR = Path('build/dumps')
CACHE_DIR = Path('build/graph_cache')

DUMP_FILES = {
    'page': DUMPS_DIR / 'enwiki-latest-page.sql.gz',
    'redirect': DUMPS_DIR / 'enwiki-latest-redirect.sql.gz',
    'linktarget': DUMPS_DIR / 'enwiki-latest-linktarget.sql.gz',
    'pagelinks': DUMPS_DIR / 'enwiki-latest-pagelinks.sql.gz',
}

ADJACENCY_CACHE_PATH = CACHE_DIR / 'adjacency.npz'
TITLES_CACHE_PATH = CACHE_DIR / 'titles.parquet'
GLOBAL_PAGERANK_CACHE_PATH = CACHE_DIR / 'global_pagerank.npy'

MEDIAWIKI_API = 'https://en.wikipedia.org/w/api.php'
USER_AGENT = 'wiki-feeds-snapshot-builder/2.0 (https://github.com/joshnicholas/wiki-feeds; local, manual run)'
REQUEST_DELAY_SECONDS = 1.5


# --- Phase 1: parsing the raw dumps into a cached graph -------------------

def _require_dumps_present():
    missing = [str(path) for path in DUMP_FILES.values() if not path.exists()]
    if missing:
        raise FileNotFoundError(
            'Missing dump file(s): ' + ', '.join(missing) + '\n'
            'Download them from https://dumps.wikimedia.org/enwiki/latest/ '
            'into build/dumps/ with their original filenames - see README.md.'
        )


_NULL_TOKEN_PATTERN = re.compile(r'(?<=[,(])NULL(?=[,)])')


def _iter_table_rows(path: Path):
    """Yields each row (as a list of field strings) from a MediaWiki SQL
    dump's INSERT blocks.

    Checked directly against the real, current dump files: these write one
    tuple per line - a bare 'INSERT INTO `table` VALUES' header line with
    no data on it, followed by one or more '(field,field,...),' lines, with
    the last tuple in each block ending ');' instead of ',' - not the
    single-line-per-INSERT format older tools (we tried `mwsql`, a
    real, purpose-built package - it just doesn't handle this current
    format) assume. Confirmed consistent across all four dump tables
    before relying on it here.

    `utf-8`, not `latin-1` - these dumps are real UTF-8 text. An earlier
    version of this used `latin-1` specifically to never raise a decode
    error, which it never did - but that was the bug, not a safety net:
    latin-1 decodes every byte without complaint, so a UTF-8 multi-byte
    sequence (any accented/non-Latin title - 1.56 million of them in the
    real graph) silently became two-or-more wrong characters ('Albrecht
    DÃ¼rer' instead of 'Albrecht Dürer') rather than erroring where it
    could be noticed. `errors='replace'` keeps the "never crash on bad
    bytes" property for the rare genuinely-invalid byte, without paying
    for it on every accented title in the dump.
    """
    with gzip.open(path, mode='rt', encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line.startswith('('):
                continue  # header lines, comments, DROP/LOCK TABLE, etc.
            if line.endswith(';') or line.endswith(','):
                line = line[:-1]
            if not line.endswith(')'):
                continue  # not a row we recognise - skip rather than crash
            line = _NULL_TOKEN_PATTERN.sub('', line)
            inner = line[1:-1]  # strip the outer ( and )
            reader = csv.reader([inner], escapechar='\\', quotechar="'", doublequote=False, strict=False)
            yield next(reader)


def _iter_pagelinks_rows(path: Path):
    """Fast path for pagelinks specifically - ~160M rows, by far the
    largest table, and unlike page/redirect/linktarget its three columns
    (pl_from, pl_from_namespace, pl_target_id) are all plain NOT NULL
    integers (verified against the live CREATE TABLE statement) with no
    possible quoting/escaping. A plain comma-split is correct here and
    avoids paying for a full csv.reader object per row, which is the
    difference between this step taking tens of minutes and taking hours
    at this many rows. `utf-8`/`errors='replace'` for consistency with
    `_iter_table_rows`, though this table's three columns are plain
    integers either way - the encoding choice can't actually matter here."""
    with gzip.open(path, mode='rt', encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.strip()
            if not line.startswith('('):
                continue
            if line.endswith(';') or line.endswith(','):
                line = line[:-1]
            if not line.endswith(')'):
                continue
            parts = line[1:-1].split(',')
            if len(parts) != 3:
                continue  # not a row we recognise - skip rather than crash
            yield parts


def _normalize_title(title: str) -> str:
    """MediaWiki's dump tables store titles with underscores in place of
    spaces - this is the one place that gets undone, so every title this
    module hands out (to seeds, the live API, or anything else) is in the
    same space-form everything else in this project already uses."""
    return title.replace('_', ' ')


def _parse_page_table(path: Path) -> tuple[dict[int, str], set[int]]:
    """Returns (page_id -> title) for namespace-0 articles, and the set of
    page_ids that are redirects (page_is_redirect == 1). Column order
    verified directly against the live dump's own CREATE TABLE statement:
    page_id, page_namespace, page_title, page_is_redirect, ...

    MediaWiki stores titles with underscores standing in for spaces
    ('The_Starry_Night', not 'The Starry Night') - every title read out of
    any of these three tables goes through `_normalize_title` so seeds,
    the live API, and this graph all agree on the same (space-form) title
    for the same page. Found the hard way: a first real run silently
    dropped every multi-word seed, since 'The Starry Night' (the seed,
    space-form) never matched 'The_Starry_Night' (the unconverted dump
    title) in the lookup."""
    title_by_id: dict[int, str] = {}
    redirect_ids: set[int] = set()
    for row in _iter_table_rows(path):
        if int(row[1]) != 0:  # page_namespace
            continue
        page_id = int(row[0])  # page_id
        title_by_id[page_id] = _normalize_title(row[2])  # page_title
        if int(row[3]) == 1:  # page_is_redirect
            redirect_ids.add(page_id)
    return title_by_id, redirect_ids


def _parse_redirect_table(path: Path) -> dict[int, str]:
    """Returns (source page_id -> target title), namespace-0 targets only.
    Column order: rd_from, rd_namespace, rd_title, ..."""
    target_by_source: dict[int, str] = {}
    for row in _iter_table_rows(path):
        if int(row[1]) != 0:  # rd_namespace
            continue
        target_by_source[int(row[0])] = _normalize_title(row[2])  # rd_from -> rd_title
    return target_by_source


def _parse_linktarget_table(path: Path) -> dict[int, str]:
    """Returns (lt_id -> title), namespace-0 targets only - pagelinks
    references lt_id rather than a raw title directly (the 2024+ schema
    normalization the plan flagged). Column order: lt_id, lt_namespace,
    lt_title."""
    title_by_lt_id: dict[int, str] = {}
    for row in _iter_table_rows(path):
        if int(row[1]) != 0:  # lt_namespace
            continue
        title_by_lt_id[int(row[0])] = _normalize_title(row[2])  # lt_id -> lt_title
    return title_by_lt_id


def _resolve_redirect(page_id: int, redirect_ids: set[int], redirect_target_title: dict[int, str],
                       title_to_id: dict[str, int], max_hops: int = 3) -> int | None:
    """Follows a redirect to its real target page_id. Capped at a few hops
    as a safety net against stale double-redirects in the dump (Wikipedia
    itself disallows them, but a dump is a snapshot and can be slightly
    inconsistent) - not expected to ever actually need more than one hop."""
    for _ in range(max_hops):
        if page_id not in redirect_ids:
            return page_id
        target_title = redirect_target_title.get(page_id)
        if target_title is None:
            return None
        next_id = title_to_id.get(target_title)
        if next_id is None or next_id == page_id:
            return None
        page_id = next_id
    return None


def build_graph_cache(force: bool = False) -> None:
    """Parses the four raw dumps into a cached sparse adjacency matrix, a
    title<->index lookup, and a cached global PageRank vector. Slow - see
    this module's docstring. Skips straight to nothing if the cache already
    exists and force=False."""
    if not force and ADJACENCY_CACHE_PATH.exists() and TITLES_CACHE_PATH.exists() \
            and GLOBAL_PAGERANK_CACHE_PATH.exists():
        print('graph cache already exists - pass force=True to rebuild it')
        return

    _require_dumps_present()

    print('parsing page table...')
    title_by_id, redirect_ids = _parse_page_table(DUMP_FILES['page'])
    title_to_id = {title: page_id for page_id, title in title_by_id.items()}
    print(f'  {len(title_by_id)} namespace-0 pages, {len(redirect_ids)} are redirects')

    print('parsing redirect table...')
    redirect_target_title = _parse_redirect_table(DUMP_FILES['redirect'])
    print(f'  {len(redirect_target_title)} redirects with a namespace-0 target')

    print('parsing linktarget table...')
    title_by_lt_id = _parse_linktarget_table(DUMP_FILES['linktarget'])
    print(f'  {len(title_by_lt_id)} namespace-0 link targets')

    # Resolve every redirect once, up front, rather than per-edge later.
    resolved_redirect = {
        page_id: _resolve_redirect(page_id, redirect_ids, redirect_target_title, title_to_id)
        for page_id in redirect_ids
    }

    print('parsing pagelinks table and building the edge list (the slow part)...')
    # array.array would also work; plain lists of ints are fine here since
    # we immediately hand them to numpy in one shot rather than growing a
    # huge Python-level structure incrementally across the whole file.
    sources: list[int] = []
    targets: list[int] = []
    # Column order: pl_from, pl_from_namespace, pl_target_id.
    rows_seen = 0
    for row in _iter_pagelinks_rows(DUMP_FILES['pagelinks']):
        rows_seen += 1
        if rows_seen % 20_000_000 == 0:
            print(f'  ...{rows_seen:,} pagelinks rows processed, {len(sources):,} edges kept so far')
        if int(row[1]) != 0:  # pl_from_namespace
            continue
        source_id = int(row[0])  # pl_from
        if source_id not in title_by_id:
            continue  # source isn't a namespace-0 page we know about
        target_title = title_by_lt_id.get(int(row[2]))  # pl_target_id
        if target_title is None:
            continue
        target_id = title_to_id.get(target_title)
        if target_id is None:
            continue
        if target_id in redirect_ids:
            target_id = resolved_redirect.get(target_id)
            if target_id is None:
                continue
        if target_id == source_id:
            continue
        sources.append(source_id)
        targets.append(target_id)
    print(f'  {len(sources):,} edges kept from {rows_seen:,} pagelinks rows')

    print('building sparse adjacency matrix...')
    all_ids = sorted(title_by_id.keys())
    id_to_index = {page_id: i for i, page_id in enumerate(all_ids)}
    n = len(all_ids)
    row_idx = np.fromiter((id_to_index[s] for s in sources), dtype=np.int64, count=len(sources))
    col_idx = np.fromiter((id_to_index[t] for t in targets), dtype=np.int64, count=len(targets))
    data = np.ones(len(sources), dtype=np.float32)
    adjacency = sp.coo_matrix((data, (row_idx, col_idx)), shape=(n, n)).tocsr()
    adjacency.sum_duplicates()  # a page can link to another more than once in raw pagelinks

    print('computing global pagerank (this part really is fast)...')
    global_pagerank = compute_pagerank(adjacency, personalization=None)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    sp.save_npz(ADJACENCY_CACHE_PATH, adjacency)
    pd.DataFrame({'page_id': all_ids, 'title': [title_by_id[i] for i in all_ids]}).to_parquet(TITLES_CACHE_PATH)
    np.save(GLOBAL_PAGERANK_CACHE_PATH, global_pagerank)
    print(f'cached graph ({n:,} nodes, {adjacency.nnz:,} edges) to {CACHE_DIR}/')


def load_graph_cache() -> tuple[sp.csr_matrix, pd.DataFrame, np.ndarray]:
    if not ADJACENCY_CACHE_PATH.exists():
        raise FileNotFoundError(
            f'No graph cache at {CACHE_DIR}/ - run build_graph_cache() first (see README.md).'
        )
    adjacency = sp.load_npz(ADJACENCY_CACHE_PATH)
    titles = pd.read_parquet(TITLES_CACHE_PATH)
    global_pagerank = np.load(GLOBAL_PAGERANK_CACHE_PATH)
    return adjacency, titles, global_pagerank


# --- PageRank itself --------------------------------------------------------

def compute_pagerank(adjacency: sp.csr_matrix, personalization: np.ndarray | None,
                      alpha: float = 0.85, max_iter: int = 100, tol: float = 1e-8) -> np.ndarray:
    """Standard PageRank power iteration over a sparse adjacency matrix,
    with proper dangling-node handling (a node with no outlinks distributes
    its rank mass according to the personalization vector each step,
    rather than losing it). `personalization=None` gives plain global
    PageRank (uniform restart); a personalization vector concentrated on a
    topic's seeds gives personalized PageRank for that topic."""
    n = adjacency.shape[0]
    out_degree = np.asarray(adjacency.sum(axis=1)).flatten()
    dangling = out_degree == 0
    inv_out_degree = np.divide(1.0, out_degree, out=np.zeros(n), where=out_degree > 0)
    transition = sp.diags(inv_out_degree) @ adjacency  # row-stochastic (dangling rows are all-zero)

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


def compute_ratio_scores(personalized: np.ndarray, global_: np.ndarray, epsilon: float = 1e-12) -> np.ndarray:
    """The actual 'interesting but not obvious' signal - see the plan's
    Research section. A node important both personally and globally (a
    country, a world war) scores modestly; a node disproportionately
    important to this topic's seed neighbourhood, without independent
    fame, scores highly."""
    return personalized / (global_ + epsilon)


def _is_namesake_disambiguation(candidate_title: str, seed_titles: list[str]) -> bool:
    """True if candidate_title is a Wikipedia disambiguation sibling of one of
    the seeds - e.g. 'George Lambert (cricketer)' or 'George Lambert, 1st
    Viscount Lambert' for the seed 'George Lambert' - rather than genuinely
    about the seed's own subject. See plan/2026-12-30-namesake-disambiguation
    -filter-plan.md: these pass the text-relevance filter because the title
    text shares the seed's exact name, not because the article's content is
    actually related."""
    for seed in seed_titles:
        if candidate_title.startswith(seed + ' (') or candidate_title.startswith(seed + ', '):
            return True
    return False


def _is_meta_list_article(candidate_title: str) -> bool:
    """True if candidate_title is a Wikipedia list/index article ('List of
    Archaeological Protected Monuments in Matale District', 'List of
    paintings by J. M. W. Turner') rather than a substantive article about
    one thing. These score high on the ratio - a list page about a topic's
    subject matter links to and from exactly the same neighbourhood the real
    seeds do - without being the kind of single-subject, story-shaped
    article this whole mechanism exists to surface. Confirmed present across
    every topic once checked directly against the real saved candidates, not
    just one: 267 in sri_lanka, 156 in art_history, 122 in melbourne, 85 in
    wikipedia_artist (all non-seed - no seed in any topic is itself a list
    article)."""
    return candidate_title.startswith('List of ') or candidate_title.startswith('Lists of ')


# --- Phase 2: per-topic ranking + the retained text-relevance filter -------

def request_with_backoff(params: dict) -> dict:
    for attempt in range(5):
        time.sleep(REQUEST_DELAY_SECONDS)
        try:
            response = requests.get(MEDIAWIKI_API, params=params, headers={'User-Agent': USER_AGENT}, timeout=30)
        except requests.exceptions.RequestException as e:
            # A real, observed failure mode at this project's larger (hundreds-of-batches)
            # build sizes - a plain network timeout/connection reset, not a rate limit - same
            # bounded, visible retry treatment as the 429 case below, not a silent catch-all.
            print(f'  network error ({e.__class__.__name__}) - retrying (attempt {attempt + 1}/5)')
            time.sleep(10 * (attempt + 1))
            continue
        if response.status_code != 429:
            response.raise_for_status()
            return response.json()
        wait = int(response.headers.get('Retry-After', 10 * (attempt + 1)))
        print(f'  rate-limited (429) - waiting {wait}s (attempt {attempt + 1}/5)')
        time.sleep(wait)
    raise RuntimeError('still failing after 5 retries (rate-limited or network errors) - '
                        'stopping rather than hammering the API')


def fetch_candidate_info(titles: list[str]) -> dict[str, dict]:
    """Batched intro text + categories + byte length - same contract the
    previous live-API approach used, kept for the text-relevance filter."""
    out = {}
    for start in range(0, len(titles), 50):
        batch = titles[start:start + 50]
        data = request_with_backoff({
            'action': 'query', 'format': 'json', 'formatversion': '2',
            'titles': '|'.join(batch), 'prop': 'extracts|categories|info',
            'exintro': '1', 'explaintext': '1', 'cllimit': '20', 'clshow': '!hidden',
        })
        for page in data.get('query', {}).get('pages', []):
            if page.get('missing'):
                continue
            out[page['title']] = {
                'extract': page.get('extract', ''),
                'categories': [cat['title'].removeprefix('Category:') for cat in page.get('categories', [])],
                'length': page.get('length', 0),
            }
    return out


def open_cache(cache_db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(cache_db_path)
    conn.execute('''
        CREATE TABLE IF NOT EXISTS candidate_info_cache (
            title TEXT PRIMARY KEY, extract TEXT, categories TEXT, length INTEGER
        )
    ''')
    return conn


def fetch_info_with_cache(conn: sqlite3.Connection, titles: list[str]) -> dict[str, dict]:
    titles = list(dict.fromkeys(titles))
    placeholders = ','.join('?' for _ in titles)
    cached = {} if not titles else {
        title: {'extract': extract, 'categories': categories.split('|'), 'length': length}
        for title, extract, categories, length in conn.execute(
            f'SELECT title, extract, categories, length FROM candidate_info_cache WHERE title IN ({placeholders})',
            titles,
        ).fetchall()
    }
    missing = [t for t in titles if t not in cached]
    if missing:
        fresh = fetch_candidate_info(missing)
        conn.executemany(
            'INSERT OR REPLACE INTO candidate_info_cache (title, extract, categories, length) VALUES (?, ?, ?, ?)',
            [(t, v['extract'], '|'.join(v['categories']), v['length']) for t, v in fresh.items()],
        )
        conn.commit()
        cached.update(fresh)
    return cached


def text_relevance_scores(titles: list[str], info_by_title: dict[str, dict],
                           seeds: list[str], negatives: list[str]) -> np.ndarray:
    """TF-IDF cosine similarity to seeds minus similarity to negatives -
    the text-relevance sanity filter kept from the previous approach (see
    the plan's Research section on why this stays even though discovery no
    longer needs it)."""
    def doc_text(title: str) -> str:
        info = info_by_title.get(title, {'extract': '', 'categories': []})
        return f"{title} {title} {' '.join(info['categories'])} {info['extract']}"

    texts = [doc_text(t) for t in titles]
    seed_texts = [doc_text(s) for s in seeds if s in info_by_title]
    negative_texts = [doc_text(n) for n in negatives if n in info_by_title]

    vectorizer = TfidfVectorizer(max_features=5000, stop_words='english')
    matrix = vectorizer.fit_transform(texts + seed_texts + negative_texts)
    n_titles, n_seed = len(texts), len(seed_texts)
    title_matrix = matrix[:n_titles]
    seed_matrix = matrix[n_titles:n_titles + n_seed]
    negative_matrix = matrix[n_titles + n_seed:]

    seed_similarity = cosine_similarity(title_matrix, seed_matrix).max(axis=1) if n_seed else np.zeros(n_titles)
    negative_similarity = (cosine_similarity(title_matrix, negative_matrix).max(axis=1)
                            if negative_matrix.shape[0] else np.zeros(n_titles))
    return seed_similarity - 0.5 * negative_similarity


def build_topic_snapshot(
    slug: str,
    seeds: list[str],
    negatives: list[str],
    output_path: Path,
    threshold: float,
    top_k: int = 5000,
    min_article_bytes: int = 3000,
    cache_db_path: Path = Path('.graph_filter_cache.sqlite'),
) -> pd.DataFrame:
    print(f'=== building snapshot for "{slug}" (dump-based) ===')
    adjacency, titles_df, global_pagerank = load_graph_cache()
    title_to_index = dict(zip(titles_df['title'], titles_df.index))

    seed_indices = [title_to_index[s] for s in seeds if s in title_to_index]
    missing_seeds = [s for s in seeds if s not in title_to_index]
    if missing_seeds:
        print(f'  seeds not found in the graph (skipped): {missing_seeds}')
    if not seed_indices:
        raise ValueError(f'none of the seeds for "{slug}" were found in the graph')

    n = adjacency.shape[0]
    personalization = np.zeros(n)
    personalization[seed_indices] = 1.0 / len(seed_indices)

    print('computing personalized pagerank...')
    personalized_pagerank = compute_pagerank(adjacency, personalization)
    ratio_scores = compute_ratio_scores(personalized_pagerank, global_pagerank)

    top_indices = np.argsort(ratio_scores)[::-1][:top_k]
    candidate_titles = titles_df['title'].iloc[top_indices].tolist()
    candidate_scores = ratio_scores[top_indices]

    print(f'fetching intro text for the top {len(candidate_titles)} by ratio score (text-relevance filter)...')
    conn = open_cache(cache_db_path)
    info_by_title = fetch_info_with_cache(conn, candidate_titles + seeds + negatives)
    conn.close()

    before_stub_filter = len(candidate_titles)
    keep_mask = np.array([info_by_title.get(t, {}).get('length', 0) >= min_article_bytes for t in candidate_titles])
    candidate_titles = [t for t, keep in zip(candidate_titles, keep_mask) if keep]
    candidate_scores = candidate_scores[keep_mask]
    print(f'  {before_stub_filter} -> {len(candidate_titles)} after dropping stubs under {min_article_bytes} bytes')

    relevance = text_relevance_scores(candidate_titles, info_by_title, seeds, negatives)
    snapshot = pd.DataFrame({
        'title': candidate_titles,
        'score': candidate_scores,
        'text_relevance': relevance,
        'is_seed': [t in seeds for t in candidate_titles],
    }).sort_values('score', ascending=False).reset_index(drop=True)

    print('\nscore distribution of all ratio-ranked candidates (for threshold tuning):')
    print(snapshot['text_relevance'].describe(percentiles=[.1, .25, .5, .75, .9, .95]).to_string())

    members = snapshot[snapshot['text_relevance'] >= threshold].reset_index(drop=True)
    print(f'\n{len(members)} / {len(snapshot)} candidates clear the text-relevance threshold {threshold} '
          f'({members["is_seed"].sum()} are seeds, {(~members["is_seed"]).sum()} are discoveries)')

    before_namesake_filter = len(members)
    namesake_mask = members.apply(
        lambda row: row['is_seed'] or not _is_namesake_disambiguation(row['title'], seeds), axis=1)
    members = members[namesake_mask].reset_index(drop=True)
    print(f'{before_namesake_filter} -> {len(members)} after dropping namesake-disambiguation titles '
          f"(e.g. 'George Lambert (cricketer)' for seed 'George Lambert')")

    before_list_filter = len(members)
    list_mask = members.apply(
        lambda row: row['is_seed'] or not _is_meta_list_article(row['title']), axis=1)
    members = members[list_mask].reset_index(drop=True)
    print(f'{before_list_filter} -> {len(members)} after dropping meta list/index articles '
          f"(e.g. 'List of caves in Sri Lanka')")

    # The lowest-scoring discoveries are consistently where generic-vocabulary false positives
    # cluster (e.g. 'Portuguese in Iceland' for a 'Portuguese Ceylon' seed, 'Wendish Crown' for
    # a 'List of ... monarchs' seed) - never a seed itself, since a seed's own text always scores
    # highly against itself. Dropped unconditionally rather than per-topic whack-a-mole.
    before_bottom_filter = len(members)
    bottom_20_titles = members.loc[~members['is_seed'], 'title'].tail(20)
    members = members[~members['title'].isin(bottom_20_titles)].reset_index(drop=True)
    print(f'{before_bottom_filter} -> {len(members)} after dropping the bottom 20 lowest-scoring discoveries')

    print('\ntop 20 by ratio score:')
    print(members.head(20).to_string(index=False))
    print('\ntop 20 discoveries (seeds excluded):')
    print(members[~members['is_seed']].head(20).to_string(index=False))
    print('\nbottom 10 discoveries kept:')
    print(members[~members['is_seed']].tail(10).to_string(index=False))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        import shutil
        backup_path = output_path.parent / f'{output_path.stem}.backup-{time.strftime("%Y%m%d%H%M%S")}{output_path.suffix}'
        shutil.copy2(output_path, backup_path)
        print(f'backed up existing snapshot to {backup_path} before overwriting')
    members.to_parquet(output_path, index=False)
    print(f'\nsaved {len(members)} candidates to {output_path}')
    return snapshot
