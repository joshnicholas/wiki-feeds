"""Shared helpers for the daily-picker scripts (the fast, scheduled half of
each topic feed). Kept deliberately light - no scikit-learn, no sqlite -
since this runs in GitHub Actions on every scheduled trigger."""

import pandas as pd
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import quote_plus
from xml.etree.ElementTree import Element, SubElement, tostring
from xml.dom.minidom import parseString

import requests

MEDIAWIKI_API = 'https://en.wikipedia.org/w/api.php'
USER_AGENT = 'wiki-feeds-daily-picker/1.0 (https://github.com/joshnicholas/wiki-feeds)'


def fetch_article(title: str) -> dict:
    response = requests.get(
        MEDIAWIKI_API,
        params={
            'action': 'query',
            'prop': 'extracts|pageimages|info',
            'explaintext': 1,
            'piprop': 'original',
            'inprop': 'url',
            'redirects': 1,
            'titles': title,
            'format': 'json',
        },
        headers={'User-Agent': USER_AGENT},
        timeout=30,
    )
    response.raise_for_status()
    page = next(iter(response.json()['query']['pages'].values()))
    return {
        'title': page['title'],
        'url': page.get('fullurl'),
        'extract': page.get('extract', ''),
        'image_url': page.get('original', {}).get('source'),
    }


def extract_to_html(extract: str) -> str:
    """Plain-text article extract -> simple paragraph/heading HTML. A section
    heading line (== Heading ==) can share a block with the paragraph that
    follows it, so headings are split out line by line rather than per-block."""
    html_parts = []
    for block in extract.split('\n\n'):
        block = block.strip()
        if not block:
            continue
        lines = block.split('\n')
        body_lines = []
        for line in lines:
            line = line.strip()
            if line.startswith('==') and line.endswith('=='):
                if body_lines:
                    html_parts.append(f'<p>{" ".join(body_lines)}</p>')
                    body_lines = []
                heading = line.strip('= ').strip()
                html_parts.append(f'<p><strong>{heading}</strong></p>')
            elif line:
                body_lines.append(line)
        if body_lines:
            html_parts.append(f'<p>{" ".join(body_lines)}</p>')
    return '\n'.join(html_parts)


def word_count(text: str) -> int:
    return len(text.split())


def truncate_to_word_count(text: str, max_words: int) -> tuple[str, bool]:
    words = text.split(' ')
    if len(words) <= max_words:
        return text, False
    return ' '.join(words[:max_words]) + '…', True


def load_seen(seen_path: Path) -> set:
    if not seen_path.exists():
        return set()
    return set(pd.read_csv(seen_path)['title'])


def record_seen(seen_path: Path, title: str):
    new_row = pd.DataFrame([{
        'title': title,
        'shown_on': datetime.now(timezone.utc).date().isoformat(),
    }])
    if seen_path.exists():
        new_row = pd.concat([pd.read_csv(seen_path), new_row], ignore_index=True)
    seen_path.parent.mkdir(parents=True, exist_ok=True)
    new_row.to_csv(seen_path, index=False)


def build_rss_item(channel, article: dict, kagi_suffix: str, max_words: int, now: str):
    item = SubElement(channel, 'item')
    SubElement(item, 'title').text = article['title']
    SubElement(item, 'link').text = article['url']
    SubElement(item, 'guid', {'isPermaLink': 'true'}).text = article['url']
    SubElement(item, 'pubDate').text = now

    kagi_query = f'{article["title"]} {kagi_suffix}'.strip()
    kagi_url = f'https://kagi.com/search?q={quote_plus(kagi_query)}'
    links_html = f'<p><a href="{kagi_url}">Search for {article["title"]} on Kagi</a></p>'

    extract, truncated = truncate_to_word_count(article['extract'], max_words)
    body_html = extract_to_html(extract)
    if truncated:
        body_html += f'\n<p><a href="{article["url"]}">Continue reading on Wikipedia</a></p>'

    body_html = f'{links_html}\n{body_html}'
    if article['image_url']:
        body_html = f'<img src="{article["image_url"]}" alt="{article["title"]}" style="max-width:100%;" />\n{body_html}'
    SubElement(item, 'description').text = body_html

    if article['image_url']:
        SubElement(item, 'media:content', {
            'url': article['image_url'],
            'medium': 'image',
        })


def write_feed(output_path: Path, title: str, link: str, description: str, articles: list[dict],
               kagi_suffix: str = '', max_words: int = 1000):
    now = format_datetime(datetime.now(timezone.utc))

    rss = Element('rss', {
        'version': '2.0',
        'xmlns:media': 'http://search.yahoo.com/mrss/',
    })
    channel = SubElement(rss, 'channel')
    SubElement(channel, 'title').text = title
    SubElement(channel, 'link').text = link
    SubElement(channel, 'description').text = description
    SubElement(channel, 'lastBuildDate').text = now
    SubElement(channel, 'language').text = 'en'

    for article in articles:
        build_rss_item(channel, article, kagi_suffix, max_words, now)

    xml_bytes = tostring(rss, encoding='unicode')
    pretty = parseString(xml_bytes).toprettyxml(indent='  ')
    lines = pretty.split('\n')
    if lines[0].startswith('<?xml'):
        lines[0] = '<?xml version="1.0" encoding="UTF-8"?>'
    output = '\n'.join(lines)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(output, encoding='utf-8')
    print(f'Feed written to {output_path} with {len(articles)} item(s)')
