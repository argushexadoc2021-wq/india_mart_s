function download(filename, content, type) {
  const blob = new Blob([content], { type });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
}

// +91 98430 12345, 0422..., possibly several separated by commas
const PHONE = /^(\+\d{1,3} ?\d{7,12}|0\d{9,10})$/;
const isPhones = (v) => typeof v === "string" && v !== "" && v.split(", ").every((p) => PHONE.test(p));

function csvCell(value) {
  let v = String(value ?? "");
  if (isPhones(v)) {
    v = v.replace(/\+/g, ""); // Excel turns "+91..." into a number like 9.2E+11
    if (/^\d+$/.test(v)) v = "'" + v; // ...and drops the leading 0 of a landline
  } else if (/^[=+\-@\t\r]/.test(v) && Number.isNaN(Number(v))) {
    v = "'" + v; // text from a website must not run as an Excel formula
  }
  return `"${v.replace(/"/g, '""')}"`;
}

function toCSV(columns, rows) {
  const lines = [columns.map(csvCell), ...rows.map((r) => columns.map((c) => csvCell(r[c])))];
  return "\uFEFF" + lines.map((l) => l.join(",")).join("\n"); // the BOM makes Excel read ₹ and Hindi correctly
}

const isUrl = (v) => typeof v === "string" && /^https?:\/\//.test(v);
const isImage = (v) => isUrl(v) && /\.(png|jpe?g|gif|webp|svg|avif)(\?|$)/i.test(v);

function Cell({ value }) {
  if (isImage(value)) return <img className="thumb" src={value} alt="" loading="lazy" />;
  if (isUrl(value))
    return (
      <a href={value} target="_blank" rel="noreferrer">
        {value}
      </a>
    );
  if (isPhones(value))
    return value.split(", ").map((p) => (
      <div key={p} className="nowrap">
        {p}{" "}
        {/^\+91 [6-9]/.test(p) && (
          <a href={`https://wa.me/${p.replace(/\D/g, "")}`} target="_blank" rel="noreferrer">WhatsApp</a>
        )}
      </div>
    ));
  if (typeof value === "string" && value.length > 60) return <div className="long">{value}</div>;
  return value || <span className="muted">—</span>;
}

export default function Results({ job }) {
  if (job.status === "failed") {
    return (
      <div className="card">
        <h3>Scrape failed</h3>
        <p className="alert error">{job.error}</p>
      </div>
    );
  }

  const columns = job.fields.map((f) => f.name);
  const rows = job.rows;
  const host = (() => {
    try {
      return new URL(job.url).hostname || "data";
    } catch {
      return "data";
    }
  })();

  return (
    <div className="card">
      <div className="row-between">
        <div>
          <h3>
            {rows.length} result{rows.length === 1 ? "" : "s"}
          </h3>
          <p className="muted small">
            {job.url}
          </p>
        </div>
        {rows.length > 0 && (
          <div className="actions">
            <button
              className="ghost-btn"
              onClick={() => download(`${host}.csv`, toCSV(columns, rows), "text/csv")}
            >
              Export CSV
            </button>
            <button
              className="ghost-btn"
              onClick={() =>
                download(`${host}.json`, JSON.stringify(rows, null, 2), "application/json")
              }
            >
              Export JSON
            </button>
          </div>
        )}
      </div>

      {rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>#</th>
                {columns.map((c) => (
                  <th key={c}>{c}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i}>
                  <td className="muted">{i + 1}</td>
                  {columns.map((c) => (
                    <td key={c}>
                      <Cell value={r[c]} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
