"""Read a company's website: name, phone numbers, emails, GST number and page text.

Only public pages are read: no logins, no CAPTCHAs, and robots.txt is respected.
"""

import ipaddress
import json
import re
import socket
import threading
import time
from urllib.parse import unquote, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .scraper import HEADERS, ScrapeError, check_blocked, looks_js_rendered

PAGES_PER_SITE = 4
MAX_BYTES = 3_000_000
HOME_CHARS, PAGE_CHARS = 10_000, 5_000  # text kept for the AI, per page
DIRECTORY_MIN_LINKS = 8  # a page linking to this many other companies is treated as a directory

DIRECTORIES = ("indiamart.com", "tradeindia.com", "exportersindia.com", "justdial.com", "sulekha.com")
# Never a company's own website
NOT_COMPANIES = DIRECTORIES + (
    "google.com", "google.co.in", "goo.gl", "gstatic.com", "googleapis.com", "youtube.com", "youtu.be",
    "facebook.com", "fb.com", "instagram.com", "linkedin.com", "twitter.com", "x.com", "t.me", "telegram.me",
    "pinterest.com", "whatsapp.com", "wa.me", "apple.com", "microsoft.com", "wikipedia.org", "imimg.com",
    "amazon.in", "amazon.com", "flipkart.com", "bit.ly", "paytm.com", "w3.org", "schema.org", "cloudflare.com",
    "weblink.in", "busy.in", "livekeeping.com",  # belong to the directories themselves
)
CONTACT_RE = re.compile(r"contact|reach[-_ ]?us|get[-_ ]in[-_ ]touch|enquir|inquir", re.I)
ABOUT_RE = re.compile(r"about|branch|location|office", re.I)


# --------------------------------------------------------------------------- phones and emails
MOBILE_RE = re.compile(r"(?<![\w.\-])(\(?(?:\+|00)?91\)?[\s.\-]{0,3}0?|0)?([6-9]\d(?:[\s.\-]?\d){8})(?![\w])")
LANDLINE_RE = re.compile(
    r"(?<![\w.\-])(?:\(?(?:\+|00)?91\)?[\s.\-]{0,3}\(?0?|\(?0)([1-8]\d{1,3})\)?[\s.\-]{0,3}(\d(?:[\s.\-]?\d){5,7})(?![\w])"
)
TOLLFREE_RE = re.compile(r"(?<![\w.\-])(1800[\s\-]?\d{2,4}[\s\-]?\d{3,4})(?![\w])")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
BAD_EMAIL_RE = re.compile(
    r"\.(png|jpe?g|gif|webp|svg|css|js)$|@(example|domain|email|yourdomain|test|sentry|indiamart|exportersindia|weblink)\.|@.*\b(wixpress|sentry)\b", re.I
)
GST_RE = re.compile(r"(?<!\w)\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z](?!\w)")
# The last two are the helplines of IndiaMART and ExportersIndia
PLACEHOLDERS = {"9876543210", "9999999999", "8888888888", "9696969696", "9700318318"}


def _classify(prefix: str, number: str) -> tuple[str, str] | None:
    """10 digits after the country code / leading 0 -> (kind, display number)."""
    digits = re.sub(r"\D", "", number)
    if digits in PLACEHOLDERS or len(set(digits)) <= 2:
        return None
    # 079-4xxxxxxx / 080-4xxxxxxx are Ahmedabad / Bengaluru lines; IndiaMART's call-forwarding numbers look like this
    landline = re.match(r"(80|79)[2-7]", digits) if prefix.strip() == "0" else re.match(r"804|794", digits)
    # "0612-2345678": a short code before the separator is an area code, not a mobile number
    if landline or (prefix and re.match(r"\d{2,3}[\s.\-]+\d{6,8}$", number)):
        return "other", f"0{digits}"
    return "mobile", f"+91 {digits}"


def phones_in_text(text: str) -> list[tuple[str, str]]:
    found, taken = [], []
    for m in MOBILE_RE.finditer(text):
        taken.append(m.span())
        if hit := _classify(m.group(1) or "", m.group(2)):
            found.append(hit)
    free = lambda m: all(m.end() <= a or m.start() >= b for a, b in taken)  # noqa: E731
    for m in LANDLINE_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group(1) + m.group(2))
        if free(m) and len(digits) == 10 and len(set(digits)) > 2:
            found.append(("other", f"0{digits}"))
    for m in TOLLFREE_RE.finditer(text):
        digits = re.sub(r"\D", "", m.group(1))
        if free(m) and len(digits) in (10, 11):
            found.append(("other", digits))
    return found


def phones_in_link(value: str) -> list[tuple[str, str]]:
    """A tel: or WhatsApp link is certainly a phone number, so foreign numbers are accepted too."""
    value = unquote(value).strip()
    digits = re.sub(r"\D", "", value)
    if hits := phones_in_text(value):
        return hits
    if digits in PLACEHOLDERS or digits[-10:] in PLACEHOLDERS:
        return []
    if value.startswith("+") and not digits.startswith("91") and 8 <= len(digits) <= 15:
        return [("other", f"+{digits}")]
    return []


def _json_ld(soup: BeautifulSoup) -> list[dict]:
    out = []

    def walk(x):
        if isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            out.append(x)
            for v in x.values():
                if isinstance(v, (dict, list)):
                    walk(v)

    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.string or ""))
        except (ValueError, RecursionError):
            pass
    return out


def read_contacts(html: str) -> dict:
    """Phones and emails on one page, in order of how reliable the source is."""
    soup = BeautifulSoup(html, "lxml")
    phones: list[tuple[str, str]] = []
    emails: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        low = href.lower()
        if low.startswith("tel:"):
            phones += phones_in_link(href[4:])
        elif low.startswith("mailto:"):
            emails += EMAIL_RE.findall(unquote(href[7:].split("?")[0]))
        elif "wa.me/" in low or "whatsapp.com/send" in low:
            m = re.search(r"(?:wa\.me/|phone=)(?:%2B|\+)?(\d{10,15})", href, re.I)
            if m:
                phones += phones_in_link("+" + m.group(1) if len(m.group(1)) > 10 else m.group(1))
    for item in _json_ld(soup):
        for key, parse in (("telephone", phones_in_link), ("email", EMAIL_RE.findall)):
            for v in item.get(key) if isinstance(item.get(key), list) else [item.get(key)]:
                if isinstance(v, str):
                    (phones if key == "telephone" else emails).extend(parse(v))
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    text = soup.get_text(" ", strip=True)
    phones += phones_in_text(text)
    emails += EMAIL_RE.findall(text)
    return {
        "phones": list(dict.fromkeys(phones)),
        "emails": list(dict.fromkeys(e.lower() for e in emails if not BAD_EMAIL_RE.search(e))),
        "gst": list(dict.fromkeys(GST_RE.findall(text))),
        "text": text,
    }


GENERIC_NAME_RE = re.compile(r"^(home|home ?page|welcome|index|contact( us)?|website|my site)$", re.I)


def company_name(soup: BeautifulSoup, host: str) -> str:
    candidates = []
    for item in _json_ld(soup):
        kind = item.get("@type")
        kinds = " ".join(kind) if isinstance(kind, list) else str(kind or "")
        if re.search(r"Organization|Business|Corporation|Store", kinds):
            candidates.append(item.get("name"))
    meta = soup.find("meta", property="og:site_name")
    candidates.append(meta.get("content") if meta else None)
    if soup.title:
        parts = re.split(r"\s+[|\-–—:•]+\s+|\s*\|\s*", soup.title.get_text(" ", strip=True))
        legal = [p for p in parts if re.search(r"\b(pvt|private|ltd|limited|llp|industries|enterprises?|technolog|engineer)", p, re.I)]
        candidates += legal[:1] + parts
    for c in candidates:
        name = re.sub(r"\s+", " ", c).strip() if isinstance(c, str) else ""
        if 2 < len(name) <= 90 and not GENERIC_NAME_RE.match(name) and not re.match(r"https?://", name):
            return name
    return host


# --------------------------------------------------------------------------- pages
def host_of(url: str) -> str:
    return re.sub(r"^www\.", "", (urlparse(url).hostname or "").lower())


def _is(host: str, domains) -> bool:
    return any(host == d or host.endswith("." + d) for d in domains)


def _is_public(url: str) -> bool:
    """Links come from other people's pages: never let one open something on this computer or network."""
    p = urlparse(url)
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    try:
        infos = socket.getaddrinfo(p.hostname, None)
        return all(ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos)
    except (OSError, ValueError, UnicodeError):
        return False


class Robots:
    """The robots.txt rules for everyone ("User-agent: *"). Python's own parser does not know the * and $
    wildcards and reads only the first group, so it allows pages that are closed."""

    def __init__(self, text: str):
        self.rules: list[tuple[int, bool, re.Pattern]] = []
        agents: list[str] = []
        in_rules = False
        for line in text.splitlines():
            key, _, value = line.split("#")[0].partition(":")
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                agents = [value] if in_rules else agents + [value]
                in_rules = False
            elif key in ("allow", "disallow"):
                in_rules = True
                if value and "*" in agents:
                    pattern = ".*".join(re.escape(x) for x in value.removesuffix("$").split("*"))
                    self.rules.append((len(value), key == "allow", re.compile(pattern + ("$" if value.endswith("$") else ""))))

    def can_fetch(self, _agent: str, url: str) -> bool:
        p = urlparse(url)
        path = (p.path or "/") + (f"?{p.query}" if p.query else "")
        # The longest matching rule wins; Allow wins a tie
        return max(((n, allow) for n, allow, rule in self.rules if rule.match(path)), default=(0, True))[1]


def _robots(url: str) -> Robots | None:
    p = urlparse(url)
    try:
        r = requests.get(f"{p.scheme}://{p.netloc}/robots.txt", headers=HEADERS, timeout=10)
    except requests.RequestException:
        return None
    if r.status_code != 200 or "<html" in r.text[:500].lower():
        return None
    return Robots(r.text)


_directory_lock = threading.Lock()  # many suppliers share one directory: read it slowly, one page at a time
DIRECTORY_PAUSE = 1.5


def _get(url: str) -> tuple[str, str]:
    """Returns (html, final url). Raises ScrapeError."""
    if _is(host_of(url), DIRECTORIES):
        with _directory_lock:
            time.sleep(DIRECTORY_PAUSE)
            return _download(url)
    return _download(url)


def _download(url: str) -> tuple[str, str]:
    try:
        with requests.get(url, headers=HEADERS, timeout=(10, 20), stream=True) as r:
            r.raise_for_status()
            if "html" not in r.headers.get("Content-Type", "html").lower():
                raise ScrapeError("Not a web page")
            body = b""
            for chunk in r.iter_content(65536):
                body += chunk
                if len(body) > MAX_BYTES:
                    break
            final = r.url
    except requests.RequestException as e:
        raise ScrapeError(f"Could not open the website ({type(e).__name__})") from e
    html = str(BeautifulSoup(body, "lxml"))  # lxml works out the encoding
    check_blocked(html, final)
    return html, final


def _contact_links(soup: BeautifulSoup, base: str) -> list[str]:
    first, second = [], []
    # A supplier's profile on a directory: stay inside it, the directory's own contact page is not theirs
    inside = "/" + urlparse(base).path.split("/")[1] + "/" if _is(host_of(base), DIRECTORIES) else "/"
    for a in soup.find_all("a", href=True):
        url = urljoin(base, a["href"].strip()).split("#")[0]
        if host_of(url) != host_of(base) or url.rstrip("/") == base.rstrip("/"):
            continue
        if not (urlparse(url).path or "/").startswith(inside):
            continue
        if inside != "/" and re.search(r"enquiry|inquiry", url):
            continue  # only a form
        label = f"{urlparse(url).path} {a.get_text(' ', strip=True)[:60]}"
        if CONTACT_RE.search(label):
            first.append(url)
        elif ABOUT_RE.search(label):
            second.append(url)
    return list(dict.fromkeys(first + second))


def read_site(url: str, get=_get, thorough: bool = False) -> dict | None:
    """Home page, then contact/about pages: all of them if thorough (for AI), otherwise until a
    mobile number and an email are found. None if robots.txt forbids it."""
    if not _is_public(url):
        return None
    robots = _robots(url)
    allowed = lambda u: robots is None or robots.can_fetch("*", u)  # noqa: E731
    if not allowed(url):
        return None
    html, base = get(url)
    soup = BeautifulSoup(html, "lxml")
    out = {"company": company_name(soup, host_of(base)), "website": base.split("?")[0].split("#")[0], "phones": [], "emails": [], "gst": [], "text": "",
           "needs_browser": looks_js_rendered(html)}
    queue = [None] + _contact_links(soup, base)[:PAGES_PER_SITE - 1]
    for link in queue:
        if link is not None:
            if not allowed(link):
                continue
            try:
                html, _ = get(link)
            except ScrapeError:
                continue
        found = read_contacts(html)
        for key in ("phones", "emails", "gst"):
            out[key] = list(dict.fromkeys(out[key] + found[key]))
        out["text"] += found["text"][:HOME_CHARS if link is None else PAGE_CHARS] + "\n\n"
        if not thorough and out["emails"] and any(kind == "mobile" for kind, _ in out["phones"]):
            break
    return out


def company_links(html: str, base: str) -> list[str]:
    """Websites of other companies linked from a page, one per company."""
    own = host_of(base)
    sites: dict[str, str] = {}
    for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
        url = urljoin(base, a["href"].strip())
        host = host_of(url)
        if not host or not url.startswith("http") or _is(host, NOT_COMPANIES + (own,)) or own.endswith("." + host):
            continue
        sites.setdefault(host, f"{urlparse(url).scheme}://{urlparse(url).netloc}/")
    return list(sites.values())
