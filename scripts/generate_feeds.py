"""Daily picker for all six topic feeds, run in one process (this is
what run.py's cron job actually calls). Each single-pick topic (everything
except Did You Know, which is structurally different - see below) is just a
config entry in TOPICS plus an 'exclude seeds from sampling' flag and an
optional 'min_word_count' override (artwork's articles run shorter than the
others - see its 'min_word_count' entry below):

None of the existing topics exclude their hand-picked seeds from sampling -
each one has seeds that are specific individual artists/figures (e.g. Kim
Jung Gi in art_history) that are themselves worth surfacing as the actual
pick, not just used to shape discovery. The flag still exists per-topic in
case a future topic wants the opposite (a topic whose seeds are all
already-familiar anchor points, where the point is surfacing only what
discovery found).

Cross-feed "seen" tracking: GLOBAL_SEEN_PATH holds every title this script
has ever picked, across every topic - checked and updated alongside each
topic's own seen file, so the same Wikipedia article never shows up twice
across the whole set of feeds, not just twice within one topic (a painting
picked by the artwork feed shouldn't also turn up as a Did You Know pick
later, for example).

Did You Know is handled separately, after the TOPICS loop, not as a TOPICS
entry - it has two genuinely different behaviours gated by the local hour
(a multi-item digest of whatever's currently live on the Main Page in the
morning, a single recency-agnostic random pick from the full historical
archive in the afternoon), not the one-config/one-pick shape every other
topic shares - see plan/2027-01-02-did-you-know-feed-plan.md.

'afternoon_only': True (wikipedia_artist, art_history) and 'morning_only':
True (melbourne) each skip a topic entirely on the other half of the day -
same local-hour check as Did You Know's own gating, just a plain skip
rather than a second behaviour.

A failure on one topic doesn't block the others - every topic gets a turn
regardless - but the script exits non-zero overall if anything failed, so
it shows up clearly in the cron log (same reasoning as run.py's own
per-script resilience, just one level down now that this is one script
instead of three)."""

import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

from wiki_feed_lib import fetch_article, load_seen, record_seen, word_count, write_feed

MIN_WORD_COUNT = 500  # lowered from 800 - admits more of the larger, rebuilt candidate pools as
                       # "substantial" rather than resampling them away, paired with
                       # min_article_bytes's matching drop to 2000 in each build script
MAX_WORD_COUNT = 2000
MAX_PICK_ATTEMPTS = 10

GLOBAL_SEEN_PATH = Path('input/20270102-globalSeen.csv')

TOPICS = [
    {
        'slug': 'wikipedia_artist',
        'candidates_path': Path('input/20261229-wikipedia_artists.parquet'),
        'seen_path': Path('input/20261229-wikipedia_artists_seen.csv'),
        'too_short_path': Path('input/20261229-wikipedia_artists_too_short.csv'),
        'output_path': Path('output/daily-artist.xml'),
        'title': 'Random Wikipedia Artist',
        'link': 'https://en.wikipedia.org',
        'description': ('A random Wikipedia artist biography - painters, watercolourists, and '
                         'draughtspersons - weighted toward more central, landmark figures'),
        'kagi_suffix': 'artist',
        'exclude_seeds_from_sampling': False,
        'afternoon_only': True,  # skip the morning run - see the main loop below
    },
    {
        'slug': 'art_history',
        'candidates_path': Path('input/art_history_candidates.parquet'),
        'seen_path': Path('input/art_history_seen.csv'),
        'too_short_path': Path('input/art_history_too_short.csv'),
        'output_path': Path('output/art-history.xml'),
        'title': 'Random Art History',
        'link': 'https://en.wikipedia.org',
        'description': ('A random Wikipedia article about the history of visual art - paintings, '
                         'drawings, techniques, and movements - weighted toward more central, '
                         'landmark topics'),
        'kagi_suffix': 'art history',
        'exclude_seeds_from_sampling': False,
        'afternoon_only': True,  # skip the morning run - see the main loop below
    },
    {
        'slug': 'melbourne',
        'candidates_path': Path('input/melbourne_candidates.parquet'),
        'seen_path': Path('input/melbourne_seen.csv'),
        'too_short_path': Path('input/melbourne_too_short.csv'),
        'output_path': Path('output/melbourne.xml'),
        'title': 'Random Melbourne',
        'link': 'https://en.wikipedia.org',
        'description': ('A random Wikipedia article about Melbourne, conceptualised widely - history, '
                         'people, culture, nature, sport, and everything in between - weighted toward '
                         'more central, landmark topics'),
        'kagi_suffix': 'Melbourne',
        'exclude_seeds_from_sampling': False,
        'morning_only': True,  # skip the afternoon run - see the main loop below
    },
    {
        'slug': 'sri_lanka',
        'candidates_path': Path('input/sri_lanka_candidates.parquet'),
        'seen_path': Path('input/sri_lanka_seen.csv'),
        'too_short_path': Path('input/sri_lanka_too_short.csv'),
        'output_path': Path('output/sri-lanka.xml'),
        'title': 'Random Sri Lankan History',
        'link': 'https://en.wikipedia.org',
        'description': ('A random Wikipedia article about Sri Lankan history, weighted toward '
                         'the pre-colonial period - kingdoms, religion, archaeology, and culture - '
                         'weighted toward more central, landmark topics'),
        'kagi_suffix': 'Sri Lankan history',
        'exclude_seeds_from_sampling': False,
    },
    {
        'slug': 'artwork',
        'candidates_path': Path('input/20270102-artworkCandidates.parquet'),
        'seen_path': Path('input/20270102-artworkSeen.csv'),
        'too_short_path': Path('input/20270102-artworkTooShort.csv'),
        'output_path': Path('output/artwork.xml'),
        'title': 'Random Wikipedia Artwork',
        'link': 'https://en.wikipedia.org',
        'description': ('A random Wikipedia article about a specific painting or drawing, weighted '
                         'toward more central, landmark works and biased toward landscapes, cityscapes, '
                         'watercolours, and plein air pieces - see plan/2027-01-02-artwork-feed-plan.md'),
        'kagi_suffix': 'painting',
        'exclude_seeds_from_sampling': False,
        # Painting/drawing articles run much shorter than biography/history articles (a real,
        # substantial single-work article can be 300-450 words, not 500+) - see that plan doc's
        # Prior art section for the real word counts this is based on.
        'min_word_count': 250,
    },
    {
        'slug': 'historic_figures',
        'candidates_path': Path('input/20270102-historicFiguresCandidates.parquet'),
        'seen_path': Path('input/20270102-historicFiguresSeen.csv'),
        'too_short_path': Path('input/20270102-historicFiguresTooShort.csv'),
        'output_path': Path('output/historic-figures.xml'),
        'title': 'Random Historic Figure',
        'link': 'https://en.wikipedia.org',
        'description': ('A random Wikipedia biography of a deceased historic figure, spanning '
                         'occupation from inventors and entrepreneurs to farmers, sailors, and '
                         'miners - weighted to draw 40% of picks from Europe/the US/Canada/'
                         'Australia/New Zealand and 60% from everywhere else, countering English '
                         "Wikipedia's own Anglo/Euro-centric coverage - see "
                         'plan/2027-01-02-historic-figures-feed-plan.md'),
        'kagi_suffix': 'biography',
        'exclude_seeds_from_sampling': False,
        # The 40/60 Anglo/Euro-vs-rest bias is already baked into this topic's 'score' column
        # at build time (see build/20270102-buildHistoricFiguresSnapshot.py's compute_score) -
        # sampling here is the same generic sqrt(score)-weighted draw every other topic uses.
    },
]


def pick_article(topic: dict, global_seen: set) -> dict:
    candidates = pd.read_parquet(topic['candidates_path'])
    if topic['exclude_seeds_from_sampling']:
        candidates = candidates[~candidates['is_seed']]
    seen = load_seen(topic['seen_path'])
    too_short = load_seen(topic['too_short_path'])  # same shape as seen - title + a date column
    candidates = candidates[~candidates['title'].isin(seen) & ~candidates['title'].isin(too_short)
                             & ~candidates['title'].isin(global_seen)]

    min_word_count = topic.get('min_word_count', MIN_WORD_COUNT)
    for attempt in range(MAX_PICK_ATTEMPTS):
        if candidates.empty:
            raise RuntimeError(f"no unseen candidates left for {topic['slug']} - time to refresh its snapshot")
        weights = np.sqrt(candidates['score'].clip(lower=0.001))
        pick = candidates.sample(n=1, weights=weights).iloc[0]
        article = fetch_article(pick['title'])
        count = word_count(article['extract'])
        if count >= min_word_count:
            print(f'  picked "{article["title"]}" ({count} words)')
            return article
        print(f'    "{article["title"]}" only {count} words - resampling (attempt {attempt + 1})')
        # Recorded permanently, not just skipped this run - a real article's word count
        # doesn't change, so there's no reason to ever re-fetch and re-reject this title.
        record_seen(topic['too_short_path'], article['title'], date_column='rejected_on')
        candidates = candidates[candidates['title'] != pick['title']]

    raise RuntimeError(f"no candidate for {topic['slug']} reached {MIN_WORD_COUNT} words "
                        f"after {MAX_PICK_ATTEMPTS} attempts")


def record_global_seen(title: str):
    record_seen(GLOBAL_SEEN_PATH, title)


# --- Did You Know - structurally different from every TOPICS entry above: a multi-item
# digest of whatever's currently live in the morning, a single random archive pick in the
# afternoon, gated by local hour (the Pi's own timezone is already Australia/Brisbane, per
# run.py's existing assumption) rather than a second cron line. See
# plan/2027-01-02-did-you-know-feed-plan.md.

MEDIAWIKI_API = 'https://en.wikipedia.org/w/api.php'
DYK_USER_AGENT = 'wiki-feeds-daily-picker/1.0 (https://github.com/joshnicholas/wiki-feeds)'

DYK_ARCHIVE_PATH = Path('input/20270102-dykArchiveCandidates.parquet')
DYK_SEEN_PATH = Path('input/20270102-dykArchiveSeen.csv')
DYK_LATEST_OUTPUT_PATH = Path('output/dyk-latest.xml')
DYK_ARCHIVE_OUTPUT_PATH = Path('output/dyk-archive.xml')

# Same bullet-line shape the archive builder already parses (modern '* ... that', legacy
# '*...that') - the live template only ever uses the modern spacing, but matching both here
# too costs nothing and keeps this regex identical to the archive builder's.
HOOK_LINE_PATTERN = re.compile(r'^\*\s*\.{3}\s*that\b', re.IGNORECASE)
HAS_BOLD_SUBJECT_PATTERN = re.compile(r"'''+\[\[[^\]]+\]\]'''+")  # just a filter - is this a real hook line
# Captures both the real title (group 1) and, if piped, the display text (group 2) - every
# wikilink gets turned into a real <a> below, not just the bolded subject, so a piped display
# ("a sanctuary in the Ligurian Sea" for "Ligurian Sea Cetacean Sanctuary") still ends up linked.
WIKILINK_PATTERN = re.compile(r'\[\[([^\]|]+)(?:\|([^\]]+))?\]\]')
BOLD_OR_ITALIC_PATTERN = re.compile(r"'{2,}")


def wikilink_to_html(match: re.Match) -> str:
    title, display = match.group(1), match.group(2)
    url = f"https://en.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
    return f'<a href="{url}">{display or title}</a>'


def fetch_live_dyk_hooks() -> list[str]:
    response = requests.get(MEDIAWIKI_API, params={
        'action': 'parse', 'page': 'Template:Did you know', 'prop': 'wikitext',
        'format': 'json', 'formatversion': '2',
    }, headers={'User-Agent': DYK_USER_AGENT}, timeout=30)
    response.raise_for_status()
    wikitext = response.json()['parse']['wikitext']
    hooks = []
    for raw_line in wikitext.split('\n'):
        line = raw_line.strip()
        if not HOOK_LINE_PATTERN.match(line):
            continue
        if not HAS_BOLD_SUBJECT_PATTERN.search(line):
            continue  # a hook line with no real bolded [[article]] link isn't usable
        text = WIKILINK_PATTERN.sub(wikilink_to_html, line)
        text = BOLD_OR_ITALIC_PATTERN.sub('', text)
        text = re.sub(r'^\*\s*', '', text).strip()
        hooks.append(text)
    return hooks


def run_dyk_morning():
    hooks = fetch_live_dyk_hooks()
    # One combined item, not one item per hook - each hook stays on its own line, extract_to_html
    # treats each newline-separated line as its own <p>.
    today = datetime.now().strftime('%B %d, %Y')
    combined_article = {
        'title': f'Did You Know - {today}',
        'url': f'https://en.wikipedia.org/wiki/Main_Page#dyk-{datetime.now().strftime("%Y-%m-%d")}',
        'extract': '\n'.join(hooks),
        'image_url': None,
    }
    write_feed(
        output_path=DYK_LATEST_OUTPUT_PATH,
        title='Did You Know - Latest',
        link='https://en.wikipedia.org/wiki/Main_Page',
        description="Every hook currently on Wikipedia's Main Page Did You Know section",
        articles=[combined_article],
        kagi_suffix=None,  # no "Search on Kagi" line for this topic
        max_words=MAX_WORD_COUNT,
    )
    print(f'  wrote {len(hooks)} hooks as one combined entry to {DYK_LATEST_OUTPUT_PATH}')


def run_dyk_afternoon(global_seen: set):
    archive = pd.read_parquet(DYK_ARCHIVE_PATH)
    dyk_seen = load_seen(DYK_SEEN_PATH)
    unseen = archive[~archive['subject'].isin(dyk_seen) & ~archive['subject'].isin(global_seen)]
    if unseen.empty:
        raise RuntimeError('no unseen Did You Know archive hooks left - time to refresh the archive')
    # Plain uniform random across the whole archive, no recency weighting - see the plan doc.
    pick = unseen.sample(n=1).iloc[0]
    article = fetch_article(pick['subject'])
    write_feed(
        output_path=DYK_ARCHIVE_OUTPUT_PATH,
        title='Did You Know - From the Archive',
        link='https://en.wikipedia.org',
        description='A random pick from the full historical Did You Know archive',
        articles=[article],
        max_words=MAX_WORD_COUNT,
    )
    record_seen(DYK_SEEN_PATH, article['title'])
    record_global_seen(article['title'])
    global_seen.add(article['title'])
    print(f'  picked "{article["title"]}" from the archive')


def run_dyk(global_seen: set):
    if datetime.now().hour < 12:
        run_dyk_morning()
    else:
        run_dyk_afternoon(global_seen)


failures = []
global_seen = load_seen(GLOBAL_SEEN_PATH)
is_morning = datetime.now().hour < 12  # same local-hour convention run_dyk already uses
for topic in TOPICS:
    print(f"=== {topic['slug']} ===")
    if topic.get('afternoon_only') and is_morning:
        print('  skipped - this topic only runs in the afternoon')
        continue
    if topic.get('morning_only') and not is_morning:
        print('  skipped - this topic only runs in the morning')
        continue
    try:
        article = pick_article(topic, global_seen)
        write_feed(
            output_path=topic['output_path'],
            title=topic['title'],
            link=topic['link'],
            description=topic['description'],
            articles=[article],
            kagi_suffix=topic['kagi_suffix'],
            max_words=MAX_WORD_COUNT,
        )
        record_seen(topic['seen_path'], article['title'])
        record_global_seen(article['title'])
        global_seen.add(article['title'])
    except Exception as e:
        print(f"  FAILED: {topic['slug']} - {e}")
        failures.append(topic['slug'])

print('=== did_you_know ===')
try:
    run_dyk(global_seen)
except Exception as e:
    print(f'  FAILED: did_you_know - {e}')
    failures.append('did_you_know')

if failures:
    print(f'\n{len(failures)} of {len(TOPICS) + 1} topic(s) failed: {", ".join(failures)}')
    sys.exit(1)
