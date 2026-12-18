"""Runs one search in the background and saves the rows as they are found.

Where to look, one per line:
  * words ("CNC machine companies in Pune"), looked up in the place the user chose:
      maps            Google Places finds companies, we read their websites
      google          Google Search, one row per result, we read the page behind each result
      indiamart, exportersindia   their category page lists suppliers, we read each one's website or profile
  * a link, read as it is (a product list, an article...), or
  * a link with "visit companies" on - we read the website of every company the page links to

What to collect: any field names. Phones, emails, names and GST numbers are read without AI;
everything else is filled in by AI. Data from Google Maps is never saved, only what the websites say.
"""

import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from urllib.parse import parse_qs, urlparse

from bs4 import BeautifulSoup

from .contacts import (
    DIRECTORIES, DIRECTORY_MIN_LINKS, NOT_COMPANIES, _is, _is_public, _robots, host_of, phones_in_text, read_site,
)
from .db import GoogleSheet, ScrapeJob, ScrapeResult, SessionLocal
from .directories import SITES as SUPPLIER_SITES
from .directories import find_suppliers, profile_of, supplier_links
from .google_search import google_search
from .places import PlacesError, find_businesses
from .sheets import SheetError, SheetWriter, sheet_url
from .scraper import (
    AIBusyError, BlockedError, BrowserSession, ScrapeError, ai_available, extract_companies_with_ai, find_next_url, scrape,
)

WORKERS = 6  # different websites at the same time; pages of one website are read one by one
MAX_SITES = 1000
AI_BATCH = 5  # companies per AI request
AI_RETRIES = 3
AI_WAIT = 40  # seconds; the free Gemini tier limits requests per minute

NAME_COL, OTHER_COL, SITE_COL = "Company name", "Other phone", "Website"
TITLE_COL, TEXT_COL, LINK_COL = "Title", "Description", "Link"  # Google Search results
SOURCES = {"maps": "Google Maps", "google": "Google Search", "link": "Links", **{k: v["name"] for k, v in SUPPLIER_SITES.items()}}


class RunError(Exception):
    """Shown to the user."""


# --------------------------------------------------------------------------- fields
_NO = r"(?:\s*(?:numbers?|nos?\.?|num))?"
KINDS = {
    "name": r"(?:the )?(?:company|business|shop|store|firm|supplier|seller|dealer|manufacturer|vendor)s?(?:\s*names?)?",
    "mobile": rf"(?:mobiles?|cell|whats\s?app)(?:\s*phones?)?{_NO}",
    "phone": rf"(?:(?:tele)?phones?|contacts?|tel|landline|calling)(?:\s*phones?)?{_NO}|(?:phone|mobile) and (?:mobile|phone){_NO}",
    "email": r"e-?mails?(?:\s*(?:ids?|address(?:es)?))?|mail ids?",
    "website": r"(?:web\s?sites?|sites?)(?:\s*(?:links?|urls?|address))?|urls?",
    "gst": rf"gst(?:in)?{_NO}",
}
# Read by AI, but common enough to split "address and products" into two columns
COMMON = (
    r"(?:full |office )?address(?:es)?|locations?|city|state|pin\s?codes?|products?|services?|prices?|rates?|owners?(?: names?)?|"
    r"contact persons?|ratings?|reviews?|about|descriptions?|working hours|timings?|social media(?: links)?|certifications?"
)


def kind_of(name: str) -> str | None:
    text = re.sub(r"\s+", " ", name.strip().lower())
    return next((k for k, pattern in KINDS.items() if re.fullmatch(pattern, text)), None)


def split_fields(fields: list[dict]) -> list[dict]:
    """"company name with mobile number" typed in one box becomes two columns."""
    out: dict[str, dict] = {}
    for f in fields:
        name = re.sub(r"\s+", " ", f["name"]).strip(" ,")
        parts = [name]
        if not f.get("selector"):
            commas = [p.strip() for p in name.split(",") if p.strip()]
            parts = []
            for part in commas:
                words = [w for w in re.split(r"\s*(?:&|\+|\band\b|\bwith\b)\s*", part, flags=re.I) if w]
                known = all(kind_of(w) or re.fullmatch(COMMON, w.lower()) for w in words)
                parts += words if len(words) > 1 and known else [part]
        for p in parts:
            p = p[:1].upper() + p[1:]
            if p:
                out.setdefault(p.lower(), {"name": p, "selector": f.get("selector")})
    return list(out.values())


def company_columns(fields: list[dict]) -> list[dict]:
    """Add the columns needed to make sense of a company row."""
    kinds = [kind_of(f["name"]) for f in fields]
    cols = [] if "name" in kinds else [{"name": NAME_COL, "selector": None}]
    for f, kind in zip(fields, kinds):
        cols.append(f)
        # A landline must not be passed off as a mobile number, so it gets its own column
        if kind == "mobile" and "phone" not in kinds:
            cols.append({"name": OTHER_COL, "selector": None})
    return cols if "website" in kinds else cols + [{"name": SITE_COL, "selector": None}]


def google_columns(fields: list[dict]) -> list[dict]:
    """What Google shows for every result, with the user's own fields in between."""
    typed = {f["name"].lower() for f in fields}
    middle = [c for c in company_columns(fields) if c["name"] not in (NAME_COL, SITE_COL) or c["name"].lower() in typed] if fields else []
    auto = lambda name: [] if name.lower() in typed else [{"name": name, "selector": None}]  # noqa: E731
    return auto(TITLE_COL) + middle + auto(TEXT_COL) + auto(LINK_COL)


def direct_values(site: dict, columns: list[dict]) -> dict:
    """The columns that can be filled without AI."""
    mobiles = [n for k, n in site["phones"] if k == "mobile"][:5]
    others = [n for k, n in site["phones"] if k == "other"][:5]
    values = {
        "name": site["company"], "website": site["website"], "email": ", ".join(site["emails"][:3]),
        "mobile": ", ".join(mobiles), "phone": ", ".join((mobiles + others)[:6]), "gst": ", ".join(site["gst"][:2]),
    }
    return {
        c["name"]: ", ".join(others) if c["name"] == OTHER_COL else values.get(kind_of(c["name"]) or "", "")
        for c in columns
    }


# --------------------------------------------------------------------------- input
def is_link(text: str) -> bool:
    return bool(re.match(r"(https?://|www\.)", text, re.I) or re.match(r"[^\s/]+\.[a-z]{2,}(:\d+)?([/?#]|$)", text, re.I))


def prepare(lines: list[str], source: str = "maps") -> list[tuple[str, str]]:
    """Each line becomes (source, words) or ("link", url)."""
    out = []
    for line in dict.fromkeys(x.strip() for x in lines if x.strip()):
        if not is_link(line):
            if source == "link":
                raise RunError(f"“{line[:80]}” is not a link. Paste a website address, or choose where to search above.")
            out.append((source, line))
            continue
        url = line if re.match(r"https?://", line, re.I) else "https://" + line
        if re.match(r"google\.[a-z.]+$", host_of(url)):  # Google blocks scrapers: run the same search our way
            words = parse_qs(urlparse(url).query).get("q", [""])[0].strip()
            if not words:
                raise RunError("This Google link has no search words. Type what you are looking for instead.")
            out.append(("google" if source == "link" else source, words))
        else:
            out.append(("link", url))
    if not out:
        raise RunError("Enter a search or a link.")
    return out


# --------------------------------------------------------------------------- state
_lock = threading.Lock()
_stop = threading.Event()
_state: dict = {"status": "idle"}


def status() -> dict:
    with _lock:
        return {**_state, "warnings": list(_state.get("warnings", []))}


def _update(**kw) -> None:
    with _lock:
        _state.update(kw)


def _warn(message: str) -> None:
    with _lock:
        if message not in _state["warnings"]:
            _state["warnings"] = (_state["warnings"] + [message])[:10]


def stop() -> None:
    _stop.set()
    with _lock:
        if _state.get("status") == "running":
            _state["step"] = "Stopping…"


def recover() -> None:
    """Close jobs that were running when the backend stopped."""
    with SessionLocal() as db:
        for job in db.query(ScrapeJob).filter(ScrapeJob.status == "pending"):
            job.status = "success" if job.item_count else "failed"
            job.error = None if job.item_count else "The backend was stopped before this finished."
        db.commit()


def start(source: str, lines: list[str], fields: list[dict], instructions: str | None, visit_companies: bool,
          per_search: int, pages: int, render_js: bool, next_selector: str | None, sheet_id: int | None = None) -> None:
    sources = prepare(lines, source)
    fields = split_fields(fields)
    from_google = any(kind == "google" for kind, _ in sources)
    if not fields and any(kind != "google" for kind, _ in sources):
        raise RunError("Type at least one piece of information you need.")
    companies = visit_companies or any(kind != "link" for kind, _ in sources)
    with _lock:
        if _state.get("status") == "running":
            raise RunError("A search is already running. Stop it first.")
        columns = google_columns(fields) if from_google else company_columns(fields) if companies else fields
        search = "  |  ".join(v if k == "link" else f"{v} ({SOURCES[k]})" for k, v in sources)[:2048]
        with SessionLocal() as db:
            sheet = db.get(GoogleSheet, sheet_id) if sheet_id is not None else None
            if sheet_id is not None and sheet is None:
                raise RunError("That Google Sheet is no longer connected. Choose another one.")
            job = ScrapeJob(url=search, fields=columns, instructions=instructions, status="pending")
            db.add(job)
            db.commit()
            job_id = job.id
        writer = SheetWriter(sheet.spreadsheet_id, sheet.name, search) if sheet else None
        _stop.clear()
        _state.clear()
        _state.update(status="running", job_id=job_id, step="Starting…", sites_total=0, sites_done=0,
                      rows=0, warnings=[], error=None, google=[],
                      sheet={"name": sheet.name, "url": sheet_url(sheet.spreadsheet_id), "rows": 0} if sheet else None)
    run = _Run(job_id, sources, fields, columns, instructions, visit_companies, per_search, pages, render_js, next_selector)
    run.sheet = writer
    threading.Thread(target=run.main, name="scrape-run", daemon=True).start()


# --------------------------------------------------------------------------- the run
class _Run:
    def __init__(self, job_id, sources, fields, columns, instructions, visit, per_search, pages, render_js, next_selector):
        self.job_id, self.sources, self.fields, self.columns = job_id, sources, fields, columns
        self.instructions, self.visit, self.per_search, self.pages = instructions, visit, per_search, pages
        self.render_js, self.next_selector = render_js, next_selector
        self.ai_fields = [c for c in columns if not kind_of(c["name"]) and c["name"] != OTHER_COL]
        self.google: dict[str, dict] = {}  # link -> what Google says about it
        if any(kind == "google" for kind, _ in sources):
            self.ai_fields = [c for c in self.ai_fields if c["name"].lower() not in ("title", "description", "link")]
        self.needs_ai = bool(self.ai_fields or instructions)
        self.blocked: dict[str, int] = {}  # directory that asked for a human check -> suppliers not read
        self.methods: set[str] = set()
        self.ready: list[dict] = []
        self.count = 0
        self.browser: BrowserSession | None = None  # opened only when needed; must stay in this thread
        self.sheet: SheetWriter | None = None  # the Google Sheet the rows are also added to

    def get_browser(self) -> BrowserSession:
        if self.browser is None:
            self.browser = BrowserSession()
        return self.browser

    def close_browser(self) -> None:
        if self.browser is not None:
            self.browser.close()
            self.browser = None

    def main(self) -> None:
        error = None
        try:
            sites: dict[str, str] = {}
            for kind, value in self.sources:
                if _stop.is_set():
                    break
                try:
                    if kind == "maps":
                        urls = self.from_maps(value)
                    elif kind == "google":
                        urls = self.from_google(value)
                    elif kind in SUPPLIER_SITES:
                        urls = self.from_supplier_site(kind, value)
                    elif self.visit:
                        urls = self.from_directory(value)
                    else:
                        self.read_page(value)
                        continue
                except (PlacesError, ScrapeError) as e:
                    _warn(f"{value[:80]}: {e}")
                    continue
                for u in urls[:MAX_SITES - len(sites)]:
                    # One row per company; one per result for Google; suppliers on a directory share its host
                    sites.setdefault(u if u in self.google else profile_of(u) or host_of(u), u)
                _update(sites_total=len(sites))
            if sites:
                self.read_companies(list(sites.values()))
        except Exception as e:  # never leave the page saying "running"
            print(f"Run failed: {type(e).__name__}: {e}")
            error = f"Unexpected error ({type(e).__name__}). Anything found before it is saved."
        finally:
            self.close_browser()
            self.to_sheet([], last=True)
            self.finish(error)

    def finish(self, error: str | None) -> None:
        stopped = _stop.is_set()
        warnings = status()["warnings"]
        if not self.count and not error and not stopped and not warnings:
            _warn("Nothing found. Check the field names, or try another website or search.")
        try:
            with SessionLocal() as db:
                job = db.get(ScrapeJob, self.job_id)
                if job is not None:
                    failed = not self.count and (error or warnings)
                    job.status = "failed" if failed else "success"
                    job.error = (error or " ".join(warnings)) if failed else None
                    job.method = "+".join(sorted(self.methods))[:20] or "auto"
                    db.commit()
        finally:
            _update(status="failed" if error else "stopped" if stopped else "done", step=None, error=error)

    def add_rows(self, rows: list[dict]) -> None:
        names = [c["name"] for c in self.columns]
        with SessionLocal() as db:
            job = db.get(ScrapeJob, self.job_id)
            if job is None:  # deleted from the history while running
                _stop.set()
                return
            for r in rows:
                db.add(ScrapeResult(job_id=job.id, row_index=self.count, data={n: r.get(n, "") for n in names}))
                self.count += 1
            job.item_count = self.count
            db.commit()
        _update(rows=self.count)
        self.to_sheet([{n: r.get(n, "") for n in names} for r in rows])

    def to_sheet(self, rows: list[dict], last: bool = False) -> None:
        """Rows are saved in the database first, so a sheet that can't be reached loses nothing."""
        if self.sheet is None or not (rows or self.sheet.pending):
            return
        if last:
            _update(step=f"Adding the rows to Google Sheet “{self.sheet.name}”…")
        try:
            self.sheet.add(rows, force=last)
        except SheetError as e:
            if last:
                _warn(f"{len(self.sheet.pending)} rows could not be added to Google Sheet “{self.sheet.name}”: {e} "
                      "They are saved here; export them as CSV from the table below.")
            else:
                _warn(f"Google Sheet “{self.sheet.name}”: {e} Trying again with the next rows.")
        with _lock:
            if _state.get("sheet"):
                _state["sheet"] = {**_state["sheet"], "rows": self.sheet.sent}

    # ---- a page read as it is
    def read_page(self, url: str) -> None:
        _update(step=f"Reading {url[:80]}")
        self.close_browser()  # scrape() opens its own, and one thread can have only one
        out = scrape(url, self.fields, self.instructions, self.render_js, self.pages, self.next_selector)
        self.methods.add(out["method"])
        if out["warning"]:
            _warn(f"{host_of(url)}: {out['warning']}")
        if _is(host_of(url), ("amazon.in", "amazon.com", "flipkart.com")) and any(
            kind_of(f["name"]) in ("mobile", "phone", "email") for f in self.fields
        ):
            _warn(f"{host_of(url)} does not show sellers' phone numbers or emails. Search in words instead, "
                  "e.g. mobile phone wholesalers in Chennai.")
        self.add_rows([{**r, SITE_COL: url} if len(self.columns) > len(self.fields) else r for r in out["rows"]])

    # ---- finding company websites
    def from_google(self, words: str) -> list[str]:
        _update(step=f"Searching Google: {words[:80]}")
        result = google_search(words, self.per_search)
        if result["warning"]:
            _warn(result["warning"])
        if not result["rows"]:
            _warn(f"{words[:80]}: Google found nothing. Try other words.")
        if not self.fields and not self.instructions:  # what Google shows is all the user asked for
            self.methods.add("google")
            new = [r for r in result["rows"] if r["link"] not in self.google]
            self.google.update({r["link"]: r for r in new})
            self.add_rows([self.google_values(r["link"]) for r in new])
            return []
        for r in result["rows"]:
            self.google.setdefault(r["link"], r)
        return [r["link"] for r in result["rows"]]

    def google_values(self, link: str) -> dict:
        info = {k: v for k, v in self.google[link].items()}
        return {c["name"]: info[c["name"].lower()] for c in self.columns if c["name"].lower() in info}

    def from_supplier_site(self, site: str, words: str) -> list[str]:
        _update(step=f"Finding suppliers on {SOURCES[site]}: {words[:80]}")
        result = find_suppliers(site, words, self.per_search, _stop.is_set)
        if result["warning"]:
            _warn(result["warning"])
        return result["urls"]

    def from_maps(self, words: str) -> list[str]:
        _update(step=f"Finding companies: {words[:80]}")
        result = find_businesses(words, self.per_search)
        if result["warning"]:
            _warn(result["warning"])
        with _lock:  # shown on the page next to the results, never saved
            seen = {r["id"] for r in _state["google"]}
            _state["google"] = _state["google"] + [r for r in result["rows"] if r["id"] not in seen]
        urls = [r["website"] for r in result["rows"] if r["website"] and not _is(host_of(r["website"]), NOT_COMPANIES)]
        missing = len(result["rows"]) - len(urls)
        if missing:
            _warn(f"{words[:80]}: {missing} of {len(result['rows'])} companies have no website of their own. "
                  "See them in the Google Maps list below the results.")
        if not result["rows"]:
            _warn(f"{words[:80]}: Google found no companies. Try other words or add a city.")
        return urls

    def from_directory(self, url: str) -> list[str]:
        _update(step=f"Finding companies: {url[:80]}")
        if not _is_public(url):
            raise ScrapeError("This address could not be found.")
        robots = _robots(url)
        if robots is not None and not robots.can_fetch("*", url):
            raise ScrapeError("This website does not allow automated reading of this page (robots.txt).")
        b = self.get_browser()
        html = b.goto(url)
        links = supplier_links(html, b.url)
        if not _is(host_of(url), DIRECTORIES) and len(links) < DIRECTORY_MIN_LINKS:
            return [url]  # a company's own website
        for _ in range(self.pages - 1):
            if _stop.is_set():
                break
            next_url = find_next_url(BeautifulSoup(html, "lxml"), b.url, self.next_selector)
            if next_url and host_of(next_url) == host_of(url) and (robots is None or robots.can_fetch("*", next_url)):
                html = b.goto(next_url)
            else:
                html = b.click_next(self.next_selector)
                if html is None:
                    break
            more = [u for u in supplier_links(html, b.url) if u not in links]
            if not more:
                break
            links += more
        if not links:
            raise ScrapeError("No company websites are linked on this page.")
        return links

    # ---- reading company websites
    def read_companies(self, urls: list[str]) -> None:
        _update(step="Reading company websites…")
        if self.needs_ai and not ai_available():
            _warn("AI is off, so only names, phones, emails, websites and GST numbers can be filled in. "
                  "Add GEMINI_API_KEY to backend/.env for the rest.")
            self.needs_ai = False
        self.methods.add("ai" if self.needs_ai else "builtin")
        retry, unread = [], 0
        with ThreadPoolExecutor(WORKERS) as pool:
            jobs = {pool.submit(self.visit_site, url): url for url in urls}
            for job in as_completed(jobs):
                site = job.result()
                if site is not None:
                    site["url"] = jobs[job]
                if site and site["needs_browser"] and not site["phones"]:
                    retry.append(jobs[job])  # JavaScript website: read it with the real browser below
                    continue
                unread += not site
                self.site_done(site or self.unread_result(jobs[job]))
        for url in retry:
            site = None
            if not _stop.is_set():
                _update(step="Reading JavaScript websites with a real browser…")
                try:
                    b = self.get_browser()
                    site = read_site(url, get=lambda u: (b.goto(u), b.url), thorough=self.needs_ai)
                except ScrapeError:
                    pass
            if site is not None:
                site["url"] = url
            unread += not site
            self.site_done(site or self.unread_result(url))
        self.flush()
        for host, count in self.blocked.items():
            unread -= count
            _warn(f"{host} asked for a human check, so {count} of its suppliers were not read. Wait an hour or so, then "
                  "search again with fewer at a time.")
        if unread > 0 and not _stop.is_set():
            _warn(f"{unread} of {len(urls)} websites could not be opened or don't allow automated reading."
                  + (" For those, only what Google shows is listed." if self.google else ""))

    def unread_result(self, url: str) -> dict | None:
        """A Google result whose page cannot be read still has a title and description."""
        if url not in self.google or _stop.is_set():
            return None
        return {"url": url, "company": "", "website": "", "phones": [], "emails": [], "gst": [], "text": "", "needs_browser": False}

    def visit_site(self, url: str) -> dict | None:
        host = host_of(url)
        if _stop.is_set():
            return None
        if host in self.blocked:  # it asked us to stop, so stop
            self.blocked[host] += 1
            return None
        try:
            return read_site(url, thorough=self.needs_ai)
        except ScrapeError as e:
            if isinstance(e, BlockedError) and profile_of(url):
                self.blocked[host] = self.blocked.get(host, 0) + 1
            return None
        except Exception as e:  # one odd website must not end the run
            print(f"{host_of(url)} failed: {type(e).__name__}")
            return None

    def site_done(self, site: dict | None) -> None:
        if site:
            if info := self.google.get(site["url"]):
                seen = f"{info['title']}\n{info['description']}"
                site["phones"] = list(dict.fromkeys(site["phones"] + phones_in_text(seen)))
                site["text"] = f"{seen}\n\n{site['text']}"
            self.ready.append(site)
        with _lock:
            _state["sites_done"] += 1
        if len(self.ready) >= (AI_BATCH if self.needs_ai else 1):
            self.flush()

    def flush(self) -> None:
        sites, self.ready = self.ready, []
        if not sites:
            return
        answers = self.ask_ai(sites) if self.needs_ai else {}
        rows = []
        for i, site in enumerate(sites):
            answer = answers.get(i, {})
            if answer.get("exclude"):
                continue
            row = direct_values(site, self.columns)
            row.update({f["name"]: answer.get(f["name"], "") for f in self.ai_fields})
            if site["url"] in self.google:
                row.update(self.google_values(site["url"]))
            rows.append(row)
        if self.google:  # a search result is worth showing even when the page lacks the details
            return self.add_rows(rows)
        # A row with only a name and a website has nothing the user asked for
        wanted = [c["name"] for c in self.columns if kind_of(c["name"]) not in ("name", "website")]
        self.add_rows([r for r in rows if not wanted or any(r[w] for w in wanted)])

    def ask_ai(self, sites: list[dict]) -> dict[int, dict]:
        for attempt in range(AI_RETRIES + 1):
            if _stop.is_set():
                return {}
            try:
                return extract_companies_with_ai(sites, self.ai_fields, self.instructions)
            except AIBusyError as e:
                if attempt == AI_RETRIES:
                    _warn(f"AI could not fill in some companies: {e}")
                    return {}
                _update(step="The AI limit was reached. Waiting before trying again…")
                _stop.wait(AI_WAIT)
                _update(step="Reading company websites…")
            except ScrapeError as e:
                _warn(f"AI could not fill in some companies: {e}")
                return {}
        return {}
