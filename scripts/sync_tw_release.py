# SPDX-License-Identifier: GPL-3.0-only
# /// script
# requires-python = ">=3.12"
# dependencies = ["lxml>=5,<7"]
# ///
"""Refresh the desktop's 1.0 reference snapshot with uv run scripts/sync_tw_release.py."""

import hashlib
import json
import re
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import Request, urlopen

from lxml import html

SITE = "https://poe2db.tw/"
PATCH = "1.0.0"
DEST = Path(__file__).resolve().parents[1] / "data" / f"poe2db-tw-{PATCH}.json"
PAGES = {
    "Conquerors_of_Wraeclast_gems": "寶石",
    "Conquerors_of_Wraeclast_uniques": "傳奇",
    "Conquerors_of_Wraeclast_items": "通貨",
    "One_Hand_Swords": "武器基底",
    "Two_Hand_Swords": "武器基底",
    "Daggers": "武器基底",
    "Traps": "武器基底",
}


def fetch(url, sources):
    request = Request(url, headers={"User-Agent": "POETool/1.0 (Exile Workshop data sync)"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=40) as response:
                raw = response.read()
            break
        except OSError:
            if attempt == 2:
                raise
            time.sleep(2**attempt)
    sources[url] = hashlib.sha256(raw).hexdigest()
    return raw.decode("utf-8")


def lines(node):
    """Keep block/BR boundaries without inserting spaces around inline keyword links."""
    chunks = []

    def visit(elem):
        if elem.tag in ("ul", "ol", "li", "p", "div", "br", "tr", "h2", "h3"):
            chunks.append("\n")
        if elem.text:
            chunks.append(elem.text)
        for child in elem:
            if isinstance(child.tag, str) and child.tag not in ("script", "style"):
                visit(child)
            if child.tail:
                chunks.append(child.tail)
        if elem.tag in ("ul", "ol", "li", "p", "div", "tr"):
            chunks.append("\n")

    visit(node)
    return [" ".join(s.split()) for s in "".join(chunks).splitlines() if s.strip()]


def cards(page, slug, locale):
    doc = html.fromstring(page)
    header = next(
        (h for h in doc.xpath("//h5") if re.search(r"/\s*\d+\s*$", h.text_content())), None
    )
    if header is None:
        raise ValueError(f"Missing catalog header in {locale}/{slug}")
    rows = header.getparent().xpath('.//div[@class="flex-grow-1 ms-2"]')
    if not rows or int(header.text_content().split("/")[-1]) != len(rows):
        raise ValueError(f"Incomplete {locale}/{slug}: found {len(rows)} cards")
    for row in rows:
        anchor = row.xpath("./a | ./div[1]/a")[0]
        url = urljoin(f"{SITE}{locale}/{slug}", anchor.get("href"))
        key = unquote(urlsplit(url).path.split("/")[-1])
        name = anchor.text_content().strip()
        if not key or not name:
            raise ValueError(f"Missing identity in {locale}/{slug}")
        section = header.text_content().rsplit("/", 1)[0].strip()
        if slug == "Conquerors_of_Wraeclast_gems":
            section = "寶石摘要" if row.xpath('./div[@class="default"]') else "寶石展示卡"
        yield key, name, lines(row), url, section


def release_cards(sources):
    records = []
    for slug, group in PAGES.items():
        aliases = defaultdict(set)
        for locale in ("us", "cn", "tw"):
            url = f"{SITE}{locale}/{slug}"
            for key, name, body, item_url, section in cards(fetch(url, sources), slug, locale):
                aliases[key].add(name)
                if locale == "tw":
                    records.append(
                        {
                            "group": group,
                            "section": section,
                            "name": name,
                            "slug": key,
                            "url": item_url,
                            "aliases": sorted(aliases[key] - {name}),
                            "lines": body,
                            "source": url,
                        }
                    )
    return records


def topic_records(sources, cards):
    """Collect the additional preview cards and classes linked from the release overview."""
    home = f"{SITE}tw/"
    doc = html.fromstring(fetch(home, sources))
    groups = doc.xpath(
        '//a[contains(@href, "Conquerors_of_Wraeclast_gems")]'
        '/ancestor::div[@class="card-body"][1]//ul'
    )
    if not groups:
        raise ValueError("Could not find the release overview")
    known = {card["slug"] for card in cards} | {*PAGES, f"Version_{PATCH}"}
    records = []
    for group in groups:
        heading = group[0].text_content().strip()
        if heading == "News":
            continue
        for link in group.xpath("./li/a"):
            url = urljoin(home, link.get("href"))
            base = urlsplit(url)
            slug = unquote(base.path.split("/")[-1])
            if slug in known or not url.startswith(home):
                continue
            known.add(slug)
            page = html.fromstring(fetch(url, sources))
            # The first preview card is the announced version. Secondary cards under
            # mt-2 can show the live 0.5 item for comparison.
            preview = page.xpath(
                '//*[@id="Deferred" or contains(@class,"page-content")]'
                '/div[@class="d-flex flex-wrap"]/div[contains(@class,"newItemPopup")]'
            )
            article = page.xpath('//*[@id="markContent"]')
            body = []
            if preview:
                body = lines(preview[0])
            elif article:
                for block in article[0]:
                    if block.tag not in ("style", "script"):
                        body.extend(lines(block))
            if body:
                category = "傳奇改動" if heading == "Changed Uniques" else "專題補充"
                records.append(
                    {
                        "group": category,
                        "name": link.text_content().strip(),
                        "slug": slug,
                        "section": heading if preview else f"社群 Wiki · {heading}",
                        "lines": body,
                        "url": url,
                        "source": url,
                    }
                )
    return records


def patch_notes(sources):
    url = f"{SITE}tw/Version_{PATCH}"
    doc = html.fromstring(fetch(url, sources))
    content = doc.get_element_by_id("markContent")
    if PATCH not in content.xpath("./h1")[0].text_content():
        raise ValueError("Unexpected patch notes version")
    records = []
    section = subsection = ""
    for block in content:
        if block.tag in ("h1", "h2"):
            section, subsection = block.text_content().strip(), ""
        elif block.tag in ("h3", "h4", "h5"):
            subsection = block.text_content().strip()
        else:
            for entry in block if block.tag in ("ul", "ol") else [block]:
                body = lines(entry)
                if body:
                    records.append(
                        {
                            "group": "更新公告",
                            "name": body[0],
                            "lines": body,
                            "section": " › ".join(filter(None, (section, subsection))),
                            "source": url,
                            "aliases": [
                                unquote(a.rsplit("/", 1)[-1]).replace("_", " ")
                                for a in entry.xpath(".//a/@href")
                                if not a.startswith("#")
                            ],
                        }
                    )
    if len(records) < 100:
        raise ValueError("Incomplete 1.0 patch notes")
    return records


def passive_tree(sources):
    url = f"{SITE}passive-1.0/"
    page = html.fromstring(fetch(url, sources))
    scripts = [src for src in page.xpath("//script/@src") if src.startswith("graph")]
    if len(scripts) != 1:
        raise ValueError("Passive tree graph asset was not found")
    data = fetch(urljoin(url, scripts[0]), sources)
    assignment = re.fullmatch(r"\s*const\s+GRAPH\s*=\s*(\{.*\})\s*;?\s*", data, flags=re.S)
    if not assignment:
        raise ValueError("Unknown passive graph format")
    graph = json.loads(assignment[1])
    count = len(graph["nodes"])
    if (
        not count
        or not graph["edges"]
        or not all(0 <= i < count for a, b, *_ in graph["edges"] for i in (a, b))
    ):
        raise ValueError("Invalid passive tree edges")
    return graph


def main():
    sources = {}
    records = release_cards(sources)
    records.extend(topic_records(sources, records))
    records.extend(patch_notes(sources))
    graph = passive_tree(sources)
    snapshot = {
        "patch": PATCH,
        "retrieved": datetime.now(UTC).isoformat(),
        "sources": sources,
        "records": records,
        "passive_graph": graph,
    }
    with NamedTemporaryFile(dir=DEST.parent, delete=False) as handle:
        tmp = Path(handle.name)
    try:
        tmp.write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), "utf-8")
        tmp.replace(DEST)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"{DEST}: {len(records)} records, {len(graph['nodes'])} nodes")


if __name__ == "__main__":
    main()
