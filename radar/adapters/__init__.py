"""Source adapters. Each takes its sources.yaml entry and returns Listings.

Adding a new kind of source means writing one function here and registering it in ADAPTERS.
"""

from __future__ import annotations

from typing import Callable

import httpx

from ..models import Listing
from .json_feed import fetch_json_feed
from .markdown_table import fetch_markdown_table
from .simplify_json import fetch_simplify_json

Adapter = Callable[[dict, httpx.Client], list[Listing]]

ADAPTERS: dict[str, Adapter] = {
    "simplify_json": fetch_simplify_json,
    "markdown_table": fetch_markdown_table,
    "json_feed": fetch_json_feed,
}
