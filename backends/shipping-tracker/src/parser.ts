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
  description: string;
}

export interface AiBinding {
  run(
    model: string,
    input: {
      messages: Array<{ role: "system" | "user"; content: string }>;
      max_tokens?: number;
      temperature?: number;
    }
  ): Promise<{ response?: string } | Record<string, unknown>>;
}

interface Candidate {
  trackingNumber: string;
  carrier: string;
}

const MAX_AI_BODY_CHARS = 3500;
const MAX_REF_LEN = 64;

const AMAZON_TBA_RE = /\bTBA\d{9,15}\b/gi;
const UPS_RE = /\b1Z[0-9A-Z]{16}\b/gi;
const USPS_RE = /\b9[2345]\d{18,22}\b/g;
const ONTRAC_RE = /\b(?:[CD]\d{14}|1LS[0-9A-Z]{12,16})\b/gi;
const FEDEX_CONTEXT_RE = /\bfedex\b/i;
const FEDEX_NUM_RE = /\b(\d{12}|\d{15}|\d{20})\b/g;
const DHL_CONTEXT_RE = /\bdhl\b/i;
const DHL_NUM_RE = /\b(\d{10}|[A-Z]{3}\d{7,15}|JD\d{18})\b/g;
const URL_TRACKING_PARAM_RE =
  /[?&](?:tracking_numbers?|tracknums?|tLabels|trackingId|tracking_id)=([0-9A-Z]{10,30})/gi;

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

function inferCarrierFromNumber(num: string, context = ""): string {
  if (/^1Z[0-9A-Z]{16}$/i.test(num)) return "UPS";
  if (/^9[2345]\d{18,22}$/.test(num)) return "USPS";
  if (/^(?:[CD]\d{14}|1LS[0-9A-Z]{12,16})$/i.test(num)) return "OnTrac";
  if (/lasership|ontrac/i.test(context)) return "OnTrac";
  if (/fedex/i.test(context)) return "FedEx";
  if (/dhl/i.test(context)) return "DHL";
  return "Carrier";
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

  const add = (raw: string, carrier: string) => {
    const num = normalizeTrackingNumber(raw);
    if (!num || isAmazonTba(num) || seen.has(num)) return;
    seen.add(num);
    results.push({ trackingNumber: num, carrier });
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
    for (const m of link.matchAll(URL_TRACKING_PARAM_RE)) {
      add(m[1], inferCarrierFromNumber(m[1], link));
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

function cleanDescription(raw: string | undefined | null, fallback: string): string {
  const cleaned = sanitizeEmailText(raw ?? "")
    .replace(/[\r\n\t]+/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (!cleaned) return fallback.slice(0, MAX_REF_LEN);
  return cleaned.slice(0, MAX_REF_LEN);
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

async function runAiExtraction(
  ai: AiBinding,
  email: EmailPayload,
  regexCandidates: Candidate[]
): Promise<{ description?: string; shipments?: Array<{ trackingNumber: string; carrier?: string; description?: string }> }> {
  const truncatedBody = sanitizeEmailText(email.textBody).slice(0, MAX_AI_BODY_CHARS);
  const systemPrompt =
    "You extract shipping tracking info from emails. Reply with ONLY valid JSON, no markdown or extra text.";

  const userPrompt =
    regexCandidates.length > 0
      ? [
          `We already detected tracking number(s): ${regexCandidates.map((c) => `${c.trackingNumber} (${c.carrier})`).join(", ")}.`,
          `Return JSON: {"description": "<short 2-6 word item or merchant name, max 50 chars>"}`,
          `From: ${email.from}`,
          `Subject: ${email.subject}`,
          `Body:\n${truncatedBody}`,
        ].join("\n")
      : [
          "Extract any parcel tracking numbers (UPS, USPS, FedEx, OnTrac, DHL, etc.) and a short item/merchant description from this email.",
          "Do NOT include Amazon Logistics numbers starting with TBA, order numbers, or phone numbers.",
          `Return JSON: {"shipments": [{"trackingNumber": "...", "carrier": "...", "description": "<2-6 words, max 50 chars>"}]}`,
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
  });

  const text =
    typeof result?.response === "string"
      ? result.response
      : JSON.stringify(result ?? {});
  const parsed = parseJsonObjectFromText(text);
  if (!parsed) return {};

  const out: {
    description?: string;
    shipments?: Array<{ trackingNumber: string; carrier?: string; description?: string }>;
  } = {};

  if (typeof parsed.description === "string") {
    out.description = parsed.description;
  }
  if (Array.isArray(parsed.shipments)) {
    out.shipments = parsed.shipments
      .filter((s): s is Record<string, unknown> => Boolean(s && typeof s === "object"))
      .filter((s) => typeof s.trackingNumber === "string" && s.trackingNumber.trim().length >= 8)
      .map((s) => ({
        trackingNumber: normalizeTrackingNumber(String(s.trackingNumber)),
        carrier: typeof s.carrier === "string" ? s.carrier.trim() : undefined,
        description: typeof s.description === "string" ? s.description : undefined,
      }))
      .filter((s) => !isAmazonTba(s.trackingNumber));
  }
  return out;
}

export async function parseShippingEmail(
  email: EmailPayload,
  ai?: AiBinding
): Promise<ExtractedShipment[]> {
  const regexCandidates = extractWithRegex(email.subject, email.textBody, email.links ?? []);
  const fallbackDesc = cleanDescription(email.subject, "Package");

  if (regexCandidates.length > 0) {
    let aiDesc: string | undefined;
    if (ai) {
      try {
        const aiRes = await runAiExtraction(ai, email, regexCandidates);
        aiDesc = aiRes.description;
      } catch (err) {
        console.error("Parser Workers AI error:", err);
      }
    }
    const description = cleanDescription(aiDesc, fallbackDesc);
    return regexCandidates.map((c) => ({
      trackingNumber: c.trackingNumber,
      carrier: c.carrier,
      description,
    }));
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
          out.push({
            trackingNumber: s.trackingNumber,
            carrier: s.carrier ?? null,
            description: cleanDescription(s.description, fallbackDesc),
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
