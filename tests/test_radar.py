from radar.adapters.markdown_table import parse_markdown_table
from radar.adapters.simplify_json import parse_simplify_json
from radar.dedupe import cluster, dedupe, find_match
from radar.models import Listing
from radar.normalize import ats_key, canon_url, classify_type, norm_company, norm_title


def L(source, sid, company, title, url="", locations=(), terms=()):
    return Listing(source=source, source_id=sid, company=company, title=title, url=url,
                   locations=list(locations), terms=list(terms))


def test_norm_company():
    assert norm_company("Stripe, Inc.") == norm_company("stripe")
    assert norm_company("Meta Platforms") == "meta"
    assert norm_company("The D. E. Shaw Group") == "d e shaw"


def test_norm_title_drops_term():
    assert norm_title("Software Engineering Intern (Summer 2027)") == norm_title("Software Engineer Internship")
    assert norm_title("SWE Intern - 2027") == "software engineer intern"


def test_canon_url_and_ats_key():
    a = "https://boards.greenhouse.io/stripe/jobs/123456?gh_src=abc&utm_source=x"
    b = "https://job-boards.greenhouse.io/stripe/jobs/123456/"
    assert ats_key(a) == ats_key(b) == "greenhouse:stripe:123456"
    assert canon_url("https://www.x.com/jobs/1/apply?utm_medium=a&id=2") == "https://x.com/jobs/1?id=2"
    assert ats_key("https://citi.wd5.myworkdayjobs.com/2/job/NYC/Tech-Analyst_261004378") == "workday:citi:261004378"


def test_classify_type():
    assert classify_type("Software Engineer Intern") == "internship"
    assert classify_type("Software Engineer, New Grad 2026") == "new_grad"
    assert classify_type("Software Engineer") == "unknown"


def test_cluster_merges_across_sources():
    groups = cluster([
        L("simplify", "1", "Stripe", "Software Engineer Intern", "https://jobs.lever.co/a/1"),
        L("vansh", "2", "Stripe, Inc.", "Software Engineering Intern (Summer 2027)", "https://go.vansh.nyc/x"),
        L("sndsh", "3", "stripe", "Software Engineer Intern", "https://stripe.com/jobs/9"),
    ])
    assert len(groups) == 1


def test_cluster_keeps_terms_apart():
    groups = cluster([
        L("simplify", "1", "Stripe", "Software Engineer Intern", terms=["Summer 2027"]),
        L("vansh", "2", "Stripe", "Software Engineer Intern", terms=["Fall"]),
    ])
    assert len(groups) == 2


def test_cluster_does_not_chain_one_sources_postings():
    # Two real Simplify postings in different cities must not merge through one vansh entry.
    groups = cluster([
        L("simplify", "a", "TikTok", "Software Engineer Intern", "https://t.com/1", ["San Jose, CA"]),
        L("simplify", "b", "TikTok", "Software Engineer Intern", "https://t.com/2", ["Seattle, WA"]),
        L("vansh", "c", "TikTok", "Software Engineer Intern", "https://go.vansh.nyc/q", ["Seattle, WA"]),
    ])
    sizes = sorted(len(g) for g in groups)
    assert sizes == [1, 2]
    pair = next(g for g in groups if len(g) == 2)
    assert {l.source_id for l in pair} == {"b", "c"}


def test_same_url_merges_within_source():
    groups = cluster([
        L("simplify", "a", "X", "Intern A", "https://jobs.lever.co/x/11111111-1111-1111-1111-111111111111"),
        L("simplify", "b", "X", "Intern B", "https://jobs.lever.co/x/11111111-1111-1111-1111-111111111111?lever-source=y"),
    ])
    assert len(groups) == 1


def test_dedupe_merge_fields():
    jobs = dedupe([
        L("vansh", "2", "Stripe", "SWE Intern", "https://go.vansh.nyc/x", ["NYC"]),
        L("simplify", "1", "Stripe", "SWE Intern", "https://jobs.lever.co/a/11111111-1111-1111-1111-111111111111", ["SF", "NYC"]),
    ], ["simplify", "vansh"], {"vansh:2": 100}, now=500)
    assert len(jobs) == 1
    j = jobs[0]
    assert j["sources"][0][0] == "simplify"
    assert j["url"].startswith("https://jobs.lever.co")
    assert j["locations"] == ["SF", "NYC"]
    assert j["first_seen"] == 100


def test_find_match():
    built = dedupe([L("simplify", "1", "Stripe", "Software Engineer Intern", terms=["Summer 2027"])], ["simplify"], {}, 0)
    assert find_match(L("ig", "s1", "Stripe Inc", "Software Engineering Internship"), built) == built[0]["id"]
    assert find_match(L("ig", "s2", "Stripe", "Product Manager Intern"), built) == ""


def test_parse_simplify_json():
    data = [
        {"id": "a", "company_name": "X", "title": "SWE Intern", "url": "u", "active": True, "is_visible": True,
         "terms": ["Summer 2027"], "category": "Software Engineering", "sponsorship": "Does Not Offer Sponsorship",
         "date_posted": 5},
        {"id": "b", "company_name": "Y", "title": "Old", "url": "u", "active": False},
        {"id": "c", "company_name": "Z", "title": "Intern", "url": "u", "active": True, "season": "Summer"},
    ]
    out = parse_simplify_json(data, "simplify")
    assert [l.source_id for l in out] == ["a", "c"]
    assert out[0].category == "SWE" and out[0].sponsorship == "no"
    assert out[1].terms == ["Summer"]


MD = """
## the list

| Company | Role | Location | Apply | Added |
| --- | --- | --- | --- | --- |
| Google | Software Engineering Intern, BS (Summer 2027) | Mountain View, CA | [apply](https://g.co/1) | 2026-07-20 |
| ↳ | Hardware Intern 🛂 | Sunnyvale, CA / Austin, TX | [apply](https://g.co/2) | - |
| Closed Co | Intern 🔒 | NYC | [apply](https://c.co) | - |

## programs open now

| org | opportunity | type | deadline |
| --- | --- | --- | --- |
| MLH | [Fellowship](https://mlh.io) | fellowship | rolling |
"""


def test_parse_markdown_table():
    cols = {"company": "Company", "title": "Role", "location": "Location", "url": "Apply", "date": "Added"}
    out = parse_markdown_table(MD, "sndsh", cols)
    assert [(l.company, l.title) for l in out] == [
        ("Google", "Software Engineering Intern, BS (Summer 2027)"),
        ("Google", "Hardware Intern"),
    ]
    assert out[0].terms == ["Summer 2027"] and out[0].date_posted > 0
    assert out[1].sponsorship == "no"
    assert out[1].locations == ["Sunnyvale, CA", "Austin, TX"]


def test_norm_category():
    from radar.normalize import norm_category
    assert norm_category("", "Software Engineer Intern - Infrastructure") == "Systems/Infra"
    assert norm_category("", "ML Infrastructure Intern") == "AI/ML"
    assert norm_category("", "Security Software Engineer Intern") == "Security"
    assert norm_category("", "Software Engineer Intern") == "SWE"
    assert norm_category("Hardware", "Engineering Intern") == "Hardware"


def test_norm_degrees_and_restrictions():
    from radar.normalize import norm_degrees, restriction_from_text
    assert norm_degrees(["Bachelor's", "Master's", "Bootcamp"], "SWE Intern") == ["Bachelor's", "Master's"]
    assert norm_degrees(["Bachelor's", "Master's", "PhD"], "Quant Researcher Intern - PhD") == ["PhD"]
    assert norm_degrees([], "Research Intern - BS/MS/PhD") == ["Bachelor's", "Master's", "PhD"]
    assert norm_degrees([], "MS Office Admin Intern") == []
    assert restriction_from_text("Software Intern (Secret Clearance Required)") == "citizen"
    assert restriction_from_text("Software Intern") == "unknown"


def test_domain_from_urls():
    from radar.logos import domain_from_urls
    assert domain_from_urls(["https://job-boards.greenhouse.io/x/jobs/1", "https://careers.sig.com/jobs/1"]) == "sig.com"
    assert domain_from_urls(["https://citi.wd5.myworkdayjobs.com/x"]) == ""
    assert domain_from_urls(["https://jobs.example.co.uk/a"]) == "example.co.uk"
