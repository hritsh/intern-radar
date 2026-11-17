from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

HERE = Path(__file__).resolve().parent.parent
load_dotenv(HERE / ".env")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Config:
    # Instagram. A burner account: scraping is against Instagram's terms and may get it banned.
    ig_target: str = field(default_factory=lambda: _env("IG_TARGET", "zero2sudo"))
    ig_username: str = field(default_factory=lambda: _env("IG_USERNAME"))
    ig_password: str = field(default_factory=lambda: _env("IG_PASSWORD"))
    # The `sessionid` cookie from a browser logged in as the burner; avoids password logins.
    ig_sessionid: str = field(default_factory=lambda: _env("IG_SESSIONID"))

    poll_min_minutes: float = field(default_factory=lambda: float(_env("POLL_MIN_MINUTES", "6")))
    poll_max_minutes: float = field(default_factory=lambda: float(_env("POLL_MAX_MINUTES", "12")))
    # Local hours (start-end) when polling slows to once every QUIET_MINUTES.
    quiet_hours: str = field(default_factory=lambda: _env("QUIET_HOURS", "2-7"))
    quiet_minutes: float = field(default_factory=lambda: float(_env("QUIET_MINUTES", "45")))

    openrouter_key: str = field(default_factory=lambda: _env("OPENROUTER_API_KEY"))
    model: str = field(default_factory=lambda: _env("RADAR_MODEL", "nvidia/nemotron-3.5-super-vl:free"))
    # Extractions below this confidence wait in the admin page for a manual approve.
    auto_publish_confidence: float = field(default_factory=lambda: float(_env("AUTO_PUBLISH_CONFIDENCE", "0.75")))

    github_token: str = field(default_factory=lambda: _env("GITHUB_TOKEN"))
    github_repo: str = field(default_factory=lambda: _env("GITHUB_REPO"))  # owner/name
    data_branch: str = field(default_factory=lambda: _env("DATA_BRANCH", "data"))
    feed_path: str = field(default_factory=lambda: _env("FEED_PATH", "instagram.json"))
    feed_days: int = field(default_factory=lambda: int(_env("FEED_DAYS", "60")))
    # The deployed jobs.json, used to tag Instagram posts that duplicate a GitHub listing.
    jobs_url: str = field(default_factory=lambda: _env("JOBS_URL"))

    ntfy_topic: str = field(default_factory=lambda: _env("NTFY_TOPIC"))
    ntfy_server: str = field(default_factory=lambda: _env("NTFY_SERVER", "https://ntfy.sh"))
    # Which job types trigger a phone notification.
    notify_types: tuple[str, ...] = field(
        default_factory=lambda: tuple(t.strip() for t in _env("NOTIFY_TYPES", "internship").split(",") if t.strip())
    )

    admin_host: str = field(default_factory=lambda: _env("ADMIN_HOST", "127.0.0.1"))
    admin_port: int = field(default_factory=lambda: int(_env("ADMIN_PORT", "8787")))

    ffmpeg: str = field(default_factory=lambda: _env("FFMPEG", "ffmpeg"))
    var_dir: Path = field(default_factory=lambda: Path(_env("VAR_DIR", str(HERE / "var"))))

    @property
    def db_path(self) -> Path:
        return self.var_dir / "radar.sqlite3"

    @property
    def media_dir(self) -> Path:
        return self.var_dir / "media"

    @property
    def session_path(self) -> Path:
        return self.var_dir / "ig_session.json"

    def in_quiet_hours(self, hour: int) -> bool:
        try:
            start, end = (int(x) for x in self.quiet_hours.split("-"))
        except ValueError:
            return False
        return start <= hour < end if start <= end else hour >= start or hour < end
