"""README tables like `| Company | Role | Location | Apply | Added |`.

The sources.yaml entry maps our fields to the table's header names, so any repo that keeps its
listings in a Markdown table can be added without code:

    columns: {company: Company, title: Role, location: Location, url: Apply, date: Added}
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone

import httpx

from ..models import Listing
from ..normalize import classify_type, norm_category, norm_degrees, restriction_from_text, stricter

_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)|href=\"([^\"]+)\"")
_TAGS = re.compile(r"<[^>]+>")
_MDLINK_TEXT = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_FLAGS = "🔒🛂🇺🇸⏳🔥⭐️🎓"
# "↳" rows repeat the company from the row above (Simplify-style tables).
_SAME_AS_ABOVE = {"↳", "", "-", "〃"}


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _text(cell: str) -> str:
    s = _MDLINK_TEXT.sub(r"\1", cell)
    s = _TAGS.sub(" ", s).replace("**", "")
    for f in _FLAGS:
        s = s.replace(f, "")
    return re.sub(r"\s+", " ", s).strip()


def _date(cell: str) -> int:
    s = _text(cell)
    for fmt in ("%Y-%m-%d", "%b %d, %Y", "%b %d", "%m/%d/%Y"):
        try:
            d = datetime.strptime(s, fmt)
        except ValueError:
            continue
        if d.year == 1900:
            d = d.replace(year=datetime.now(timezone.utc).year)
        return int(d.replace(tzinfo=timezone.utc).timestamp())
    return 0


def _locations(cell: str) -> list[str]:
    s = _TAGS.sub(" / ", cell.replace("<br>", " / ").replace("</br>", " / "))
    parts = re.split(r"\s+/\s+|;", _text(s))
    return [p.strip() for p in parts if p.strip()]


def parse_markdown_table(md: str, source: str, columns: dict[str, str]) -> list[Listing]:
    want = {v.strip().lower(): k for k, v in columns.items()}
    lines = md.splitlines()
    out: list[Listing] = []
    i = 0
    while i < len(lines):
        header = _cells(lines[i]) if lines[i].lstrip().startswith("|") else []
        idx = {want[h.lower()]: n for n, h in enumerate(header) if h.lower() in want}
        if not {"company", "title", "url"} <= idx.keys():
            i += 1
            continue
        i += 2  # skip header and the --- separator
        company = ""
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            row = _cells(lines[i])
            i += 1
            if len(row) < len(header):
                continue
            raw_company = _text(row[idx["company"]])
            company = company if raw_company in _SAME_AS_ABOVE else raw_company
            title_cell = row[idx["title"]]
            url_cell = row[idx["url"]]
            closed = "🔒" in title_cell or "🔒" in url_cell or "🔒" in row[idx["company"]]
            link = _LINK.search(url_cell)
            url = (link.group(1) or link.group(2)) if link else ""
            if closed or not url or not company:
                continue
            title = _text(title_cell)
            flags = "".join(row)
            sponsorship = "citizen" if "🇺🇸" in flags else ("no" if "🛂" in flags else "unknown")
            sponsorship = stricter(sponsorship, restriction_from_text(title))
            terms = re.findall(r"\b(?:Summer|Fall|Winter|Spring)\s+20\d\d\b", title)
            out.append(
                Listing(
                    source=source,
                    source_id=hashlib.sha1(f"{company}|{title}|{url}".encode()).hexdigest()[:16],
                    company=company,
                    title=title,
                    url=url,
                    locations=_locations(row[idx["location"]]) if "location" in idx else [],
                    terms=terms,
                    category=norm_category("", title),
                    sponsorship=sponsorship,
                    date_posted=_date(row[idx["date"]]) if "date" in idx else 0,
                    type="new_grad" if classify_type(title) == "new_grad" else "internship",
                    degrees=norm_degrees([], title),
                )
            )
    return out


def fetch_markdown_table(cfg: dict, client: httpx.Client) -> list[Listing]:
    resp = client.get(cfg["url"])
    resp.raise_for_status()
    return parse_markdown_table(resp.text, cfg["id"], cfg["columns"])
