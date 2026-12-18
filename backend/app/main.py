import mimetypes
import os
from datetime import datetime
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import runner
from . import sheets
from .db import USING_LOCAL_DB, Base, GoogleSheet, ScrapeJob, engine, get_db
from .google_search import MAX_PAGES, serper_key
from .places import api_key
from .scraper import ai_available, ai_provider

app = FastAPI(title="Web Scraper API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("FRONTEND_ORIGIN", "http://localhost:5173")],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def startup():
    # Creates the tables if you have not run database/schema.sql yet
    Base.metadata.create_all(engine)
    runner.recover()


# --------------------------------------------------------------------------- schemas
class FieldIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    selector: str | None = None


class RunIn(BaseModel):
    source: Literal["maps", "google", "indiamart", "exportersindia", "link"] = "maps"  # where words are looked up
    lines: list[str] = Field(min_length=1, max_length=50)  # searches or links
    fields: list[FieldIn] = Field(default=[], max_length=30)  # may be empty for Google Search
    instructions: str | None = Field(default=None, max_length=1000)
    visit_companies: bool = False  # links: read the company websites linked on the page, not the page itself
    per_search: int = Field(default=1, ge=1, le=MAX_PAGES)  # words: result pages (Maps stops at 3) or categories
    pages: int = Field(default=1, ge=1, le=50)  # links: pages to read
    render_js: bool = False  # links: always use the browser (Playwright)
    next_selector: str | None = Field(default=None, max_length=300)  # CSS for the "Next" link/button
    sheet_id: int | None = None  # a connected Google Sheet the rows are also added to


class SheetIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    link: str = Field(min_length=1, max_length=2048)


class SheetOut(BaseModel):
    id: int
    name: str
    url: str


def sheet_out(s: GoogleSheet) -> SheetOut:
    return SheetOut(id=s.id, name=s.name, url=sheets.sheet_url(s.spreadsheet_id))


class JobSummary(BaseModel):
    id: int
    url: str
    status: str
    method: str
    item_count: int
    created_at: datetime


class JobDetail(JobSummary):
    fields: list[dict]
    instructions: str | None
    error: str | None
    rows: list[dict]


def to_detail(job: ScrapeJob) -> JobDetail:
    return JobDetail(
        id=job.id, url=job.url, status=job.status, method=job.method,
        item_count=job.item_count, created_at=job.created_at,
        fields=job.fields, instructions=job.instructions, error=job.error,
        rows=[r.data for r in job.results],
    )


# --------------------------------------------------------------------------- routes
@app.get("/api/health")
def health():
    return {"ok": True, "ai_enabled": ai_available(), "ai_provider": ai_provider(), "local_db": USING_LOCAL_DB,
            "places_enabled": bool(api_key()), "google_enabled": bool(serper_key()),
            "sheets_email": sheets.service_email()}


@app.post("/api/run")
def start_run(body: RunIn):
    """Starts in the background. Rows are added to the job GET /api/run names."""
    fields = [{"name": f.name.strip(), "selector": (f.selector or "").strip() or None} for f in body.fields if f.name.strip()]
    try:
        runner.start(
            body.source, body.lines, fields, (body.instructions or "").strip() or None, body.visit_companies,
            body.per_search, body.pages, body.render_js, (body.next_selector or "").strip() or None, body.sheet_id,
        )
    except runner.RunError as e:
        raise HTTPException(400, str(e)) from e
    return runner.status()


@app.get("/api/run")
def run_status():
    return runner.status()


@app.post("/api/run/stop")
def stop_run():
    runner.stop()
    return runner.status()


@app.get("/api/jobs", response_model=list[JobSummary])
def list_jobs(db: Session = Depends(get_db)):
    jobs = db.scalars(select(ScrapeJob).order_by(ScrapeJob.id.desc()).limit(50)).all()
    return [JobSummary(id=j.id, url=j.url, status=j.status, method=j.method,
                       item_count=j.item_count, created_at=j.created_at) for j in jobs]


@app.get("/api/jobs/{job_id}", response_model=JobDetail)
def get_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(ScrapeJob, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return to_detail(job)


@app.delete("/api/jobs/{job_id}")
def delete_job(job_id: int, db: Session = Depends(get_db)):
    job = db.get(ScrapeJob, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    db.delete(job)
    db.commit()
    return {"deleted": job_id}


@app.get("/api/sheets", response_model=list[SheetOut])
def list_sheets(db: Session = Depends(get_db)):
    return [sheet_out(s) for s in db.scalars(select(GoogleSheet).order_by(GoogleSheet.name)).all()]


@app.post("/api/sheets", response_model=SheetOut)
def add_sheet(body: SheetIn, db: Session = Depends(get_db)):
    """Connects a sheet after checking that the backend can open it."""
    name = " ".join(body.name.split())
    try:
        sid = sheets.spreadsheet_id(body.link)
        for s in db.scalars(select(GoogleSheet)).all():
            if s.spreadsheet_id == sid:
                raise sheets.SheetError(f"This sheet is already connected as “{s.name}”.")
            if s.name.lower() == name.lower():
                raise sheets.SheetError(f"A sheet named “{s.name}” is already connected. Choose another name.")
        sheets.sheet_title(sid)
    except sheets.SheetError as e:
        raise HTTPException(400, str(e)) from e
    sheet = GoogleSheet(name=name, spreadsheet_id=sid)
    db.add(sheet)
    db.commit()
    return sheet_out(sheet)


@app.delete("/api/sheets/{sheet_id}")
def delete_sheet(sheet_id: int, db: Session = Depends(get_db)):
    """Only disconnects it; the Google Sheet and its rows stay as they are."""
    sheet = db.get(GoogleSheet, sheet_id)
    if not sheet:
        raise HTTPException(404, "Sheet not found")
    db.delete(sheet)
    db.commit()
    return {"deleted": sheet_id}


# --------------------------------------------------------------------------- frontend
# Serves the built UI (`npm run build` in frontend/). Keep this last: "/" matches every path,
# so any route added below it would never be reached.
DIST_DIR = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if DIST_DIR.is_dir():
    # Windows can map .js to text/plain in the registry, and browsers then refuse to run it
    mimetypes.add_type("text/javascript", ".js")
    app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="frontend")
