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


# Role categories from the title, first match wins, so the specific ones come first:
# "ML Infrastructure Intern" is AI/ML, "Security Software Engineer" is Security.
_CATEGORY_RULES = [
    ("Quant", r"quant(itative)?|trading|trader|market\s+making"),
    ("AI/ML", r"machine\s+learning|\bml\b|\bai\b|artificial\s+intelligence|deep\s+learning|computer\s+vision|"
              r"\bnlp\b|\bllms?\b|gen\s*ai|perception|reinforcement\s+learning|applied\s+scien"),
    ("Research", r"research(er)?\b"),
    ("Data", r"data|analytics|business\s+intelligence|\bbi\b"),
    ("Security", r"security|cyber|infosec|offensive|red\s+team|penetration|vulnerab|detection\s+engineer|insider\s+risk"),
    ("Embedded", r"embedded|firmware|robotics\s+software|autonomy\s+software"),
    ("Hardware", r"hardware|asic|fpga|silicon|vlsi|\brf\b|electrical|analog|circuit|physical\s+design|"
                 r"\bchip\b|semiconductor|soc\b|verification\s+engineer|design\s+verification"),
    ("Systems/Infra", r"systems?\b|infrastructure|\binfra\b|platform|devops|\bsre\b|site\s+reliability|cloud|"
                      r"distributed|kernel|operating\s+systems?|network(ing)?|performance|compiler|storage|"
                      r"database|low[\s-]latency|\bhpc\b|gpu"),
    ("Mobile", r"\bios\b|android|mobile"),
    ("Product", r"product\s+(manager|management|owner)|\bapm\b|\bpm\b|program\s+manag"),
    ("Design", r"designer|\bux\b|\bui\b|user\s+experience"),
    ("SWE", r"software|\bswe\b|developer|back[\s-]?end|front[\s-]?end|full[\s-]?stack|\bweb\b|programmer|"
            r"forward\s+deployed|application\s+(engineer|develop)|\bsdet\b|quality\s+(assurance|engineer)|\bqa\b|"
            r"test\s+automation|computer\s+science"),
    ("IT", r"\bit\b|information\s+(technology|management|systems)|help\s*desk|technical\s+support|informatics|"
           r"\berp\b|technology\s+(intern|analyst|consult)|tech\s+consult|digital\s+transformation"),
    ("Other Engineering", r"mechanical|civil|chemical|manufacturing|aerospace|industrial|structural|materials"),
]
_CATEGORY_RULES = [(name, re.compile(pat, re.I)) for name, pat in _CATEGORY_RULES]

# A source's own category, used when the title alone says nothing ("Engineering Intern").
_CATEGORY_ALIASES = {
    "software engineering": "SWE",
    "software": "SWE",
    "data science, ai & machine learning": "AI/ML",
    "ai/ml/data": "AI/ML",
    "product management": "Product",
    "product": "Product",
    "quantitative finance": "Quant",
    "quant": "Quant",
    "hardware engineering": "Hardware",
    "hardware": "Hardware",
}


def norm_category(category: str, title: str) -> str:
    for name, pat in _CATEGORY_RULES:
        if pat.search(title):
            return name
    return _CATEGORY_ALIASES.get(category.strip().lower(), "Other")


_DEGREE_RULES = [
    ("PhD", re.compile(r"\bph\.?\s?d\b|doctoral|doctorate", re.I)),
    ("Master's", re.compile(r"master'?s|\bm\.?s\.?c?\b(?!\s*office)|\bmba\b|\bmeng\b|graduate\s+student", re.I)),
    ("Bachelor's", re.compile(r"bachelor'?s|\bb\.?s\.?\b|\bba\b|undergrad(uate)?", re.I)),
]
_DEGREE_ALIASES = {"mba": "Master's", "associate's": "Bachelor's"}


def norm_degrees(degrees: list[str], title: str) -> list[str]:
    """Bachelor's / Master's / PhD the posting is open to; empty means it doesn't say."""
    order = ["Bachelor's", "Master's", "PhD"]
    # Anything else a source tags (e.g. "Bootcamp") isn't a degree level we filter on.
    out = {_DEGREE_ALIASES.get(d.lower(), d) for d in degrees if d} & set(order)
    # The title is more specific than the source's tags: "Quant Researcher - PhD" is PhD only.
    from_title = {name for name, pat in _DEGREE_RULES if pat.search(title)}
    return sorted(from_title or out, key=order.index)


_CITIZEN = re.compile(r"u\.?s\.?\s+citizen|citizenship\s+required|security\s+clearance|\bclearance\b|"
                      r"\bts/sci\b|\btop\s+secret\b|\bsecret\s+clearance\b|\bitar\b", re.I)
_NO_SPONSOR = re.compile(r"no\s+(visa\s+)?sponsorship|does\s+not\s+(offer\s+)?sponsor", re.I)


def restriction_from_text(text: str) -> str:
    if _CITIZEN.search(text):
        return "citizen"
    if _NO_SPONSOR.search(text):
        return "no"
    return "unknown"


def norm_sponsorship(value: str) -> str:
    v = (value or "").lower()
    if "citizen" in v:
        return "citizen"
    if "does not" in v or "no sponsorship" in v or v == "no":
        return "no"
    if "offers" in v or v == "yes":
        return "yes"
    return "unknown"


_SPONSOR_RANK = {"citizen": 3, "no": 2, "yes": 1, "unknown": 0}


def stricter(*values: str) -> str:
    """The most restrictive sponsorship status: citizens-only beats no-sponsorship beats unknown."""
    return max(values, key=lambda v: _SPONSOR_RANK.get(v, 0))


def norm_location(loc: str) -> str:
    return _squash(_ascii(loc))
