import type { UnifiedShipment } from "./ship24";

export const FAVICON_SVG = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect width="64" height="64" rx="16" fill="#0f172a"/>
  <path d="M32 14L49 23.5V40.5L32 50L15 40.5V23.5L32 14Z" fill="none" stroke="#66cc99" stroke-width="3.5" stroke-linejoin="round"/>
  <path d="M15 23.5L32 33L49 23.5M32 33V50M23.5 18.75L40.5 28.25" fill="none" stroke="#66cc99" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>
</svg>`;

const FAVICON_LINK = `<link rel="icon" type="image/svg+xml" href="/favicon.svg">`;

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function safeUrl(raw: string | null | undefined): string {
  if (!raw) return "";
  const trimmed = raw.trim();
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  return "";
}

function prettyStatus(status: string): string {
  return status
    .replace(/_/g, " ")
    .split(" ")
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(" ");
}

function statusTone(status: string): "delivered" | "active" | "alert" | "pending" {
  if (status === "delivered") return "delivered";
  if (status === "in_transit" || status === "shipped" || status === "out_for_delivery") {
    return "active";
  }
  if (status === "exception" || status === "failed_attempt") return "alert";
  return "pending";
}

function formatDateShort(raw: string | null | undefined): string {
  if (!raw) return "";
  const iso = raw.match(/^(\d{4}-\d{2}-\d{2})/);
  return iso ? iso[1] : raw;
}

function relativeDaysLabel(ymd: string, now: Date): string {
  const m = ymd.match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return "";
  const targetUtc = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const todayUtc = Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate());
  const diffDays = Math.round((targetUtc - todayUtc) / 86400000);
  if (diffDays === 0) return "today";
  if (diffDays === 1) return "tomorrow";
  if (diffDays > 1) return `in ${diffDays} days`;
  return "";
}

function formatTimeAgo(raw: string | null | undefined, now: Date): string {
  if (!raw) return "";
  const ms = Date.parse(raw);
  if (Number.isNaN(ms)) return "";
  const diffSec = Math.floor((now.getTime() - ms) / 1000);
  if (diffSec < 0) return "";
  if (diffSec < 60) return "just now";
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

function formatEta(raw: string | null | undefined, now: Date): { text: string; isoDate: string } {
  if (!raw) return { text: "", isoDate: "" };
  const short = formatDateShort(raw);
  const iso = raw.match(/^(\d{4}-\d{2}-\d{2})/);
  if (iso) {
    const rel = relativeDaysLabel(iso[1], now);
    return {
      text: rel ? `ETA ${short} (${rel})` : `ETA ${short}`,
      isoDate: iso[1],
    };
  }
  return { text: `ETA ${short}`, isoDate: "" };
}

function renderCard(s: UnifiedShipment, now: Date): string {
  const title = s.itemName || s.store || s.trackingNumber || "Package";
  const badge = s.store || s.carrier || "";
  const tone = statusTone(s.status);
  const trackUrl = safeUrl(s.trackingUrl);

  const metaParts: string[] = [];
  if (s.carrier && s.carrier.toLowerCase() !== badge.toLowerCase()) {
    metaParts.push(s.carrier);
  }
  metaParts.push(prettyStatus(s.status));
  if (s.status === "delivered" && s.deliveredAt) {
    const d = formatDateShort(s.deliveredAt);
    if (d) metaParts.push(d);
  }
  if (s.lastLocation) {
    metaParts.push(s.lastLocation);
  }
  let etaHtml = "";
  if (s.status !== "delivered" && s.eta) {
    const eta = formatEta(s.eta, now);
    if (eta.isoDate) {
      etaHtml = ` · <span data-eta-date="${escapeHtml(eta.isoDate)}">${escapeHtml(eta.text)}</span>`;
    } else if (eta.text) {
      metaParts.push(eta.text);
    }
  }

  const titleHtml = trackUrl
    ? `<a class="title-link" href="${escapeHtml(trackUrl)}" target="_blank" rel="noopener noreferrer">${escapeHtml(title)}</a>`
    : `<span class="title-text">${escapeHtml(title)}</span>`;

  const badgeHtml = badge ? `<span class="badge">${escapeHtml(badge)}</span>` : "";

  const actions: string[] = [];
  if (s.trackingNumber) {
    actions.push(
      `<button class="chip" type="button" data-copy="${escapeHtml(s.trackingNumber)}" title="Copy tracking number">Tracking: <code>${escapeHtml(s.trackingNumber)}</code></button>`
    );
  }
  if (s.orderNumber && s.orderNumber !== s.trackingNumber) {
    actions.push(
      `<button class="chip" type="button" data-copy="${escapeHtml(s.orderNumber)}" title="Copy order number">Order: <code>${escapeHtml(s.orderNumber)}</code></button>`
    );
  }
  if (trackUrl) {
    actions.push(
      `<a class="chip chip-link" href="${escapeHtml(trackUrl)}" target="_blank" rel="noopener noreferrer">Track ↗</a>`
    );
  }
  if (s.status === "delivered") {
    const archiveId = s.source === "ship24" ? s.trackerId : (s.orderNumber || s.trackingNumber);
    if (archiveId) {
      actions.push(
        `<button class="chip chip-archive" type="button" data-archive-source="${escapeHtml(s.source)}" data-archive-id="${escapeHtml(archiveId)}">Archive</button>`
      );
    }
  } else if (s.source === "amazon") {
    const archiveId = s.orderNumber || s.trackingNumber;
    if (archiveId) {
      actions.push(
        `<button class="chip chip-delete" type="button" data-archive-source="amazon" data-archive-id="${escapeHtml(archiveId)}">Delete</button>`
      );
    }
  }

  let updatedHtml = "";
  if (s.status !== "delivered") {
    const lastUpdatedAt = s.updatedAt ?? s.events?.[0]?.occurrenceDatetime;
    const ago = formatTimeAgo(lastUpdatedAt, now);
    if (ago && lastUpdatedAt) {
      updatedHtml = ` · <span data-updated-at="${escapeHtml(lastUpdatedAt)}">Last updated: ${escapeHtml(ago)}</span>`;
    }
  }
  let eventsHtml = "";
  if (s.events && s.events.length > 0) {
    const rows = s.events
      .map((ev) => {
        const parts: string[] = [];
        if (ev.occurrenceDatetime) parts.push(formatDateShort(ev.occurrenceDatetime));
        if (ev.location) parts.push(ev.location);
        const sub = parts.length > 0 ? `<span class="ev-meta">${escapeHtml(parts.join(" · "))}</span>` : "";
        return `<li><span class="ev-status">${escapeHtml(ev.status || "Update")}</span>${sub}</li>`;
      })
      .join("");
    eventsHtml = `<details class="events"><summary>Recent updates (${s.events.length})</summary><ul>${rows}</ul></details>`;
  }

  return `<article class="card">
  <div class="card-top">
    <div class="card-title-row">
      <span class="dot dot-${tone}" aria-hidden="true"></span>
      ${titleHtml}
    </div>
    ${badgeHtml}
  </div>
  <p class="meta">${escapeHtml(metaParts.join(" · "))}${etaHtml}${updatedHtml}</p>
  ${actions.length > 0 ? `<div class="actions">${actions.join("")}</div>` : ""}
  ${eventsHtml}
</article>`;
}

export function renderUnauthorizedHtml(): string {
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
${FAVICON_LINK}
<title>Packages — Unauthorized</title>
<style>
  :root { color-scheme: light dark; }
  body {
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    font: 15px/1.5 -apple-system, BlinkMacSystemFont, "SF Pro Text", system-ui, sans-serif;
    background: Canvas; color: CanvasText;
  }
  .box { text-align: center; padding: 24px; opacity: 0.8; }
  h1 { margin: 0 0 6px; font-size: 18px; font-weight: 600; }
  p { margin: 0; font-size: 14px; }
</style>
</head>
<body>
  <div class="box">
    <h1>Unauthorized</h1>
    <p>Provide a valid <code>?token=</code> query parameter to view packages.</p>
  </div>
</body>
</html>`;
}

export function renderDashboardHtml(
  shipments: UnifiedShipment[],
  now: Date = new Date()
): string {
  const pending = shipments.filter((s) => s.status !== "delivered");
  const delivered = shipments.filter((s) => s.status === "delivered");

  const summary =
    shipments.length === 0
      ? "No active packages"
      : `${pending.length} in progress · ${delivered.length} delivered`;

  const sections: string[] = [];
  if (pending.length > 0) {
    sections.push(
      `<section data-section="pending"><h2>In Progress</h2><div class="list">${pending.map((s) => renderCard(s, now)).join("")}</div></section>`
    );
  }
  if (delivered.length > 0) {
    sections.push(
      `<section data-section="delivered"><div class="section-head"><h2>Delivered</h2><button class="refresh-btn" type="button" data-archive-all>Archive all</button></div><div class="list">${delivered.map((s) => renderCard(s, now)).join("")}</div></section>`
    );
  }
  if (sections.length === 0) {
    sections.push(`<div class="empty">No active packages right now.</div>`);
  }

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="color-scheme" content="light dark">
<meta name="theme-color" content="#f6f7f9" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#0f1115" media="(prefers-color-scheme: dark)">
<meta name="robots" content="noindex, nofollow">
${FAVICON_LINK}
<title>Packages</title>
<style>
  :root {
    color-scheme: light dark;
    --bg: #f6f7f9;
    --surface: #ffffff;
    --border: rgba(15, 23, 42, 0.08);
    --shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
    --text: #0f172a;
    --muted: #64748b;
    --chip-bg: #f1f5f9;
    --chip-hover: #e2e8f0;
    --badge-bg: #eef2f7;
    --badge-text: #334155;
    --green: #22c55e;
    --amber: #eab308;
    --coral: #f97316;
    --gray: #94a3b8;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0f1115;
      --surface: #171a21;
      --border: rgba(255, 255, 255, 0.08);
      --shadow: none;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --chip-bg: #222631;
      --chip-hover: #2d3342;
      --badge-bg: #242936;
      --badge-text: #cbd5e1;
      --green: #66cc99;
      --amber: #f2c94c;
      --coral: #ff9e6d;
      --gray: #64748b;
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--text);
    font: 15px/1.5 -apple-system, BlinkMacSystemFont, "SF Pro Text", "Inter", system-ui, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  main {
    max-width: 680px;
    margin: 0 auto;
    padding: 32px 18px 56px;
  }
  header {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
    margin-bottom: 24px;
  }
  h1 {
    margin: 0;
    font-size: 22px;
    font-weight: 650;
    letter-spacing: -0.02em;
  }
  .summary {
    margin: 2px 0 0;
    font-size: 13px;
    color: var(--muted);
  }
  .refresh-btn {
    appearance: none;
    border: 1px solid var(--border);
    background: var(--surface);
    color: var(--text);
    font: inherit;
    font-size: 13px;
    padding: 6px 12px;
    border-radius: 999px;
    cursor: pointer;
    transition: background 0.15s ease;
  }
  .refresh-btn:hover { background: var(--chip-bg); }
  section + section { margin-top: 28px; }
  h2 {
    margin: 0 0 10px 2px;
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--muted);
  }
  .section-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin: 0 2px 10px;
  }
  .section-head h2 { margin: 0; }
  .refresh-btn:disabled, .chip:disabled { opacity: 0.5; cursor: default; }
  .list {
    display: flex;
    flex-direction: column;
    gap: 10px;
  }
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    box-shadow: var(--shadow);
    border-radius: 14px;
    padding: 14px 16px;
  }
  .card-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }
  .card-title-row {
    display: flex;
    align-items: center;
    gap: 10px;
    min-width: 0;
  }
  .dot {
    width: 10px;
    height: 10px;
    border-radius: 3px;
    flex: 0 0 auto;
  }
  .dot-delivered { background: var(--green); }
  .dot-active { background: var(--amber); }
  .dot-alert { background: var(--coral); }
  .dot-pending { background: var(--gray); }
  .title-link, .title-text {
    font-weight: 600;
    font-size: 15px;
    color: var(--text);
    text-decoration: none;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .title-link:hover { text-decoration: underline; }
  .badge {
    flex: 0 0 auto;
    font-size: 12px;
    font-weight: 500;
    padding: 2px 9px;
    border-radius: 999px;
    background: var(--badge-bg);
    color: var(--badge-text);
  }
  .meta {
    margin: 6px 0 0 20px;
    font-size: 13px;
    color: var(--muted);
  }
  .actions {
    margin: 10px 0 0 20px;
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  .chip {
    appearance: none;
    border: none;
    background: var(--chip-bg);
    color: var(--text);
    font: inherit;
    font-size: 12px;
    padding: 4px 9px;
    border-radius: 8px;
    cursor: pointer;
    text-decoration: none;
    display: inline-flex;
    align-items: center;
    gap: 4px;
    transition: background 0.15s ease;
  }
  .chip:hover { background: var(--chip-hover); }
  .chip code {
    font-family: ui-monospace, "SF Mono", Menlo, monospace;
    font-size: 11.5px;
  }
  .events {
    margin: 10px 0 0 20px;
    font-size: 12.5px;
    color: var(--muted);
  }
  .events summary {
    cursor: pointer;
    user-select: none;
  }
  .events ul {
    list-style: none;
    margin: 8px 0 0;
    padding: 0 0 0 10px;
    border-left: 2px solid var(--border);
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .events li {
    display: flex;
    flex-direction: column;
    gap: 1px;
  }
  .ev-status { color: var(--text); }
  .ev-meta { font-size: 11.5px; color: var(--muted); }
  .empty {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 36px 20px;
    text-align: center;
    color: var(--muted);
  }
</style>
</head>
<body>
<main>
  <header>
    <div>
      <h1>Packages</h1>
      <p class="summary">${escapeHtml(summary)}</p>
    </div>
    <button class="refresh-btn" type="button" onclick="location.reload()">Refresh</button>
  </header>
  ${sections.join("")}
</main>
<script>
// Recompute relative ETA labels using the visitor's local calendar date
(function() {
  const now = new Date();
  const todayUtc = Date.UTC(now.getFullYear(), now.getMonth(), now.getDate());
  for (const el of document.querySelectorAll("[data-eta-date]")) {
    const ymd = el.getAttribute("data-eta-date") || "";
    const m = ymd.match(/^(\d{4})-(\d{2})-(\d{2})$/);
    if (!m) continue;
    const diff = Math.round((Date.UTC(+m[1], +m[2] - 1, +m[3]) - todayUtc) / 86400000);
    const rel = diff === 0 ? "today" : diff === 1 ? "tomorrow" : diff > 1 ? "in " + diff + " days" : "";
    el.textContent = rel ? "ETA " + ymd + " (" + rel + ")" : "ETA " + ymd;
  }
  for (const el of document.querySelectorAll("[data-updated-at]")) {
    const raw = el.getAttribute("data-updated-at") || "";
    const ms = Date.parse(raw);
    if (Number.isNaN(ms)) continue;
    const sec = Math.floor((now.getTime() - ms) / 1000);
    if (sec < 0) continue;
    const ago = sec < 60 ? "just now" : sec < 3600 ? Math.floor(sec / 60) + "m ago" : sec < 86400 ? Math.floor(sec / 3600) + "h ago" : Math.floor(sec / 86400) + "d ago";
    el.textContent = "Last updated: " + ago;
  }
})();
function getToken() {
  return new URLSearchParams(location.search).get("token") || "";
}
function updateSummary() {
  const pending = document.querySelectorAll('section:not([data-section="delivered"]) .card').length;
  const delivered = document.querySelectorAll('section[data-section="delivered"] .card').length;
  const el = document.querySelector(".summary");
  if (el) {
    el.textContent = pending + delivered === 0
      ? "No active packages"
      : pending + " in progress · " + delivered + " delivered";
  }
  if (pending === 0) {
    const sec = document.querySelector('section[data-section="pending"]');
    if (sec) sec.remove();
  }
  if (delivered === 0) {
    const sec = document.querySelector('section[data-section="delivered"]');
    if (sec) sec.remove();
  }
  if (pending + delivered === 0 && !document.querySelector(".empty")) {
    const empty = document.createElement("div");
    empty.className = "empty";
    empty.textContent = "No active packages right now.";
    document.querySelector("main").appendChild(empty);
  }
}
document.addEventListener("click", async (e) => {
  const copyBtn = e.target.closest("button[data-copy]");
  if (copyBtn) {
    const val = copyBtn.getAttribute("data-copy");
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      const orig = copyBtn.innerHTML;
      copyBtn.textContent = "Copied!";
      setTimeout(() => { copyBtn.innerHTML = orig; }, 1200);
    } catch {}
    return;
  }

  const archiveBtn = e.target.closest("button[data-archive-id]");
  if (archiveBtn) {
    const source = archiveBtn.getAttribute("data-archive-source");
    const id = archiveBtn.getAttribute("data-archive-id");
    if (!source || !id) return;
    const origLabel = archiveBtn.textContent || "Archive";
    archiveBtn.disabled = true;
    archiveBtn.textContent = origLabel === "Delete" ? "Deleting…" : "Archiving…";
    try {
      const tok = getToken();
      const res = await fetch("/shipments/archive", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(tok ? { Authorization: "Bearer " + tok } : {}),
        },
        body: JSON.stringify({ source, id }),
      });
      if (res.ok) {
        const card = archiveBtn.closest(".card");
        if (card) card.remove();
        updateSummary();
      } else {
        archiveBtn.disabled = false;
        archiveBtn.textContent = origLabel;
      }
    } catch {
      archiveBtn.disabled = false;
      archiveBtn.textContent = origLabel;
    }
    return;
  }

  const archiveAllBtn = e.target.closest("button[data-archive-all]");
  if (archiveAllBtn) {
    archiveAllBtn.disabled = true;
    archiveAllBtn.textContent = "Archiving…";
    try {
      const tok = getToken();
      const res = await fetch("/shipments/archive-delivered", {
        method: "POST",
        headers: tok ? { Authorization: "Bearer " + tok } : {},
      });
      if (res.ok) {
        const sec = document.querySelector('section[data-section="delivered"]');
        if (sec) sec.remove();
        updateSummary();
      } else {
        archiveAllBtn.disabled = false;
        archiveAllBtn.textContent = "Archive all";
      }
    } catch {
      archiveAllBtn.disabled = false;
      archiveAllBtn.textContent = "Archive all";
    }
  }
});
</script>
</body>
</html>`;
}
