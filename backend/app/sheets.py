"""Connected Google Sheets: the rows of a run are added to the sheet chosen for it.

The backend signs in to Google as a service account, using its key file (see the README).
Each sheet is shared with that account's email as Editor, then connected in the UI with a name.
Rows go to the first tab of the sheet. New columns are added to its header row when a run
has columns the sheet doesn't have yet, so runs with different fields can share one sheet.
"""

import json
import os
import re
import threading
import time
from datetime import datetime

import gspread
from gspread.exceptions import APIError, SpreadsheetNotFound

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_KEY_FILE = "google-service-account.json"
SCRAPED_AT, SEARCH = "Scraped at", "Search"
SEND_EVERY = 5  # seconds; Google allows about 60 writes a minute
MAX_CELL = 50_000  # Google's limit per cell


class SheetError(Exception):
    """Shown to the user."""


def key_file() -> str:
    path = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE") or DEFAULT_KEY_FILE
    return path if os.path.isabs(path) else os.path.join(BACKEND_DIR, path)


def service_email() -> str | None:
    """The email to share sheets with, or None when no key file is set up."""
    try:
        with open(key_file(), encoding="utf-8") as f:
            return json.load(f).get("client_email") or None
    except (OSError, ValueError):
        return None


_client: gspread.Client | None = None
_client_lock = threading.Lock()


def client() -> gspread.Client:
    global _client
    if not service_email():
        raise SheetError("Google Sheets is not set up yet. The README explains how to add the key file.")
    with _client_lock:
        if _client is None:
            _client = gspread.service_account(filename=key_file())
        return _client


def spreadsheet_id(link: str) -> str:
    link = link.strip()
    m = re.search(r"/spreadsheets/d/([\w-]{20,})", link) or re.fullmatch(r"([\w-]{30,})", link)
    if not m:
        raise SheetError("This is not a Google Sheets link. Open the sheet and copy the link from the address bar.")
    return m.group(1)


def sheet_url(sid: str) -> str:
    return f"https://docs.google.com/spreadsheets/d/{sid}/edit"


def explain(e: Exception) -> SheetError:
    """A Google error in words the user can act on."""
    if isinstance(e, SheetError):
        return e
    text = str(e)
    code = getattr(getattr(e, "response", None), "status_code", None)
    if "has not been used" in text or "is disabled" in text or "SERVICE_DISABLED" in text:
        api = "Google Drive API" if "Drive API" in text else "Google Sheets API"
        return SheetError(f"The {api} is off. In Google Cloud Console, open the project of the key file, "
                          f"enable “{api}”, wait a minute and try again.")
    if isinstance(e, (SpreadsheetNotFound, PermissionError)) or code in (403, 404):
        return SheetError(f"No access to this sheet. In Google Sheets click Share, add {service_email()} as Editor, "
                          "then try again.")
    if code == 429:
        return SheetError("Google's limit of writes per minute was reached.")
    if isinstance(e, APIError):
        return SheetError(f"Google Sheets said: {text[:200]}")
    return SheetError(f"Could not reach Google Sheets ({type(e).__name__}).")


def sheet_title(sid: str) -> str:
    """Opens the sheet to check it can be reached, and returns its title."""
    try:
        return client().open_by_key(sid).title
    except Exception as e:
        raise explain(e) from e


class SheetWriter:
    """Adds one run's rows to a sheet. Rows are sent every few seconds, not one by one."""

    def __init__(self, sid: str, name: str, search: str):
        self.sid, self.name, self.search = sid, name, search
        self.pending: list[dict] = []
        self.sent = 0
        self.last = 0.0
        self.tab: gspread.Worksheet | None = None
        self.header: list[str] = []

    def add(self, rows: list[dict], force: bool = False) -> None:
        """Raises SheetError; the rows not sent are kept and sent with the next ones."""
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        self.pending += [{SCRAPED_AT: stamp, SEARCH: self.search, **r} for r in rows]
        if self.pending and (force or time.monotonic() - self.last >= SEND_EVERY):
            self.last = time.monotonic()
            try:
                self._send()
            except Exception as e:
                self.tab = None  # open it again next time
                raise explain(e) from e

    def _send(self) -> None:
        if self.tab is None:
            self.tab = client().open_by_key(self.sid).get_worksheet(0)
            self.header = self.tab.row_values(1)
        names = list(dict.fromkeys(k for r in self.pending for k in r))
        new = [n for n in names if n not in self.header]
        if new:
            header = self.header + new
            if len(header) > self.tab.col_count:
                self.tab.add_cols(len(header) - self.tab.col_count)
            self.tab.update([header], "A1", value_input_option="RAW")
            self.header = header
        # RAW: a phone number like +91 98... stays text instead of becoming a number or a formula
        values = [[str(r.get(h, ""))[:MAX_CELL] for h in self.header] for r in self.pending]
        self.tab.append_rows(values, value_input_option="RAW", insert_data_option="INSERT_ROWS", table_range="A1")
        self.sent += len(self.pending)
        self.pending = []
