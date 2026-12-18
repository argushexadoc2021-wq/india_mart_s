import { useState } from "react";

export default function Sheets({ sheets, email, onAdd, onDelete }) {
  const [name, setName] = useState("");
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await onAdd({ name: name.trim(), link: link.trim() });
      setName("");
      setLink("");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card sheets">
      <h3>Google Sheets</h3>
      {!email ? (
        <p className="muted small">
          Not set up yet. Put the Google service account key file in the backend folder as{" "}
          <code>google-service-account.json</code> and restart the backend. The README explains how.
        </p>
      ) : (
        <>
          <ul>
            {sheets.map((s) => (
              <li key={s.id}>
                <a className="sheet-name" href={s.url} target="_blank" rel="noreferrer" title="Open in Google Sheets">{s.name}</a>
                <a className="open-sheet" href={s.url} target="_blank" rel="noreferrer">Open sheet ↗</a>
                <button
                  className="icon-btn small"
                  title="Disconnect (the sheet itself is not changed)"
                  aria-label={`Disconnect ${s.name}`}
                  onClick={() => window.confirm(`Disconnect “${s.name}”? The sheet itself is not changed.`) && onDelete(s.id)}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
          {sheets.length === 0 && <p className="muted small">No sheets connected yet.</p>}

          <form className="sheet-form" onSubmit={submit}>
            <input
              className="input"
              placeholder="Name, e.g. Coimbatore leads"
              aria-label="Sheet name"
              value={name}
              maxLength={100}
              onChange={(e) => setName(e.target.value)}
            />
            <input
              className="input"
              placeholder="Sheet link (https://docs.google.com/spreadsheets/d/…)"
              aria-label="Sheet link"
              value={link}
              onChange={(e) => setLink(e.target.value)}
            />
            <button className="ghost-btn" disabled={busy || !name.trim() || !link.trim()}>
              {busy ? "Checking…" : "Connect sheet"}
            </button>
            {error && <div className="alert error">{error}</div>}
          </form>
        </>
      )}
    </div>
  );
}
