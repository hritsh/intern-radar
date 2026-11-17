"""Poll the target's stories, extract jobs from new ones, publish."""

from __future__ import annotations

import logging
import random
import threading
import time
from datetime import datetime

import httpx
from instagrapi.exceptions import (
    ChallengeRequired,
    FeedbackRequired,
    LoginRequired,
    PleaseWaitFewMinutes,
    RateLimitError,
)

from .config import Config
from .extract import extract
from .ig import Instagram, unwrap_link
from .publish import Publisher, notify
from .store import Store

log = logging.getLogger("radar_ig.poller")


class Poller:
    def __init__(self, cfg: Config, store: Store, publisher: Publisher):
        self.cfg = cfg
        self.store = store
        self.publisher = publisher
        self.ig = Instagram(cfg)
        self.http = httpx.Client()
        self.wake = threading.Event()  # set by the admin page's "poll now"
        self.last_poll = 0
        self.last_error = ""
        self.publish_lock = threading.Lock()

    def process(self, story) -> list[dict]:
        """Download and extract one story; returns the jobs it auto-published."""
        item = self.ig.download(story)
        self.store.add_story(item.pk, item.taken_at, item.media_type, [p.name for p in item.media], item.links)
        return self.extract_story(item.pk)

    def extract_story(self, pk: str) -> list[dict]:
        story = self.store.story(pk)
        images = [self.cfg.media_dir / name for name in story["media"]]
        try:
            result = extract(self.http, self.cfg.openrouter_key, self.cfg.model, images, story["links"])
        except Exception as e:
            log.exception("extraction failed for %s", pk)
            self.store.set_story(pk, status="error", error=str(e)[:500])
            return []

        jobs = [j for j in result.jobs if j.type != "other" and j.company and j.title]
        self.store.delete_jobs(pk)  # re-extracting replaces what an earlier run found
        published = []
        for n, j in enumerate(jobs):
            # A single link sticker on a single-job story is that job's apply link.
            url = unwrap_link(j.url) or (story["links"][0] if len(story["links"]) == 1 and len(jobs) == 1 else "")
            job = {
                "id": f"{pk}-{n}",
                "story_pk": pk,
                "company": j.company.strip(),
                "title": j.title.strip(),
                "url": url,
                "type": j.type,
                "locations": j.locations,
                "terms": j.terms,
                "deadline": j.deadline,
                "degrees": j.degrees,
                "sponsorship": j.sponsorship,
                "confidence": j.confidence,
                "status": "published" if j.confidence >= self.cfg.auto_publish_confidence else "pending",
                "created_at": int(time.time()),
            }
            job["match_id"] = self.publisher.match(job, story["taken_at"])
            self.store.add_job(job)
            if job["status"] == "published":
                published.append(job)
            else:
                notify(self.cfg, "Story needs review", f"{j.company}: {j.title} ({j.confidence:.0%} sure)", priority=2)
        self.store.set_story(pk, status="extracted" if jobs else "not_job", notes=result.notes, error="")
        return published

    def publish(self, new_jobs: list[dict]) -> None:
        with self.publish_lock:
            self.publisher.publish()
        for job in new_jobs:
            if job["type"] not in self.cfg.notify_types:
                continue
            seen = " (also on GitHub lists)" if job["match_id"] else " (not on the GitHub lists yet)"
            notify(self.cfg, f"{job['company']}: {job['title']}", "New on Instagram" + seen,
                   url=job["url"], priority=4)

    def poll_once(self) -> int:
        stories = self.ig.stories()
        self.last_poll = int(time.time())
        new = [s for s in stories if not self.store.has_story(str(s.pk))]
        log.info("%d stories up, %d new", len(stories), len(new))
        published = []
        for story in sorted(new, key=lambda s: s.taken_at):
            published += self.process(story)
        if published:
            self.publish(published)
        return len(new)

    def interval(self) -> float:
        if self.cfg.in_quiet_hours(datetime.now().hour):
            return self.cfg.quiet_minutes * 60
        return random.uniform(self.cfg.poll_min_minutes, self.cfg.poll_max_minutes) * 60

    def run(self) -> None:
        backoff = 0
        logged_in = False
        while True:
            delay = self.interval()
            try:
                if not logged_in:
                    self.ig.login()
                    logged_in = True
                self.poll_once()
                self.last_error = ""
                backoff = 0
            except ChallengeRequired as e:
                # Instagram wants a human to confirm the login. Polling harder makes it worse.
                self._fail("Instagram challenge: log in to the burner in a browser, then run `login` again", e)
                logged_in = False
                delay = 6 * 3600
            except LoginRequired as e:
                self._fail("Instagram session expired", e)
                logged_in = False
                delay = 30 * 60
            except (PleaseWaitFewMinutes, RateLimitError, FeedbackRequired) as e:
                backoff = min(backoff + 1, 5)
                delay = 15 * 60 * 2**backoff
                self._fail(f"Instagram rate limit, backing off {delay // 60:.0f} min", e, notify_user=backoff >= 3)
            except Exception as e:
                backoff = min(backoff + 1, 5)
                delay = max(delay, 5 * 60 * 2**backoff)
                self._fail("Poll failed", e, notify_user=backoff >= 3)
            log.info("next poll in %.1f min", delay / 60)
            self.wake.wait(delay)
            self.wake.clear()

    def _fail(self, what: str, err: Exception, notify_user: bool = True) -> None:
        log.error("%s: %r", what, err)
        self.last_error = f"{what}: {err!r}"[:500]
        if notify_user:
            notify(self.cfg, "Intern Radar poller", self.last_error, priority=4)
