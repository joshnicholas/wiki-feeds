"""Daily picker for all four topic feeds, run in one process (this is
what run.py's cron job actually calls). Each topic is just a config entry
plus an 'exclude seeds from sampling' flag:

None of the three topics exclude their hand-picked seeds from sampling -
each one has seeds that are specific individual artists/figures (e.g. Kim
Jung Gi in art_history) that are themselves worth surfacing as the actual
pick, not just used to shape discovery. The flag still exists per-topic in
case a future topic wants the opposite (a topic whose seeds are all
already-familiar anchor points, where the point is surfacing only what
discovery found).

A failure on one topic doesn't block the others - every topic gets a turn
regardless - but the script exits non-zero overall if anything failed, so
it shows up clearly in the cron log (same reasoning as run.py's own
per-script resilience, just one level down now that this is one script
instead of three)."""

import sys

import numpy as np
import pandas as pd
from pathlib import Path

from wiki_feed_lib import fetch_article, load_seen, record_seen, word_count, write_feed

MIN_WORD_COUNT = 500  # lowered from 800 - admits more of the larger, rebuilt candidate pools as
                       # "substantial" rather than resampling them away, paired with
                       # min_article_bytes's matching drop to 2000 in each build script
MAX_WORD_COUNT = 2000
MAX_PICK_ATTEMPTS = 10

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
]


def pick_article(topic: dict) -> dict:
    candidates = pd.read_parquet(topic['candidates_path'])
    if topic['exclude_seeds_from_sampling']:
        candidates = candidates[~candidates['is_seed']]
    seen = load_seen(topic['seen_path'])
    too_short = load_seen(topic['too_short_path'])  # same shape as seen - title + a date column
    candidates = candidates[~candidates['title'].isin(seen) & ~candidates['title'].isin(too_short)]

    for attempt in range(MAX_PICK_ATTEMPTS):
        if candidates.empty:
            raise RuntimeError(f"no unseen candidates left for {topic['slug']} - time to refresh its snapshot")
        weights = np.sqrt(candidates['score'].clip(lower=0.001))
        pick = candidates.sample(n=1, weights=weights).iloc[0]
        article = fetch_article(pick['title'])
        count = word_count(article['extract'])
        if count >= MIN_WORD_COUNT:
            print(f'  picked "{article["title"]}" ({count} words)')
            return article
        print(f'    "{article["title"]}" only {count} words - resampling (attempt {attempt + 1})')
        # Recorded permanently, not just skipped this run - a real article's word count
        # doesn't change, so there's no reason to ever re-fetch and re-reject this title.
        record_seen(topic['too_short_path'], article['title'], date_column='rejected_on')
        candidates = candidates[candidates['title'] != pick['title']]

    raise RuntimeError(f"no candidate for {topic['slug']} reached {MIN_WORD_COUNT} words "
                        f"after {MAX_PICK_ATTEMPTS} attempts")


failures = []
for topic in TOPICS:
    print(f"=== {topic['slug']} ===")
    try:
        article = pick_article(topic)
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
    except Exception as e:
        print(f"  FAILED: {topic['slug']} - {e}")
        failures.append(topic['slug'])

if failures:
    print(f'\n{len(failures)} of {len(TOPICS)} topic(s) failed: {", ".join(failures)}')
    sys.exit(1)
