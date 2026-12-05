export interface EmailPayload {
  messageId?: string;
  from: string;
  subject: string;
  textBody: string;
  links?: string[];
  date?: string;
}

export interface ExtractedShipment {
  trackingNumber: string;
  carrier: string | null;
  store?: string;
  itemName?: string;
  orderNumber?: string;
  title: string;
  description: string;
  note?: string;
}

export interface AiBinding {
  run(
    model: string,
    input: {
      messages: Array<{ role: "system" | "user"; content: string }>;
      max_tokens?: number;
      temperature?: number;
      response_format?: { type: "json_object" };
    }
  ): Promise<Record<string, unknown>>;
}

interface Candidate {
  trackingNumber: string;
  carrier: string;
  orderNumber?: string;
}

const MAX_AI_BODY_CHARS = 3500;
const MAX_TITLE_LEN = 100;
const MAX_NOTE_LEN = 500;

const AMAZON_TBA_RE = /\bTBA\d{9,15}\b/gi;
const UPS_RE = /\b1Z[0-9A-Z]{16}\b/gi;
const USPS_RE = /\b9[2345]\d{18,22}\b/g;
const ONTRAC_RE = /\b(?:[CD]\d{14}|1LS[0-9A-Z]{12,16})\b/gi;
const FEDEX_CONTEXT_RE = /\bfedex\b/i;
const FEDEX_NUM_RE = /\b(\d{12}|\d{15}|\d{20})\b/g;
const DHL_CONTEXT_RE = /\bdhl\b/i;
const DHL_NUM_RE = /\b(\d{10}|[A-Z]{3}\d{7,15}|JD\d{18})\b/g;
const URL_TRACKING_PARAM_RE =
  /[?&](?:tracking_?numbers?|tracknums?|tLabels|tracking_?id)=([0-9A-Z]{10,30})/gi;
const URL_ORDER_PARAM_RE = /[?&](?:order_number|orderNumber|orderId|order_id)=([A-Z0-9_-]{4,32})/i;
const MAX_REDIRECT_PROBES = 3;
const REDIRECT_PROBE_HEADERS = {
  "User-Agent":
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
  Accept: "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
};

function normalizeTrackingNumber(raw: string): string {
  return raw.replace(/[\s-]/g, "").toUpperCase();
}

function isAmazonTba(num: string): boolean {
  return /^TBA\d{9,15}$/i.test(num);
}

function sanitizeEmailText(raw: string): string {
  return raw
    .replace(/&#847;|&#x034f;|[\u034f\u200b-\u200f\u00ad\ufeff]/gi, " ")
    .replace(/[ \t]+/g, " ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function cleanField(raw: string | undefined | null, maxLen = MAX_TITLE_LEN): string {
  return sanitizeEmailText(raw ?? "")
    .replace(/[\r\n\t]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, maxLen);
}

/**
 * Extracts a clean store/shipper name from the From header, e.g.:
 *   'Arc\'teryx <email@news.arcteryx.com>' -> "Arc'teryx"
 *   '"woom USA" <woom@woom.com>' -> "woom USA"
 *   'noreply@e.lululemon.com' -> "lululemon"
 */
export function extractStoreName(from: string): string {
  const trimmed = from.trim();
  const displayMatch = trimmed.match(/^"?([^"<]+?)"?\s*<[^>]+>/);
  if (displayMatch) {
    const name = cleanField(displayMatch[1], 48);
    if (name && !/@/.test(name)) return name;
  }
  const domainMatch = trimmed.match(/@(?:[a-z0-9-]+\.)*([a-z0-9-]+)\.[a-z]{2,}/i);
  if (domainMatch) {
    return cleanField(domainMatch[1], 48);
  }
  return "";
}

export function extractOrderNumber(
  subject: string,
  textBody: string,
  links: string[] = []
): string {
  for (const link of links) {
    const m = link.match(URL_ORDER_PARAM_RE);
    if (m) return m[1];
  }

  const combined = sanitizeEmailText(`${subject}\n${textBody.slice(0, 2000)}`);
  const patterns = [
    /\border\s*(?:#|number|no\.?|id)?[:\s#]+([A-Z0-9][A-Z0-9-]{3,24})\b/i,
    /\[([A-Z0-9][A-Z0-9-]{5,24})\]/i,
  ];
  for (const re of patterns) {
    const m = combined.match(re);
    if (m && /\d/.test(m[1])) return m[1];
  }
  return "";
}

function inferCarrierFromNumber(num: string, context = ""): string {
  if (/^1Z[0-9A-Z]{16}$/i.test(num)) return "UPS";
  if (/^9[2345]\d{18,22}$/.test(num)) return "USPS";
  if (/^(?:[CD]\d{14}|1LS[0-9A-Z]{12,16})$/i.test(num)) return "OnTrac";
  if (/lasership|ontrac/i.test(context)) return "OnTrac";
  if (/tfesg|tforce/i.test(context)) return "TForce";
  if (/fedex/i.test(context)) return "FedEx";
  if (/dhl/i.test(context)) return "DHL";
  return "Carrier";
}

function decodeBase64Url(input: string): string | null {
  try {
    const base64 = input.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    return atob(padded);
  } catch {
    return null;
  }
}

/**
 * Extracts tracking numbers (and order_number) from Narvar URLs carrying a JWT
 * in `?t=<header>.<payload>.<sig>`.
 */
export function extractFromNarvarJwt(rawUrl: string): Candidate[] {
  let url: URL;
  try {
    url = new URL(rawUrl);
  } catch {
    return [];
  }
  const token = url.searchParams.get("t");
  if (!token) return [];
  const parts = token.split(".");
  if (parts.length !== 3) return [];

  const decoded = decodeBase64Url(parts[1]);
  if (!decoded) return [];

  let payload: Record<string, unknown>;
  try {
    payload = JSON.parse(decoded) as Record<string, unknown>;
  } catch {
    return [];
  }

  const rawNums = payload.tracking_numbers ?? payload.trackingNumber ?? payload.tracking_number;
  const nums: string[] = [];
  if (typeof rawNums === "string") {
    nums.push(...rawNums.split(/[\s,]+/));
  } else if (Array.isArray(rawNums)) {
    for (const item of rawNums) {
      if (typeof item === "string") nums.push(item);
    }
  }

  const orderNumber =
    typeof payload.order_number === "string"
      ? payload.order_number
      : typeof payload.orderNumber === "string"
        ? payload.orderNumber
        : undefined;

  const pathCarrier = url.pathname.match(/\/tracking\/([a-z0-9_-]+)/i)?.[1] ?? rawUrl;
  const results: Candidate[] = [];
  const seen = new Set<string>();
  for (const r of nums) {
    const num = normalizeTrackingNumber(r);
    if (num.length < 8 || isAmazonTba(num) || seen.has(num)) continue;
    seen.add(num);
    results.push({
      trackingNumber: num,
      carrier: inferCarrierFromNumber(num, pathCarrier),
      ...(orderNumber ? { orderNumber } : {}),
    });
  }
  return results;
}

export async function resolveTrackingRedirects(
  links: string[],
  fetchFn: typeof fetch = fetch
): Promise<Candidate[]> {
  const candidates: Candidate[] = [];
  const seen = new Set<string>();

  const addAll = (items: Candidate[]) => {
    for (const item of items) {
      if (seen.has(item.trackingNumber)) continue;
      seen.add(item.trackingNumber);
      candidates.push(item);
    }
  };

  let probed = 0;
  for (const link of links) {
    if (probed >= MAX_REDIRECT_PROBES) break;
    if (!/^https?:\/\//i.test(link)) continue;
    const directJwt = extractFromNarvarJwt(link);
    if (directJwt.length > 0) {
      addAll(directJwt);
      continue;
    }

    probed++;
    try {
      let resp = await fetchFn(link, {
        method: "HEAD",
        redirect: "manual",
        headers: REDIRECT_PROBE_HEADERS,
      });
      let location = resp.headers.get("location");
      if (!location) {
        resp = await fetchFn(link, {
          method: "GET",
          redirect: "manual",
          headers: REDIRECT_PROBE_HEADERS,
        });
        location = resp.headers.get("location");
        await resp.body?.cancel?.();
      }
      if (!location) continue;
      const resolvedUrl = new URL(location, link).toString();
      addAll(extractFromNarvarJwt(resolvedUrl));
      for (const m of resolvedUrl.matchAll(URL_TRACKING_PARAM_RE)) {
        const num = normalizeTrackingNumber(m[1]);
        if (num && !isAmazonTba(num)) {
          const orderMatch = resolvedUrl.match(URL_ORDER_PARAM_RE);
          addAll([
            {
              trackingNumber: num,
              carrier: inferCarrierFromNumber(num, resolvedUrl),
              ...(orderMatch ? { orderNumber: orderMatch[1] } : {}),
            },
          ]);
        }
      }
      if (candidates.length > 0) break;
    } catch {
      // Ignore unreachable redirect links
    }
  }

  return candidates;
}

/**
 * Deterministic regex extraction for UPS, USPS, FedEx, OnTrac/LaserShip, DHL,
 * and common tracking query params inside email links (e.g. Narvar).
 * Skips private Amazon Logistics (TBA...) numbers so they don't consume Ship24 quota.
 */
export function extractWithRegex(
  subject: string,
  textBody: string,
  links: string[] = []
): Candidate[] {
  const combined = sanitizeEmailText(`${subject}\n${textBody}\n${links.join("\n")}`);
  const seen = new Set<string>();
  const results: Candidate[] = [];

  const add = (raw: string, carrier: string, orderNumber?: string) => {
    const num = normalizeTrackingNumber(raw);
    if (!num || isAmazonTba(num) || seen.has(num)) return;
    seen.add(num);
    results.push({ trackingNumber: num, carrier, ...(orderNumber ? { orderNumber } : {}) });
  };

  for (const m of combined.matchAll(UPS_RE)) {
    add(m[0], "UPS");
  }
  for (const m of combined.matchAll(USPS_RE)) {
    add(m[0], "USPS");
  }
  for (const m of combined.matchAll(ONTRAC_RE)) {
    add(m[0], "OnTrac");
  }

  for (const link of links) {
    const orderMatch = link.match(URL_ORDER_PARAM_RE);
    for (const m of link.matchAll(URL_TRACKING_PARAM_RE)) {
      add(m[1], inferCarrierFromNumber(m[1], link), orderMatch?.[1]);
    }
    for (const c of extractFromNarvarJwt(link)) {
      add(c.trackingNumber, c.carrier, c.orderNumber);
    }
  }

  if (FEDEX_CONTEXT_RE.test(combined)) {
    for (const m of combined.matchAll(FEDEX_NUM_RE)) {
      if (seen.has(m[1])) continue;
      if (/^9[2345]\d{18}$/.test(m[1])) continue;
      add(m[1], "FedEx");
    }
  }

  if (DHL_CONTEXT_RE.test(combined)) {
    for (const m of combined.matchAll(DHL_NUM_RE)) {
      if (seen.has(m[1])) continue;
      const idx = m.index ?? 0;
      const before = combined.slice(Math.max(0, idx - 20), idx).toLowerCase();
      if (/(phone|tel|call|fax|support|\+1)/.test(before)) continue;
      add(m[1], "DHL");
    }
  }

  return results;
}

export function hasOnlyAmazonTba(subject: string, textBody: string): boolean {
  const combined = `${subject}\n${textBody}`;
  return AMAZON_TBA_RE.test(combined) && extractWithRegex(subject, textBody).length === 0;
}

function parseJsonObjectFromText(text: string): Record<string, unknown> | null {
  const trimmed = text.trim();
  const fenced = trimmed.match(/```(?:json)?\s*([\s\S]*?)```/i);
  const candidate = fenced ? fenced[1].trim() : trimmed;
  const start = candidate.indexOf("{");
  const end = candidate.lastIndexOf("}");
  if (start === -1 || end === -1 || end <= start) return null;
  try {
    const parsed = JSON.parse(candidate.slice(start, end + 1));
    return parsed && typeof parsed === "object" ? (parsed as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}

function extractAiObject(result: Record<string, unknown> | undefined): Record<string, unknown> | null {
  if (!result || typeof result !== "object") return null;

  // Workers AI may return { response: {...} } (object) or { response: "..." } (string)
  const resp = result.response;
  if (resp && typeof resp === "object" && !Array.isArray(resp)) {
    return resp as Record<string, unknown>;
  }
  if (typeof resp === "string") {
    return parseJsonObjectFromText(resp);
  }

  // OpenAI-compatible shape: { choices: [{ message: { content: "..." } }] }
  if (Array.isArray(result.choices) && result.choices.length > 0) {
    const first = result.choices[0] as Record<string, unknown>;
    const msg = first?.message as Record<string, unknown> | undefined;
    if (typeof msg?.content === "string") {
      return parseJsonObjectFromText(msg.content);
    }
  }

  return null;
}

interface AiParsedOutput {
  store?: string;
  itemName?: string;
  orderNumber?: string;
  shipments?: Array<{
    trackingNumber: string;
    carrier?: string;
    store?: string;
    itemName?: string;
    orderNumber?: string;
    description?: string;
  }>;
}

async function runAiExtraction(
  ai: AiBinding,
  email: EmailPayload,
  regexCandidates: Candidate[]
): Promise<AiParsedOutput> {
  const truncatedBody = sanitizeEmailText(email.textBody).slice(0, MAX_AI_BODY_CHARS);
  const systemPrompt =
    "You extract shipping metadata from emails. Reply with ONLY valid JSON, no markdown or extra text.";

  const userPrompt =
    regexCandidates.length > 0
      ? [
          `We detected tracking number(s): ${regexCandidates.map((c) => `${c.trackingNumber} (${c.carrier})`).join(", ")}.`,
          'Extract the store/brand name, the main purchased item name (concise 2-6 words, empty string "" if not listed in the email), and the order number (empty string "" if not present).',
          'Return JSON: {"store": "...", "itemName": "...", "orderNumber": "..."}',
          `From: ${email.from}`,
          `Subject: ${email.subject}`,
          `Body:\n${truncatedBody}`,
        ].join("\n")
      : [
          "Extract any parcel tracking numbers (UPS, USPS, FedEx, OnTrac, DHL, etc.), store name, main purchased item name (2-6 words), and order number from this email.",
          "Do NOT include Amazon Logistics numbers starting with TBA, order numbers as tracking numbers, or phone numbers.",
          'Return JSON: {"shipments": [{"trackingNumber": "...", "carrier": "...", "store": "...", "itemName": "...", "orderNumber": "..."}]}',
          'If there are no carrier tracking numbers, return {"shipments": []}.',
          `From: ${email.from}`,
          `Subject: ${email.subject}`,
          `Body:\n${truncatedBody}`,
        ].join("\n");

  const result = await ai.run("@cf/meta/llama-3.1-8b-instruct-fast", {
    messages: [
      { role: "system", content: systemPrompt },
      { role: "user", content: userPrompt },
    ],
    max_tokens: 256,
    temperature: 0,
    response_format: { type: "json_object" },
  });

  const parsed = extractAiObject(result);
  if (!parsed) return {};

  const out: AiParsedOutput = {};
  if (typeof parsed.store === "string") out.store = cleanField(parsed.store, 48);
  if (typeof parsed.itemName === "string") out.itemName = cleanField(parsed.itemName, 64);
  else if (typeof parsed.description === "string") out.itemName = cleanField(parsed.description, 64);
  if (typeof parsed.orderNumber === "string") out.orderNumber = cleanField(parsed.orderNumber, 40);

  if (Array.isArray(parsed.shipments)) {
    out.shipments = parsed.shipments
      .filter((s): s is Record<string, unknown> => Boolean(s && typeof s === "object"))
      .filter((s) => typeof s.trackingNumber === "string" && s.trackingNumber.trim().length >= 8)
      .map((s) => ({
        trackingNumber: normalizeTrackingNumber(String(s.trackingNumber)),
        carrier: typeof s.carrier === "string" ? cleanField(s.carrier, 32) : undefined,
        store: typeof s.store === "string" ? cleanField(s.store, 48) : undefined,
        itemName:
          typeof s.itemName === "string"
            ? cleanField(s.itemName, 64)
            : typeof s.description === "string"
              ? cleanField(s.description, 64)
              : undefined,
        orderNumber: typeof s.orderNumber === "string" ? cleanField(s.orderNumber, 40) : undefined,
      }))
      .filter((s) => !isAmazonTba(s.trackingNumber));
  }
  return out;
}

function buildTitle(store: string, itemName: string, fallbackSubject: string): string {
  if (store && itemName) {
    // Avoid duplicating store name if itemName already starts with it (e.g. "woom GO 2 US")
    const firstWord = store.split(/\s+/)[0].toLowerCase();
    if (firstWord.length >= 3 && itemName.toLowerCase().startsWith(firstWord)) {
      return cleanField(itemName, MAX_TITLE_LEN);
    }
    return cleanField(`${store} - ${itemName}`, MAX_TITLE_LEN);
  }
  if (itemName) return cleanField(itemName, MAX_TITLE_LEN);
  if (store) return cleanField(store, MAX_TITLE_LEN);
  return cleanField(fallbackSubject || "Package", MAX_TITLE_LEN);
}

function buildNote(store: string, itemName: string, subject: string): string {
  const parts: string[] = [];
  if (store) parts.push(`Store: ${store}`);
  if (itemName) parts.push(`Item: ${itemName}`);
  if (subject) parts.push(`Subject: ${cleanField(subject, 120)}`);
  return cleanField(parts.join(" | "), MAX_NOTE_LEN);
}

export async function parseShippingEmail(
  email: EmailPayload,
  ai?: AiBinding,
  fetchFn: typeof fetch = fetch
): Promise<ExtractedShipment[]> {
  let regexCandidates = extractWithRegex(email.subject, email.textBody, email.links ?? []);
  const regexStore = extractStoreName(email.from);
  const regexOrder = extractOrderNumber(email.subject, email.textBody, email.links ?? []);

  if (regexCandidates.length === 0 && (email.links?.length ?? 0) > 0) {
    regexCandidates = await resolveTrackingRedirects(email.links!, fetchFn);
  }

  if (regexCandidates.length > 0) {
    let aiRes: AiParsedOutput = {};
    if (ai) {
      try {
        aiRes = await runAiExtraction(ai, email, regexCandidates);
      } catch (err) {
        console.error("Parser Workers AI error:", err);
      }
    }
    const store = aiRes.store || regexStore;
    const itemName = aiRes.itemName || "";
    const title = buildTitle(store, itemName, email.subject);
    const note = buildNote(store, itemName, email.subject);

    return regexCandidates.map((c) => {
      const orderNumber = c.orderNumber || aiRes.orderNumber || regexOrder || undefined;
      return {
        trackingNumber: c.trackingNumber,
        carrier: c.carrier,
        ...(store ? { store } : {}),
        ...(itemName ? { itemName } : {}),
        ...(orderNumber ? { orderNumber } : {}),
        title,
        description: title,
        ...(note ? { note } : {}),
      };
    });
  }

  if (hasOnlyAmazonTba(email.subject, email.textBody)) {
    return [];
  }

  if (ai) {
    try {
      const aiRes = await runAiExtraction(ai, email, []);
      if (aiRes.shipments && aiRes.shipments.length > 0) {
        const seen = new Set<string>();
        const out: ExtractedShipment[] = [];
        for (const s of aiRes.shipments) {
          if (seen.has(s.trackingNumber)) continue;
          seen.add(s.trackingNumber);
          const store = s.store || regexStore;
          const itemName = s.itemName || "";
          const orderNumber = s.orderNumber || regexOrder || undefined;
          const title = buildTitle(store, itemName, email.subject);
          const note = buildNote(store, itemName, email.subject);
          out.push({
            trackingNumber: s.trackingNumber,
            carrier: s.carrier ?? null,
            ...(store ? { store } : {}),
            ...(itemName ? { itemName } : {}),
            ...(orderNumber ? { orderNumber } : {}),
            title,
            description: title,
            ...(note ? { note } : {}),
          });
        }
        return out;
      }
    } catch (err) {
      console.error("Parser Workers AI fallback error:", err);
      return [];
    }
  }

  return [];
}
