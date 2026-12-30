"""Dump-based snapshot builder for the Sri Lankan history feed. Run this by
hand after build_wikipedia_graph.py has built the graph cache - see
README.md. Same mechanism as build_art_history_snapshot.py/
build_melbourne_snapshot.py (personalized/global PageRank ratio over the
full link graph, text-relevance filter on top) - see
plan/2026-12-31-sri-lanka-history-feed-plan.md for how this seed list was
put together.

Seeds below come from two sources, both checked against the live Wikipedia
API before being committed here (titles that didn't resolve, or resolved
to a different canonical title via a redirect, were fixed up rather than
guessed): a hand-curated list spanning the pre-Anuradhapura/Anuradhapura/
Polonnaruwa/post-Polonnaruwa periods plus a deliberately thinner slice of
the colonial period (weighted toward pre-colonial per the plan's goal),
and real members of six Wikipedia categories (Category:Buddhism in Sri
Lanka, Category:Archaeological sites in Sri Lanka, Category:Kingdom of
Kandy, Category:Ancient Sri Lanka, Category:History of Sri Lanka,
Category:Sri Lankan monarchs). 9 titles the category crawl pulled in were
dropped as off-topic modern noise rather than kept as seeds (modern
institutions/media/politics, not history): Shraddha TV, Walk for Peace in
Sri Lanka, Cattle slaughter in Sri Lanka, The Buddhist, Mahamevnawa
Buddhist Monastery, Buddhist and Pali University of Sri Lanka, Sinhalese
Buddhist nationalism, Independence Memorial Hall, and History of Sri Lanka
itself (moved to NEGATIVES below - it's the umbrella overview article, not
a seed, same role Melbourne plays in the Melbourne topic's negatives)."""

from pathlib import Path

from wikipedia_graph_lib import build_topic_snapshot

SEEDS = [
    'Abhayagiri Vihāra', "Adam's Peak", 'Ambagahawatte Indrasabhawara Gnanasami Maha Thera',
    'Ananda Sastralaya, Kotte', 'Ancient Mihintale Hospital Complex',
    'Ancient constructions of Sri Lanka', 'Anglo-Kandyan Wars', 'Anuradhapura',
    'Anuradhapura kingdom', 'Archaeological Protected Monuments in Sri Lanka',
    'Aryacakravarti dynasty', 'Atamasthana', 'Batadombalena', 'Belilena Cave', 'Bodhi tree',
    'British Ceylon', 'Buddhism amongst Tamils in Sri Lanka', 'Buddhism in Sri Lanka',
    'Cartography of Sri Lanka', 'Chola dynasty', 'Cūḷavaṃsa', 'Dambagasare Sumedhankara Thera',
    'Dasasīlamātā', 'Deva people', 'Devanampiya Tissa', 'Dewa people of Sri Lanka', 'Dhatusena',
    'Diyawadana Nilame', 'Dutch Ceylon', 'Dutugamunu the Great', 'Dīpavaṃsa', 'Ehelepola Walauwa',
    'Elara', 'Fa Hien Cave', 'Gal Vihara', 'Godavaya', 'Great Rebellion of 1817–1818',
    'Hatadage', 'Hunugalagala Limestone Cave', 'Jaffna kingdom', 'Jetavanaramaya', 'Kala Wewa',
    'Kalinga Magha', 'Kandyan Convention', 'Kandyan Royal Consorts', 'Kandyan law', 'Kashyapa I',
    'Kataragama Bodhiya', 'Kingdom of Gampola', 'Kingdom of Kandy', 'Kingdom of Kotte',
    'Kingdom of Polonnaruwa', 'Kingdom of Sitawaka', 'Kiri Vehera', 'Kiri Vehera (Polonnaruwa)',
    'Konda Karavas', 'Kuragala', 'Kuveni', 'List of Kandyan monarchs',
    'List of Sinhalese female monarchs', 'List of Sri Lankan monarchs', 'Mahanayaka',
    'Mahasena of Anuradhapura', 'Mahinda (Buddhist monk)', 'Mahāvaṃsa', 'Matale rebellion',
    'Mayura Pirivena', 'Megalithic graffiti symbols', 'Mihintale', 'Minneriya',
    'Mirisawetiya Vihara', 'Moggallana I', 'Nissanka Malla', 'Pandukabhaya', 'Pandya dynasty',
    'Parakrama Samudra', 'Parakramabahu I', 'Pidurangala Rock', 'Pirivena', 'Polonnaruwa',
    'Polonnaruwa period', 'Portuguese Ceylon', 'Pre-Anuradhapura period',
    'Principality of Ruhuna', 'Radala', 'Rankoth Vehera', 'Relic of the tooth of the Buddha',
    'Ritigala', 'Ruins of the Jaffna kingdom', 'Ruwanwelisaya', 'Rājākariya', 'Sampur Stupa',
    'Sanghamitta', 'Sena and Guttika', 'Sigiriya', 'Siladhara Order', 'Sinhalese people',
    'Sri Angulimala Maha Stupa, Sri Lanka', 'Sri Lankan Forest Tradition', 'Sri Lankan Malays',
    'Sri Lankan Tamils', 'Sri Lankan crown jewels', 'Stupa', 'Stupas in Sri Lanka',
    'Tamrashatiya', 'Tank cascade system', 'Temple of the Tooth', 'Valagamba', 'Vatadage',
    'Veddas', 'Vidyalankara Pirivena', 'Vidyodaya Pirivena', 'Vijayabahu I',
    'Vimaladharmasuriya I', 'Waulpane Cave', 'Yakadadoli', 'Yapahuwa', 'Yudaganawa','Joseph West Ridgeway',

    # Second pass - food, art, science/engineering, nature/plants, geography, philosophy/
    # religion, legal systems (see plan/2026-12-31-sri-lanka-history-feed-plan.md's "Second
    # seed pass" section for what else was tried and didn't resolve to a real article).
    'Sri Lankan cuisine', 'Kottu', 'Pol sambol', 'Jaggery', 'Arrack', 'Betel', 'Appam',
    'Idiyappam', 'Sri Lankan art', 'Kandyan dance', "Giant's Tank", 'Sorabora Wewa',
    'Wildlife of Sri Lanka', 'Sri Lankan elephant', 'Cinnamomum verum', 'Gems of Sri Lanka',
    'Ratnapura', 'Corypha umbraculifera', 'Palm-leaf manuscript', 'Rajarata', 'Mahaweli River',
    "Adam's Bridge", 'Central Highlands of Sri Lanka', 'Pali Canon', 'Visuddhimagga',
    'Buddhaghosa', 'Theravada Abhidhamma', 'Thesavalamai', 'Roman-Dutch law',

    # Third pass - the top 50 non-seed discoveries from the 147-seed build (after the
    # meta-list-article filter), promoted into seeds so the next build's personalized
    # PageRank walk restarts from them too, not just discovers them once per run.
    'Pidurangala Vihara', 'Matara Bodhiya', 'Kiribathgoda Gnanananda Thera', 'Bambawa',
    'Appuhami', 'Dematamal Viharaya', 'Mahiyangana', 'Statue of Parakramabahu I',
    'Kalutara Bodhiya', 'Dimbulagala Raja Maha Vihara', 'Minneriya National Park',
    'Buddhadasa of Anuradhapura', 'Mahanaga, Prince of Ruhuna', 'Galagama Sri Aththadassi Thera',
    'The Six Dravidians', 'Jagatīpāla', 'Maha Adigar', 'Sena I', 'The Five Dravidians',
    'Niliya of Anuradhapura', 'Seruwila Mangala Raja Maha Vihara', 'Chodaganga of Polonnaruwa',
    'Vatuka of Anuradhapura', 'Maha Naga of Anuradhapura', 'Aggabodhi I', 'Kuda Tissa',
    "Gajabahu's invasion of Chola", 'Chulabhaya', 'Mahinda II', 'Kutakanna Tissa', 'Kalyanavati',
    'Saddha Tissa of Anuradhapura', 'King Loka', 'Parakrama Pandu (Sinhalese king)', 'Dharmasoka',
    'Pandyan invasion of Anuradhapura', 'Moggallana III', 'Kanirajanu Tissa', 'Chandamukha',
    'Mahinda I', 'Sahassa Malla', 'Ilanaga', 'Jettha Tissa III', 'Sangha Tissa II',
    'Dathopa Tissa II', 'Sena II', 'Jettha Tissa I', 'Mahallaka Naga', 'Udaya II',
    'Amandagamani Abhaya',
]

NEGATIVES = [
    'History of Sri Lanka', 'Sri Lanka',
    # Found on the first real build (see plan doc's Schematic review) - generic shared
    # vocabulary ("Portuguese", "Buddhism") pulling in unrelated by-country template articles,
    # and a namesake the title-prefix disambiguation filter doesn't catch (no parenthetical/
    # comma suffix). Same whack-a-mole precedent as art_history's John Chinaman/John Oliver
    # entries - fixes what's been seen, not the whole pattern (flagged as an open question).
    'Portuguese in Iceland', 'Portuguese in Liechtenstein', 'Buddhism in New Zealand',
    'Nichiren Buddhism', 'Elara Pictures',
]

OUTPUT_PATH = Path('input/sri_lanka_candidates.parquet')
THRESHOLD = 0.1  # closer to art_history's tuned value - a coherent period, not deliberate breadth
TOP_K = 10000  # consistent with art_history/melbourne
MIN_ARTICLE_BYTES = 2000  # consistent with art_history/melbourne

build_topic_snapshot(
    slug='sri_lanka',
    seeds=SEEDS,
    negatives=NEGATIVES,
    output_path=OUTPUT_PATH,
    threshold=THRESHOLD,
    top_k=TOP_K,
    min_article_bytes=MIN_ARTICLE_BYTES,
)
