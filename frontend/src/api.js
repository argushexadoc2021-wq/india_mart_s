async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body.detail === "string") msg = body.detail;
      else if (Array.isArray(body.detail)) msg = body.detail.map((d) => d.msg).join(", ");
    } catch {}
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
  health: () => request("/health"),
  run: () => request("/run"),
  startRun: (payload) => request("/run", { method: "POST", body: JSON.stringify(payload) }),
  stopRun: () => request("/run/stop", { method: "POST" }),
  jobs: () => request("/jobs"),
  job: (id) => request(`/jobs/${id}`),
  deleteJob: (id) => request(`/jobs/${id}`, { method: "DELETE" }),
  sheets: () => request("/sheets"),
  addSheet: (payload) => request("/sheets", { method: "POST", body: JSON.stringify(payload) }),
  deleteSheet: (id) => request(`/sheets/${id}`, { method: "DELETE" }),
};
