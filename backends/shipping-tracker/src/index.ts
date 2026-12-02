import {
  type KvLike,
  archiveDeliveredAmazonOrders,
  isAmazonEmail,
  listAmazonOrders,
  parseAmazonEmail,
  upsertAmazonOrder,
} from "./amazon";
import { type AiBinding, type EmailPayload, parseShippingEmail } from "./parser";
import { registerShip24Tracker } from "./ship24";

export interface Env {
  AI?: AiBinding;
  AMAZON_ORDERS?: KvLike;
  SHIP24_API_KEY: string;
  API_TOKEN: string;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function constantTimeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

export function isAuthorized(req: Request, secret: string): boolean {
  if (!secret) return false;
  const auth = req.headers.get("Authorization") ?? "";
  if (!auth.startsWith("Bearer ")) return false;
  return constantTimeEqual(auth.slice(7), secret);
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return jsonResponse({ ok: true });
    }

    if (request.method === "GET" && url.pathname === "/amazon") {
      if (!isAuthorized(request, env.API_TOKEN)) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      if (!env.AMAZON_ORDERS) {
        return jsonResponse({ orders: [] });
      }
      const orders = await listAmazonOrders(env.AMAZON_ORDERS);
      return jsonResponse({ orders });
    }

    if (request.method === "POST" && url.pathname === "/amazon/archive-delivered") {
      if (!isAuthorized(request, env.API_TOKEN)) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      if (!env.AMAZON_ORDERS) {
        return jsonResponse({ archived: [] });
      }
      const archived = await archiveDeliveredAmazonOrders(env.AMAZON_ORDERS);
      return jsonResponse({ archived });
    }

    if (request.method === "POST" && url.pathname === "/ingest/email") {
      if (!isAuthorized(request, env.API_TOKEN)) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }

      let payload: EmailPayload;
      try {
        payload = (await request.json()) as EmailPayload;
      } catch {
        return jsonResponse({ error: "Invalid JSON body" }, 400);
      }

      if (typeof payload.subject !== "string" && typeof payload.textBody !== "string") {
        return jsonResponse({ error: "Missing subject or textBody" }, 400);
      }

      const email: EmailPayload = {
        messageId: payload.messageId,
        from: payload.from ?? "",
        subject: payload.subject ?? "",
        textBody: payload.textBody ?? "",
        links: Array.isArray(payload.links) ? payload.links.filter((l) => typeof l === "string") : [],
        date: payload.date,
      };

      const dryRun = url.searchParams.get("dryRun") === "true";

      // Track Amazon orders via email milestones in KV (preserves Ship24 quota)
      if (isAmazonEmail(email)) {
        const update = await parseAmazonEmail(email, env.AI);
        if (!update) {
          return jsonResponse({ skipped: true, source: "amazon", dryRun });
        }
        if (dryRun) {
          return jsonResponse({ skipped: false, source: "amazon", dryRun: true, update });
        }
        if (!env.AMAZON_ORDERS) {
          return jsonResponse({ error: "AMAZON_ORDERS KV binding not configured" }, 500);
        }
        const order = await upsertAmazonOrder(env.AMAZON_ORDERS, update);
        return jsonResponse({ skipped: false, source: "amazon", order });
      }

      const shipments = await parseShippingEmail(email, env.AI);
      if (shipments.length === 0) {
        return jsonResponse({ skipped: true, source: "ship24", dryRun, results: [] });
      }

      if (dryRun) {
        return jsonResponse({ skipped: false, source: "ship24", dryRun: true, shipments });
      }

      const results = [];
      for (const shipment of shipments) {
        results.push(await registerShip24Tracker(env.SHIP24_API_KEY, shipment));
      }

      const anyFailed = results.some((r) => r.status === "error");
      return jsonResponse({ skipped: false, source: "ship24", results }, anyFailed ? 502 : 200);
    }

    return jsonResponse({ error: "Not found" }, 404);
  },
};
