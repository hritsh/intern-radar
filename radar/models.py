from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Listing:
    """One posting as a single source reports it, before dedupe."""

    source: str
    source_id: str
    company: str
    title: str
    url: str
    locations: list[str] = field(default_factory=list)
    terms: list[str] = field(default_factory=list)
    category: str = ""
    # yes | no | citizen | unknown
    sponsorship: str = "unknown"
    # epoch seconds, 0 when the source has no date
    date_posted: int = 0
    # internship | new_grad | unknown
    type: str = "internship"
    degrees: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.source}:{self.source_id}"

    def to_dict(self) -> dict:
        return asdict(self)
