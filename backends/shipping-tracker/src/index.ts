import {
  type AmazonOrder,
  type KvLike,
  archiveAmazonOrder,
  archiveDeliveredAmazonOrders,
  isAmazonEmail,
  listAmazonOrders,
  parseAmazonEmail,
  upsertAmazonOrder,
} from "./amazon";
import { FAVICON_SVG, renderDashboardHtml, renderUnauthorizedHtml } from "./dashboard";
import { type AiBinding, type EmailPayload, parseShippingEmail } from "./parser";
import {
  type UnifiedShipment,
  archiveShip24Tracker,
  listShip24Shipments,
  registerShip24Tracker,
} from "./ship24";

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

export function isAuthorized(req: Request, secret: string, allowQueryToken = false): boolean {
  if (!secret) return false;
  const auth = req.headers.get("Authorization") ?? "";
  if (auth.startsWith("Bearer ")) {
    return constantTimeEqual(auth.slice(7), secret);
  }
  if (allowQueryToken) {
    const token = new URL(req.url).searchParams.get("token") ?? "";
    if (token) return constantTimeEqual(token, secret);
  }
  return false;
}

function htmlResponse(html: string, status = 200): Response {
  return new Response(html, {
    status,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "private, no-store",
      "X-Robots-Tag": "noindex, nofollow",
    },
  });
}

function amazonOrderToUnified(order: AmazonOrder): UnifiedShipment {
  return {
    source: "amazon",
    trackerId: null,
    trackingNumber: order.orderId,
    orderNumber: order.orderId,
    carrier: "Amazon",
    itemName: order.itemName,
    store: order.store || "Amazon",
    status: order.milestone,
    eta: order.eta ?? null,
    lastLocation: order.lastLocation ?? null,
    trackingUrl: order.trackingUrl,
    deliveredAt: order.deliveredAt ?? null,
    updatedAt: order.updatedAt ?? null,
    events: [],
  };
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);

    if (request.method === "GET" && url.pathname === "/health") {
      return jsonResponse({ ok: true });
    }

    if (request.method === "GET" && (url.pathname === "/favicon.svg" || url.pathname === "/favicon.ico")) {
      return new Response(FAVICON_SVG, {
        status: 200,
        headers: {
          "Content-Type": "image/svg+xml; charset=utf-8",
          "Cache-Control": "public, max-age=604800",
        },
      });
    }

    if (request.method === "GET" && url.pathname === "/") {
      if (!isAuthorized(request, env.API_TOKEN, true)) {
        return htmlResponse(renderUnauthorizedHtml(), 401);
      }
      try {
        const [ship24List, amazonOrders] = await Promise.all([
          env.SHIP24_API_KEY
            ? listShip24Shipments(env.SHIP24_API_KEY, env.AMAZON_ORDERS)
            : Promise.resolve([]),
          env.AMAZON_ORDERS ? listAmazonOrders(env.AMAZON_ORDERS) : Promise.resolve([]),
        ]);
        const shipments: UnifiedShipment[] = [
          ...ship24List,
          ...amazonOrders.map(amazonOrderToUnified),
        ];
        return htmlResponse(renderDashboardHtml(shipments));
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to load shipments";
        return jsonResponse({ error: message }, 502);
      }
    }

    if (request.method === "GET" && url.pathname === "/shipments") {
      if (!isAuthorized(request, env.API_TOKEN)) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      try {
        const [ship24List, amazonOrders] = await Promise.all([
          env.SHIP24_API_KEY
            ? listShip24Shipments(env.SHIP24_API_KEY, env.AMAZON_ORDERS)
            : Promise.resolve([]),
          env.AMAZON_ORDERS ? listAmazonOrders(env.AMAZON_ORDERS) : Promise.resolve([]),
        ]);
        const shipments: UnifiedShipment[] = [
          ...ship24List,
          ...amazonOrders.map(amazonOrderToUnified),
        ];
        return jsonResponse({ shipments });
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to fetch shipments";
        return jsonResponse({ error: message }, 502);
      }
    }

    if (request.method === "POST" && url.pathname === "/shipments/archive") {
      if (!isAuthorized(request, env.API_TOKEN, true)) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      let body: { source?: string; id?: string };
      try {
        body = (await request.json()) as { source?: string; id?: string };
      } catch {
        return jsonResponse({ error: "Invalid JSON body" }, 400);
      }
      const source = body.source ?? "";
      const id = (body.id ?? "").trim();
      if (!id || (source !== "ship24" && source !== "amazon")) {
        return jsonResponse({ error: "Invalid source or id" }, 400);
      }
      if (source === "ship24") {
        if (!env.SHIP24_API_KEY) {
          return jsonResponse({ error: "SHIP24_API_KEY not configured" }, 500);
        }
        const ok = await archiveShip24Tracker(env.SHIP24_API_KEY, id);
        return jsonResponse({ archived: ok, source, id }, ok ? 200 : 502);
      }
      if (!env.AMAZON_ORDERS) {
        return jsonResponse({ error: "AMAZON_ORDERS KV binding not configured" }, 500);
      }
      const ok = await archiveAmazonOrder(env.AMAZON_ORDERS, id);
      return jsonResponse({ archived: ok, source, id });
    }

    if (request.method === "POST" && url.pathname === "/shipments/archive-delivered") {
      if (!isAuthorized(request, env.API_TOKEN, true)) {
        return jsonResponse({ error: "Unauthorized" }, 401);
      }
      const archivedShip24: string[] = [];
      if (env.SHIP24_API_KEY) {
        const ship24List = await listShip24Shipments(env.SHIP24_API_KEY, env.AMAZON_ORDERS);
        for (const s of ship24List) {
          if (s.status === "delivered" && s.trackerId) {
            const ok = await archiveShip24Tracker(env.SHIP24_API_KEY, s.trackerId);
            if (ok) archivedShip24.push(s.trackerId);
          }
        }
      }
      const archivedAmazon = env.AMAZON_ORDERS
        ? await archiveDeliveredAmazonOrders(env.AMAZON_ORDERS)
        : [];
      return jsonResponse({
        archived: {
          ship24: archivedShip24,
          amazon: archivedAmazon,
        },
      });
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
        links: Array.isArray(payload.links)
          ? payload.links.filter((l) => typeof l === "string")
          : [],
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
        results.push(
          await registerShip24Tracker(env.SHIP24_API_KEY, shipment, fetch, env.AMAZON_ORDERS)
        );
      }

      const anyFailed = results.some((r) => r.status === "error");
      return jsonResponse({ skipped: false, source: "ship24", results }, anyFailed ? 502 : 200);
    }

    return jsonResponse({ error: "Not found" }, 404);
  },
};
