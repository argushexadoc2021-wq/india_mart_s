"""AI mode test: scrapes real pages with plain-English field names (no CSS selectors).

Needs GEMINI_API_KEY (free) or ANTHROPIC_API_KEY in backend/.env. About 4 AI requests in total.
Run from the backend folder:
    venv\\Scripts\\python tests\\test_ai.py
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from app.scraper import ScrapeError, ai_available, ai_provider, scrape  # noqa: E402

CASES = [
    {
        "name": "Product list (books)",
        "url": "https://books.toscrape.com/",
        "fields": ["Book title", "Price", "Star rating", "In stock?"],
        "check": lambda rows: len(rows) == 20
        and rows[0]["Book title"].startswith("A Light in the")
        and "51.77" in rows[0]["Price"]
        and any(s in rows[0]["Star rating"].lower() for s in ("three", "3")),
    },
    {
        "name": "JavaScript site + 2 pages (quotes)",
        "url": "https://quotes.toscrape.com/js/",
        "fields": ["Quote", "Author", "Tags"],
        "max_pages": 2,
        "check": lambda rows: len(rows) == 20
        and rows[0]["Author"] == "Albert Einstein",
    },
    {
        "name": "Single item page with instructions",
        "url": "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
        "fields": ["Title", "Price", "UPC", "Number available"],
        "instructions": "Number available should be just the number.",
        "check": lambda rows: len(rows) == 1
        and rows[0]["UPC"] == "a897fe39b1053632"
        and rows[0]["Number available"].strip() == "22",
    },
]


def main() -> int:
    if not ai_available():
        print("No AI key set. Add GEMINI_API_KEY or ANTHROPIC_API_KEY to backend/.env and run again.")
        return 1

    print("AI provider:", ai_provider())
    failed = 0
    for case in CASES:
        print(f"\n=== {case['name']} — {case['url']}")
        start = time.time()
        try:
            out = scrape(
                case["url"],
                [{"name": f, "selector": None} for f in case["fields"]],
                case.get("instructions"),
                max_pages=case.get("max_pages", 1),
            )
        except ScrapeError as e:
            print(f"FAIL  error: {e}")
            failed += 1
            continue

        rows = out["rows"]
        secs = time.time() - start
        print(f"method={out['method']} pages={out['pages_scraped']} browser={out['rendered_js']} "
              f"rows={len(rows)} time={secs:.1f}s")
        for r in rows[:3]:
            print("   ", r)
        if out["warning"]:
            print("  warning:", out["warning"])

        try:
            ok = out["method"] == "ai" and case["check"](rows)
        except (KeyError, IndexError):
            ok = False
        print("PASS" if ok else "FAIL  (data didn't match what the page shows)")
        failed += not ok

    print(f"\n{len(CASES) - failed}/{len(CASES)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
