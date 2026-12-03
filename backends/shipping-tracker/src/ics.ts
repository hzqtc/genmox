import type { UnifiedShipment } from "./ship24";

const MONTHS: Record<string, number> = {
  jan: 1,
  january: 1,
  feb: 2,
  february: 2,
  mar: 3,
  march: 3,
  apr: 4,
  april: 4,
  may: 5,
  jun: 6,
  june: 6,
  jul: 7,
  july: 7,
  aug: 8,
  august: 8,
  sep: 9,
  sept: 9,
  september: 9,
  oct: 10,
  october: 10,
  nov: 11,
  november: 11,
  dec: 12,
  december: 12,
};

const WEEKDAYS: Record<string, number> = {
  sunday: 0,
  sun: 0,
  monday: 1,
  mon: 1,
  tuesday: 2,
  tue: 2,
  tues: 2,
  wednesday: 3,
  wed: 3,
  thursday: 4,
  thu: 4,
  thur: 4,
  thurs: 4,
  friday: 5,
  fri: 5,
  saturday: 6,
  sat: 6,
};

function pad2(n: number): string {
  return String(n).padStart(2, "0");
}

function formatYmd(year: number, month: number, day: number): string {
  return `${year}${pad2(month)}${pad2(day)}`;
}

function addDaysYmd(ymd: string, days: number): string {
  const y = Number(ymd.slice(0, 4));
  const m = Number(ymd.slice(4, 6)) - 1;
  const d = Number(ymd.slice(6, 8));
  const dt = new Date(Date.UTC(y, m, d + days));
  return formatYmd(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
}

/**
 * Parses an ISO timestamp or human-readable Amazon ETA (e.g. "tomorrow",
 * "Tuesday", "Dec 5", "Tue, Dec 5") into an ICS DATE string `YYYYMMDD`.
 */
export function parseDateToYmd(
  raw: string | null | undefined,
  referenceDate: Date = new Date()
): string | null {
  if (!raw) return null;
  const s = raw.trim();
  if (!s) return null;

  // ISO-8601 date prefix: preserve the local calendar date directly (e.g. 2026-11-24T10:31:31-08:00 -> 20261124)
  const isoMatch = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (isoMatch) {
    return `${isoMatch[1]}${isoMatch[2]}${isoMatch[3]}`;
  }

  const lower = s.toLowerCase();
  const refYmd = formatYmd(
    referenceDate.getUTCFullYear(),
    referenceDate.getUTCMonth() + 1,
    referenceDate.getUTCDate()
  );

  if (/\btoday\b/.test(lower)) return refYmd;
  if (/\btomorrow\b/.test(lower)) return addDaysYmd(refYmd, 1);

  // Month Day[, Year] e.g. "Tue, Dec 5" or "December 5, 2026"
  const monthDayMatch = lower.match(
    /\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(\d{1,2})(?:,?\s+(\d{4}))?\b/
  );
  if (monthDayMatch) {
    const month = MONTHS[monthDayMatch[1]];
    const day = Number(monthDayMatch[2]);
    let year = monthDayMatch[3] ? Number(monthDayMatch[3]) : referenceDate.getUTCFullYear();
    // Handle year rollover (e.g. in December seeing "Jan 3")
    if (!monthDayMatch[3] && month < referenceDate.getUTCMonth() + 1 - 6) {
      year += 1;
    }
    if (month && day >= 1 && day <= 31) {
      return formatYmd(year, month, day);
    }
  }

  // Weekday only e.g. "Tuesday"
  const weekdayMatch = lower.match(
    /\b(sunday|monday|tuesday|wednesday|thursday|friday|saturday|sun|mon|tues?|wed|thurs?|fri|sat)\b/
  );
  if (weekdayMatch) {
    const targetDow = WEEKDAYS[weekdayMatch[1]];
    const currentDow = referenceDate.getUTCDay();
    let delta = (targetDow - currentDow + 7) % 7;
    if (delta === 0) delta = 7;
    return addDaysYmd(refYmd, delta);
  }

  const parsedMs = Date.parse(s);
  if (!Number.isNaN(parsedMs)) {
    const dt = new Date(parsedMs);
    return formatYmd(dt.getUTCFullYear(), dt.getUTCMonth() + 1, dt.getUTCDate());
  }

  return null;
}

function escapeIcsText(value: string): string {
  return value
    .replace(/\\/g, "\\\\")
    .replace(/\r?\n/g, "\\n")
    .replace(/;/g, "\\;")
    .replace(/,/g, "\\,");
}

function formatUtcStamp(date: Date): string {
  return (
    `${date.getUTCFullYear()}${pad2(date.getUTCMonth() + 1)}${pad2(date.getUTCDate())}` +
    `T${pad2(date.getUTCHours())}${pad2(date.getUTCMinutes())}${pad2(date.getUTCSeconds())}Z`
  );
}

function prettyStatus(status: string): string {
  return status
    .replace(/_/g, " ")
    .split(" ")
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(" ");
}

export function buildShipmentsIcs(
  shipments: UnifiedShipment[],
  now: Date = new Date()
): string {
  const dtstamp = formatUtcStamp(now);
  const lines: string[] = [
    "BEGIN:VCALENDAR",
    "VERSION:2.0",
    "PRODID:-//GenMoX//Shipping Tracker//EN",
    "CALSCALE:GREGORIAN",
    "METHOD:PUBLISH",
    "X-WR-CALNAME:Package Deliveries",
    "REFRESH-INTERVAL;VALUE=DURATION:PT30M",
    "X-PUBLISHED-TTL:PT30M",
  ];

  for (const s of shipments) {
    const isDelivered = s.status === "delivered";
    const eventYmd = isDelivered
      ? parseDateToYmd(s.deliveredAt, now)
      : parseDateToYmd(s.eta, now);

    if (!eventYmd) continue;

    const endYmd = addDaysYmd(eventYmd, 1);
    const idPart = (s.trackerId || s.trackingNumber || "unknown").replace(/[^A-Za-z0-9_.-]/g, "_");
    const uid = `${s.source}-${idPart}@shipping-tracker`;

    const label = s.store || s.carrier;
    const item = s.itemName || s.trackingNumber || "Package";
    const prefix = isDelivered ? "✅" : "📦";
    const summary = label && !item.toLowerCase().startsWith(label.toLowerCase())
      ? `${prefix} ${item} (${label})`
      : `${prefix} ${item}`;

    const descParts: string[] = [`Status: ${prettyStatus(s.status)}`];
    if (s.carrier) descParts.push(`Carrier: ${s.carrier}`);
    if (s.store) descParts.push(`Store: ${s.store}`);
    if (s.trackingNumber) descParts.push(`Tracking: ${s.trackingNumber}`);
    if (s.orderNumber && s.orderNumber !== s.trackingNumber) {
      descParts.push(`Order: ${s.orderNumber}`);
    }
    if (s.lastLocation) descParts.push(`Location: ${s.lastLocation}`);
    if (s.trackingUrl) descParts.push(`Track: ${s.trackingUrl}`);

    lines.push(
      "BEGIN:VEVENT",
      `UID:${uid}`,
      `DTSTAMP:${dtstamp}`,
      `DTSTART;VALUE=DATE:${eventYmd}`,
      `DTEND;VALUE=DATE:${endYmd}`,
      `SUMMARY:${escapeIcsText(summary)}`,
      `DESCRIPTION:${escapeIcsText(descParts.join("\n"))}`,
      ...(s.lastLocation ? [`LOCATION:${escapeIcsText(s.lastLocation)}`] : []),
      ...(s.trackingUrl ? [`URL:${s.trackingUrl}`] : []),
      "TRANSP:TRANSPARENT",
      "END:VEVENT"
    );
  }

  lines.push("END:VCALENDAR", "");
  return lines.join("\r\n");
}
