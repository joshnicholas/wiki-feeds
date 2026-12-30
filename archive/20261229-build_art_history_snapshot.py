"""Local, by-hand snapshot builder for the art-history topic feed. Run this
yourself whenever the topic needs refreshing or re-tuning - it is not part
of the GitHub Action. See plan/PLAN.md for the overall approach and the
request-budget reasoning behind the caps below."""

from pathlib import Path

from wiki_snapshot_lib import build_snapshot

# Landmark articles across many different dimensions of visual art history -
# materials/pigments, techniques, movements/periods, non-Western traditions,
# mediums, key figures, and tools/inventions - not just "painting" broadly.
SEEDS = [
    # materials / pigments
    'Watercolor painting', 'Teal', 'Ultramarine', 'Tyrian purple', 'Lead white', 'Tempera',
    # techniques
    'Perspective (graphical)', 'Fresco', 'Chiaroscuro', 'Sfumato', 'Printmaking',
    'Oil painting', 'Camera obscura', 'Pointillism',
    # movements / periods
    'Renaissance art', 'Byzantine art', 'Impressionism', 'Cubism',
    'Abstract expressionism', 'Baroque painting', 'Gothic art',
    # non-Western / diverse traditions
    'Ukiyo-e', 'Ink wash painting', 'Chinese painting', 'Indigenous Australian art',
    'Islamic art', 'Persian miniature',
    # mediums
    'Illuminated manuscript', 'Drawing', 'Mural',
    # key figures / landmark moments
    'Albert Namatjira', 'Giotto', 'J. M. W. Turner', 'Hilma af Klint',
    # tools / inventions
    'Oil paint', 'Canvas', 'Paintbrush',
    # more regional / diverse traditions
    'African art', 'Caribbean art', 'Latin American art',
    'Visual arts of the Indigenous peoples of the Americas',
    # more techniques / materials
    'Urban Sketchers', 'En plein air', 'Architectural drawing', 'Forced perspective',
    'Ochre', 'Charcoal', 'Gum arabic', 'Aerial perspective', 'Abstraction',
    # more movements / influences
    'Absurdism',
    # more key figures
    'John Brack', 'Hokusai', 'Pierre Bonnard', 'Maurice Prendergast', 'Julian Ashton',
    # specific landmark artworks - anchors the similarity space toward
    # individual-painting vocabulary (artist/date/subject/collection), not
    # just technique/movement vocabulary, since Josh specifically wants more
    # of these surfaced (e.g. "The Ghost of Vermeer of Delft Which Can Be
    # Used as a Table" - found last run, ranked low, since surfaced)
    'The Ghost of Vermeer of Delft Which Can Be Used as a Table',
    'The Starry Night', 'Guernica (Picasso)', 'The Persistence of Memory', 'American Gothic',
    'The Scream', 'Las Meninas', 'Girl with a Pearl Earring', 'Nighthawks (Hopper)',
    'The Night Watch', 'Olympia (Manet)',
    'Primavera (Botticelli)', 'The Birth of Venus', 'Arnolfini Portrait', 'The School of Athens',
    'The Last Supper (Leonardo)', 'The Kiss (Klimt)', 'Water Lilies (Monet series)',
    'Sunflowers (Van Gogh series)', 'The Hay Wain', 'Liberty Leading the People',
    'The Third of May 1808', "Whistler's Mother", 'The Son of Man', "Christina's World",
    "Campbell's Soup Cans", 'No. 5, 1948', 'The Garden of Earthly Delights', 'Dogs Playing Poker',
    'Composition with Red, Blue and Yellow', 'The Great Wave off Kanagawa',
    # Turner watercolours specifically - there's no clean per-medium Wikipedia
    # category for Turner (Works/Drawings/Watercolours by J.M.W. Turner all
    # don't exist as categories), so these are the only 5 of his 185
    # catalogued individual-painting articles whose lead text actually says
    # "watercolour" (checked directly against Category:Paintings by J. M. W.
    # Turner - most of what's there reads as oils)
    'Chichester Canal (painting)', 'Interior of a Gothic Church (J. M. W. Turner)',
    'Funeral of Sir Thomas Lawrence', 'A First Rate Taking in Stores',
    'Quillebeuf, Mouth of the Seine',
]

# Generic/meta articles that would otherwise look topically close under a
# bag-of-words similarity score - including a few confirmed false positives
# from the last run (generic "paint" product/activity articles, not art
# history, that got pulled in via Category:Painting's direct members).
NEGATIVES = [
    'Painting', 'Visual arts', 'Lists of painters', 'Outline of the visual arts', 'Art',
    'Paint roller', 'Paint robot', 'Paint and sip', 'Paint mixing',
    'John Chinaman', 'Tobacco (Last Week Tonight with John Oliver)', 'John Muir',
]

# 'Painting' and 'Illustration' both dropped as category seeds. Both failed
# the same way: their direct/subcategory structure is dominated by
# individual-person biographies (painters, or - for Illustration - book
# illustrators), not art-history content, and exclude_patterns only filters
# which subcategories get crawled into, not a seed category's own direct
# members. Illustration's bios also cross-link to unrelated people (John
# Muir, a stray "John Chinaman" caricature article, a John Oliver TV
# segment), which the bootstrap round then promoted as if they were
# confidently on-topic. Their genuinely useful subcategories are already
# covered via seeds themselves (Architectural drawing, Illuminated
# manuscript, etc.), so they still get crawled via seed-link expansion.
# 'Paintings' (individual artworks, distinct from 'Painting' above) added
# specifically to surface more things like "The Ghost of Vermeer of Delft
# Which Can Be Used as a Table" - its subcategories split into genuinely
# useful ones (by movement/period, by subject) and administrative ones
# (by city, by date, by collection) excluded below.
# 'Watercolor paintings' and 'Paintings by J. M. W. Turner' added directly
# (rather than relying on discovery to find them via seed-link expansion)
# since they're both large, genuinely on-topic collections of individual
# artworks - exactly what more seeds/candidates should pull from.
CATEGORY_SEEDS = ['History of art', 'Drawing', 'Paintings', 'Watercolor paintings',
                  'Paintings by J. M. W. Turner']

# Loosened to only exclude genuine fan-out hubs (Art by decade/century/year
# etc. - confirmed via live research to have dozens of subcategories each),
# Wikipedia's own navigational/media category types (images of, lists of),
# clearly off-topic domains (repatriation law, paint brands, video games),
# and genuine meta-works - articles *about* art writing/coverage, not art
# itself (journals, books about, television series, encyclopedias). People
# (painters, collectors, historians) are explicitly fine, and so are real
# individual works (lost works, manifestos as primary documents,
# controversies as real history, materials/pigments as real content) - the
# line is "a work about the subject" vs "the subject or the people in it."
CATEGORY_EXCLUDE_PATTERNS = (
    'stub', 'by decade', 'by century', 'by year', 'by country', 'by city', 'by date',
    'by collection', 'images of', 'lists of',
    'journals', 'books about', 'television series', 'encyclopedias',
    'repatriation', 'conservation and restoration',
    'defunct', 'paint brands', 'paint manufacturers', 'video games',
)

SEARCH_QUERIES = [
    'history of painting technique pigment invention',
    'art movement origin development history',
    'non-Western painting tradition history',
    'invention of drawing technique art history',
    'art forgery fraud history painting',
    'propaganda art history painting',
    'religious sacred art painting history',
    'war art history painting conflict',
    'outsider art folk art history',
    'art conservation restoration history painting',
    'photography painting history influence',
    'art criticism theory history movement',
    'prehistoric ancient art cave painting history',
    'printmaking engraving woodblock history',
    'illuminated manuscript medieval art history',
    'abstract modern art history painting',
    'censorship art history painting controversy',
    'art patron commission history painting',
]

OUTPUT_PATH = Path('input/art_history_candidates.parquet')
# Nudged up from 0.08 - that got us to "thousands" (3926 candidates) but let
# some out-of-scope tail items in (bronze/ceramics/archaeological-dating
# content, not painting/drawing). Last run's diagnostic showed 0.10 keeps
# 3092 - still well into the thousands, with a tighter floor.
THRESHOLD = 0.10


build_snapshot(
    slug='art_history',
    seeds=SEEDS,
    negatives=NEGATIVES,
    category_seeds=CATEGORY_SEEDS,
    search_queries=SEARCH_QUERIES,
    output_path=OUTPUT_PATH,
    threshold=THRESHOLD,
    category_exclude_patterns=CATEGORY_EXCLUDE_PATTERNS,
    # raised further to reach into Category:Paintings by artist (per-painter
    # subcategories of individual works) without starving History of
    # art/Drawing's own exploration
    max_categories_visited=400,
    max_candidates=10000,  # raw discovery likely exceeds the old 5000 cap with more categories crawled
    bootstrap_min_score=0.6,  # raised from the library default (0.5) after the illustrator-biography drift
    tfidf_weight=0.4,
    pagerank_weight=0.6,  # raised from the original 60/40 split - lean toward well-linked pages
)
