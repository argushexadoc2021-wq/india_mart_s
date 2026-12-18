import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import ScrapeForm from "./components/ScrapeForm";
import RunStatus from "./components/RunStatus";
import Results from "./components/Results";
import BusinessResults from "./components/BusinessResults";
import History from "./components/History";
import Sheets from "./components/Sheets";

export default function App() {
  const [health, setHealth] = useState({ ai_enabled: false, places_enabled: true, google_enabled: true });
  const [serverDown, setServerDown] = useState(false);
  const [run, setRun] = useState(null);
  const [job, setJob] = useState(null);
  const [jobs, setJobs] = useState([]);
  const [sheets, setSheets] = useState([]);
  const [openId, setOpenId] = useState(null);
  const [error, setError] = useState("");
  const latest = useRef(0);

  const running = run?.status === "running";
  const loadJobs = () => api.jobs().then(setJobs).catch(() => {});
  const loadRun = () => api.run().then(setRun).catch(() => {});
  const loadSheets = () => api.sheets().then(setSheets).catch(() => {});

  useEffect(() => {
    api.health().then(setHealth).catch(() => setServerDown(true));
    loadSheets();
    // Coming back while a search is running: show it
    api
      .run()
      .then((r) => {
        setRun(r);
        if (r.status === "running") setOpenId(r.job_id);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!running) return;
    const t = setInterval(loadRun, 1500);
    return () => clearInterval(t);
  }, [running]);

  useEffect(() => {
    loadJobs();
  }, [run?.job_id, run?.status, run?.rows]);

  // The open job gains rows while it runs; other jobs never change
  const version = run?.job_id === openId ? `${run?.rows}-${run?.status}` : "";
  useEffect(() => {
    const id = ++latest.current; // ignore replies that arrive out of order
    if (openId == null) {
      setJob(null);
      return;
    }
    api
      .job(openId)
      .then((j) => id === latest.current && setJob(j))
      .catch((e) => id === latest.current && setError(e.message));
  }, [openId, version]);

  async function start(payload) {
    setError("");
    try {
      const r = await api.startRun(payload);
      setJob(null);
      setRun(r);
      setOpenId(r.job_id);
    } catch (e) {
      setError(e.message);
    }
  }

  async function removeJob(id) {
    await api.deleteJob(id).catch(() => {});
    if (openId === id) setOpenId(null);
    loadJobs();
    loadRun();
  }

  const showsRun = run?.job_id != null && (openId === run.job_id || running);
  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <img className="logo" src="/logo.png" alt="Argus" /> Web Scraper
        </div>
        <div className="badges">
          {health.local_db && (
            <span className="badge" title="Set DATABASE_URL in backend/.env to use Supabase">
              Local database
            </span>
          )}
          <span className={`badge ${health.ai_enabled ? "on" : ""}`}>
            {health.ai_enabled ? `AI mode on · ${health.ai_provider === "gemini" ? "Gemini" : "Claude"}` : "AI mode off"}
          </span>
        </div>
      </header>

      {serverDown && (
        <div className="alert error">
          Cannot reach the backend. Start it with <code>uvicorn app.main:app</code> in the backend folder.
        </div>
      )}

      <main className="layout">
        <section className="main-col">
          <ScrapeForm
            onSubmit={start}
            running={running}
            aiEnabled={health.ai_enabled}
            placesEnabled={health.places_enabled}
            googleEnabled={health.google_enabled}
            sheets={sheets}
          />
          {error && <div className="alert error">{error}</div>}
          {showsRun && <RunStatus run={run} onStop={() => api.stopRun().then(setRun).catch((e) => setError(e.message))} />}
          {job && (job.status !== "pending" || job.rows.length > 0) && <Results job={job} />}
          {openId != null && openId === run?.job_id && run.google?.length > 0 && <BusinessResults rows={run.google} />}
        </section>
        <aside className="side-col">
          <Sheets
            sheets={sheets}
            email={health.sheets_email}
            onAdd={(payload) => api.addSheet(payload).then(loadSheets)}
            onDelete={(id) => api.deleteSheet(id).catch((e) => setError(e.message)).then(loadSheets)}
          />
          <History
            jobs={jobs}
            activeId={openId}
            onOpen={(id) => {
              setError("");
              setOpenId(id);
            }}
            onDelete={removeJob}
          />
        </aside>
      </main>
    </div>
  );
}
