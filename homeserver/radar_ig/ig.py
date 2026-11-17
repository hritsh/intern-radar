"""Instagram access through instagrapi (Instagram's private mobile API)."""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from instagrapi import Client
from instagrapi.exceptions import LoginRequired

from .config import Config

log = logging.getLogger("radar_ig.ig")


@dataclass
class StoryItem:
    pk: str
    taken_at: int
    media_type: int  # 1 photo, 2 video
    links: list[str]
    media: list[Path]


def unwrap_link(url: str) -> str:
    """Link stickers come wrapped as l.instagram.com/?u=<real url>."""
    parts = urlsplit(url)
    if parts.netloc.endswith("l.instagram.com"):
        target = parse_qs(parts.query).get("u")
        if target:
            return target[0]
    return url


class Instagram:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.cl = Client()
        # instagrapi sleeps a random 1-3s between its own requests, like a person tapping around.
        self.cl.delay_range = [1, 3]
        self.target_id: str | None = None

    def login(self) -> None:
        cfg = self.cfg
        if cfg.session_path.exists():
            self.cl.load_settings(cfg.session_path)
        try:
            if cfg.ig_sessionid and not cfg.session_path.exists():
                self.cl.login_by_sessionid(cfg.ig_sessionid)
            elif cfg.ig_username and cfg.ig_password:
                # Reuses the saved session's device and cookies instead of a fresh login.
                self.cl.login(cfg.ig_username, cfg.ig_password)
            else:
                self.cl.get_timeline_feed()  # checks the saved session is still valid
        except LoginRequired:
            if not (cfg.ig_username and cfg.ig_password):
                raise
            log.warning("saved session expired, logging in again")
            old = self.cl.get_settings()
            self.cl.set_settings({})
            self.cl.set_uuids(old.get("uuids", {}))
            self.cl.login(cfg.ig_username, cfg.ig_password)
        cfg.session_path.parent.mkdir(parents=True, exist_ok=True)
        self.cl.dump_settings(cfg.session_path)
        log.info("logged in to Instagram")

    def stories(self) -> list:
        if self.target_id is None:
            self.target_id = self.cl.user_id_from_username(self.cfg.ig_target)
        return self.cl.user_stories(self.target_id)

    def download(self, story) -> StoryItem:
        media_dir = self.cfg.media_dir
        media_dir.mkdir(parents=True, exist_ok=True)
        pk = str(story.pk)
        links = [unwrap_link(str(l.webUri)) for l in (story.links or []) if l.webUri]
        for sticker in story.stickers or []:
            url = getattr(getattr(sticker, "story_link", None), "url", None)
            if url:
                links.append(unwrap_link(str(url)))
        path = self.cl.story_download(story.pk, filename=pk, folder=media_dir)
        media = [path] if story.media_type == 1 else self._frames(path)
        return StoryItem(
            pk=pk,
            taken_at=int(story.taken_at.timestamp()),
            media_type=story.media_type,
            links=list(dict.fromkeys(links)),
            media=media,
        )

    def _frames(self, video: Path, count: int = 4) -> list[Path]:
        """A few stills spread across a video story; the job text is usually on screen throughout."""
        out = video.with_suffix("")
        duration = 15.0
        try:
            probe = subprocess.run(
                [self.cfg.ffmpeg.replace("ffmpeg", "ffprobe"), "-v", "error", "-show_entries", "format=duration",
                 "-of", "default=nw=1:nk=1", str(video)],
                capture_output=True, text=True, timeout=30,
            )
            duration = float(probe.stdout.strip() or duration)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        frames = []
        for i in range(count):
            t = duration * (i + 0.5) / count
            frame = Path(f"{out}-f{i}.jpg")
            subprocess.run(
                [self.cfg.ffmpeg, "-y", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(video),
                 "-frames:v", "1", "-vf", "scale='min(1080,iw)':-2", str(frame)],
                check=False, timeout=60,
            )
            if frame.exists():
                frames.append(frame)
        return frames
