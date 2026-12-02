/**
 * Google Apps Script bridge: forwards Gmail messages labeled `shipping-inbox`
 * to your Cloudflare Worker (`POST /ingest/email`) and moves them to
 * `shipping-processed`.
 *
 * Setup at https://script.google.com:
 * 1. Paste this file into a new Apps Script project.
 * 2. Project Settings -> Script Properties -> add:
 *      WORKER_URL = https://shipping-tracker.<your-subdomain>.workers.dev
 *      API_TOKEN  = <same secret set via `wrangler secret put API_TOKEN`>
 * 3. Run `processShippingEmails()` once manually to authorize Gmail access.
 * 4. Triggers -> Add Trigger -> `processShippingEmails` -> Time-driven -> Every 5 minutes.
 */

const INBOX_LABEL = "shipping-inbox";
const PROCESSED_LABEL = "shipping-processed";
const MAX_BODY_CHARS = 12000;

function getOrCreateLabel_(name) {
  return GmailApp.getUserLabelByName(name) || GmailApp.createLabel(name);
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

  const threads = GmailApp.search(`label:${INBOX_LABEL} -label:${PROCESSED_LABEL}`, 0, 20);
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

      const resp = UrlFetchApp.fetch(`${workerUrl}/ingest/email`, {
        method: "post",
        contentType: "application/json",
        headers: {
          Authorization: `Bearer ${apiToken}`,
        },
        payload: JSON.stringify(payload),
        muteHttpExceptions: true,
      });

      const code = resp.getResponseCode();
      if (code < 200 || code >= 300) {
        Logger.log(`Failed (${code}) for "${payload.subject}": ${resp.getContentText()}`);
        allSucceeded = false;
      }
    }

    if (allSucceeded) {
      thread.addLabel(processedLabel);
      thread.removeLabel(inboxLabel);
    }
  }
}
