import type { AiBinding, EmailPayload } from "./parser";

export type AmazonMilestone = "ordered" | "shipped" | "out_for_delivery" | "delivered";

export interface AmazonOrder {
  orderId: string;
  description: string;
  milestone: AmazonMilestone;
  statusDetail: string;
  trackingUrl: string;
  deliveredAt?: string;
  updatedAt: string;
}

export interface AmazonOrderUpdate {
  orderId: string;
  description?: string;
  milestone: AmazonMilestone;
  statusDetail?: string;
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

function extractEta(subject: string, textBody: string): string {
  const combined = `${subject}\n${textBody.slice(0, 1500)}`;
  const m = combined.match(
    /\b(?:arriving|estimated delivery|delivery date)[:\s]+([A-Za-z]+,?\s+[A-Za-z]+\s+\d{1,2}|today|tomorrow|[A-Za-z]+day)/i
  );
  return m ? cleanText(`Arriving ${m[1]}`, 48) : "";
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

async function extractAmazonDetailsWithAi(
  ai: AiBinding,
  email: EmailPayload
): Promise<{ description?: string; statusDetail?: string }> {
  const cleanedBody = cleanText(email.textBody, 3000);
  const prompt = [
    "Extract the main purchased item name (short 2-6 words, max 50 chars) and optional delivery ETA (e.g. 'Arriving Tue, Dec 2') from this Amazon email.",
    'Reply ONLY with JSON: {"description": "...", "statusDetail": "..."} (use "" if not present).',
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
  });

  const text =
    typeof result?.response === "string"
      ? result.response
      : JSON.stringify(result ?? {});
  const parsed = parseJsonObject(text);
  if (!parsed) return {};

  return {
    description: typeof parsed.description === "string" ? cleanText(parsed.description) : undefined,
    statusDetail: typeof parsed.statusDetail === "string" ? cleanText(parsed.statusDetail, 48) : undefined,
  };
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

  let description = extractAmazonSubjectItem(email.subject);
  let statusDetail = extractEta(email.subject, email.textBody);

  if (ai && (!description || !statusDetail)) {
    try {
      const aiDetails = await extractAmazonDetailsWithAi(ai, email);
      if (!description && aiDetails.description) description = aiDetails.description;
      if (!statusDetail && aiDetails.statusDetail) statusDetail = aiDetails.statusDetail;
    } catch (err) {
      console.error("Amazon Workers AI error:", err);
    }
  }

  return {
    orderId,
    description: description || undefined,
    milestone,
    statusDetail: statusDetail || undefined,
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
  const existingDesc =
    existing?.description && existing.description !== `Amazon Order ${update.orderId}`
      ? existing.description
      : "";
  const description = update.description || existingDesc || `Amazon Order ${update.orderId}`;

  const nowIso = now.toISOString();
  const deliveredAt =
    nextMilestone === "delivered"
      ? existing?.deliveredAt || nowIso
      : undefined;

  const statusDetail =
    nextMilestone === "delivered"
      ? ""
      : update.statusDetail ?? existing?.statusDetail ?? "";

  const order: AmazonOrder = {
    orderId: update.orderId,
    description,
    milestone: nextMilestone,
    statusDetail,
    trackingUrl: `https://www.amazon.com/gp/your-account/order-details?orderID=${update.orderId}`,
    ...(deliveredAt ? { deliveredAt } : {}),
    updatedAt: nowIso,
  };

  const expirationTtl =
    nextMilestone === "delivered" ? DELIVERED_TTL_SECONDS : ACTIVE_TTL_SECONDS;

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
      orders.push(JSON.parse(raw) as AmazonOrder);
    } catch {
      // Skip malformed entries
    }
  }
  orders.sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
  return orders;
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
