"""Reading company websites, choosing columns and running a search. Uses a temporary database, no internet.
Run in backend/:  venv\\Scripts\\python tests\\test_contacts.py"""

import os
import sys
import tempfile
import time
from pathlib import Path

tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(tmp.name) / "test.db").as_posix()
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import contacts as cf  # noqa: E402
from app import directories as dr  # noqa: E402
from app import google_search as gs  # noqa: E402
from app import main, runner  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.scraper import AIBusyError, BlockedError, ScrapeError, check_blocked  # noqa: E402

Base.metadata.create_all(engine)

M, O = "mobile", "other"
for text, want in {
    "Call +91 98430 12345 now": [(M, "+91 9843012345")],
    "+91-9843012345": [(M, "+91 9843012345")],
    "(+91) 9843012345": [(M, "+91 9843012345")],
    "09843012345": [(M, "+91 9843012345")],
    "Mob: 98430-12345, 98430 12346": [(M, "+91 9843012345"), (M, "+91 9843012346")],
    "9843012345 9843012346": [(M, "+91 9843012345"), (M, "+91 9843012346")],
    "9843012345/9843012346": [(M, "+91 9843012345"), (M, "+91 9843012346")],
    "Call 07949344409 64% Response": [(O, "07949344409")],
    "8043831498": [(O, "08043831498")],
    "08047551306": [(O, "08047551306")],
    "0422-2567891": [(O, "04222567891")],
    "+91 422 2567891": [(O, "04222567891")],
    "0612-2345678": [(O, "06122345678")],
    "+91-22-28765432": [(O, "02228765432")],
    "Toll free 1800 123 4567": [(O, "18001234567")],
    # not phone numbers
    "GST 24ACQFS6339E1ZU IEC 0814023789": [],
    "Order 98430123456789": [],
    "9999999999 9876543210": [],
    "2024-2025 price 12,65,000": [],
}.items():
    got = cf.phones_in_text(text)
    assert got == want, (text, got, want)

page = """<html><head><title>Home | Acme Tools Pvt Ltd</title>
<script type="application/ld+json">{"@type":"Organization","telephone":["+91-9843012345"]}</script></head><body>
<a href="tel:+919843012345">Call</a> <a href="https://wa.me/919843012346">WhatsApp</a> <a href="tel:+14155550123">US</a>
<a href="mailto:Sales@acme.in?subject=x">Mail</a> logo@2x.png info@example.com <a href="/contact-us">Contact</a>
<a href="/about">About</a><a href="https://facebook.com/acme">fb</a></body></html>"""
r = cf.read_contacts(page)
assert r["phones"] == [(M, "+91 9843012345"), (M, "+91 9843012346"), (O, "+14155550123")], r
assert r["emails"] == ["sales@acme.in"], r
soup = cf.BeautifulSoup(page, "lxml")
assert cf.company_name(soup, "acme.in") == "Acme Tools Pvt Ltd"
assert cf._contact_links(soup, "https://www.acme.in/") == ["https://www.acme.in/contact-us", "https://www.acme.in/about"]

listing = """<a href="https://www.a.in/x">A</a><a href="https://a.in/y">A again</a><a href="http://b.com/">B</a>
<a href="https://m.indiamart.com/z">own</a><a href="https://www.youtube.com/z">yt</a><a href="javascript:x()">js</a>"""
assert cf.company_links(listing, "https://dir.indiamart.com/impcat/x.html") == ["https://www.a.in/", "http://b.com/"]

assert runner.prepare(["cnc in Pune", "cnc in Pune", "acme.in", "https://www.google.com/search?q=cnc+pune&x=1"]) == [
    ("maps", "cnc in Pune"), ("link", "https://acme.in"), ("maps", "cnc pune")]
assert runner.prepare(["a b", "acme.in"], "indiamart") == [("indiamart", "a b"), ("link", "https://acme.in")]
assert runner.prepare(["https://www.google.com/search?q=cnc"], "link") == [("google", "cnc")]
for bad in (["https://www.google.com/"], [" "]):
    try:
        runner.prepare(bad)
    except runner.RunError:
        pass
    else:
        raise AssertionError(bad)

for private in ("http://localhost:8000/", "http://127.0.0.1/", "http://192.168.1.1/", "file:///c:/x"):
    assert not cf._is_public(private), private

# ---- robots.txt: wildcards, several groups, the longest rule wins
rules = cf.Robots("""User-agent: *
Disallow: /search.mp
Disallow: */search.html*
Disallow: /*?page=*
User-agent: ClaudeBot
Disallow: /
User-agent: *
Disallow: /private/
Allow: /private/open$
""")
for path, want in {"/": True, "/search.mp?ss=x": False, "/a/search.html?q=1": False, "/list?page=2": False, "/impcat/x.html": True,
                   "/private/x": False, "/private/open": True, "/private/open2": False}.items():
    assert rules.can_fetch("*", "https://x.in" + path) is want, path

# ---- IndiaMART / ExportersIndia
assert dr.split_place("CNC machine manufacturers in Coimbatore") == ("cnc machine", "coimbatore")
assert dr.split_place("Water tanks in India") == ("water tanks", "")
assert dr.slugs("cnc machines") == ["cnc-machines", "cnc-machine"] and dr.slugs("battery") == ["battery", "batterys"]
assert dr.profile_of("https://www.indiamart.com/texstar/") == dr.profile_of("https://www.indiamart.com/texstar/profile.html") == "https://www.indiamart.com/texstar/"
for other in ("https://www.indiamart.com/", "https://www.indiamart.com/proddetail/x-1.html", "https://www.indiamart.com/company/1/", "https://acme.in/x/"):
    assert dr.profile_of(other) is None, other
PAGES = {"https://dir.indiamart.com/impcat/water-tanks.html":
         '<a href="https://www.indiamart.com/acme/">A</a><a href="https://tanks.in/x">T</a><a href="https://www.indiamart.com/proddetail/1.html">p</a>'}


def fake_get(url):
    if url not in PAGES:
        raise ScrapeError("404")
    return PAGES[url], url


dr._get, dr._robots, dr._suggestions = fake_get, lambda url: None, lambda item: []
got = dr.find_suppliers("indiamart", "water tank in Pune")
assert got["urls"] == ["https://tanks.in/", "https://www.indiamart.com/acme/"] and "Pune" in got["warning"], got
try:
    dr.find_suppliers("indiamart", "zzqq")
except ScrapeError:
    pass
else:
    raise AssertionError("unknown category")
for url, want in {"https://www.indiamart.com/verify/": True, "https://www.indiamart.com/acme/": False}.items():
    try:
        check_blocked("<p>hello</p>", url)
        assert not want
    except BlockedError:
        assert want
profile = '<a href="/acme/enquiry.htm">Contact</a><a href="/contact-us.htm">Contact</a><a href="/acme/contact.htm">Contact</a>'
assert cf._contact_links(cf.BeautifulSoup(profile, "lxml"), "https://www.exportersindia.com/acme/") == ["https://www.exportersindia.com/acme/contact.htm"]


def names(*typed):
    return [f["name"] for f in runner.split_fields([{"name": t, "selector": None} for t in typed])]


assert names("company name with mobile number") == ["Company name", "Mobile number"]
assert names("name of owner, GST", "address and products") == ["Name of owner", "GST", "Address", "Products"]
assert names("types of mobiles with rate") == ["Types of mobiles with rate"]  # one thing, not two
assert names("Price", "price ") == ["Price"]

# ---- a whole run with fake websites, Google and AI
SITES = {
    f"https://c{i}.in/": {"company": f"Company {i}", "website": f"https://c{i}.in/", "phones": [(M, f"+91 984301234{i}"), (O, "04222567891")],
                          "emails": [], "gst": [], "text": "text", "needs_browser": False} for i in range(7)
}
SITES["https://c6.in/"]["phones"] = []
google = [{"id": str(i), "website": u} for i, u in enumerate(SITES)] + [{"id": "x", "website": ""}, {"id": "y", "website": "https://down.in/"}]
asked = []


def fake_ai(sites, fields, instructions):
    asked.append(len(sites))
    if len(asked) == 1:
        raise AIBusyError("limit")
    return {i: {"Owner": "Owner of " + x["company"], "exclude": x["company"] == "Company 0"} for i, x in enumerate(sites)}


runner.find_businesses = lambda words, n: {"rows": google, "warning": None}
runner.read_site = lambda url, thorough=False, **k: SITES.get(url)
runner.extract_companies_with_ai = fake_ai
runner.ai_available = lambda: True
runner.AI_WAIT = 0


def run(fields, instructions=None, source="maps"):
    runner.start(source, ["cnc in Pune"], [{"name": f, "selector": None} for f in fields], instructions, False, 1, 1, False, None)
    for _ in range(500):
        st = runner.status()
        if st["status"] != "running":
            with SessionLocal() as db:
                return st, main.get_job(st["job_id"], db)
        time.sleep(0.02)
    raise AssertionError(st)


st, job = run(["mobile number"])
assert st["status"] == "done" and job.status == "success" and job.method == "builtin" and not asked, (st, job)
assert [f["name"] for f in job.fields] == ["Company name", "Mobile number", "Other phone", "Website"]
assert len(job.rows) == 6, "the company without any number is left out"
assert {"Company name": "Company 1", "Mobile number": "+91 9843012341", "Other phone": "04222567891", "Website": "https://c1.in/"} in job.rows
assert len(st["google"]) == 9 and any("1 of 9" in w for w in st["warnings"]) and any("1 of 8 websites" in w for w in st["warnings"]), st

st, job = run(["Owner", "website"], "not company 0")
assert asked[:2] == [5, 5] and sum(asked[1:]) == 7, asked  # busy once, retried; 7 websites in batches of 5
assert len(job.rows) == 6 and all(r["Owner"] == "Owner of " + r["Company name"] for r in job.rows), job.rows

# ---- Google Search: one row per result, also when its page cannot be read
asked[:] = [1]
results = [{"title": "Company 1 home", "link": "https://c1.in/", "description": "About 1"},
           {"title": "Video", "link": "https://down.in/v", "description": "Call 98430 99999"}]
runner.google_search = lambda words, n: {"rows": results, "warning": None}
st, job = run([], source="google")
assert job.rows == [{"Title": r["title"], "Description": r["description"], "Link": r["link"]} for r in results] and len(asked) == 1, job
st, job = run(["mobile", "Owner"], source="google")
assert [f["name"] for f in job.fields] == ["Title", "Mobile", "Other phone", "Owner", "Description", "Link"], job.fields
by_link = {r["Link"]: r for r in job.rows}
assert len(job.rows) == 2 and by_link["https://down.in/v"]["Mobile"] == "+91 9843099999", job.rows
assert by_link["https://c1.in/"]["Mobile"] == "+91 9843012341" and by_link["https://c1.in/"]["Owner"] == "Owner of Company 1", job.rows
assert any("1 of 2 websites" in w for w in st["warnings"]), st

# ---- a directory that asks for a human check is left alone and reported
visits = []


def verify(url, **k):
    visits.append(url)
    raise BlockedError("verify")


runner.find_suppliers = lambda *a: {"urls": [f"https://www.indiamart.com/s{i}/" for i in range(30)], "warning": None}
runner.read_site = verify
st, job = run(["mobile"], source="indiamart")
assert not job.rows and len(visits) <= runner.WORKERS and any("30 of its suppliers" in w for w in st["warnings"]), (visits, st)
assert len(st["warnings"]) == 1, st


class Reply:
    def __init__(self, code, body):
        self.ok, self.status_code, self.json = code == 200, code, lambda: body


served = [Reply(200, {"organic": [{"title": "a", "link": "https://a.in/", "snippet": "s"}]}),
          Reply(200, {"organic": [{"title": "b", "link": "https://b.in/"}]}), Reply(400, {"message": "Not enough credits"})]
sent = []
gs.serper_key = lambda: "key"
gs.requests.post = lambda url, json, **k: (sent.append(json["page"]), served.pop(0))[1]
got = gs.google_search("x", 5)
assert [r["link"] for r in got["rows"]] == ["https://a.in/", "https://b.in/"] and sent == [1, 2, 3] and "credits" in got["warning"], got

time.sleep(0.2)
engine.dispose()
print("All tests passed")
