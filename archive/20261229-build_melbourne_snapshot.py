"""Local, by-hand snapshot builder for the Melbourne topic feed. Run this
yourself whenever the topic needs refreshing or re-tuning - it is not part
of the GitHub Action. See plan/PLAN.md for the overall approach, the
dimension-breadth/balance reasoning behind this specific seed list, and the
request-budget reasoning behind the caps below.

Seeds are grouped by dimension (Indigenous history, colonisation, cars,
sport, etc. - see PLAN.md's full dimension list) so the breadth is visible
at a glance, not just a flat list. A handful of dimensions Josh named
(outlook, colours, tastes, sounds, sights, sites, diversity, culture,
mistakes, sliding doors moments) are deliberately left without a dedicated
seed - he confirmed these are meant loosely ("just be Melbourne related"),
not as individually anchored topics - so they're trusted to the broader
category/search net rather than forced into a seed that doesn't exist."""

from pathlib import Path

from wiki_snapshot_lib import build_snapshot

SEEDS = [
    # Indigenous nations / history / stories
    'Kulin nation', 'Wurundjeri', 'Bunurong', 'William Barak', 'Coranderrk', 'Bunjil',

    # Colonisation
    "Batman's Treaty", 'John Batman', 'John Pascoe Fawkner', 'Port Phillip District',

    # Weather / climate
    'Climate of Melbourne', 'Four Seasons in One Day', 'Black Saturday bushfires',

    # Cars / trucks / bikes / transport
    'Holden', 'Fishermans Bend', 'Toyota Australia', 'W class Melbourne tram', 'Melbourne Bike Share',

    # Famous people
    'John Monash', 'Nellie Melba', 'Graham Kennedy',

    # Infamous people / controversies / mistakes
    'Ned Kelly', 'Squizzy Taylor', 'Tasty nightclub raid', 'West Gate Bridge',

    # Bricks / colours / design
    'Bluestone', 'HM Prison Pentridge', 'Robin Boyd (architect)', 'Manchester Unity Building',

    # Coffee / food / inventions
    "Pellegrini's Espresso Bar", 'Vegemite', 'Dim sim', 'Flight recorder',

    # Water quality / rivers / geography
    'Yarra River', 'Maribyrnong River', 'Merri Creek', 'Melbourne Water', 'Port Phillip',

    # Street names / notable buildings / exhibitions
    'Hoddle Grid', 'Flinders Street railway station', 'Royal Exhibition Building',
    'Melbourne Town Hall', 'Melbourne International Exhibition',

    # Protests / unions
    'Eight-hour day movement', 'Moratorium to End the War in Vietnam', 'Builders Labourers Federation',

    # Historic shops / companies
    'Queen Victoria Market', 'Myer', 'Ansett Australia',

    # Migrant stories
    'Chinatown, Melbourne', 'Footscray', 'Brunswick, Victoria',

    # Music / art / galleries
    'Paul Kelly', 'Crowded House', 'Heide Museum of Modern Art', 'Hosier Lane', 'National Gallery of Victoria',

    # Animals / plants
    'Melbourne Zoo', 'Yarra Bend Park', 'Royal Botanic Gardens Victoria',

    # Hospitals
    'Royal Melbourne Hospital',

    # Media / awards / festivals
    'The Age', 'Logie Awards', 'Melbourne International Comedy Festival',

    # Sport - club/competition/ground history, deliberately not individual player bios
    'History of Australian rules football', 'Melbourne Cricket Ground', 'Melbourne Cricket Club',
    'Sheffield Shield', 'Melbourne Football Club', 'Victorian Football League', '1956 Summer Olympics',
    'Australian Open', 'Melbourne Cup',
]

# Generic/meta articles (the umbrella topic itself, broad survey articles,
# biography-list articles) plus the real false positive risk this topic has
# that art history didn't: other places literally named Melbourne. Also a
# confirmed batch of interstate/international AFL-competition false
# positives from the first real run (sport category crawl reaches the whole
# national AFL structure, not just Melbourne's part of it - e.g. seeding
# 'Victorian Football League clubs' cross-links to rivalry/hall-of-fame
# pages for Sydney, Adelaide, Tasmania, Fremantle, Gold Coast clubs).
NEGATIVES = [
    'Melbourne', 'History of Melbourne', 'Victoria (state)', 'List of people from Melbourne',
    'Melbourne, Florida', 'Melbourne, Derbyshire', 'Melbourne, Iowa', 'Melbourne, Arkansas', 'Melbourne, Kentucky',
    'Sydney Swans', 'Tasmania Football Club', 'History of the Port Adelaide Football Club',
    'Adelaide Crows', 'West Coast Eagles', 'Fremantle Football Club', 'Gold Coast Suns',
    'Brisbane Lions', 'Adelaide',
]

# 'People from Melbourne' added directly (previously excluded, along with
# the broad 'Melbourne' category, for being dominated by individual
# biographies - but individual biographies are exactly real content, not
# meta-works, so now explicitly leaned on rather than avoided).
CATEGORY_SEEDS = [
    'History of Melbourne', 'Buildings and structures in Melbourne', 'Culture of Melbourne',
    'Geography of Melbourne', 'Suburbs of Melbourne', 'Kulin',
    'History of Australian rules football', 'Victorian Football League clubs', 'Sport in Melbourne',
    'Visitor attractions in Melbourne', 'People from Melbourne',
]

# Art history's exclusions (stub/admin/navigational/meta-work categories)
# plus patterns aimed specifically at the player-bio flood this topic's
# sport dimension risks (see PLAN.md) - the goal is club/ground/competition
# history getting through while individual player stubs don't. 'people from'
# removed deliberately - the line Josh drew is "primary articles about
# people from Melbourne" (real content) vs "books about people from
# Melbourne" (a meta-work) - 'books about'/'journals'/'television series'/
# 'encyclopedias' below are what actually catch the latter.
CATEGORY_EXCLUDE_PATTERNS = (
    'stub', 'by decade', 'by century', 'by year', 'by date', 'by country',
    'images of', 'lists of', 'journals', 'books about', 'television series', 'encyclopedias',
    'defunct', 'video games',
    'footballers', 'cricketers', 'players', 'coaches', 'umpires',
    # confirmed from the first run: the AFL category tree is national, not Melbourne-local -
    # these block the crawl from descending into other states' club/competition structure
    'queensland', 'new south wales', 'tasmania', 'south australia', 'western australia',
    'gold coast', 'sydney', 'adelaide', 'fremantle', 'perth', 'hobart', 'darwin', 'rivalry',
)

SEARCH_QUERIES = [
    'Melbourne Victoria Aboriginal Indigenous history Kulin Wurundjeri',
    'Melbourne Victoria colonisation early settlement history',
    'Melbourne Victoria weather climate bushfire',
    'Melbourne Victoria automotive industry car manufacturing history',
    'Melbourne Victoria notable historic building landmark',
    'Melbourne Victoria street name history Hoddle grid',
    'Melbourne Victoria protest strike union history',
    'Melbourne Victoria scandal controversy raid',
    'Melbourne Victoria historic shop market department store',
    'Melbourne Victoria migrant community history suburb',
    'Melbourne Victoria design architecture architect',
    'Melbourne Victoria music band scene history',
    'Melbourne Victoria art gallery artist history',
    'Melbourne Victoria food dish invention',
    'Melbourne Victoria animal wildlife urban nature',
    'Melbourne Victoria plant tree garden botanic',
    'Melbourne Victoria river water supply quality',
    'Melbourne Victoria sport club history football cricket',
    'Melbourne Victoria hospital prison institution history',
    'Melbourne Victoria festival award media history',
    'Melbourne Victoria company business history invention',
]

OUTPUT_PATH = Path('input/melbourne_candidates.parquet')
THRESHOLD = 0.08  # starting guess, leaning inclusive per Josh's "don't throw anything out" -
                   # tune against the printed score-distribution breakdown below


build_snapshot(
    slug='melbourne',
    seeds=SEEDS,
    negatives=NEGATIVES,
    category_seeds=CATEGORY_SEEDS,
    search_queries=SEARCH_QUERIES,
    output_path=OUTPUT_PATH,
    threshold=THRESHOLD,
    category_exclude_patterns=CATEGORY_EXCLUDE_PATTERNS,
    max_categories_visited=250,
    max_candidates=8000,
    bootstrap_rounds=0,  # off for this build - see PLAN.md: bootstrapping reinforces whatever's
                         # already strong, the wrong direction for a topic chosen for breadth
    tfidf_weight=0.4,
    pagerank_weight=0.6,  # leans toward well-linked pages, same as art history
)
