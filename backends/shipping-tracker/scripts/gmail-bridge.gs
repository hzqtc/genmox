/**
 * Google Apps Script bridge: forwards Gmail messages labeled `Shipping Inbox`
 * to your Cloudflare Worker (`POST /ingest/email`) and moves them to
 * `Shipping Processed`.
 *
 * Setup at https://script.google.com:
 * 1. Paste this file into a new Apps Script project.
 * 2. Project Settings -> Script Properties -> add:
 *      WORKER_URL = https://shipping-tracker.<your-subdomain>.workers.dev
 *      API_TOKEN  = <same secret set via `wrangler secret put API_TOKEN`>
 * 3. Run `processShippingEmails()` once manually to authorize Gmail access.
 * 4. Triggers -> Add Trigger -> `processShippingEmails` -> Time-driven -> Every 5 minutes.
 */

const INBOX_LABEL = "Shipping Inbox";
const PROCESSED_LABEL = "Shipping Processed";
const CALENDAR_NAME = "Package Deliveries";
const MAX_BODY_CHARS = 12000;

function getOrCreateLabel_(name) {
  const exact = GmailApp.getUserLabelByName(name);
  if (exact) return exact;

  // Gmail label creation is case-insensitive, while getUserLabelByName is case-sensitive
  const lower = name.toLowerCase();
  const match = GmailApp.getUserLabels().find((l) => l.getName().toLowerCase() === lower);
  if (match) return match;

  return GmailApp.createLabel(name);
}

function extractTrackingLinks_(htmlBody) {
  if (!htmlBody) return [];
  const seen = {};
  const priority = [];
  const other = [];

  const pushUrl = (rawUrl, target) => {
    const url = rawUrl.replace(/&amp;/gi, "&");
    if (seen[url]) return;
    seen[url] = true;
    target.push(url);
  };

  // Prioritize anchor links whose label mentions "track" (e.g. Narvar "Track Your Items" CTA)
  const anchorRe = /<a[^>]+href=["'](https?:\/\/[^"']+)["'][^>]*>([\s\S]*?)<\/a>/gi;
  let m;
  while ((m = anchorRe.exec(htmlBody)) !== null) {
    const label = m[2].replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
    if (/track/i.test(label)) {
      pushUrl(m[1], priority);
    }
  }

  const matches = htmlBody.match(/https?:\/\/[^\s"'<>]+/gi) || [];
  for (const url of matches) {
    if (!/(track|ups|fedex|usps|ontrac|lasership|dhl|narvar|aftership)/i.test(url)) continue;
    pushUrl(url, other);
  }

  return priority.concat(other).slice(0, 20);
}

function processShippingEmails() {
  const props = PropertiesService.getScriptProperties();
  const workerUrl = (props.getProperty("WORKER_URL") || "").replace(/\/+$/, "");
  const apiToken = props.getProperty("API_TOKEN") || "";

  if (!workerUrl || !apiToken) {
    throw new Error("Set WORKER_URL and API_TOKEN in Script Properties.");
  }

  const inboxLabel = getOrCreateLabel_(INBOX_LABEL);
  const processedLabel = getOrCreateLabel_(PROCESSED_LABEL);

  const threads = GmailApp.search(
    `label:"${inboxLabel.getName()}" -label:"${processedLabel.getName()}"`,
    0,
    20
  );

  for (const thread of threads) {
    const messages = thread.getMessages();
    let allSucceeded = true;

    for (const msg of messages) {
      const cleanBody = (msg.getPlainBody() || "")
        .replace(/&#847;|&#x034f;|[\u034f\u200b-\u200f\u00ad\ufeff]/gi, " ")
        .replace(/[ \t]+/g, " ")
        .slice(0, MAX_BODY_CHARS);
      const payload = {
        messageId: msg.getId(),
        from: msg.getFrom(),
        subject: msg.getSubject(),
        date: msg.getDate().toISOString(),
        textBody: cleanBody,
        links: extractTrackingLinks_(msg.getBody()),
      };

      const url = `${workerUrl}/ingest/email`;
      Logger.log(
        `POST ${url} | from="${payload.from}" subject="${payload.subject}" links=${payload.links.length} bodyLen=${payload.textBody.length}`
      );

      const resp = UrlFetchApp.fetch(url, {
        method: "post",
        contentType: "application/json",
        headers: {
          Authorization: `Bearer ${apiToken}`,
        },
        payload: JSON.stringify(payload),
        muteHttpExceptions: true,
      });

      const code = resp.getResponseCode();
      const respBody = resp.getContentText();
      Logger.log(`Response (${code}) for "${payload.subject}": ${respBody}`);
      if (code < 200 || code >= 300) {
        allSucceeded = false;
      }
    }

    if (allSucceeded) {
      thread.addLabel(processedLabel);
      thread.removeLabel(inboxLabel);
    }
  }

  syncShippingCalendar_(workerUrl, apiToken);
}

function syncShippingCalendar() {
  const props = PropertiesService.getScriptProperties();
  const workerUrl = (props.getProperty("WORKER_URL") || "").replace(/\/+$/, "");
  const apiToken = props.getProperty("API_TOKEN") || "";

  if (!workerUrl || !apiToken) {
    throw new Error("Set WORKER_URL and API_TOKEN in Script Properties.");
  }

  syncShippingCalendar_(workerUrl, apiToken);
}

function getOrCreateCalendar_(name) {
  const existing = CalendarApp.getCalendarsByName(name);
  if (existing.length > 0) return existing[0];
  return CalendarApp.createCalendar(name);
}

function parseDateToLocalDate_(raw) {
  if (!raw) return null;
  const s = String(raw).trim();
  if (!s) return null;

  const isoMatch = s.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (isoMatch) {
    return new Date(Number(isoMatch[1]), Number(isoMatch[2]) - 1, Number(isoMatch[3]));
  }

  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const lower = s.toLowerCase();

  if (/\btoday\b/.test(lower)) return today;
  if (/\btomorrow\b/.test(lower)) {
    return new Date(today.getFullYear(), today.getMonth(), today.getDate() + 1);
  }

  const months = {
    jan: 0, january: 0, feb: 1, february: 1, mar: 2, march: 2,
    apr: 3, april: 3, may: 4, jun: 5, june: 5, jul: 6, july: 6,
    aug: 7, august: 7, sep: 8, sept: 8, september: 8,
    oct: 9, october: 9, nov: 10, november: 10, dec: 11, december: 11,
  };
  const monthDay = lower.match(
    /\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t|tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(\d{1,2})(?:,?\s+(\d{4}))?\b/
  );
  if (monthDay) {
    const month = months[monthDay[1]];
    const day = Number(monthDay[2]);
    let year = monthDay[3] ? Number(monthDay[3]) : today.getFullYear();
    if (!monthDay[3] && month < today.getMonth() - 6) year += 1;
    if (month !== undefined && day >= 1 && day <= 31) {
      return new Date(year, month, day);
    }
  }

  const weekdays = {
    sunday: 0, sun: 0, monday: 1, mon: 1, tuesday: 2, tue: 2, tues: 2,
    wednesday: 3, wed: 3, thursday: 4, thu: 4, thur: 4, thurs: 4,
    friday: 5, fri: 5, saturday: 6, sat: 6,
  };
  const wd = lower.match(
    /\b(sunday|monday|tuesday|wednesday|thursday|friday|saturday|sun|mon|tues?|wed|thurs?|fri|sat)\b/
  );
  if (wd) {
    let delta = (weekdays[wd[1]] - today.getDay() + 7) % 7;
    if (delta === 0) delta = 7;
    return new Date(today.getFullYear(), today.getMonth(), today.getDate() + delta);
  }

  const parsed = new Date(s);
  if (!isNaN(parsed.getTime())) {
    return new Date(parsed.getFullYear(), parsed.getMonth(), parsed.getDate());
  }
  return null;
}

function sameCalendarDay_(a, b) {
  return (
    a.getFullYear() === b.getFullYear() &&
    a.getMonth() === b.getMonth() &&
    a.getDate() === b.getDate()
  );
}

function prettyStatus_(status) {
  return String(status || "")
    .replace(/_/g, " ")
    .split(" ")
    .filter(Boolean)
    .map((w) => w[0].toUpperCase() + w.slice(1))
    .join(" ");
}

function syncShippingCalendar_(workerUrl, apiToken) {
  const resp = UrlFetchApp.fetch(`${workerUrl}/shipments`, {
    method: "get",
    headers: { Authorization: `Bearer ${apiToken}` },
    muteHttpExceptions: true,
  });

  const code = resp.getResponseCode();
  if (code < 200 || code >= 300) {
    Logger.log(`Calendar sync skipped: GET /shipments returned ${code}`);
    return;
  }

  const data = JSON.parse(resp.getContentText() || "{}");
  const shipments = Array.isArray(data.shipments) ? data.shipments : [];
  if (shipments.length === 0) return;

  const cal = getOrCreateCalendar_(CALENDAR_NAME);
  const now = new Date();
  const windowStart = new Date(now.getFullYear(), now.getMonth(), now.getDate() - 60);
  const windowEnd = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 90);

  const existingByUid = {};
  for (const ev of cal.getEvents(windowStart, windowEnd)) {
    const uid = ev.getTag("shippingUid");
    if (uid) existingByUid[uid] = ev;
  }

  for (const s of shipments) {
    const isDelivered = s.status === "delivered";
    const targetDate = parseDateToLocalDate_(isDelivered ? s.deliveredAt : s.eta);
    if (!targetDate) continue;

    const uid = `${s.source || "ship24"}-${s.trackerId || s.trackingNumber || "unknown"}`;
    const label = s.store || s.carrier;
    const item = s.itemName || s.trackingNumber || "Package";
    const prefix = isDelivered ? "✅" : "📦";
    const title =
      label && !item.toLowerCase().startsWith(label.toLowerCase())
        ? `${prefix} ${item} (${label})`
        : `${prefix} ${item}`;

    const descParts = [`Status: ${prettyStatus_(s.status)}`];
    if (s.carrier) descParts.push(`Carrier: ${s.carrier}`);
    if (s.store) descParts.push(`Store: ${s.store}`);
    if (s.trackingNumber) descParts.push(`Tracking: ${s.trackingNumber}`);
    if (s.orderNumber && s.orderNumber !== s.trackingNumber) {
      descParts.push(`Order: ${s.orderNumber}`);
    }
    if (s.lastLocation) descParts.push(`Location: ${s.lastLocation}`);
    if (s.trackingUrl) descParts.push(`Track: ${s.trackingUrl}`);
    const description = descParts.join("\n");
    const location = s.lastLocation || "";

    const existing = existingByUid[uid];
    if (existing) {
      if (!sameCalendarDay_(existing.getAllDayStartDate(), targetDate)) {
        existing.setAllDayDate(targetDate);
      }
      if (existing.getTitle() !== title) existing.setTitle(title);
      if (existing.getDescription() !== description) existing.setDescription(description);
      if (existing.getLocation() !== location) existing.setLocation(location);
    } else {
      const created = cal.createAllDayEvent(title, targetDate, { description, location });
      created.setTag("shippingUid", uid);
      Logger.log(`Created calendar event: ${title} on ${targetDate.toDateString()}`);
    }
  }
}
