import { describe, expect, it, vi } from "vitest";
import {
  type KvLike,
  detectAmazonMilestone,
  isAmazonEmail,
  listAmazonOrders,
  parseAmazonEmail,
  upsertAmazonOrder,
} from "../src/amazon";
import worker from "../src/index";
import { extractWithRegex, parseShippingEmail, type AiBinding } from "../src/parser";
import { registerShip24Tracker } from "../src/ship24";

function createMemoryKv(): KvLike & { ttls: Map<string, number | undefined> } {
  const store = new Map<string, string>();
  const ttls = new Map<string, number | undefined>();
  return {
    ttls,
    async get(key: string) {
      return store.get(key) ?? null;
    },
    async put(key: string, value: string, options?: { expirationTtl?: number }) {
      store.set(key, value);
      ttls.set(key, options?.expirationTtl);
    },
    async list(options?: { prefix?: string }) {
      const prefix = options?.prefix ?? "";
      const keys = [...store.keys()]
        .filter((k) => k.startsWith(prefix))
        .map((name) => ({ name }));
      return { keys };
    },
  };
}

describe("extractWithRegex", () => {
  it("extracts UPS tracking numbers", () => {
    const res = extractWithRegex(
      "Your order has shipped!",
      "Track your UPS package: 1Z999AA10123456784"
    );
    expect(res).toEqual([{ trackingNumber: "1Z999AA10123456784", carrier: "UPS" }]);
  });

  it("extracts USPS tracking numbers", () => {
    const res = extractWithRegex(
      "USPS Shipment Notification",
      "Tracking #: 9400111899223344556677"
    );
    expect(res).toEqual([{ trackingNumber: "9400111899223344556677", carrier: "USPS" }]);
  });

  it("extracts FedEx tracking numbers when FedEx is mentioned", () => {
    const res = extractWithRegex(
      "FedEx package on the way",
      "Your FedEx tracking number is 784912345678."
    );
    expect(res).toEqual([{ trackingNumber: "784912345678", carrier: "FedEx" }]);
  });

  it("extracts OnTrac tracking numbers", () => {
    const res = extractWithRegex(
      "Your package shipped via OnTrac",
      "Tracking number: C11099999999999"
    );
    expect(res).toEqual([{ trackingNumber: "C11099999999999", carrier: "OnTrac" }]);
  });

  it("extracts OnTrac/LaserShip 1LS tracking numbers from Narvar links", () => {
    const res = extractWithRegex(
      "Your order is on its way!",
      "&#847; ".repeat(200) + "Coming soon",
      [
        "https://trackingimg.narvar.com/lululemon/trackingimg/lasership?tracking_numbers=1LSCXM8006E39Q6&order_number=c179",
      ]
    );
    expect(res).toEqual([{ trackingNumber: "1LSCXM8006E39Q6", carrier: "OnTrac" }]);
  });

  it("extracts DHL tracking numbers and ignores phone numbers", () => {
    const res = extractWithRegex(
      "DHL Express Shipment",
      "Call support at 8005551234. Your DHL waybill is 1234567890."
    );
    expect(res).toEqual([{ trackingNumber: "1234567890", carrier: "DHL" }]);
  });

  it("skips Amazon Logistics TBA numbers", () => {
    const res = extractWithRegex(
      "Your Amazon.com order has shipped",
      "Tracking ID: TBA304918273645"
    );
    expect(res).toEqual([]);
  });
});

describe("parseShippingEmail", () => {
  it("uses Workers AI to extract a clean description for regex matches", async () => {
    const mockAi: AiBinding = {
      run: vi.fn().mockResolvedValue({
        response: '{"description": "Keychron Q1 Keyboard"}',
      }),
    };

    const res = await parseShippingEmail(
      {
        from: "orders@keychron.com",
        subject: "Order #12345 has shipped",
        textBody: "Your Keychron Q1 Pro Mechanical Keyboard shipped via UPS 1Z999AA10123456784.",
      },
      mockAi
    );

    expect(res).toEqual([
      {
        trackingNumber: "1Z999AA10123456784",
        carrier: "UPS",
        description: "Keychron Q1 Keyboard",
      },
    ]);
  });

  it("uses AI fallback when regex finds nothing", async () => {
    const mockAi: AiBinding = {
      run: vi.fn().mockResolvedValue({
        response:
          '{"shipments":[{"trackingNumber":"RR123456789CN","carrier":"China Post","description":"USB-C Cable"}]}',
      }),
    };
    const res = await parseShippingEmail(
      {
        from: "shop@example.com",
        subject: "Your package is on its way",
        textBody: "Tracking code: RR123456789CN for your USB-C Cable.",
      },
      mockAi
    );
    expect(res).toEqual([
      {
        trackingNumber: "RR123456789CN",
        carrier: "China Post",
        description: "USB-C Cable",
      },
    ]);
  });
});

describe("Amazon email parsing & KV lifecycle", () => {
  it("detects Amazon sender and milestones", () => {
    expect(
      isAmazonEmail({
        from: "Amazon.com <shipment-tracking@amazon.com>",
        subject: "Shipped: USB-C Hub",
        textBody: "",
      })
    ).toBe(true);

    expect(detectAmazonMilestone("Ordered: USB-C Hub", "")).toBe("ordered");
    expect(detectAmazonMilestone("Shipped: USB-C Hub", "")).toBe("shipped");
    expect(
      detectAmazonMilestone(
        "Shipped 1 item: Shoes",
        "Ordered\nShipped\nOut for delivery\nDelivered\nArriving tomorrow"
      )
    ).toBe("shipped");
    expect(detectAmazonMilestone("Out for delivery: USB-C Hub", "")).toBe("out_for_delivery");
    expect(detectAmazonMilestone("Delivered: Your Amazon.com order", "")).toBe("delivered");
  });

  it("preserves item description, never regresses status, and sets 7-day TTL on delivered", async () => {
    const kv = createMemoryKv();
    const mockAi: AiBinding = {
      run: vi.fn().mockResolvedValue({
        response: '{"description": "Anker USB-C Hub", "statusDetail": "Arriving Tuesday"}',
      }),
    };

    const shipped = await parseAmazonEmail(
      {
        from: "shipment-tracking@amazon.com",
        subject: "Your Amazon.com order has shipped",
        textBody: "Order #111-2222222-3333333. Arriving Tuesday.",
      },
      mockAi
    );
    expect(shipped?.orderId).toBe("111-2222222-3333333");
    expect(shipped?.milestone).toBe("shipped");

    await upsertAmazonOrder(kv, shipped!);
    expect(kv.ttls.get("order:111-2222222-3333333")).toBe(60 * 86400);

    // Delivered email without item name should preserve "Anker USB-C Hub" and set 7-day TTL
    const delivered = await upsertAmazonOrder(kv, {
      orderId: "111-2222222-3333333",
      milestone: "delivered",
    });
    expect(delivered.description).toBe("Anker USB-C Hub");
    expect(delivered.milestone).toBe("delivered");
    expect(delivered.deliveredAt).toBeTruthy();
    expect(kv.ttls.get("order:111-2222222-3333333")).toBe(7 * 86400);

    // Late-arriving "shipped" email must not regress delivered status
    const lateShipped = await upsertAmazonOrder(kv, {
      orderId: "111-2222222-3333333",
      milestone: "shipped",
    });
    expect(lateShipped.milestone).toBe("delivered");

    const all = await listAmazonOrders(kv);
    expect(all).toHaveLength(1);
    expect(all[0].trackingUrl).toBe(
      "https://www.amazon.com/gp/your-account/order-details?orderID=111-2222222-3333333"
    );
  });
});

describe("registerShip24Tracker", () => {
  it("returns registered on 201", async () => {
    const fakeFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ data: { tracker: { trackerId: "trk-1" } } }), {
        status: 201,
      })
    );
    const res = await registerShip24Tracker(
      "secret-key",
      { trackingNumber: "1Z999AA10123456784", carrier: "UPS", description: "Keyboard" },
      fakeFetch
    );
    expect(res).toEqual({
      trackingNumber: "1Z999AA10123456784",
      description: "Keyboard",
      status: "registered",
      trackerId: "trk-1",
    });
  });

  it("treats duplicate trackers as already_exists", async () => {
    const fakeFetch = vi
      .fn()
      .mockResolvedValue(new Response('{"errors":[{"code":"tracker_already_exists"}]}', { status: 400 }));
    const res = await registerShip24Tracker(
      "secret-key",
      { trackingNumber: "1Z999AA10123456784", carrier: "UPS", description: "Keyboard" },
      fakeFetch
    );
    expect(res.status).toBe("already_exists");
  });
});

describe("worker fetch handler", () => {
  it("rejects unauthorized requests", async () => {
    const req = new Request("https://example.com/ingest/email", {
      method: "POST",
      body: JSON.stringify({ subject: "hi", textBody: "bye" }),
    });
    const res = await worker.fetch(req, {
      SHIP24_API_KEY: "s24",
      API_TOKEN: "topsecret",
    });
    expect(res.status).toBe(401);
  });

  it("ingests Amazon email and serves it on GET /amazon", async () => {
    const kv = createMemoryKv();
    const env = {
      AMAZON_ORDERS: kv,
      SHIP24_API_KEY: "s24",
      API_TOKEN: "topsecret",
    };

    const ingestReq = new Request("https://example.com/ingest/email", {
      method: "POST",
      headers: {
        Authorization: "Bearer topsecret",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        from: "order-update@amazon.com",
        subject: "Out for delivery: Your Amazon.com order",
        textBody: "Order #114-5555555-6666666 is out for delivery today.",
      }),
    });
    const ingestRes = await worker.fetch(ingestReq, env);
    expect(ingestRes.status).toBe(200);
    const ingestJson = (await ingestRes.json()) as { source: string; order: { milestone: string } };
    expect(ingestJson.source).toBe("amazon");
    expect(ingestJson.order.milestone).toBe("out_for_delivery");

    const getReq = new Request("https://example.com/amazon", {
      headers: { Authorization: "Bearer topsecret" },
    });
    const getRes = await worker.fetch(getReq, env);
    expect(getRes.status).toBe(200);
    const getJson = (await getRes.json()) as { orders: Array<{ orderId: string }> };
    expect(getJson.orders).toHaveLength(1);
    expect(getJson.orders[0].orderId).toBe("114-5555555-6666666");
  });

  it("responds ok on /health", async () => {
    const req = new Request("https://example.com/health");
    const res = await worker.fetch(req, {
      SHIP24_API_KEY: "s24",
      API_TOKEN: "topsecret",
    });
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ ok: true });
  });
});
