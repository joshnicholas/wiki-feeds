"""One-time (occasional) bulk crawl of the entire Did You Know archive - run
this by hand, locally - see plan/2027-01-02-did-you-know-feed-plan.md for
the design and live research behind it.

Crawls every page in Category:Wikipedia Did you know archives (523 pages,
confirmed live this session), parses each into individual hooks (subject
article title(s), hook text, and a date - exact where the page has real date
headers, approximated from the page's own first-revision timestamp on the
handful of legacy pages that don't), and saves one row per hook. No
PageRank/score column - DYK's own human review process (an uninvolved editor
has to judge every hook genuinely interesting before it runs) is already
this topic's quality filter, see the plan doc's Prior art section."""

import re
import time
from pathlib import Path

import pandas as pd
import requests

MEDIAWIKI_API = 'https://en.wikipedia.org/w/api.php'
USER_AGENT = 'wiki-feeds-dyk-archive-snapshot/1.0 (https://github.com/joshnicholas/wiki-feeds; local, manual run)'
REQUEST_DELAY_SECONDS = 0.5

OUTPUT_PATH = Path('input/20270102-dykArchiveCandidates.parquet')

# Handles both real eras' bullet spacing - modern pages write '* ... that',
# legacy numbered pages (pre-~2007) write '*...that' with no spaces - confirmed
# live against a real page from each era, see the plan doc's Prior art section.
HOOK_LINE_PATTERN = re.compile(r'^\*\s*\.{3}\s*that\b', re.IGNORECASE)
DATE_HEADER_PATTERN = re.compile(r'^===\s*(.+?)\s*===$')
SUBJECT_PATTERN = re.compile(r"'''+\[\[([^\]|]+)(?:\|[^\]]+)?\]\]'''+")
WIKILINK_PATTERN = re.compile(r'\[\[(?:[^\]|]+\|)?([^\]]+)\]\]')
BOLD_OR_ITALIC_PATTERN = re.compile(r"'{2,}")


def request_with_retry(params: dict, attempts: int = 4) -> dict:
    """The live API genuinely, intermittently times out across a crawl this
    size (523 pages) - confirmed directly by a real failed run, not assumed.
    Bounded, visible retry - same spirit as wikipedia_graph_lib.py's existing
    429 backoff, just also covering plain network timeouts/resets."""
    for attempt in range(attempts):
        try:
            response = requests.get(MEDIAWIKI_API, params=params, headers={'User-Agent': USER_AGENT}, timeout=30)
            response.raise_for_status()
            return response.json()
        except requests.exceptions.RequestException as e:
            print(f'    request failed ({e.__class__.__name__}) - retrying (attempt {attempt + 1}/{attempts})')
            time.sleep(10 * (attempt + 1))
    raise RuntimeError(f'request still failing after {attempts} attempts - stopping')


def list_archive_pages() -> list[str]:
    pages = []
    params = {
        'action': 'query', 'list': 'categorymembers',
        'cmtitle': 'Category:Wikipedia Did you know archives',
        'cmlimit': 500, 'format': 'json', 'formatversion': '2',
    }
    while True:
        data = request_with_retry(params)
        pages.extend(page['title'] for page in data['query']['categorymembers'])
        if 'continue' not in data:
            break
        params['cmcontinue'] = data['continue']['cmcontinue']
        time.sleep(REQUEST_DELAY_SECONDS)
    # '/History' subpages are page-move records, not real archived hook content.
    return [p for p in pages if not p.endswith('/History')]


def fetch_wikitext(page_title: str) -> str:
    data = request_with_retry({
        'action': 'parse', 'page': page_title, 'prop': 'wikitext',
        'format': 'json', 'formatversion': '2',
    })
    if 'error' in data:
        return ''  # a handful of category members are redirects/missing - skip, don't crash
    return data['parse']['wikitext']


def fetch_page_creation_date(page_title: str):
    data = request_with_retry({
        'action': 'query', 'titles': page_title, 'prop': 'revisions',
        'rvlimit': 1, 'rvdir': 'newer', 'rvprop': 'timestamp',
        'format': 'json', 'formatversion': '2',
    })
    revisions = data['query']['pages'][0].get('revisions', [])
    if not revisions:
        return None
    return pd.Timestamp(revisions[0]['timestamp']).tz_localize(None)


def parse_hook_line(line: str) -> dict:
    subjects = SUBJECT_PATTERN.findall(line)
    text = WIKILINK_PATTERN.sub(lambda m: m.group(1), line)
    text = BOLD_OR_ITALIC_PATTERN.sub('', text)
    text = re.sub(r'^\*\s*', '', text).strip()
    return {'subjects': subjects, 'text': text}


def parse_archive_page(page_title: str, wikitext: str) -> list[dict]:
    """One row per hook line. `date` is None where the page has no date
    header covering it yet - backfilled by the caller from the page's own
    first-revision timestamp if every hook on the page ends up dateless."""
    hooks = []
    current_date = None
    for raw_line in wikitext.split('\n'):
        line = raw_line.strip()
        date_match = DATE_HEADER_PATTERN.match(line)
        if date_match:
            parsed_date = pd.to_datetime(date_match.group(1), errors='coerce')
            if pd.notna(parsed_date):
                current_date = parsed_date
            continue
        if HOOK_LINE_PATTERN.match(line):
            parsed = parse_hook_line(line)
            if not parsed['subjects']:
                continue  # a hook line with no real [[article]] link isn't usable
            hooks.append({'page': page_title, 'date': current_date,
                           'subjects': parsed['subjects'], 'text': parsed['text']})
    return hooks


print('=== building Did You Know archive snapshot ===')
print('listing archive pages (Category:Wikipedia Did you know archives)...')
archive_pages = list_archive_pages()
print(f'  {len(archive_pages)} archive pages to crawl')

all_hooks = []
for i, page_title in enumerate(archive_pages):
    wikitext = fetch_wikitext(page_title)
    time.sleep(REQUEST_DELAY_SECONDS)
    if not wikitext:
        print(f'  [{i + 1}/{len(archive_pages)}] {page_title} - empty/missing, skipped')
        continue
    page_hooks = parse_archive_page(page_title, wikitext)
    if page_hooks and all(h['date'] is None for h in page_hooks):
        fallback_date = fetch_page_creation_date(page_title)
        time.sleep(REQUEST_DELAY_SECONDS)
        for h in page_hooks:
            h['date'] = fallback_date
    all_hooks.extend(page_hooks)
    if (i + 1) % 25 == 0 or i + 1 == len(archive_pages):
        print(f'  [{i + 1}/{len(archive_pages)}] {page_title} - {len(page_hooks)} hooks, '
              f'{len(all_hooks)} total so far')

archive = pd.DataFrame(all_hooks)
print(f'\n{len(archive)} raw hooks parsed from {len(archive_pages)} pages')

before = len(archive)
archive = archive.drop_duplicates(subset=['page', 'text']).reset_index(drop=True)
print(f'{before} -> {len(archive)} after dropping exact duplicate hook lines '
      f'(the current "Did you know archive" page briefly overlaps the start of "archive/2027/January")')

archive['subject'] = archive['subjects'].apply(lambda subs: subs[0])  # primary subject - see the plan
                                                                       # doc's Open Questions on multi-subject hooks
archive['date'] = pd.to_datetime(archive['date'])
no_date = archive['date'].isna().sum()
print(f'{no_date} hooks have no resolvable date at all (no date header, no fetchable page revision)')

OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
archive[['subject', 'text', 'date', 'page']].to_parquet(OUTPUT_PATH, index=False)
print(f'\nsaved {len(archive)} hooks to {OUTPUT_PATH}')
