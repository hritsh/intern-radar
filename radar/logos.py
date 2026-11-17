"""Find each company's own domain, so the dashboard can show its favicon as a logo.

The apply link's host works when the company runs its own careers site (careers.sig.com ->
sig.com). Most links point to an ATS (Greenhouse, Workday, …) instead, so those companies are
looked up by name in Clearbit's free autocomplete API. Results are cached across builds.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import httpx

from .normalize import norm_company

log = logging.getLogger("radar.logos")

# Hosts that belong to an ATS, job board or link service, never to the hiring company.
_NOT_COMPANY = (
    "myworkdayjobs.com", "myworkdaysite.com", "greenhouse.io", "ashbyhq.com", "lever.co", "oraclecloud.com",
    "icims.com", "smartrecruiters.com", "workable.com", "eightfold.ai", "jobvite.com", "taleo.net",
    "successfactors.com", "successfactors.eu", "ultipro.com", "ukg.net", "paylocity.com", "adp.com",
    "bamboohr.com", "recruitee.com", "breezy.hr", "applytojob.com", "jazzhr.com", "rippling.com", "dover.com",
    "wellfound.com", "ycombinator.com", "workatastartup.com", "simplify.jobs", "linkedin.com", "indeed.com",
    "google.com", "vansh.nyc", "csod.com", "brassring.com", "avature.net", "teamtailor.com", "pinpointhq.com",
    "gem.com", "join.com", "personio.de", "personio.com", "notion.site", "hire.trakstar.com", "jobs.gem.com",
    "careers-page.com", "zohorecruit.com", "phenompeople.com", "instagram.com", "forms.gle", "typeform.com",
    "github.com", "governmentjobs.com", "usajobs.gov", "handshake.com", "joinhandshake.com", "fountain.com",
)
# Second-level labels under which the registrable domain has three parts (bbc.co.uk).
_SLD = {"co", "com", "ac", "org", "gov", "net", "edu"}

LOOKUP_URL = "https://autocomplete.clearbit.com/v1/companies/suggest"


def registrable(host: str) -> str:
    parts = host.lower().removeprefix("www.").split(".")
    if len(parts) >= 3 and parts[-2] in _SLD and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def domain_from_urls(urls: list[str]) -> str:
    for url in urls:
        host = urlsplit(url).netloc.lower()
        if host and not any(host == h or host.endswith("." + h) for h in _NOT_COMPANY):
            return registrable(host)
    return ""


def _lookup(client: httpx.Client, company: str) -> str:
    try:
        r = client.get(LOOKUP_URL, params={"query": company}, timeout=10)
        r.raise_for_status()
        hits = r.json()
    except (httpx.HTTPError, ValueError):
        return ""
    want = norm_company(company)
    exact = [h for h in hits if norm_company(h.get("name", "")) == want]
    # Only trust a non-exact hit when nothing matches by name: "Jane Street Quilts" is not Jane Street.
    pick = exact[0] if exact else (hits[0] if len(hits) == 1 else None)
    return (pick or {}).get("domain", "") or ""


def assign_domains(jobs: list[dict], cache: dict[str, str], client: httpx.Client) -> None:
    """Set job["domain"]; `cache` maps normalized company name to domain ("" = not found)."""
    by_company: dict[str, list[dict]] = {}
    for job in jobs:
        by_company.setdefault(norm_company(job["company"]), []).append(job)

    todo = []
    for key, group in by_company.items():
        if key in cache:
            continue
        found = domain_from_urls([s[1] for j in group for s in j["sources"]])
        if found:
            cache[key] = found
        else:
            todo.append((key, group[0]["company"]))

    with ThreadPoolExecutor(8) as pool:
        for (key, _), domain in zip(todo, pool.map(lambda kc: _lookup(client, kc[1]), todo)):
            cache[key] = domain
    log.info("looked up %d company domains (%d cached)", len(todo), len(cache))

    for key, group in by_company.items():
        for job in group:
            job["domain"] = cache.get(key, "")
