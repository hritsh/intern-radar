"""The listings.json format used by SimplifyJobs and its forks (vanshb03 etc.)."""

from __future__ import annotations

import httpx

from ..models import Listing
from ..normalize import classify_type, norm_category, norm_degrees, norm_sponsorship, restriction_from_text, stricter


def parse_simplify_json(data: list[dict], source: str) -> list[Listing]:
    out = []
    for x in data:
        if not x.get("active") or not x.get("is_visible", True):
            continue
        terms = x.get("terms") or ([x["season"]] if x.get("season") else [])
        title = x.get("title", "")
        out.append(
            Listing(
                source=source,
                source_id=str(x["id"]),
                company=x.get("company_name", "").strip(),
                title=title.strip(),
                url=x.get("url", ""),
                locations=x.get("locations") or [],
                terms=[t for t in terms if t and t != "N/A"],
                category=norm_category(x.get("category", ""), title),
                sponsorship=stricter(norm_sponsorship(x.get("sponsorship", "")), restriction_from_text(title)),
                date_posted=int(x.get("date_posted") or 0),
                # These repos are internship-only, so only the title can say otherwise.
                type="new_grad" if classify_type(title) == "new_grad" else "internship",
                degrees=norm_degrees(x.get("degrees") or [], title),
            )
        )
    return out


def fetch_simplify_json(cfg: dict, client: httpx.Client) -> list[Listing]:
    resp = client.get(cfg["url"])
    resp.raise_for_status()
    return parse_simplify_json(resp.json(), cfg["id"])
