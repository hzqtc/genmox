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
  if (threads.length === 0) return;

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
}
