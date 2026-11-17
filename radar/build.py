"""Fetch every enabled source, dedupe, and write the dashboard's jobs.json.

    python -m radar.build --config sources.yaml --out web/data/jobs.json --state .state
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml

from .adapters import ADAPTERS
from .dedupe import dedupe
from .logos import assign_domains
from .models import Listing

log = logging.getLogger("radar.build")

USER_AGENT = "intern-radar/0.1 (+https://github.com)"


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def resolve_shortlinks(listings: list[Listing], hosts: set[str], cache: dict[str, str], client: httpx.Client) -> None:
    """Swap shortlinks for where they redirect, so URL-based dedupe can see the real ATS link."""
    todo = sorted({l.url for l in listings if urlsplit(l.url).netloc in hosts and l.url not in cache})

    def resolve(url: str) -> tuple[str, str]:
        try:
            r = client.head(url, follow_redirects=True, timeout=10)
            return url, str(r.url)
        except httpx.HTTPError:
            return url, ""

    with ThreadPoolExecutor(16) as pool:
        for url, final in pool.map(resolve, todo):
            if final:
                cache[url] = final
    log.info("resolved %d new shortlinks (%d cached)", len(todo), len(cache))
    for l in listings:
        l.url = cache.get(l.url, l.url)


def build(config: dict, state_dir: Path, now: int) -> dict:
    sources = [s for s in config["sources"] if s.get("enabled", True)]
    first_seen: dict[str, int] = load_json(state_dir / "first_seen.json", {})
    redirects: dict[str, str] = load_json(state_dir / "redirects.json", {})
    domains: dict[str, str] = load_json(state_dir / "domains.json", {})

    listings: list[Listing] = []
    meta = []
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=60, follow_redirects=True) as client:
        for src in sources:
            adapter = ADAPTERS[src["type"]]
            entry = {"id": src["id"], "name": src.get("name", src["id"]), "url": src.get("home", ""), "ok": True}
            if src.get("public_url"):
                # Where the dashboard can fetch this feed between builds.
                entry["feed_url"] = src["public_url"]
            try:
                got = adapter(src, client)
                if src.get("resolve_hosts"):
                    resolve_shortlinks(got, set(src["resolve_hosts"]), redirects, client)
                listings.extend(got)
                entry["count"] = len(got)
            except Exception as e:  # one broken source must not take the dashboard down
                log.exception("source %s failed", src["id"])
                entry.update(ok=False, count=0, error=str(e)[:300])
            meta.append(entry)
            log.info("%s: %s", src["id"], entry.get("count"))

    priority = [s["id"] for s in sources]
    # With no saved state (first run, or the Actions cache expired) everything would look brand
    # new, so fall back to the source's posted date until we have our own observations.
    # Only listings still around are kept, so the state file doesn't grow forever.
    bootstrap = not first_seen
    first_seen = {
        l.key: first_seen.get(l.key, (l.date_posted or now) if bootstrap else now) for l in listings
    }
    jobs = dedupe(listings, priority, first_seen, now)
    with httpx.Client(headers={"User-Agent": USER_AGENT}) as client:
        assign_domains(jobs, domains, client)

    state_dir.mkdir(parents=True, exist_ok=True)
    (state_dir / "first_seen.json").write_text(json.dumps(first_seen))
    (state_dir / "redirects.json").write_text(json.dumps(redirects))
    (state_dir / "domains.json").write_text(json.dumps(domains))

    # The dashboard also polls json_feed sources live and skips items already in this build.
    feed_ids = {
        src["id"]: sorted({l.source_id for l in listings if l.source == src["id"]})
        for src in sources
        if src["type"] == "json_feed"
    }
    return {"generated_at": now, "sources": meta, "feed_ids": feed_ids, "jobs": jobs}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="sources.yaml")
    ap.add_argument("--out", default="web/data/jobs.json")
    ap.add_argument("--state", default=".state")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    config = yaml.safe_load(Path(args.config).read_text())
    result = build(config, Path(args.state), int(time.time()))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, separators=(",", ":")))
    log.info("wrote %d jobs from %d listings to %s", len(result["jobs"]), sum(s["count"] for s in result["sources"]), out)


if __name__ == "__main__":
    main()
