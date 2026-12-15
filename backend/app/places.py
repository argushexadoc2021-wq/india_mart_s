"""Find businesses (name, phone, address, website) with the official Google Places API.

Google's terms do not allow saving this data (only place IDs may be kept), so results are
returned to the UI and never written to the database.
"""

import os
from pathlib import Path

import requests
from dotenv import dotenv_values

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
PAGE_SIZE = 20  # Google's maximum
MAX_PAGES = 3  # Google returns at most 60 results per search

# Phone, website and rating are billed at the "Text Search Enterprise" rate, per page.
FIELD_MASK = ",".join([
    "places.id", "places.displayName", "places.nationalPhoneNumber",
    "places.internationalPhoneNumber", "places.formattedAddress", "places.websiteUri",
    "places.rating", "places.userRatingCount", "places.googleMapsUri", "nextPageToken",
])


class PlacesError(Exception):
    pass


def api_key() -> str:
    # Also read .env directly, so adding the key does not need a backend restart
    key = os.getenv("GOOGLE_MAPS_API_KEY") or dotenv_values(ENV_FILE).get("GOOGLE_MAPS_API_KEY") or ""
    return key.strip()


def _request(key: str, body: dict) -> dict:
    try:
        resp = requests.post(
            SEARCH_URL, json=body, timeout=25,
            headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": FIELD_MASK},
        )
    except requests.RequestException as e:
        raise PlacesError("Could not reach the Google Places API. Check your internet connection.") from e
    try:
        data = resp.json()
    except ValueError:
        data = {}
    if resp.ok:
        return data

    message = (data.get("error") or {}).get("message") or f"HTTP {resp.status_code}"
    if "API key not valid" in message:
        raise PlacesError("The Google Maps key is invalid. Check GOOGLE_MAPS_API_KEY in backend/.env.")
    if resp.status_code == 403:
        raise PlacesError(
            "Google refused the key. Check that 'Places API (New)' and billing are enabled for its "
            f"project, and that the key's restrictions allow it. Google said: {message}"
        )
    if resp.status_code == 429:
        raise PlacesError("The Google Places quota has been reached. Try again later.")
    raise PlacesError(f"Google Places request failed: {message}")


def find_businesses(query: str, max_pages: int = 1) -> dict:
    """Returns {"rows", "warning"}. Each page is one billed request."""
    key = api_key()
    if not key:
        raise PlacesError("Add GOOGLE_MAPS_API_KEY to backend/.env to search for businesses.")

    body = {"textQuery": query, "pageSize": PAGE_SIZE, "regionCode": "IN", "languageCode": "en"}
    rows: list[dict] = []
    seen: set[str] = set()
    warning = None
    for page in range(min(max_pages, MAX_PAGES)):
        try:
            data = _request(key, body)
        except PlacesError as e:
            if page == 0:
                raise
            warning = f"Stopped at page {page + 1}: {e}"  # keep the pages already paid for
            break
        for p in data.get("places", []):
            if p.get("id") in seen:
                continue
            seen.add(p.get("id"))
            rows.append({
                "id": p.get("id", ""),
                "name": (p.get("displayName") or {}).get("text", ""),
                "phone": p.get("nationalPhoneNumber") or p.get("internationalPhoneNumber") or "",
                "address": p.get("formattedAddress", ""),
                "website": p.get("websiteUri", ""),
                "rating": p.get("rating"),
                "reviews": p.get("userRatingCount"),
                "maps_url": p.get("googleMapsUri", ""),
            })
        token = data.get("nextPageToken")
        if not token:
            break
        body["pageToken"] = token
    return {"rows": rows, "warning": warning}
