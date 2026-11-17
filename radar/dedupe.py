"""Cluster listings from different sources that describe the same job."""

from __future__ import annotations

import hashlib
from collections import defaultdict

from rapidfuzz import fuzz

from .models import Listing
from .normalize import ats_key, canon_url, norm_company, norm_location, norm_title, seasons_of, stricter

FUZZY_THRESHOLD = 90


class _UnionFind:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, i: int) -> int:
        while self.parent[i] != i:
            self.parent[i] = self.parent[self.parent[i]]
            i = self.parent[i]
        return i

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def _compatible(a: Listing, b: Listing) -> bool:
    """Same role text can still be a different posting if the terms differ (Summer vs Fall)."""
    sa, sb = seasons_of(a.terms, a.title), seasons_of(b.terms, b.title)
    return not sa or not sb or bool(sa & sb)


def _loc_overlap(a: Listing, b: Listing) -> bool:
    la = {w for l in a.locations for w in norm_location(l).split() if len(w) > 2}
    lb = {w for l in b.locations for w in norm_location(l).split() if len(w) > 2}
    return bool(la & lb)


def cluster(listings: list[Listing]) -> list[list[Listing]]:
    uf = _UnionFind(len(listings))
    companies = [norm_company(l.company) for l in listings]
    titles = [norm_title(l.title) for l in listings]

    # Pass 1: the same ATS posting or canonical URL is the same job, even within one source.
    by_url: dict[str, int] = {}
    for i, l in enumerate(listings):
        for k in filter(None, (ats_key(l.url), canon_url(l.url))):
            if k in by_url:
                uf.union(by_url[k], i)
            else:
                by_url[k] = i

    # Pass 2: same company and a near-identical title, across sources only. A source listing
    # the same title twice means two real postings (other locations or terms), so a cluster
    # may never hold two of one source's postings; otherwise a single cross-source match
    # would chain them together. Best-scoring pairs merge first so each finds its closest twin.
    by_company: dict[str, list[int]] = defaultdict(list)
    for i, c in enumerate(companies):
        by_company[c].append(i)

    pairs: list[tuple[float, int, int]] = []
    for idxs in by_company.values():
        for x, i in enumerate(idxs):
            for j in idxs[x + 1 :]:
                a, b = listings[i], listings[j]
                if a.source == b.source or not _compatible(a, b):
                    continue
                score = 100.0 if titles[i] == titles[j] else fuzz.token_sort_ratio(titles[i], titles[j])
                if score < FUZZY_THRESHOLD:
                    continue
                if _loc_overlap(a, b):
                    score += 10
                pairs.append((score, i, j))
    pairs.sort(key=lambda p: -p[0])

    sources_in: dict[int, set[str]] = defaultdict(set)
    for i, l in enumerate(listings):
        sources_in[uf.find(i)].add(l.source)
    for _, i, j in pairs:
        ri, rj = uf.find(i), uf.find(j)
        if ri == rj or sources_in[ri] & sources_in[rj]:
            continue
        uf.union(ri, rj)
        sources_in[uf.find(ri)] = sources_in.pop(ri) | sources_in.pop(rj)

    groups: dict[int, list[Listing]] = defaultdict(list)
    for i, l in enumerate(listings):
        groups[uf.find(i)].append(l)
    return list(groups.values())


def cluster_id(members: list[Listing]) -> str:
    # The smallest member hash keeps an id stable as other sources join the cluster later.
    return min(hashlib.sha1(m.key.encode()).hexdigest()[:12] for m in members)


def merge(members: list[Listing], priority: list[str], first_seen: dict[str, int], now: int) -> dict:
    """Collapse a cluster into one job, preferring fields from higher-priority sources."""
    rank = {s: i for i, s in enumerate(priority)}
    ordered = sorted(members, key=lambda m: rank.get(m.source, len(rank)))
    best = ordered[0]

    locations, seen_locs = [], set()
    for m in ordered:
        for loc in m.locations:
            n = norm_location(loc)
            if n and n not in seen_locs:
                seen_locs.add(n)
                locations.append(loc)

    terms = sorted({t for m in members for t in m.terms if t and t != "N/A"})
    dates = [m.date_posted for m in members if m.date_posted]
    seen = [first_seen.get(m.key, now) for m in members]
    types = {m.type for m in members}
    sponsorship = stricter(*(m.sponsorship for m in members))
    # A shortlink (e.g. go.vansh.nyc) is worse than a direct ATS link from another source.
    url = next((m.url for m in ordered if ats_key(m.url)), best.url)

    return {
        "id": cluster_id(members),
        "company": best.company,
        "title": best.title,
        "url": url,
        "locations": locations,
        "terms": terms,
        "category": next((m.category for m in ordered if m.category not in ("", "Other")), "Other"),
        "sponsorship": sponsorship,
        # Sources that list degrees can disagree; the narrowest list is the safest to show.
        "degrees": min((m.degrees for m in members if m.degrees), key=len, default=[]),
        "type": "internship" if "internship" in types else ("new_grad" if "new_grad" in types else "unknown"),
        "date_posted": min(dates) if dates else 0,
        "first_seen": min(seen),
        "sources": [[m.source, m.url] for m in ordered],
    }


def dedupe(listings: list[Listing], priority: list[str], first_seen: dict[str, int], now: int) -> list[dict]:
    jobs = [merge(group, priority, first_seen, now) for group in cluster(listings)]
    jobs.sort(key=lambda j: (j["date_posted"] or j["first_seen"]), reverse=True)
    return jobs


def find_match(listing: Listing, jobs: list[dict]) -> str:
    """Id of the built job that this listing duplicates, or "" (used for live feed items)."""
    company = norm_company(listing.company)
    title = norm_title(listing.title)
    keys = set(filter(None, (ats_key(listing.url), canon_url(listing.url))))
    best, best_score = "", 0.0
    for job in jobs:
        if keys and any(k in keys for _, url in job["sources"] for k in (ats_key(url), canon_url(url)) if k):
            return job["id"]
        if norm_company(job["company"]) != company:
            continue
        other = Listing(source="", source_id="", company=job["company"], title=job["title"], url="", terms=job["terms"])
        if not _compatible(listing, other):
            continue
        score = fuzz.token_sort_ratio(title, norm_title(job["title"]))
        if score >= FUZZY_THRESHOLD and score > best_score:
            best, best_score = job["id"], score
    return best
