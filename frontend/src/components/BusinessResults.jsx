export default function BusinessResults({ rows }) {
  return (
    <div className="card">
      <div className="row-between">
        <h3>
          Google Maps list: {rows.length} business{rows.length === 1 ? "" : "es"}
        </h3>
        <span className="maps-credit" translate="no">Google Maps</span>
      </div>
      <p className="muted small">
        Includes companies without a website. Shown only until your next search: Google's terms don't allow storing
        or exporting this list.
      </p>
      {rows.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>#</th>
                <th>Company</th>
                <th>Phone</th>
                <th>Address</th>
                <th>Website</th>
                <th>Rating</th>
                <th>Map</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.id || i}>
                  <td className="muted">{i + 1}</td>
                  <td>{r.name}</td>
                  <td className="nowrap">
                    {r.phone ? <a href={`tel:${r.phone.replace(/\s/g, "")}`}>{r.phone}</a> : <span className="muted">—</span>}
                  </td>
                  <td>{r.address}</td>
                  <td>
                    {r.website ? (
                      <a href={r.website} target="_blank" rel="noreferrer">{r.website}</a>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                  <td className="nowrap">{r.rating != null ? `${r.rating} (${r.reviews ?? 0})` : <span className="muted">—</span>}</td>
                  <td className="nowrap">{r.maps_url && <a href={r.maps_url} target="_blank" rel="noreferrer">Open</a>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
