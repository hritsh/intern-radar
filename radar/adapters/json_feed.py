"""A plain JSON feed of Listing dicts, as the home server publishes for Instagram.

Shape: {"updated_at": <epoch>, "jobs": [Listing.to_dict(), ...]}
"""

from __future__ import annotations

import dataclasses

import httpx

from ..models import Listing

_FIELDS = {f.name for f in dataclasses.fields(Listing)}


def parse_json_feed(data: dict, source: str) -> list[Listing]:
    out = []
    for x in data.get("jobs", []):
        item = {k: v for k, v in x.items() if k in _FIELDS}
        item["source"] = source
        out.append(Listing(**item))
    return out


def fetch_json_feed(cfg: dict, client: httpx.Client) -> list[Listing]:
    resp = client.get(cfg["url"])
    if resp.status_code == 404:
        # The home server has not published anything yet.
        return []
    resp.raise_for_status()
    return parse_json_feed(resp.json(), cfg["id"])
