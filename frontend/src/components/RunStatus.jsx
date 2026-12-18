export default function RunStatus({ run, onStop }) {
  const running = run.status === "running";
  const sheet = run.sheet;
  if (!running && !run.warnings.length && !run.error && !sheet?.rows) return null;
  return (
    <div className="card" aria-live="polite">
      {running && (
        <>
          <div className="row-between">
            <div className="loading">
              <div className="spinner" />
              <span>
                {run.step}
                {run.sites_total > 0 && ` ${run.sites_done} of ${run.sites_total} websites`}
                {run.rows > 0 && ` · ${run.rows} results so far`}
                {sheet && ` · saving to “${sheet.name}”`}
              </span>
            </div>
            <button type="button" className="ghost-btn" onClick={onStop}>Stop</button>
          </div>
          {run.sites_total > 0 && (
            <div
              className="progress"
              role="progressbar"
              aria-label="Progress"
              aria-valuemin={0}
              aria-valuemax={run.sites_total}
              aria-valuenow={run.sites_done}
            >
              <div style={{ width: `${(run.sites_done / run.sites_total) * 100}%` }} />
            </div>
          )}
        </>
      )}
      {!running && sheet?.rows > 0 && (
        <div className="alert ok">
          {sheet.rows} row{sheet.rows > 1 ? "s" : ""} added to Google Sheet{" "}
          <a href={sheet.url} target="_blank" rel="noreferrer">{sheet.name}</a>
        </div>
      )}
      {run.error && <div className="alert error">{run.error}</div>}
      {run.warnings.map((w) => (
        <div className="alert warn" key={w}>{w}</div>
      ))}
    </div>
  );
}
