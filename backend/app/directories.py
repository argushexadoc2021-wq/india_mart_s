"""Find suppliers on IndiaMART and ExportersIndia from typed words.

Their search pages are closed to automated reading (robots.txt), but their category pages are open and list
the same suppliers: "CNC machines in Coimbatore" -> dir.indiamart.com/coimbatore/cnc-machines.html
"""

import re
from functools import cache
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .contacts import _get, _robots, company_links, host_of
from .scraper import HEADERS, ScrapeError

SITES = {
    "indiamart": {
        "name": "IndiaMART", "page": "https://dir.indiamart.com/{place}/{item}.html", "india": "impcat",
        "profiles": "www.indiamart.com",
    },
    "exportersindia": {
        "name": "ExportersIndia", "page": "https://www.exportersindia.com/{place}/{item}.htm", "india": "indian-suppliers",
        "profiles": "www.exportersindia.com",
    },
}
MAX_CATEGORIES = 5
# First part of addresses that are not a supplier's profile
NOT_PROFILES = {
    "advertise", "company", "proddetail", "product-detail", "select-industries", "indian-suppliers", "impcat", "indianexporters",
    "about-us", "help", "jobs", "login", "search", "city", "trade", "buyers", "industry", "manufacturers", "suppliers",
    "indian-manufacturers", "exporters", "popular-products", "foreign-buyers", "buy-leads", "messages", "my", "blog", "web-stories", "register-business-online",
}
NOISE = r"\b(?:list of|top|best|all|companies|company|manufacturers?|suppliers?|dealers?|exporters?|traders?|wholesalers?|sellers?|prices?)\b"


def profile_of(url: str) -> str | None:
    """The address of a supplier's own page on a directory, or None. Product and category pages are not profiles."""
    p = urlparse(url)
    if p.hostname not in {s["profiles"] for s in SITES.values()}:
        return None
    parts = [x for x in p.path.split("/") if x]
    if not parts or parts[0].lower() in NOT_PROFILES or "." in parts[0] or len(parts) > 2:
        return None
    if len(parts) == 2 and not re.match(r"(profile|contact|about|enquiry)", parts[1]):
        return None
    return f"https://{p.hostname}/{parts[0]}/"


def supplier_links(html: str, base: str) -> list[str]:
    """Companies on a directory page: their own websites, and profiles for those without one."""
    links = company_links(html, base)
    if any(host_of(base).endswith(host_of(s["page"])) for s in SITES.values()):
        for a in BeautifulSoup(html, "lxml").find_all("a", href=True):
            if profile := profile_of(urljoin(base, a["href"].strip())):
                links.append(profile)
    return list(dict.fromkeys(links))


def split_place(words: str) -> tuple[str, str]:
    """"CNC machine manufacturers in Coimbatore" -> ("cnc machine", "coimbatore")"""
    text = re.sub(r"[^\w\s&-]", " ", words.lower())
    item, _, place = re.sub(r"\s+(?:near|at)\s+", " in ", text).partition(" in ")
    item = re.sub(r"\s+", " ", re.sub(NOISE, " ", item)).strip(" -&") or item.strip()
    place = re.sub(r"\s+", " ", place).strip()
    return item, "" if place == "india" else place


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("&", " ")).strip("-")


def slugs(item: str) -> list[str]:
    """Category names are sometimes singular and sometimes plural."""
    s = _slug(item)
    if not s:
        return []
    other = s[:-3] + "y" if s.endswith("ies") else s[:-1] if s.endswith("s") and not s.endswith("ss") else s + "s"
    return [s, other]


def _suggestions(item: str) -> list[str]:
    """IndiaMART's own list of category names that match the words."""
    try:
        r = requests.get("https://suggest.imimg.com/suggest/suggest.php", headers=HEADERS, timeout=10,
                         params={"q": item, "limit": 10, "type": "mcat", "match": "fuzzy"})
        return [str(x["value"]) for x in r.json().get("mcat", [])]
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return []


def find_suppliers(site: str, words: str, max_categories: int = 1, stopped=lambda: False) -> dict:
    """Returns {"urls", "warning"}."""
    info = SITES[site]
    item, place = split_place(words)
    robots = _robots(info["page"])
    suggestions = cache(lambda: _suggestions(item))  # asked once, and only when needed

    def open_page(where: str, slug: str) -> list[str]:
        url = info["page"].format(place=where, item=slug)
        if stopped() or (robots is not None and not robots.can_fetch("*", url)):
            return []
        try:
            html, final = _get(url)
        except ScrapeError:  # usually 404: no such category
            return []
        return supplier_links(html, final) if urlparse(final).path == urlparse(url).path else []

    def read(where: str) -> tuple[list[str], list[str]]:
        found: list[str] = []
        used: list[str] = []
        tried: set[str] = set()

        def read_first(names: list[str]) -> None:
            for slug in names:
                if slug in tried:
                    continue
                tried.add(slug)
                if urls := open_page(where, slug):
                    used.append(slug.replace("-", " "))
                    found.extend(u for u in urls if u not in found)
                    return

        read_first(slugs(item))
        if len(used) < max_categories:
            for name in suggestions():
                if len(used) >= max_categories or stopped():
                    break
                read_first(slugs(name))
        return found, used

    warning = None
    urls, used = read(_slug(place) or info["india"])
    if not urls and place and not stopped():
        urls, used = read(info["india"])
        warning = f"{info['name']} has no page for {item} in {place.title()}, so suppliers from all over India are shown."
    if not urls and not stopped():
        raise ScrapeError(f"{info['name']} has no category for “{item}”. Type only the product and city, e.g. CNC machines in Coimbatore.")
    asked = set(slugs(item))
    if used and not asked & {_slug(u) for u in used}:
        warning = " ".join(filter(None, [warning, f"The closest {info['name']} category was used: {used[0]}."]))
    return {"urls": urls, "warning": warning}
