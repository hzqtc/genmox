import type { AiBinding, EmailPayload } from "./parser";

export type AmazonMilestone = "ordered" | "shipped" | "out_for_delivery" | "delivered";

export interface AmazonOrder {
  orderId: string;
  itemName: string;
  store: string;
  description: string;
  milestone: AmazonMilestone;
  eta: string | null;
  statusDetail: string;
  lastLocation: string | null;
  trackingUrl: string;
  deliveredAt?: string;
  updatedAt: string;
}

export interface AmazonOrderUpdate {
  orderId: string;
  itemName?: string;
  description?: string;
  milestone: AmazonMilestone;
  eta?: string;
  statusDetail?: string;
  eventDate?: string;
}

export interface KvLike {
  get(key: string): Promise<string | null>;
  put(key: string, value: string, options?: { expirationTtl?: number }): Promise<void>;
  delete(key: string): Promise<void>;
  list(options?: { prefix?: string }): Promise<{ keys: Array<{ name: string }> }>;
}

const MILESTONE_RANK: Record<AmazonMilestone, number> = {
  ordered: 1,
  shipped: 2,
  out_for_delivery: 3,
  delivered: 4,
};

const DELIVERED_TTL_SECONDS = 7 * 86400; // 7 days
const ACTIVE_TTL_SECONDS = 60 * 86400; // 60 days safety cap
const ORDER_PREFIX = "order:";
const MAX_DESC_LEN = 64;

const AMAZON_FROM_RE = /@([a-z0-9-]+\.)*amazon\.[a-z.]+/i;
const AMAZON_ORDER_ID_RE = /\b(\d{3}-\d{7}-\d{7})\b/;
const AMAZON_SUBJECT_ITEM_RE =
  /^(?:ordered|shipped|out for delivery|delivered)(?:\s+\d+\s+items?)?:\s*(.+)$/i;

export function isAmazonEmail(email: EmailPayload): boolean {
  return AMAZON_FROM_RE.test(email.from);
}

/**
 * Detect Amazon order milestone. Checks the subject FIRST because Amazon's
 * email body includes a 4-step progress bar ("Ordered / Shipped / Out for
 * delivery / Delivered") that would otherwise match every milestone.
 */
export function detectAmazonMilestone(subject: string, textBody: string): AmazonMilestone | null {
  const s = subject.toLowerCase();
  if (/\bdelivered\b/.test(s)) return "delivered";
  if (/\bout for delivery\b/.test(s)) return "out_for_delivery";
  if (/\bshipped\b|\bon the way\b|\barriving\b|\bdispatched\b/.test(s)) return "shipped";
  if (/\border(?:ed)?\b|\border confirmation\b|\bthanks for your order\b/.test(s)) return "ordered";

  const b = textBody.slice(0, 1500).toLowerCase();
  if (/\bwas delivered\b|\byour package was delivered\b/.test(b)) return "delivered";
  if (/\bis out for delivery\b/.test(b)) return "out_for_delivery";
  if (/\bwas shipped\b|\bhas shipped\b/.test(b)) return "shipped";
  if (/\border confirmed\b|\bthank you for your order\b/.test(b)) return "ordered";
  return null;
}

function cleanText(raw: string | undefined | null, maxLen = MAX_DESC_LEN): string {
  return (raw ?? "")
    .replace(/&#847;|[\u034f\u200b-\u200f\u00ad\ufeff]/g, " ")
    .replace(/[\r\n\t]+/g, " ")
    .replace(/\s+/g, " ")
    .trim()
    .slice(0, maxLen);
}

export function extractAmazonSubjectItem(subject: string): string {
  const m = subject.trim().match(AMAZON_SUBJECT_ITEM_RE);
  if (!m) return "";
  const item = cleanText(m[1]);
  if (/^your amazon(\.com)? order$/i.test(item)) return "";
  return item;
}

export function extractAmazonEta(subject: string, textBody: string): string {
  const combined = `${subject}\n${textBody.slice(0, 2000)}`;
  const patterns = [
    /\b(?:arriving|estimated delivery|delivery date|guaranteed delivery)[:\s]+([A-Za-z]+,?\s+[A-Za-z]+\s+\d{1,2}(?:,\s*\d{4})?)/i,
    /\b(?:arriving|expected)\s+(today|tomorrow|[A-Za-z]+day(?:\s+by\s+\d{1,2}(?::\d{2})?\s*(?:am|pm))?)/i,
  ];
  for (const re of patterns) {
    const m = combined.match(re);
    if (m) return cleanText(m[1], 48);
  }
  return "";
}

function parseJsonObject(text: string): Record<string, unknown> | null {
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
  const resp = result.response;
  if (resp && typeof resp === "object" && !Array.isArray(resp)) {
    return resp as Record<string, unknown>;
  }
  if (typeof resp === "string") {
    return parseJsonObject(resp);
  }
  if (Array.isArray(result.choices) && result.choices.length > 0) {
    const first = result.choices[0] as Record<string, unknown>;
    const msg = first?.message as Record<string, unknown> | undefined;
    if (typeof msg?.content === "string") {
      return parseJsonObject(msg.content);
    }
  }
  return null;
}

async function extractAmazonDetailsWithAi(
  ai: AiBinding,
  email: EmailPayload
): Promise<{ itemName?: string; eta?: string }> {
  const cleanedBody = cleanText(email.textBody, 3000);
  const prompt = [
    "Extract the main purchased item name (short 2-6 words, max 50 chars) and delivery ETA (e.g. 'Tue, Dec 2' or 'Tomorrow', empty string if not present) from this Amazon email.",
    'Reply ONLY with JSON: {"itemName": "...", "eta": "..."}',
    `Subject: ${email.subject}`,
    `Body:\n${cleanedBody}`,
  ].join("\n");

  const result = await ai.run("@cf/meta/llama-3.1-8b-instruct-fast", {
    messages: [
      { role: "system", content: "You extract Amazon order details. Reply with ONLY valid JSON." },
      { role: "user", content: prompt },
    ],
    max_tokens: 160,
    temperature: 0,
    response_format: { type: "json_object" },
  });

  const parsed = extractAiObject(result);
  if (!parsed) return {};

  const rawItem =
    typeof parsed.itemName === "string"
      ? parsed.itemName
      : typeof parsed.description === "string"
        ? parsed.description
        : undefined;
  const rawEta =
    typeof parsed.eta === "string"
      ? parsed.eta
      : typeof parsed.statusDetail === "string"
        ? parsed.statusDetail
        : undefined;

  return {
    itemName: rawItem ? cleanText(rawItem) : undefined,
    eta: rawEta ? cleanText(rawEta, 48) : undefined,
  };
}

function parseEmailDate(raw: string | undefined): string | undefined {
  if (!raw) return undefined;
  const ms = Date.parse(raw);
  if (Number.isNaN(ms)) return undefined;
  return new Date(ms).toISOString();
}

export async function parseAmazonEmail(
  email: EmailPayload,
  ai?: AiBinding
): Promise<AmazonOrderUpdate | null> {
  const combined = `${email.subject}\n${email.textBody}`;
  const orderMatch = combined.match(AMAZON_ORDER_ID_RE);
  if (!orderMatch) return null;

  const orderId = orderMatch[1];
  const milestone = detectAmazonMilestone(email.subject, email.textBody);
  if (!milestone) return null;

  let itemName = extractAmazonSubjectItem(email.subject);
  let eta = extractAmazonEta(email.subject, email.textBody);

  if (ai && (!itemName || (!eta && milestone !== "delivered"))) {
    try {
      const aiDetails = await extractAmazonDetailsWithAi(ai, email);
      if (!itemName && aiDetails.itemName) itemName = aiDetails.itemName;
      if (!eta && aiDetails.eta) eta = aiDetails.eta;
    } catch (err) {
      console.error("Amazon Workers AI error:", err);
    }
  }

  const eventDate = parseEmailDate(email.date);

  return {
    orderId,
    itemName: itemName || undefined,
    description: itemName || undefined,
    milestone,
    eta: eta || undefined,
    statusDetail: eta ? `Arriving ${eta}` : undefined,
    ...(eventDate ? { eventDate } : {}),
  };
}

export async function upsertAmazonOrder(
  kv: KvLike,
  update: AmazonOrderUpdate,
  now: Date = new Date()
): Promise<AmazonOrder> {
  const key = `${ORDER_PREFIX}${update.orderId}`;
  const existingRaw = await kv.get(key);
  let existing: AmazonOrder | null = null;
  if (existingRaw) {
    try {
      existing = JSON.parse(existingRaw) as AmazonOrder;
    } catch {
      existing = null;
    }
  }

  const nextMilestone =
    existing && MILESTONE_RANK[existing.milestone] > MILESTONE_RANK[update.milestone]
      ? existing.milestone
      : update.milestone;

  // Preserve a descriptive item name from earlier emails if this update has none
  const existingItem =
    existing?.itemName && existing.itemName !== `Amazon Order ${update.orderId}`
      ? existing.itemName
      : existing?.description && existing.description !== `Amazon Order ${update.orderId}`
        ? existing.description
        : "";
  const itemName =
    update.itemName || update.description || existingItem || `Amazon Order ${update.orderId}`;

  const nowIso = now.toISOString();
  const deliveredAt =
    nextMilestone === "delivered"
      ? (update.milestone === "delivered" ? update.eventDate : undefined) ||
        existing?.deliveredAt ||
        nowIso
      : undefined;

  const eta =
    nextMilestone === "delivered"
      ? null
      : update.eta ?? existing?.eta ?? null;

  const statusDetail =
    nextMilestone === "delivered"
      ? ""
      : eta
        ? `Arriving ${eta}`
        : update.statusDetail ?? existing?.statusDetail ?? "";

  const order: AmazonOrder = {
    orderId: update.orderId,
    itemName,
    store: "Amazon",
    description: itemName,
    milestone: nextMilestone,
    eta,
    statusDetail,
    lastLocation: null,
    trackingUrl: `https://www.amazon.com/gp/your-account/order-details?orderID=${update.orderId}`,
    ...(deliveredAt ? { deliveredAt } : {}),
    updatedAt: nowIso,
  };

  let expirationTtl = ACTIVE_TTL_SECONDS;
  if (nextMilestone === "delivered" && deliveredAt) {
    const deliveredMs = Date.parse(deliveredAt);
    const remainingSec = Number.isNaN(deliveredMs)
      ? DELIVERED_TTL_SECONDS
      : Math.floor((deliveredMs + DELIVERED_TTL_SECONDS * 1000 - now.getTime()) / 1000);
    expirationTtl = Math.max(60, remainingSec);
  }

  await kv.put(key, JSON.stringify(order), { expirationTtl });
  return order;
}

export async function listAmazonOrders(kv: KvLike): Promise<AmazonOrder[]> {
  const listed = await kv.list({ prefix: ORDER_PREFIX });
  const raws = await Promise.all(listed.keys.map((k) => kv.get(k.name)));
  const orders: AmazonOrder[] = [];
  for (const raw of raws) {
    if (!raw) continue;
    try {
      const parsed = JSON.parse(raw) as Partial<AmazonOrder> & { orderId: string };
      const itemName = parsed.itemName || parsed.description || `Amazon Order ${parsed.orderId}`;
      orders.push({
        orderId: parsed.orderId,
        itemName,
        store: parsed.store || "Amazon",
        description: parsed.description || itemName,
        milestone: (parsed.milestone as AmazonMilestone) || "ordered",
        eta: parsed.eta ?? null,
        statusDetail: parsed.statusDetail ?? "",
        lastLocation: parsed.lastLocation ?? null,
        trackingUrl:
          parsed.trackingUrl ||
          `https://www.amazon.com/gp/your-account/order-details?orderID=${parsed.orderId}`,
        ...(parsed.deliveredAt ? { deliveredAt: parsed.deliveredAt } : {}),
        updatedAt: parsed.updatedAt || new Date().toISOString(),
      });
    } catch {
      // Skip malformed entries
    }
  }
  orders.sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  return orders;
}

export async function archiveAmazonOrder(kv: KvLike, orderId: string): Promise<boolean> {
  if (!orderId) return false;
  await kv.delete(`${ORDER_PREFIX}${orderId}`);
  return true;
}

export async function archiveDeliveredAmazonOrders(kv: KvLike): Promise<string[]> {
  const orders = await listAmazonOrders(kv);
  const archived: string[] = [];
  for (const order of orders) {
    if (order.milestone === "delivered") {
      await kv.delete(`${ORDER_PREFIX}${order.orderId}`);
      archived.push(order.orderId);
    }
  }
  return archived;
}
