export default function RunStatus({ run, onStop }) {
  const running = run.status === "running";
  if (!running && !run.warnings.length && !run.error) return null;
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
      {run.error && <div className="alert error">{run.error}</div>}
      {run.warnings.map((w) => (
        <div className="alert warn" key={w}>{w}</div>
      ))}
    </div>
  );
}
