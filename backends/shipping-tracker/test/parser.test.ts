import { describe, expect, it, vi } from "vitest";
import {
  type KvLike,
  detectAmazonMilestone,
  isAmazonEmail,
  listAmazonOrders,
  parseAmazonEmail,
  upsertAmazonOrder,
} from "../src/amazon";
import { renderDashboardHtml } from "../src/dashboard";
import worker from "../src/index";
import {
  extractFromNarvarJwt,
  extractWithRegex,
  parseShippingEmail,
  resolveTrackingRedirects,
  type AiBinding,
} from "../src/parser";
import { listShip24Shipments, registerShip24Tracker } from "../src/ship24";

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
    async delete(key: string) {
      store.delete(key);
      ttls.delete(key);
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

  it("extracts tracking number and carrier from Narvar JWT links", () => {
    const payload = btoa(JSON.stringify({ order_number: "US549594", tracking_numbers: "385328397569" }))
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
    const url = `https://tracking.narvar.com/woomus/tracking/fedex?t=eyJ0eXAiOiJKV1QifQ.${payload}.sig`;
    expect(extractFromNarvarJwt(url)).toEqual([
      { trackingNumber: "385328397569", carrier: "FedEx", orderNumber: "US549594" },
    ]);
  });

  it("resolves Narvar 302 redirect links via HEAD", async () => {
    const payload = btoa(JSON.stringify({ order_number: "US549594", tracking_numbers: "385328397569" }))
      .replace(/\+/g, "-")
      .replace(/\//g, "_")
      .replace(/=+$/, "");
    const fakeFetch = vi.fn().mockResolvedValue(
      new Response(null, {
        status: 302,
        headers: {
          Location: `https://tracking.narvar.com/woomus/tracking/fedex?t=eyJ0eXAiOiJKV1QifQ.${payload}.sig`,
        },
      })
    );
    const res = await resolveTrackingRedirects(["https://cta.narvar.com/f/a/abc"], fakeFetch);
    expect(res).toEqual([
      { trackingNumber: "385328397569", carrier: "FedEx", orderNumber: "US549594" },
    ]);
  });

  it("falls back to GET when HEAD fails and extracts camelCase trackingNumber (e.g. Zara -> TForce)", async () => {
    const fakeFetch = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockResolvedValueOnce(
        new Response(null, {
          status: 302,
          headers: {
            Location:
              "https://direct.tfesg.com/finalmiletrack/track/externalTracking.jsp?trackingNumber=23141829889700100030",
          },
        })
      );
    const res = await resolveTrackingRedirects(
      ["https://www.zara.com/integration/1/tracking/abc123"],
      fakeFetch
    );
    expect(res).toEqual([{ trackingNumber: "23141829889700100030", carrier: "TForce" }]);
    expect(fakeFetch).toHaveBeenCalledTimes(2);
    expect((fakeFetch.mock.calls[0][1] as RequestInit).method).toBe("HEAD");
    expect((fakeFetch.mock.calls[1][1] as RequestInit).method).toBe("GET");
  });
});

describe("parseShippingEmail", () => {
  it("uses Workers AI to extract store, itemName, and orderNumber for regex matches", async () => {
    const mockAi: AiBinding = {
      run: vi.fn().mockResolvedValue({
        response: '{"store": "Keychron", "itemName": "Keychron Q1 Keyboard", "orderNumber": "12345"}',
      }),
    };

    const res = await parseShippingEmail(
      {
        from: "Keychron <orders@keychron.com>",
        subject: "Order #12345 has shipped",
        textBody: "Your Keychron Q1 Pro Mechanical Keyboard shipped via UPS 1Z999AA10123456784.",
      },
      mockAi
    );

    expect(res).toEqual([
      {
        trackingNumber: "1Z999AA10123456784",
        carrier: "UPS",
        store: "Keychron",
        itemName: "Keychron Q1 Keyboard",
        orderNumber: "12345",
        title: "Keychron Q1 Keyboard",
        description: "Keychron Q1 Keyboard",
        note: "Store: Keychron | Item: Keychron Q1 Keyboard | Subject: Order #12345 has shipped",
      },
    ]);
  });

  it("uses AI fallback when regex finds nothing", async () => {
    const mockAi: AiBinding = {
      run: vi.fn().mockResolvedValue({
        response:
          '{"shipments":[{"trackingNumber":"RR123456789CN","carrier":"China Post","store":"Anker","itemName":"USB-C Cable"}]}',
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
        store: "Anker",
        itemName: "USB-C Cable",
        title: "Anker - USB-C Cable",
        description: "Anker - USB-C Cable",
        note: "Store: Anker | Item: USB-C Cable | Subject: Your package is on its way",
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
    expect(shipped?.eta).toBe("Tuesday");

    const savedShipped = await upsertAmazonOrder(kv, shipped!);
    expect(savedShipped.eta).toBe("Tuesday");
    expect(savedShipped.store).toBe("Amazon");
    expect(kv.ttls.get("order:111-2222222-3333333")).toBe(60 * 86400);

    // Delivered email with explicit Date header from yesterday uses email date (not ingestion date)
    const now = new Date("2026-12-02T20:00:00.000Z");
    const parsedDelivered = await parseAmazonEmail({
      from: "order-update@amazon.com",
      subject: "Delivered: Your Amazon.com order",
      date: "Tue, 1 Dec 2026 20:00:00 +0000",
      textBody: "Order #111-2222222-3333333 was delivered.",
    });
    const delivered = await upsertAmazonOrder(kv, parsedDelivered!, now);
    expect(delivered.description).toBe("Anker USB-C Hub");
    expect(delivered.milestone).toBe("delivered");
    expect(delivered.deliveredAt).toBe("2026-12-01T20:00:00.000Z");
    expect(kv.ttls.get("order:111-2222222-3333333")).toBe(6 * 86400);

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
  it("sends title, orderNumber, shipmentReference, and note and returns registered on 201", async () => {
    const fakeFetch = vi.fn().mockResolvedValue(
      new Response(JSON.stringify({ data: { tracker: { trackerId: "trk-1" } } }), {
        status: 201,
      })
    );
    const res = await registerShip24Tracker(
      "secret-key",
      {
        trackingNumber: "1Z999AA10123456784",
        carrier: "UPS",
        title: "Keychron - Q1 Keyboard",
        description: "Keychron - Q1 Keyboard",
        orderNumber: "ORD-123",
        note: "Store: Keychron",
      },
      fakeFetch
    );
    expect(res).toEqual({
      trackingNumber: "1Z999AA10123456784",
      title: "Keychron - Q1 Keyboard",
      orderNumber: "ORD-123",
      status: "registered",
      trackerId: "trk-1",
    });
    const sentBody = JSON.parse((fakeFetch.mock.calls[0][1] as RequestInit).body as string);
    expect(sentBody).toEqual({
      trackingNumber: "1Z999AA10123456784",
      courierCode: ["ups"],
      title: "Keychron - Q1 Keyboard",
      shipmentReference: "Keychron - Q1 Keyboard",
      orderNumber: "ORD-123",
      note: "Store: Keychron",
    });
  });

  it("lists Ship24 shipments with ETA, events, lastLocation, and KV metadata", async () => {
    const kv = createMemoryKv();
    await kv.put(
      "s24meta:t1",
      JSON.stringify({ store: "Arc'teryx", itemName: "Covert Vest Men's", orderNumber: "0050166292" })
    );

    const fakeFetch = vi.fn().mockImplementation(async (url: string) => {
      if (url.includes("/public/v1/trackers?page=1")) {
        return new Response(
          JSON.stringify({
            data: { trackers: [{ trackerId: "t1", trackingNumber: "1Z123", isSubscribed: true }] },
          }),
          { status: 200 }
        );
      }
      return new Response(
        JSON.stringify({
          data: {
            trackings: [
              {
                tracker: { trackerId: "t1", trackingNumber: "1Z123", shipmentReference: "Arc'teryx - Covert Vest Men's" },
                shipment: {
                  statusMilestone: "in_transit",
                  delivery: { estimatedDeliveryDate: "2026-12-05T00:00:00.000Z" },
                },
                events: [
                  {
                    status: "Departed facility",
                    location: "Eagan, MN, United States",
                    occurrenceDatetime: "2026-12-02T10:00:00.000Z",
                    courierCode: "ups",
                  },
                ],
              },
            ],
          },
        }),
        { status: 200 }
      );
    });

    const shipments = await listShip24Shipments("key", kv, fakeFetch);
    expect(shipments).toHaveLength(1);
    expect(shipments[0]).toMatchObject({
      source: "ship24",
      trackerId: "t1",
      trackingNumber: "1Z123",
      orderNumber: "0050166292",
      carrier: "UPS",
      itemName: "Covert Vest Men's",
      store: "Arc'teryx",
      status: "in_transit",
      eta: "2026-12-05T00:00:00.000Z",
      lastLocation: "Eagan, MN, United States",
      trackingUrl: "https://www.ups.com/track?tracknum=1Z123",
    });
    expect(shipments[0].events).toHaveLength(1);
  });

  it("treats duplicate trackers as already_exists", async () => {
    const fakeFetch = vi
      .fn()
      .mockResolvedValue(new Response('{"errors":[{"code":"tracker_already_exists"}]}', { status: 400 }));
    const res = await registerShip24Tracker(
      "secret-key",
      {
        trackingNumber: "1Z999AA10123456784",
        carrier: "UPS",
        title: "Keyboard",
        description: "Keyboard",
      },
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

  it("archives delivered Amazon orders via POST /amazon/archive-delivered", async () => {
    const kv = createMemoryKv();
    const env = {
      AMAZON_ORDERS: kv,
      SHIP24_API_KEY: "s24",
      API_TOKEN: "topsecret",
    };
    await upsertAmazonOrder(kv, { orderId: "111-1111111-1111111", milestone: "delivered" });
    await upsertAmazonOrder(kv, { orderId: "222-2222222-2222222", milestone: "shipped" });

    const req = new Request("https://example.com/amazon/archive-delivered", {
      method: "POST",
      headers: { Authorization: "Bearer topsecret" },
    });
    const res = await worker.fetch(req, env);
    expect(res.status).toBe(200);
    expect(await res.json()).toEqual({ archived: ["111-1111111-1111111"] });

    const remaining = await listAmazonOrders(kv);
    expect(remaining.map((o) => o.orderId)).toEqual(["222-2222222-2222222"]);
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

  it("renders read-only HTML dashboard on GET / with token and rejects without token", async () => {
    const kv = createMemoryKv();
    const env = {
      AMAZON_ORDERS: kv,
      SHIP24_API_KEY: "",
      API_TOKEN: "topsecret",
    };
    await upsertAmazonOrder(kv, {
      orderId: "111-2222222-3333333",
      milestone: "shipped",
      itemName: "USB-C <Hub>",
      eta: "Dec 10",
    });
    await upsertAmazonOrder(kv, {
      orderId: "111-2222222-4444444",
      milestone: "delivered",
      itemName: "Shoes",
    });

    const unauth = await worker.fetch(new Request("https://example.com/"), env);
    expect(unauth.status).toBe(401);
    expect(unauth.headers.get("content-type")).toContain("text/html");

    const ok = await worker.fetch(new Request("https://example.com/?token=topsecret"), env);
    expect(ok.status).toBe(200);
    expect(ok.headers.get("content-type")).toContain("text/html");
    const html = await ok.text();
    expect(html).toContain("In Progress");
    expect(html).toContain("Delivered");
    expect(html).toContain("USB-C &lt;Hub&gt;");
    expect(html).toContain("ETA Dec 10");
    expect(html).toContain("Shoes");
    expect(html).toContain('data-archive-id="111-2222222-4444444"');
    expect(html).toContain("Archive all");

    // Archive single delivered Amazon order via POST /shipments/archive
    const archRes = await worker.fetch(
      new Request("https://example.com/shipments/archive", {
        method: "POST",
        headers: {
          Authorization: "Bearer topsecret",
          "Content-Type": "application/json",
        },
        body: JSON.stringify({ source: "amazon", id: "111-2222222-4444444" }),
      }),
      env
    );
    expect(archRes.status).toBe(200);
    expect(await archRes.json()).toEqual({
      archived: true,
      source: "amazon",
      id: "111-2222222-4444444",
    });
    const remaining = await listAmazonOrders(kv);
    expect(remaining.map((o) => o.orderId)).toEqual(["111-2222222-3333333"]);

    // Relative ETA labels on ISO dates
    const relHtml = renderDashboardHtml(
      [
        {
          source: "ship24",
          trackerId: "t1",
          trackingNumber: "1Z1",
          orderNumber: null,
          carrier: "UPS",
          itemName: "Item A",
          store: "Store",
          status: "in_transit",
          eta: "2026-12-07T18:00:00Z",
          lastLocation: null,
          trackingUrl: "https://example.com/1",
          deliveredAt: null,
          events: [
            {
              status: "In transit",
              location: "Seattle, WA",
              occurrenceDatetime: "2026-12-06T09:00:00Z",
              courierCode: "ups",
            },
          ],
        },
        {
          source: "ship24",
          trackerId: "t2",
          trackingNumber: "1Z2",
          orderNumber: null,
          carrier: "USPS",
          itemName: "Item B",
          store: "Store",
          status: "in_transit",
          eta: "2026-12-10T21:00:00Z",
          lastLocation: null,
          trackingUrl: "https://example.com/2",
          deliveredAt: null,
          events: [],
        },
        {
          source: "amazon",
          trackerId: null,
          trackingNumber: "111-2222222-5555555",
          orderNumber: "111-2222222-5555555",
          carrier: "Amazon",
          itemName: "Amazon Item",
          store: "Amazon",
          status: "shipped",
          eta: "Dec 8",
          lastLocation: null,
          trackingUrl: "https://amazon.com/order",
          deliveredAt: null,
          events: [
            {
              status: "Shipped",
              location: null,
              occurrenceDatetime: "2026-12-06T10:00:00Z",
              courierCode: null,
            },
          ],
        },
      ],
      new Date("2026-12-06T12:00:00Z")
    );
    expect(relHtml).toContain("ETA 2026-12-07 (tomorrow)");
    expect(relHtml).toContain("ETA 2026-12-10 (in 4 days)");
    expect(relHtml).toContain("Last updated: 3h ago");
    expect(relHtml).not.toContain("Last updated: 2h ago");
  });
});
