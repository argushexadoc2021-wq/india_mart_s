export default function History({ jobs, activeId, onOpen, onDelete }) {
  return (
    <div className="card history">
      <h3>History</h3>
      {jobs.length === 0 && <p className="muted small">No scrapes yet.</p>}
      <ul>
        {jobs.map((j) => {
          let host = j.url;
          try {
            if (!j.url.includes("  |  ")) host = new URL(j.url).hostname;
          } catch {}
          return (
            <li key={j.id} className={j.id === activeId ? "active" : ""} onClick={() => onOpen(j.id)}>
              <div className="h-main">
                <span className={`dot ${j.status}`} />
                <span className="h-host" title={j.url}>
                  {host}
                </span>
              </div>
              <div className="h-meta">
                <span>
                  {j.status === "success" ? `${j.item_count} items` : j.status === "pending" ? "running" : j.status}
                </span>
                <span>{new Date(j.created_at).toLocaleString()}</span>
                <button
                  className="icon-btn small"
                  title="Delete"
                  onClick={(e) => {
                    e.stopPropagation();
                    onDelete(j.id);
                  }}
                >
                  ×
                </button>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
