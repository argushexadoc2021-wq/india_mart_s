import { useEffect, useState } from "react";

const emptyField = () => ({ name: "", selector: "" });
const SUGGESTIONS = ["Company name", "Mobile number", "Email", "Address", "Products", "GST number"];

const SUPPLIER_PAGES = [[1, "Closest category only"], [3, "3 similar categories"], [5, "5 similar categories"]];
const SOURCES = {
  maps: {
    label: "Google Maps",
    hint: "Finds businesses on Google Maps, then reads each one's website. For more than 60, add a line per city or area.",
    example: "CNC machine companies in Coimbatore\nCNC machine companies in Tiruppur",
    pagesLabel: "Pages to search",
    pages: [[1, "1 page (up to 20)"], [2, "2 pages (up to 40)"], [3, "3 pages (up to 60, Google's maximum)"]],
    start: 3,
  },
  google: {
    label: "Google Search",
    hint: "Searches Google and opens every result to find your information. Leave the information empty to list only the results.",
    example: "best CNC machine manufacturers in Tamil Nadu",
    pagesLabel: "Pages to search",
    pages: [1, 2, 3, 5, 10].map((n) => [n, `${n} page${n > 1 ? "s" : ""} (about ${n * 10} results)`]),
    start: 1,
  },
  indiamart: {
    label: "IndiaMART",
    hint: "Finds suppliers on IndiaMART and reads their website or profile. Type a product and a city.",
    example: "CNC machines in Coimbatore\nwater tanks in Chennai",
    pagesLabel: "How much to search",
    pages: SUPPLIER_PAGES,
    start: 1,
  },
  exportersindia: {
    label: "ExportersIndia",
    hint: "Finds suppliers on ExportersIndia and reads their website or profile. Type a product and a city.",
    example: "CNC machines in Chennai\nLED lights",
    pagesLabel: "How much to search",
    pages: SUPPLIER_PAGES,
    start: 1,
  },
  link: {
    label: "Website link",
    hint: "Reads the links you paste.",
    example: "https://dir.indiamart.com/impcat/cnc-machines.html\nhttps://www.example.com/products",
  },
};

// A link is read; anything else is searched for in the chosen place. Google links become a search too.
const isLink = (t) => /^(https?:\/\/|www\.)/i.test(t) || /^[^\s/]+\.[a-z]{2,}(:\d+)?([/?#]|$)/i.test(t);
const hostOf = (t) => {
  try {
    return new URL(/^https?:\/\//i.test(t) ? t : `https://${t}`).hostname.replace(/^www\./, "");
  } catch {
    return "";
  }
};
const isGoogle = (t) => /^google\.[a-z.]+$/.test(hostOf(t));
const isDirectory = (t) => /(^|\.)(indiamart|tradeindia|exportersindia|justdial|sulekha)\.com$/.test(hostOf(t));
const isHomePage = (t) => /^(https?:\/\/)?[^/?#]+\/?$/i.test(t);
const wantsContact = (f) => /mobile|phone|contact|whats ?app|e-?mail|gst/i.test(f.name);

export default function ScrapeForm({ onSubmit, running, aiEnabled, placesEnabled, googleEnabled, sheets = [] }) {
  const [source, setSource] = useState("maps");
  const [text, setText] = useState("");
  const [fields, setFields] = useState([emptyField()]);
  const [instructions, setInstructions] = useState("");
  const [perSearch, setPerSearch] = useState({}); // source -> chosen number of pages
  const [visitChoice, setVisitChoice] = useState(null); // null: decide automatically
  const [pages, setPages] = useState(1);
  const [nextSelector, setNextSelector] = useState("");
  const [renderJs, setRenderJs] = useState(false);
  const [showSelectors, setShowSelectors] = useState(false);
  useEffect(() => setShowSelectors(!aiEnabled), [aiEnabled]);
  const [sheetId, setSheetId] = useState(() => localStorage.getItem("sheetId") || "");
  const sheet = sheets.find((s) => String(s.id) === sheetId);
  const chooseSheet = (id) => {
    setSheetId(id);
    localStorage.setItem("sheetId", id);
  };

  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const links = lines.filter((l) => isLink(l) && !isGoogle(l));
  const hasWords = lines.length > links.length;
  const src = SOURCES[source];
  const usesGoogle = source === "google" || (source === "link" && lines.some(isGoogle));
  const noKey = (source === "maps" && !placesEnabled) || (usesGoogle && !googleEnabled);
  const hasLinks = links.length > 0;
  const autoVisit = hasLinks && fields.some(wantsContact) && links.every((l) => isDirectory(l) || isHomePage(l));
  const visit = visitChoice ?? autoVisit;
  const readsPage = hasLinks && !visit;

  const update = (i, key, value) =>
    setFields((fs) => fs.map((f, idx) => (idx === i ? { ...f, [key]: value } : f)));
  const add = () => setFields((fs) => [...fs, emptyField()]);
  const remove = (i) => setFields((fs) => (fs.length > 1 ? fs.filter((_, idx) => idx !== i) : [emptyField()]));
  const suggest = (name) =>
    setFields((fs) => [...fs.filter((f) => f.name.trim()), { name, selector: "" }]);
  const used = fields.map((f) => f.name.trim().toLowerCase());

  function submit(e) {
    e.preventDefault();
    const clean = fields
      .filter((f) => f.name.trim())
      .map((f) => ({ name: f.name.trim(), selector: (readsPage && showSelectors && f.selector.trim()) || null }));
    onSubmit({
      source,
      lines,
      fields: clean,
      instructions: instructions.trim() || null,
      visit_companies: visit,
      per_search: perSearch[source] ?? src.start ?? 1,
      pages: Math.min(50, Math.max(1, Number(pages) || 1)),
      render_js: readsPage && renderJs,
      next_selector: (hasLinks && pages > 1 && nextSelector.trim()) || null,
      sheet_id: sheet ? sheet.id : null,
    });
  }

  return (
    <form className="card form" onSubmit={submit}>
      <label className="label" htmlFor="source">Where to search</label>
      <select id="source" className="input" value={source} onChange={(e) => setSource(e.target.value)}>
        {Object.entries(SOURCES).map(([key, s]) => (
          <option key={key} value={key}>{s.label}</option>
        ))}
      </select>
      <p className="hint">{src.hint}</p>

      <label className="label" htmlFor="where">
        {source === "link" ? "Links, one per line" : "What are you looking for? One search per line"}
      </label>
      <textarea
        id="where"
        className="input"
        rows={3}
        placeholder={src.example}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />

      <div className="row-between">
        <span className="label">What information do you need?{source === "google" && " (optional)"}</span>
        {readsPage && (
          <button type="button" className="link-btn" onClick={() => setShowSelectors((s) => !s)}>
            {showSelectors ? "Hide CSS selectors" : "Use CSS selectors"}
          </button>
        )}
      </div>

      <div className="fields">
        {fields.map((f, i) => (
          <div className="field-row" key={i}>
            <input
              className="input"
              aria-label={`Information ${i + 1}`}
              placeholder="Type anything, e.g. Mobile number, Owner name, Price"
              value={f.name}
              maxLength={100}
              onChange={(e) => update(i, "name", e.target.value)}
            />
            {readsPage && showSelectors && (
              <input
                className="input mono"
                aria-label={`CSS selector ${i + 1}`}
                placeholder="CSS selector (optional) e.g. .price or img@src"
                value={f.selector}
                onChange={(e) => update(i, "selector", e.target.value)}
              />
            )}
            <button type="button" className="icon-btn" onClick={() => remove(i)} title="Remove" aria-label="Remove">
              ×
            </button>
          </div>
        ))}
        <div className="chips">
          <button type="button" className="ghost-btn" onClick={add}>+ Add field</button>
          {SUGGESTIONS.filter((s) => !used.includes(s.toLowerCase())).map((s) => (
            <button type="button" className="chip" key={s} onClick={() => suggest(s)}>+ {s}</button>
          ))}
        </div>
      </div>

      {aiEnabled && (
        <>
          <label className="label" htmlFor="instructions">Extra instructions (optional)</label>
          <input
            id="instructions"
            className="input"
            placeholder="e.g. Only manufacturers, not dealers"
            value={instructions}
            maxLength={1000}
            onChange={(e) => setInstructions(e.target.value)}
          />
        </>
      )}

      {hasLinks && (
        <label className="check">
          <input type="checkbox" checked={visit} onChange={(e) => setVisitChoice(e.target.checked)} />
          <span>
            Open company websites{" "}
            <span className="muted">
              (for directories like IndiaMART: reads every company's website linked on the page. Off: reads only the page
              itself)
            </span>
          </span>
        </label>
      )}

      {(src.pages || hasLinks) && (
        <div className="pages-row">
          {src.pages && (
            <div>
              <label className="label" htmlFor="per-search">{src.pagesLabel}</label>
              <select
                id="per-search"
                className="input"
                value={perSearch[source] ?? src.start}
                onChange={(e) => setPerSearch((p) => ({ ...p, [source]: Number(e.target.value) }))}
              >
                {src.pages.map(([n, label]) => (
                  <option key={n} value={n}>{label}</option>
                ))}
              </select>
            </div>
          )}
          {hasLinks && (
            <div className="pages-box">
              <label className="label" htmlFor="pages">Pages per link</label>
              <input
                id="pages"
                className="input"
                type="number"
                min={1}
                max={50}
                value={pages}
                onChange={(e) => setPages(e.target.value)}
              />
            </div>
          )}
          {hasLinks && pages > 1 && (
            <div className="grow">
              <label className="label" htmlFor="next-selector">Next button selector (optional)</label>
              <input
                id="next-selector"
                className="input mono"
                placeholder="Found automatically, e.g. li.next a or button.load-more"
                value={nextSelector}
                onChange={(e) => setNextSelector(e.target.value)}
              />
            </div>
          )}
        </div>
      )}

      {readsPage && (
        <label className="check">
          <input type="checkbox" checked={renderJs} onChange={(e) => setRenderJs(e.target.checked)} />
          <span>
            Always use a real browser{" "}
            <span className="muted">(slower; JavaScript sites are detected automatically)</span>
          </span>
        </label>
      )}

      {sheets.length > 0 && (
        <>
          <label className="label" htmlFor="sheet">Save to Google Sheet</label>
          <select id="sheet" className="input" value={sheet ? sheetId : ""} onChange={(e) => chooseSheet(e.target.value)}>
            <option value="">Don't save to a sheet</option>
            {sheets.map((s) => (
              <option key={s.id} value={String(s.id)}>{s.name}</option>
            ))}
          </select>
        </>
      )}

      {!aiEnabled && (
        <p className="hint">
          AI is off: give a CSS selector per field, or use built-in fields (company name, mobile, phone, email, website,
          GST, title, headings, links, images, prices).
        </p>
      )}
      {source === "maps" && !placesEnabled && (
        <div className="alert warn">
          Google Maps needs <code>GOOGLE_MAPS_API_KEY</code> in backend/.env. The README explains how to get a key.
        </div>
      )}
      {usesGoogle && !googleEnabled && (
        <div className="alert warn">
          Google Search needs a key. Sign up at{" "}
          <a href="https://serper.dev" target="_blank" rel="noreferrer">serper.dev</a>, copy the API key, add the line{" "}
          <code>SERPER_API_KEY=your key</code> to backend/.env, then refresh this page.
        </div>
      )}

      <button className="primary-btn" disabled={running || !lines.length || (noKey && hasWords) || (source !== "google" && !used.some(Boolean))}>
        {running ? "Working…" : "Get information"}
      </button>
    </form>
  );
}
