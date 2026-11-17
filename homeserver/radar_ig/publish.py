"""Publish instagram.json to the repo's data branch and tell the build to pick it up."""

from __future__ import annotations

import base64
import json
import logging
import time
from urllib.parse import quote_plus

import httpx

from radar.dedupe import find_match
from radar.models import Listing
from radar.normalize import norm_category, norm_degrees, restriction_from_text, stricter

from .config import Config
from .store import Store

log = logging.getLogger("radar_ig.publish")

API = "https://api.github.com"


def to_listing(job: dict, taken_at: int, source: str) -> Listing:
    url = job["url"] or (
        # No apply link in the story: a search is the next best thing.
        "https://www.google.com/search?q=" + quote_plus(f"{job['company']} {job['title']} apply")
    )
    return Listing(
        source=source,
        source_id=job["id"],
        company=job["company"],
        title=job["title"],
        url=url,
        locations=job["locations"],
        terms=job["terms"],
        category=norm_category("", job["title"]),
        sponsorship=stricter(job.get("sponsorship", "unknown"), restriction_from_text(job["title"])),
        date_posted=taken_at,
        type=job["type"],
        degrees=norm_degrees(job.get("degrees", []), job["title"]),
    )


class Publisher:
    def __init__(self, cfg: Config, store: Store):
        self.cfg = cfg
        self.store = store
        self.http = httpx.Client(
            timeout=30,
            headers={
                "Authorization": f"Bearer {cfg.github_token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        self._jobs: list[dict] = []
        self._jobs_at = 0.0

    def built_jobs(self) -> list[dict]:
        """The deployed jobs.json, refreshed at most every 15 minutes."""
        if self.cfg.jobs_url and time.time() - self._jobs_at > 900:
            try:
                r = httpx.get(self.cfg.jobs_url, timeout=60)
                r.raise_for_status()
                # Built jobs that came from this feed must not count as a match for themselves.
                self._jobs = [
                    j for j in r.json()["jobs"] if any(s[0] != self.cfg.ig_target for s in j["sources"])
                ]
                self._jobs_at = time.time()
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.warning("could not load jobs.json: %s", e)
        return self._jobs

    def match(self, job: dict, taken_at: int) -> str:
        return find_match(to_listing(job, taken_at, self.cfg.ig_target), self.built_jobs())

    def feed(self) -> dict:
        since = int(time.time()) - self.cfg.feed_days * 86400
        items = []
        for job in self.store.published_since(since):
            d = to_listing(job, job["taken_at"], self.cfg.ig_target).to_dict()
            d["match_id"] = job["match_id"]
            if job["deadline"]:
                d["deadline"] = job["deadline"]
            items.append(d)
        return {"updated_at": int(time.time()), "jobs": items}

    def publish(self) -> None:
        if not (self.cfg.github_token and self.cfg.github_repo):
            log.warning("GITHUB_TOKEN / GITHUB_REPO not set; not publishing")
            return
        body = json.dumps(self.feed(), indent=1).encode()
        repo, branch, path = self.cfg.github_repo, self.cfg.data_branch, self.cfg.feed_path
        self._ensure_branch()

        url = f"{API}/repos/{repo}/contents/{path}"
        for attempt in range(3):
            r = self.http.get(url, params={"ref": branch})
            sha = r.json().get("sha") if r.status_code == 200 else None
            if sha and base64.b64decode(r.json().get("content", "")) == body:
                return
            payload = {"message": "Update Instagram feed", "content": base64.b64encode(body).decode(), "branch": branch}
            if sha:
                payload["sha"] = sha
            r = self.http.put(url, json=payload)
            if r.status_code in (200, 201):
                break
            if r.status_code == 409 and attempt < 2:  # someone else updated the file first
                continue
            r.raise_for_status()
        log.info("published %s", path)

        # Rebuild jobs.json now so the new items get merged and deduped server-side too.
        r = self.http.post(f"{API}/repos/{repo}/dispatches", json={"event_type": "feed-updated"})
        if r.status_code >= 300:
            log.warning("repository_dispatch failed: %s %s", r.status_code, r.text[:200])

    def _ensure_branch(self) -> None:
        repo, branch = self.cfg.github_repo, self.cfg.data_branch
        r = self.http.get(f"{API}/repos/{repo}/git/ref/heads/{branch}")
        if r.status_code == 200:
            return
        # An orphan branch: a single commit with only the feed, unrelated to main's history.
        empty_tree = self.http.post(f"{API}/repos/{repo}/git/trees", json={"tree": [
            {"path": "README.md", "mode": "100644", "type": "blob",
             "content": "Data published by the home server. Do not edit by hand.\n"},
        ]})
        empty_tree.raise_for_status()
        commit = self.http.post(f"{API}/repos/{repo}/git/commits", json={
            "message": "Start data branch", "tree": empty_tree.json()["sha"], "parents": [],
        })
        commit.raise_for_status()
        self.http.post(f"{API}/repos/{repo}/git/refs", json={
            "ref": f"refs/heads/{branch}", "sha": commit.json()["sha"],
        }).raise_for_status()
        log.info("created branch %s", branch)


def notify(cfg: Config, title: str, message: str, url: str = "", priority: int = 3) -> None:
    if not cfg.ntfy_topic:
        return
    # JSON publishing keeps non-ASCII titles intact, which HTTP headers would not.
    body = {"topic": cfg.ntfy_topic, "title": title, "message": message, "priority": priority, "tags": ["briefcase"]}
    if url:
        body["click"] = url
    try:
        httpx.post(cfg.ntfy_server, json=body, timeout=15)
    except httpx.HTTPError as e:
        log.warning("ntfy failed: %s", e)
