"""Runs scripts/generate_feeds.py (all four topics, in one process - see
that file for the per-topic resilience), then commits and pushes whatever
changed. This is what the Raspberry Pi's cron job calls - see README.md
for the Pi setup and crontab.example for the schedule."""

import subprocess
import sys
from pathlib import Path

SEEN_FILES = [
    'input/20261229-wikipedia_artists_seen.csv',
    'input/art_history_seen.csv',
    'input/melbourne_seen.csv',
    'input/sri_lanka_seen.csv',
    'input/20270102-artworkSeen.csv',
    'input/20270102-historicFiguresSeen.csv',
    'input/20270102-dykArchiveSeen.csv',
    'input/20270102-globalSeen.csv',
    # too-short rejection logs - don't necessarily exist after every run (not
    # every run rejects a candidate), so these are filtered to existing paths
    # below before `git add` - an add on a path that doesn't exist is a hard
    # error, unlike the _seen.csv files above which always exist by this point.
    'input/20261229-wikipedia_artists_too_short.csv',
    'input/art_history_too_short.csv',
    'input/melbourne_too_short.csv',
    'input/sri_lanka_too_short.csv',
    'input/20270102-artworkTooShort.csv',
    'input/20270102-historicFiguresTooShort.csv',
]

print('=== generating feeds ===')
generate_result = subprocess.run([sys.executable, 'scripts/generate_feeds.py'])

print('=== committing and pushing ===')
existing_seen_files = [f for f in SEEN_FILES if Path(f).exists()]
subprocess.run(['git', 'add', 'output/', *existing_seen_files], check=True)
nothing_staged = subprocess.run(['git', 'diff', '--cached', '--quiet']).returncode == 0
if nothing_staged:
    print('  nothing changed, skipping commit')
else:
    subprocess.run(['git', 'commit', '-m', 'chore: update daily feeds'], check=True)
    subprocess.run(['git', 'pull', '--rebase'], check=True)
    subprocess.run(['git', 'push'], check=True)

if generate_result.returncode != 0:
    sys.exit(generate_result.returncode)
