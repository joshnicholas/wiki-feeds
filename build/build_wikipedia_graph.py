"""Run this once (or whenever the dumps are refreshed) before any of the
build_<topic>_snapshot.py scripts. Parses the four raw SQL dumps in
build/dumps/ into a cached sparse graph plus a cached global PageRank
vector - see wikipedia_graph_lib.py's docstring and
plan/20261230-wikipedia_dump_pagerank_plan.md for what this actually does
and why it's split from the fast per-topic step. Genuinely slow - the real
run this was built against took about an hour end to end (19.4M nodes,
733.6M edges after dedup, parsed from a 1.68 *billion*-row pagelinks
table), not the "~30 seconds" some online write-ups quote for a vaguer
"~160M links" estimate of the graph's size."""

from wikipedia_graph_lib import build_graph_cache

build_graph_cache()
