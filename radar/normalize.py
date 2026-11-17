"""Canonical forms used to decide whether two listings are the same job."""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SEASONS = ("summer", "fall", "winter", "spring")

_COMPANY_SUFFIXES = re.compile(
    r"\b(inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|gmbh|ag|sa|lp|llp|holdings|group)\b\.?",
)
_COMPANY_ALIASES = {
    "facebook": "meta",
    "meta platforms": "meta",
    "alphabet": "google",
    "amazon web services": "amazon",
    "aws": "amazon",
    "jpmorgan chase": "jpmorgan",
    "jp morgan": "jpmorgan",
    "jpmorganchase": "jpmorgan",
    "the d e shaw group": "d e shaw",
    "de shaw": "d e shaw",
}

# Query params that only track where the click came from.
_TRACKING_PARAMS = {
    "source", "src", "ref", "referrer", "gh_src", "lever-source", "lever-origin",
    "iis", "iisn", "jobboard", "codes", "mode", "utm", "fbclid", "gclid", "s",
    "sid", "trk", "trackingid", "jobpipeline", "jobsource", "medium",
}


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _squash(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def norm_company(name: str) -> str:
    s = _squash(_ascii(name).replace("&", " and "))
    s = re.sub(r"^the ", "", s)
    s = _squash(_COMPANY_SUFFIXES.sub(" ", s))
    return _COMPANY_ALIASES.get(s, s)


def norm_title(title: str) -> str:
    s = _ascii(title).lower()
    # "(Summer 2027)", "- Fall 2026", "2027 Summer" and bare years carry the term, not the role.
    s = re.sub(r"\b(?:%s)\s*'?\d{2,4}\b" % "|".join(SEASONS), " ", s)
    s = re.sub(r"\b\d{4}\s*(?:%s)\b" % "|".join(SEASONS), " ", s)
    s = re.sub(r"\b20\d{2}\b", " ", s)
    s = re.sub(r"\binternships?\b", "intern", s)
    s = re.sub(r"\bco[\s-]?ops?\b", "coop", s)
    s = re.sub(r"\bsoftware engineering\b", "software engineer", s)
    s = re.sub(r"\bswe\b", "software engineer", s)
    s = re.sub(r"\bml\b", "machine learning", s)
    s = re.sub(r"\bai\b", "artificial intelligence", s)
    return _squash(s)


def seasons_of(terms: list[str], title: str = "") -> set[str]:
    text = " ".join(terms + [title]).lower()
    return {s for s in SEASONS if s in text}


def canon_url(url: str) -> str:
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return url.strip()
    host = parts.netloc.lower().removeprefix("www.")
    path = re.sub(r"/(apply|application|applications)/?$", "", parts.path)
    path = path.rstrip("/")
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=False)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    ]
    return urlunsplit(("https", host, path, urlencode(sorted(query)), ""))


_ATS_PATTERNS = [
    ("greenhouse", re.compile(r"greenhouse\.io/(?:embed/job_app\?.*?for=)?([\w-]+)/jobs/(\d+)")),
    ("greenhouse", re.compile(r"[?&]gh_jid=(\d+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([\w.-]+)/([0-9a-f-]{36})")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)/([0-9a-f-]{36})")),
    ("rippling", re.compile(r"ats\.rippling\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)/jobs/([0-9a-f-]{36})")),
    ("workday", re.compile(r"([\w-]+)\.wd\d+\.myworkdayjobs\.com/.*?_((?:JR|R|REQ)?-?\d{4,}(?:-\d+)?)(?:[/?]|$)", re.I)),
    ("smartrecruiters", re.compile(r"smartrecruiters\.com/([\w-]+)/(\d{6,})")),
    ("icims", re.compile(r"([\w-]+)\.icims\.com/jobs/(\d+)")),
    ("workable", re.compile(r"apply\.workable\.com/([\w-]+)/j/([0-9A-F]+)", re.I)),
]


def ats_key(url: str) -> str:
    """A stable id for the posting on its ATS, independent of tracking junk."""
    for ats, pat in _ATS_PATTERNS:
        m = pat.search(url or "")
        if m:
            return f"{ats}:" + ":".join(g.lower() for g in m.groups())
    return ""


_NEW_GRAD = re.compile(
    r"\b(new\s*grad(uate)?s?|entry[\s-]level|early\s+career|university\s+grad(uate)?|"
    r"full[\s-]time|graduate\s+program|class\s+of\s+20\d\d|20\d\d\s+grad(uate)?s?|"
    r"rotational\s+program|analyst\s+program|associate\s+program)\b",
    re.I,
)
_INTERN = re.compile(r"\b(intern(ship)?s?|co[\s-]?ops?|summer\s+(analyst|associate|scholar)|apprentice(ship)?)\b", re.I)


def classify_type(*texts: str) -> str:
    text = " ".join(t for t in texts if t)
    intern = bool(_INTERN.search(text))
    grad = bool(_NEW_GRAD.search(text))
    if intern and not grad:
        return "internship"
    if grad and not intern:
        return "new_grad"
    return "unknown"


_CATEGORY_RULES = [
    ("Quant", re.compile(r"\b(quant|quantitative|trading|trader)\b", re.I)),
    ("Product", re.compile(r"\b(product\s+(manager|management)|apm|\bpm\b)", re.I)),
    ("Hardware", re.compile(r"\b(hardware|fpga|asic|embedded|firmware|electrical|silicon|vlsi|rf)\b", re.I)),
    ("AI/ML/Data", re.compile(r"\b(machine\s+learning|ml|ai|data|research\s+scientist|analytics)\b", re.I)),
    ("Software", re.compile(r"\b(software|swe|developer|engineer|backend|frontend|full[\s-]?stack|infrastructure)\b", re.I)),
]

_CATEGORY_ALIASES = {
    "software engineering": "Software",
    "software": "Software",
    "data science, ai & machine learning": "AI/ML/Data",
    "ai/ml/data": "AI/ML/Data",
    "product management": "Product",
    "product": "Product",
    "quantitative finance": "Quant",
    "quant": "Quant",
    "hardware engineering": "Hardware",
    "hardware": "Hardware",
}


def norm_category(category: str, title: str) -> str:
    if category:
        alias = _CATEGORY_ALIASES.get(category.strip().lower())
        if alias:
            return alias
    for name, pat in _CATEGORY_RULES:
        if pat.search(title):
            return name
    return category.strip() or "Other"


def norm_sponsorship(value: str) -> str:
    v = (value or "").lower()
    if "citizen" in v:
        return "citizen"
    if "does not" in v or "no sponsorship" in v or v == "no":
        return "no"
    if "offers" in v or v == "yes":
        return "yes"
    return "unknown"


def norm_location(loc: str) -> str:
    return _squash(_ascii(loc))
