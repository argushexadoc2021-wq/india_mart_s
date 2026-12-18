# Web Scraper

Choose where to search (Google Maps, Google Search, IndiaMART, ExportersIndia or your own links) and what information you need, and get the data back as a table you can export to CSV or JSON. Everything read from websites is saved in the database.

```
frontend/   React (Vite) UI            -> http://localhost:5173
backend/    Python FastAPI + scraper   -> http://localhost:8000
database/   schema.sql (MySQL)
```

## 1. Database (Supabase)
1. Supabase dashboard -> **SQL Editor** -> paste [database/schema.sql](database/schema.sql) -> **Run**.
2. Supabase dashboard -> **Connect** -> copy the **Session pooler** connection string.
3. Put it in `backend/.env` as `DATABASE_URL=...` with your database password filled in.

Without `DATABASE_URL`, the backend uses a local SQLite file (`backend/scraper_local.db`) and the UI shows a "Local database" badge. MySQL also works with [database/schema_mysql.sql](database/schema_mysql.sql).

## 2. Backend
```bash
cd backend
python -m venv venv
venv\Scripts\activate          # Windows
pip install -r requirements.txt
python -m playwright install chromium   # browser for JavaScript sites
copy .env.example .env         # then edit DATABASE_URL (and optionally ANTHROPIC_API_KEY)
uvicorn app.main:app --reload --port 8000
```

## 3. Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:5173

### Without the dev server
Run `npm run build` in `frontend`, then start (or restart) the backend. It serves the built UI from `frontend/dist` at http://localhost:8000, so only one server is needed. Rebuild after each frontend change.

## How extraction works
| You give | Method used |
|---|---|
| A CSS selector for every field (e.g. `.price`, `img.photo@src`) | **selector**: exact and free |
| Plain field names + `GEMINI_API_KEY` (free) or `ANTHROPIC_API_KEY` set | **ai**: Gemini or Claude reads the page and finds the fields |
| Plain field names, no AI key | **builtin**: title, description, headings, paragraphs, links, images, emails, phones, prices |

`selector@attr` reads an attribute, for example `a.product@href` or `img@src`.

Test AI mode: `venv\Scripts\python tests\test_ai.py` (in `backend`, about 4 AI requests).

## API
| Method | Path | |
|---|---|---|
| GET | `/api/health` | status + whether AI mode is on |
| POST | `/api/run` | start: `{ source: maps\|google\|indiamart\|exportersindia\|link, lines: [], fields: [{name, selector?}], instructions?, visit_companies?, per_search?, pages?, render_js?, next_selector? }` |
| GET | `/api/run` | progress of the current run and its `job_id` |
| POST | `/api/run/stop` | stop it; rows found so far are kept |
| GET | `/api/jobs` | last 50 scrapes |
| GET | `/api/jobs/{id}` | one scrape with all results |
| DELETE | `/api/jobs/{id}` | delete a scrape |
| GET | `/api/sheets` | connected Google Sheets |
| POST | `/api/sheets` | connect one: `{ name, link }` |
| DELETE | `/api/sheets/{id}` | disconnect it (the sheet itself is not changed) |

`/api/run` also takes `sheet_id` to add the rows to that sheet.

## Where to look
Choose it in the **Where to search** list and enter one search per line. A pasted link is read as a link whatever is chosen.

| Choice | What is read |
|---|---|
| Google Maps | Google Places finds up to 60 companies per search (3 pages), then each company's own website is read. One row per company |
| Google Search | Every result of 1-10 Google pages is opened. One row per result; if the page can't be read, only Google's title and description |
| IndiaMART, ExportersIndia | Their category page for the product and city (`CNC machines in Coimbatore`) lists suppliers; each one's own website or public profile is read. Their search pages are closed by robots.txt |
| A link, with **Open company websites** on | The website of every company linked on the page, e.g. an IndiaMART category. Or a company's own site including its contact page |
| A link, with it off | Only that page, e.g. a product list |

**What information**: type anything. Company name, mobile, phone, email, website and GST number are read without AI. Everything else (address, products, owner...) is filled in by AI, 5 companies per request. `company name with mobile number` in one box is split into two columns.

Numbers that a site shows only after a login, such as IndiaMART's "Call" button, are not collected, and robots.txt is respected. Amazon and Flipkart don't show sellers' numbers. On IndiaMART-hosted company sites the number is usually a call-forwarding line (079-4..., 080-4...), listed under "Other phone"; WhatsApp doesn't work on those.

### Google Search key
Google blocks scrapers with a CAPTCHA, and its own search API takes no new customers and ends on 1 January 2027. So results come from [serper.dev](https://serper.dev), a paid service with free starting credits: copy the key from its dashboard into `backend/.env` as `SERPER_API_KEY=...` and refresh the page. Each page of 10 results is one credit.

### Google Maps key
1. In [Google Cloud Console](https://console.cloud.google.com), create a project and turn on billing.
2. Enable **Places API (New)**, then create an API key and restrict it to that API.
3. Put it in `backend/.env` as `GOOGLE_MAPS_API_KEY=...` and refresh the page.

Each 20 companies is one billed request (Text Search Enterprise rate), with at most 60 per search. Set a quota in Google Cloud to limit spending. Google's own list is shown under the results but not saved or exportable, because Google's terms don't allow it.

Test: `venv\Scripts\python tests\test_contacts.py` (in `backend`, no internet needed).

## Google Sheets
Every run is saved in the database. You can also have its rows added to a Google Sheet. Connect as many sheets as you like, give each one a name, and choose one under **Save to Google Sheet** before you start.

One-time setup:
1. In [Google Cloud Console](https://console.cloud.google.com) (the Google Maps project is fine), open **APIs & Services → Library** and enable **Google Sheets API**.
2. Open **IAM & Admin → Service Accounts → Create service account**. Any name works and it needs no roles.
3. Open the new account, then go to **Keys → Add key → Create new key → JSON**. A file downloads.
4. Save that file as `backend/google-service-account.json` and restart the backend. It is in `.gitignore`, so it won't be committed.

For each sheet:
1. The **Google Sheets** panel in the app shows the service account's email. In your sheet, click **Share** and add that email as **Editor**.
2. In the panel, type a name and paste the sheet's link, then click **Connect sheet**.

Rows go to the sheet's **first tab**. The first row holds the column names, and *Scraped at* and *Search* are added to each row. A run with new fields adds its new columns at the end, so different searches can share one sheet. Rows are sent every few seconds while the run is going. If Google can't be reached, the rows are still saved in the database, and you can export them as CSV.

## JavaScript sites
Pages are first loaded with a fast plain request. The scraper switches to a real headless Chrome (Playwright) when:
- the page has almost no text without JavaScript (React/Vue/Angular sites),
- the plain request is blocked or fails, or
- the plain HTML gave no results.

Tick **Always use a real browser** in the UI (or send `"render_js": true`) to skip the plain request. The browser scrolls the page a few times so lazy-loaded items appear.

## Pagination
Set **Pages per link** (1–50). For each extra page the scraper:
1. follows the "Next" link (`rel="next"`, `.pagination .next`, links labelled Next / › / »), or
2. if there is no link, opens the page in the browser and clicks a JavaScript **Next** or **Load more** button.

It stops early when there is no next page or a page gives no new rows. Duplicate rows are removed. If your site's next button isn't found, enter its CSS selector in **Next button selector** (e.g. `a.pager-next` or `button.load-more`). In AI mode each page is a separate AI request.

API: `"pages": 5, "next_selector": "li.next a"` in the `/api/run` body.

## Limits
- Logins and CAPTCHAs aren't supported.
- Some sites block scrapers. Check a site's terms and robots.txt before you scrape it.
