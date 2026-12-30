"""Shared helpers for the local, by-hand snapshot builders (the slow,
discovery-and-ranking half of each topic feed). Not used by the GitHub
Action - this is the half that's allowed to take a bit of time and a bit of
dependency weight (scikit-learn, sqlite), because it only ever runs on
Josh's machine, by hand, occasionally.

Request volume is the binding constraint here (see plan/PLAN.md's Request
Budget section) - every network call goes through `get_json`/`get_sparql`,
which count calls and sleep between them, and the category crawl and
candidate pool both have hard caps so a bug can't spiral into thousands of
requests.
"""

import shutil
import sqlite3
import time
from pathlib import Path

import networkx as nx
import numpy as np
import pandas as pd
import requests
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

MEDIAWIKI_API = 'https://en.wikipedia.org/w/api.php'
WDQS_API = 'https://query.wikidata.org/sparql'
USER_AGENT = 'wiki-feeds-snapshot-builder/1.0 (https://github.com/joshnicholas/wiki-feeds; local, manual run)'
REQUEST_DELAY_SECONDS = 1.5
MAX_RETRIES = 5
DEFAULT_BACKOFF_SECONDS = 10  # used when a 429 response has no Retry-After header

request_count = 0  # module-level, printed at the end of a build so the actual request volume is visible, not assumed


def request_with_backoff(url: str, params: dict, timeout: int, headers: dict) -> requests.Response:
    """A 429 here means we're leaning on Wikipedia/Wikidata too hard - back off
    and retry rather than hammering it again immediately or just crashing."""
    global request_count
    for attempt in range(MAX_RETRIES):
        request_count += 1
        time.sleep(REQUEST_DELAY_SECONDS)
        response = requests.get(url, params=params, headers=headers, timeout=timeout)
        if response.status_code != 429:
            response.raise_for_status()
            return response
        wait = int(response.headers.get('Retry-After', DEFAULT_BACKOFF_SECONDS * (attempt + 1)))
        print(f'  rate-limited (429) - waiting {wait}s before retrying (attempt {attempt + 1}/{MAX_RETRIES})')
        time.sleep(wait)
    raise RuntimeError(f'still rate-limited after {MAX_RETRIES} retries - stopping rather than hammering the API')


def get_json(params: dict) -> dict:
    response = request_with_backoff(MEDIAWIKI_API, params, timeout=30, headers={'User-Agent': USER_AGENT})
    return response.json()


def get_sparql(query: str) -> list[dict]:
    response = request_with_backoff(
        WDQS_API,
        params={'query': query, 'format': 'json'},
        timeout=60,
        headers={'User-Agent': USER_AGENT, 'Accept': 'application/sparql-results+json'},
    )
    return response.json()['results']['bindings']


def fetch_links_and_categories(titles: list[str], max_links_per_page: int = 40) -> dict[str, dict]:
    out = {}
    for start in range(0, len(titles), 25):
        batch = titles[start:start + 25]
        data = get_json({
            'action': 'query', 'format': 'json', 'formatversion': '2',
            'titles': '|'.join(batch), 'prop': 'links|categories',
            'plnamespace': '0', 'pllimit': str(max_links_per_page),
            'cllimit': '30', 'clshow': '!hidden',
        })
        for page in data.get('query', {}).get('pages', []):
            if page.get('missing'):
                continue
            out[page['title']] = {
                'links': [link['title'] for link in page.get('links', [])],
                'categories': [cat['title'].removeprefix('Category:') for cat in page.get('categories', [])],
            }
    return out


def fetch_categorymembers(category_title: str) -> list[tuple[str, int]]:
    data = get_json({
        'action': 'query', 'format': 'json', 'list': 'categorymembers',
        'cmtitle': f'Category:{category_title}', 'cmlimit': '500',
        'cmtype': 'page|subcat',
    })
    return [(m['title'], m['ns']) for m in data.get('query', {}).get('categorymembers', [])]


def crawl_category(seed_categories: list[str], max_depth: int, max_categories_visited: int,
                    exclude_patterns: tuple[str, ...]) -> set[str]:
    visited_categories = set()
    to_visit = [(cat, 0) for cat in seed_categories]
    articles = set()
    while to_visit:
        if len(visited_categories) >= max_categories_visited:
            print(f'  WARNING: category crawl hit the {max_categories_visited}-category cap - '
                  f'results may be an incomplete slice of the tree')
            break
        category, depth = to_visit.pop(0)
        if category in visited_categories:
            continue
        visited_categories.add(category)
        for title, namespace in fetch_categorymembers(category):
            if namespace == 0:
                articles.add(title)
            elif namespace == 14 and depth < max_depth:
                subcat_name = title.removeprefix('Category:')
                if not any(pattern.lower() in subcat_name.lower() for pattern in exclude_patterns):
                    to_visit.append((subcat_name, depth + 1))
    print(f'  category crawl: visited {len(visited_categories)} categories, found {len(articles)} articles')
    return articles


def search_wikipedia(query: str, limit: int = 30) -> list[str]:
    data = get_json({
        'action': 'query', 'format': 'json', 'list': 'search',
        'srsearch': query, 'srnamespace': '0', 'srlimit': str(limit),
    })
    return [row['title'] for row in data.get('query', {}).get('search', [])]


def query_wikidata_titles(sparql: str) -> list[str]:
    rows = get_sparql(sparql)
    return [row['articleTitle']['value'].replace('_', ' ') for row in rows if 'articleTitle' in row]


def fetch_candidate_info(titles: list[str]) -> dict[str, dict]:
    """Batched intro text + categories + byte length, for scoring and stub
    filtering - never the full article (that only happens once, for the one
    article actually picked, in the daily-picker script)."""
    out = {}
    for start in range(0, len(titles), 50):
        batch = titles[start:start + 50]
        data = get_json({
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
            title TEXT PRIMARY KEY,
            extract TEXT,
            categories TEXT,
            length INTEGER
        )
    ''')
    return conn


def get_cached_info(conn: sqlite3.Connection, titles: list[str]) -> dict[str, dict]:
    if not titles:
        return {}
    placeholders = ','.join('?' for _ in titles)
    rows = conn.execute(
        f'SELECT title, extract, categories, length FROM candidate_info_cache WHERE title IN ({placeholders})',
        titles,
    ).fetchall()
    return {title: {'extract': extract, 'categories': categories.split('|'), 'length': length}
            for title, extract, categories, length in rows}


def save_info_to_cache(conn: sqlite3.Connection, info: dict[str, dict]):
    conn.executemany(
        'INSERT OR REPLACE INTO candidate_info_cache (title, extract, categories, length) VALUES (?, ?, ?, ?)',
        [(title, v['extract'], '|'.join(v['categories']), v['length']) for title, v in info.items()],
    )
    conn.commit()


def fetch_info_with_cache(conn: sqlite3.Connection, titles: list[str]) -> dict[str, dict]:
    titles = list(dict.fromkeys(titles))  # dedupe, keep order
    cached = get_cached_info(conn, titles)
    missing = [t for t in titles if t not in cached]
    if missing:
        fresh = fetch_candidate_info(missing)
        save_info_to_cache(conn, fresh)
        cached.update(fresh)
    return cached


def score_candidates(pool: list[str], info_by_title: dict[str, dict], seeds: list[str], negatives: list[str],
                      sources_by_title: dict[str, set]) -> np.ndarray:
    def doc_text(title: str) -> str:
        info = info_by_title.get(title, {'extract': '', 'categories': []})
        # title repeated for extra weight, same trick as a title/body boost in search ranking
        return f"{title} {title} {' '.join(info['categories'])} {info['extract']}"

    pool_texts = [doc_text(t) for t in pool]
    seed_texts = [doc_text(s) for s in seeds if s in info_by_title]
    negative_texts = [doc_text(n) for n in negatives if n in info_by_title]

    vectorizer = TfidfVectorizer(max_features=5000, stop_words='english')
    matrix = vectorizer.fit_transform(pool_texts + seed_texts + negative_texts)

    n_pool, n_seed = len(pool_texts), len(seed_texts)
    pool_matrix = matrix[:n_pool]
    seed_matrix = matrix[n_pool:n_pool + n_seed]
    negative_matrix = matrix[n_pool + n_seed:]

    seed_similarity = cosine_similarity(pool_matrix, seed_matrix).max(axis=1) if n_seed else np.zeros(n_pool)
    negative_similarity = (cosine_similarity(pool_matrix, negative_matrix).max(axis=1)
                            if negative_matrix.shape[0] else np.zeros(n_pool))
    source_bonus = np.array([0.05 * min(len(sources_by_title.get(t, ())), 3) for t in pool])

    return np.clip(seed_similarity - 0.5 * negative_similarity + source_bonus, 0, None)


def compute_pagerank_scores(titles: list[str], seeds: list[str]) -> dict[str, float]:
    """Personalized PageRank over the induced subgraph of links *between
    these titles only* (never the whole of Wikipedia), seeded from whichever
    seeds are present among them. Reflects importance and connectedness
    relative to our topic's exemplars, not generic Wikipedia-wide fame.
    Scoped to an already-small set (the thresholded members, not the raw
    pool) specifically so this is cheap enough to run on every build."""
    title_set = set(titles)
    graph = nx.DiGraph()
    graph.add_nodes_from(titles)

    for title, meta in fetch_links_and_categories(titles, max_links_per_page=100).items():
        for link in meta['links']:
            if link in title_set and link != title:
                graph.add_edge(title, link)

    seeds_present = [s for s in seeds if s in title_set]
    personalization = {t: (1.0 if t in seeds_present else 0.0) for t in titles} if seeds_present else None
    pagerank = nx.pagerank(graph, alpha=0.85, personalization=personalization)

    values = np.array(list(pagerank.values()))
    low, high = values.min(), values.max()
    spread = high - low if high > low else 1.0
    return {title: (score - low) / spread for title, score in pagerank.items()}


def score_pool(sources_by_title: dict[str, set], seeds: list[str], negatives: list[str], max_candidates: int,
               min_article_bytes: int, cache_db_path: Path) -> pd.DataFrame:
    """Build the candidate pool from whatever's been discovered so far, fetch
    its intro text (batched, cached), drop stubs, and score it. Used both
    mid-loop during seed bootstrapping and for the final pass, which is the
    project's own bar for pulling repeated logic into one place."""
    pool = list(sources_by_title.keys())[:max_candidates]
    if len(sources_by_title) > max_candidates:
        print(f'  capped pool at {max_candidates} candidates (seeds are always kept, '
              f'since they are inserted first)')

    conn = open_cache(cache_db_path)
    info_by_title = fetch_info_with_cache(conn, pool + seeds + negatives)
    conn.close()

    before_stub_filter = len(pool)
    pool = [t for t in pool if info_by_title.get(t, {}).get('length', 0) >= min_article_bytes]
    print(f'  {before_stub_filter} -> {len(pool)} after dropping stubs under {min_article_bytes} bytes')

    scores = score_candidates(pool, info_by_title, seeds, negatives, sources_by_title)
    return pd.DataFrame({
        'title': pool,
        'score': scores,
        'sources': [','.join(sorted(sources_by_title.get(t, ()))) for t in pool],
    }).sort_values('score', ascending=False).reset_index(drop=True)


def build_snapshot(
    slug: str,
    seeds: list[str],
    negatives: list[str],
    category_seeds: list[str],
    search_queries: list[str],
    output_path: Path,
    threshold: float,
    category_exclude_patterns: tuple[str, ...] = (),
    wikidata_sparql: str | None = None,
    max_candidates: int = 5000,
    max_category_depth: int = 2,
    max_categories_visited: int = 150,
    min_article_bytes: int = 3000,
    bootstrap_rounds: int = 1,
    bootstrap_top_n: int = 15,
    bootstrap_min_score: float = 0.5,
    tfidf_weight: float = 0.6,
    pagerank_weight: float = 0.4,
    cache_db_path: Path = Path('.snapshot_cache.sqlite'),
) -> pd.DataFrame:
    print(f'=== building snapshot for "{slug}" ===')

    sources_by_title: dict[str, set] = {title: {'seed'} for title in seeds}

    print('expanding seed links/categories...')
    for meta in fetch_links_and_categories(seeds).values():
        for link in meta['links']:
            sources_by_title.setdefault(link, set()).add('seed_link')

    if category_seeds:
        print('crawling category tree...')
        for title in crawl_category(category_seeds, max_category_depth, max_categories_visited,
                                     category_exclude_patterns):
            sources_by_title.setdefault(title, set()).add('category')

    print('searching...')
    for query in search_queries:
        for title in search_wikipedia(query):
            sources_by_title.setdefault(title, set()).add('search')

    if wikidata_sparql:
        print('querying wikidata...')
        for title in query_wikidata_titles(wikidata_sparql):
            sources_by_title.setdefault(title, set()).add('wikidata')

    print(f'{len(sources_by_title)} raw candidates discovered')

    # Pseudo-relevance feedback: fold the most confidently-scored genuine
    # discoveries back in as extra seeds, then expand links/categories from
    # just those, so discovery can grow past the hand-picked seed list
    # without us having to think of every landmark article ourselves.
    # Capped at a few rounds and a high confidence bar (bootstrap_min_score)
    # to limit topic drift from a wrongly-promoted candidate.
    seeds = list(seeds)
    for round_num in range(1, bootstrap_rounds + 1):
        print(f'bootstrap round {round_num}: scoring so far to find promotion candidates...')
        table = score_pool(sources_by_title, seeds, negatives, max_candidates, min_article_bytes, cache_db_path)
        already_seed = table['sources'].str.contains(r'(?:^|,)(?:seed|bootstrap_seed)(?:,|$)')
        promotable = table[~already_seed & (table['score'] >= bootstrap_min_score)]
        to_promote = promotable.head(bootstrap_top_n)['title'].tolist()
        if not to_promote:
            print('  nothing scored high enough to promote - stopping bootstrap early')
            break
        print(f'  promoting {len(to_promote)} to seeds: {", ".join(to_promote)}')
        for title in to_promote:
            seeds.append(title)
            sources_by_title[title].add('bootstrap_seed')
        for meta in fetch_links_and_categories(to_promote).values():
            for link in meta['links']:
                sources_by_title.setdefault(link, set()).add('seed_link')

    print('final scoring...')
    snapshot = score_pool(sources_by_title, seeds, negatives, max_candidates, min_article_bytes, cache_db_path)

    print('\nscore distribution of all scored candidates (for threshold tuning):')
    print(snapshot['score'].describe(percentiles=[.1, .25, .5, .75, .9, .95]).to_string())
    print('member count at various candidate thresholds:')
    for candidate_threshold in (0.03, 0.05, 0.08, 0.10, 0.12, 0.15, 0.20, 0.25, 0.30):
        count = (snapshot['score'] >= candidate_threshold).sum()
        print(f'  {candidate_threshold:.2f}: {count}')

    members = snapshot[snapshot['score'] >= threshold].reset_index(drop=True)

    print('\ncomputing personalized pagerank over the member link graph '
          '(membership was already decided above - this only re-weights within it)...')
    pagerank_by_title = compute_pagerank_scores(members['title'].tolist(), seeds)
    members['tfidf_score'] = members['score']
    members['pagerank_score'] = members['title'].map(pagerank_by_title).fillna(0.0)
    members['score'] = tfidf_weight * members['tfidf_score'] + pagerank_weight * members['pagerank_score']
    members = members.sort_values('score', ascending=False).reset_index(drop=True)

    is_hand_picked_seed = members['sources'].str.contains(r'(?:^|,)seed(?:,|$)')
    is_bootstrap_seed = members['sources'].str.contains(r'(?:^|,)bootstrap_seed(?:,|$)')
    is_discovery = ~is_hand_picked_seed & ~is_bootstrap_seed
    print(f'{len(members)} / {len(snapshot)} candidates above threshold {threshold}: '
          f'{is_hand_picked_seed.sum()} hand-picked seeds, {is_bootstrap_seed.sum()} bootstrap-promoted, '
          f'{is_discovery.sum()} pure discoveries')
    print(f'total requests made this run: {request_count}')

    print('\ntop 20 by score:')
    print(members.head(20).to_string(index=False))
    print('\ntop 20 pure discoveries (hand-picked and bootstrap seeds excluded):')
    print(members[is_discovery].head(20).to_string(index=False))
    print('\nbottom 10 pure discoveries kept:')
    print(members[is_discovery].tail(10).to_string(index=False))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        timestamp = time.strftime('%Y%m%d%H%M%S')
        backup_path = output_path.parent / f'{output_path.stem}.backup-{timestamp}{output_path.suffix}'
        shutil.copy2(output_path, backup_path)
        print(f'backed up existing snapshot to {backup_path} before overwriting')
    members.to_parquet(output_path, index=False)
    print(f'\nsaved {len(members)} candidates to {output_path}')

    return snapshot
