"""Google Search results through Serper (serper.dev).

Google answers scrapers with a CAPTCHA and its own search API is closed to new customers (it ends on
1 January 2027), so a search service with a key is used. One page of 10 results is one credit.
"""

import os

import requests
from dotenv import dotenv_values

from .places import ENV_FILE
from .scraper import ScrapeError

SEARCH_URL = "https://google.serper.dev/search"
MAX_PAGES = 10


def serper_key() -> str:
    # Also read .env directly, so adding the key does not need a backend restart
    return (os.getenv("SERPER_API_KEY") or dotenv_values(ENV_FILE).get("SERPER_API_KEY") or "").strip()


def _request(key: str, query: str, page: int) -> dict:
    try:
        resp = requests.post(SEARCH_URL, json={"q": query, "gl": "in", "hl": "en", "page": page}, timeout=25,
                             headers={"X-API-KEY": key})
    except requests.RequestException as e:
        raise ScrapeError("Could not reach the Google Search service. Check your internet connection.") from e
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.ok:
        return data
    message = str(data.get("message") or f"HTTP {resp.status_code}")
    if "credit" in message.lower():
        raise ScrapeError("Your Serper credits are used up. Add more at serper.dev.")
    if resp.status_code in (401, 403):
        raise ScrapeError("The Google Search key was refused. Check SERPER_API_KEY in backend/.env.")
    if resp.status_code == 429:
        raise ScrapeError("Too many Google searches at once. Wait a minute and try again.")
    raise ScrapeError(f"Google Search failed: {message}")


def google_search(query: str, max_pages: int = 1) -> dict:
    """Returns {"rows": [{title, link, description}], "warning"}."""
    key = serper_key()
    if not key:
        raise ScrapeError("Google Search needs a key. Add SERPER_API_KEY to backend/.env (free at serper.dev).")
    rows: dict[str, dict] = {}
    warning = None
    for page in range(1, min(max_pages, MAX_PAGES) + 1):
        try:
            found = _request(key, query, page).get("organic") or []
        except ScrapeError as e:
            if page == 1:
                raise
            warning = f"Stopped at Google page {page}: {e}"  # keep the pages already paid for
            break
        before = len(rows)
        for r in found:
            link = str(r.get("link") or "")
            if link.startswith("http"):
                rows.setdefault(link, {"title": str(r.get("title") or ""), "link": link, "description": str(r.get("snippet") or "")})
        if len(rows) == before:
            break  # no more results
    return {"rows": list(rows.values()), "warning": warning}
