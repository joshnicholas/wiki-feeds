"""Daily picker for the Melbourne topic feed (the fast, scheduled half -
see plan/PLAN.md). Samples one unseen candidate from the snapshot built by
20261229-build_melbourne_snapshot.py, weighted by relevance score.

Deliberately different from the art-history picker here: hand-picked seeds
are NOT excluded from sampling. Several of Josh's named dimensions (e.g.
inventions, hospitals, awards) only have one or two hand-picked anchor
articles each, with no bootstrap round to grow discoveries around them
(bootstrap_rounds=0 in the builder) - excluding seeds from sampling would
starve those thin dimensions in the actual delivered feed, defeating the
point of curating for breadth in the first place."""

import numpy as np
import pandas as pd
from pathlib import Path

from wiki_feed_lib import fetch_article, load_seen, record_seen, word_count, write_feed

CANDIDATES_PATH = Path('input/melbourne_candidates.parquet')
SEEN_PATH = Path('input/melbourne_seen.csv')
OUTPUT_PATH = Path('output/melbourne.xml')

TITLE = 'Random Melbourne'
LINK = 'https://en.wikipedia.org'
DESCRIPTION = ('A random Wikipedia article about Melbourne, conceptualised widely - history, '
               'people, culture, nature, sport, and everything in between - weighted toward '
               'more central, landmark topics')
KAGI_SUFFIX = 'Melbourne'

MIN_WORD_COUNT = 800  # the hard floor from plan/PLAN.md
MAX_WORD_COUNT = 2000  # display truncation, same as the other feeds
MAX_PICK_ATTEMPTS = 10


def pick_article() -> dict:
    candidates = pd.read_parquet(CANDIDATES_PATH)
    seen = load_seen(SEEN_PATH)
    candidates = candidates[~candidates['title'].isin(seen)]

    for attempt in range(MAX_PICK_ATTEMPTS):
        if candidates.empty:
            raise RuntimeError('no unseen candidates left in the snapshot - time to refresh it')
        weights = np.sqrt(candidates['score'].clip(lower=0.001))
        pick = candidates.sample(n=1, weights=weights).iloc[0]
        article = fetch_article(pick['title'])
        count = word_count(article['extract'])
        if count >= MIN_WORD_COUNT:
            print(f'picked "{article["title"]}" ({count} words)')
            return article
        print(f'  "{article["title"]}" only {count} words - resampling (attempt {attempt + 1})')
        candidates = candidates[candidates['title'] != pick['title']]

    raise RuntimeError(f'no candidate reached {MIN_WORD_COUNT} words after {MAX_PICK_ATTEMPTS} attempts')


article = pick_article()

write_feed(
    output_path=OUTPUT_PATH,
    title=TITLE,
    link=LINK,
    description=DESCRIPTION,
    articles=[article],
    kagi_suffix=KAGI_SUFFIX,
    max_words=MAX_WORD_COUNT,
)

record_seen(SEEN_PATH, article['title'])
