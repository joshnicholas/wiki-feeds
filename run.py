"""Runs every topic's daily-picker script in sequence, so one scheduled
GitHub Action can publish all the feeds in a single job. Each script is
unchanged and still works exactly the same way run directly - this just
sequences them via subprocess, rather than merging their logic together.
A failure in one topic doesn't block the others - every script gets a turn
regardless - but the run still exits non-zero overall if anything failed,
so the GitHub Action shows it needs attention."""

import subprocess
import sys

SCRIPTS = [
    '20261229-generate_wikipedia_feed.py',
    '20261229-generate_art_history_feed.py',
    '20261229-generate_melbourne_feed.py',
]

failures = []
for script in SCRIPTS:
    print(f'=== running {script} ===')
    try:
        subprocess.run([sys.executable, script], check=True)
    except subprocess.CalledProcessError as e:
        print(f'  FAILED: {script} exited with code {e.returncode}')
        failures.append(script)

if failures:
    print(f'\n{len(failures)} of {len(SCRIPTS)} feed(s) failed: {", ".join(failures)}')
    sys.exit(1)
