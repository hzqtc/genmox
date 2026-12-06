import type { KvLike } from "./amazon";
import type { ExtractedShipment } from "./parser";

export interface RegisterResult {
  trackingNumber: string;
  title: string;
  orderNumber?: string;
  status: "registered" | "already_exists" | "error";
  trackerId?: string;
  error?: string;
}

export interface ShipmentEvent {
  status: string;
  location: string | null;
  occurrenceDatetime: string | null;
  courierCode: string | null;
}

export interface UnifiedShipment {
  source: "ship24" | "amazon";
  trackerId: string | null;
  trackingNumber: string | null;
  orderNumber: string | null;
  carrier: string | null;
  itemName: string;
  store: string | null;
  status: string;
  eta: string | null;
  lastLocation: string | null;
  trackingUrl: string;
  deliveredAt: string | null;
  updatedAt?: string | null;
  events: ShipmentEvent[];
}

export interface Ship24Meta {
  store?: string;
  itemName?: string;
  orderNumber?: string;
}

const SHIP24_API_BASE = "https://api.ship24.com";
const SHIP24_TRACKERS_URL = `${SHIP24_API_BASE}/public/v1/trackers`;
const META_PREFIX = "s24meta:";
const META_TTL_SECONDS = 60 * 86400; // 60 days

export function toShip24CourierCode(carrier: string | null | undefined): string[] | undefined {
  if (!carrier) return undefined;
  switch (carrier.trim().toLowerCase()) {
    case "ups":
      return ["ups"];
    case "usps":
    case "us-post":
      return ["us-post"];
    case "fedex":
      return ["fedex"];
    case "ontrac":
    case "lasership":
      return ["ontrac", "lasership"];
    case "dhl":
      return ["dhl"];
    case "tforce":
    case "tforce-finalmile":
      return ["tforce-finalmile"];
    default:
      return undefined;
  }
}

export function prettyCourierName(codeOrName: string | null | undefined): string | null {
  if (!codeOrName) return null;
  const v = codeOrName.trim();
  if (!v) return null;
  if (/^us-post$/i.test(v)) return "USPS";
  if (/^(ups|usps|dhl)$/i.test(v)) return v.toUpperCase();
  if (/^fedex$/i.test(v)) return "FedEx";
  if (/^(ontrac|lasership)$/i.test(v)) return "OnTrac";
  if (/^tforce(-finalmile)?$/i.test(v)) return "TForce";
  return v;
}

export function buildCarrierTrackingUrl(
  carrier: string | null | undefined,
  trackingNumber: string | null | undefined
): string {
  if (!trackingNumber) return "https://www.ship24.com/";
  const num = encodeURIComponent(trackingNumber);
  switch ((carrier ?? "").trim().toLowerCase()) {
    case "ups":
      return `https://www.ups.com/track?tracknum=${num}`;
    case "usps":
    case "us-post":
      return `https://tools.usps.com/go/TrackConfirmAction?tLabels=${num}`;
    case "fedex":
      return `https://www.fedex.com/apps/fedextrack/?tracknumbers=${num}`;
    case "ontrac":
    case "lasership":
      return `https://www.ontrac.com/tracking/?number=${num}`;
    case "dhl":
      return `https://www.dhl.com/global-en/home/tracking.html?tracking-id=${num}`;
    case "tforce":
    case "tforce-finalmile":
      return `https://direct.tfesg.com/finalmiletrack/track/externalTracking.jsp?trackingNumber=${num}`;
    default:
      return `https://www.ship24.com/tracking?p=${num}`;
  }
}

function toUtcIso(raw: string | null | undefined): string | null {
  if (!raw) return null;
  const ms = Date.parse(raw);
  if (Number.isNaN(ms)) return null;
  return new Date(ms).toISOString().replace(/\.\d{3}Z$/, "Z");
}

function splitReference(ref: string | null | undefined): { store: string | null; itemName: string | null } {
  if (!ref) return { store: null, itemName: null };
  const trimmed = ref.trim();
  if (!trimmed) return { store: null, itemName: null };
  const idx = trimmed.indexOf(" - ");
  if (idx > 0) {
    return {
      store: trimmed.slice(0, idx).trim() || null,
      itemName: trimmed.slice(idx + 3).trim() || null,
    };
  }
  return { store: null, itemName: trimmed };
}

export async function saveShip24Meta(
  kv: KvLike | undefined,
  trackerId: string | undefined,
  shipment: ExtractedShipment
): Promise<void> {
  if (!kv || !trackerId) return;
  const meta: Ship24Meta = {
    ...(shipment.store ? { store: shipment.store } : {}),
    ...(shipment.itemName ? { itemName: shipment.itemName } : {}),
    ...(shipment.orderNumber ? { orderNumber: shipment.orderNumber } : {}),
  };
  if (Object.keys(meta).length === 0) return;
  await kv.put(`${META_PREFIX}${trackerId}`, JSON.stringify(meta), {
    expirationTtl: META_TTL_SECONDS,
  });
}

export async function registerShip24Tracker(
  apiKey: string,
  shipment: ExtractedShipment,
  fetchFn: typeof fetch = fetch,
  kv?: KvLike
): Promise<RegisterResult> {
  const title = shipment.title || shipment.description;
  const body: Record<string, unknown> = {
    trackingNumber: shipment.trackingNumber,
    title,
    shipmentReference: title,
  };
  const courierCode = toShip24CourierCode(shipment.carrier);
  if (courierCode) {
    body.courierCode = courierCode;
  }
  if (shipment.orderNumber) {
    body.orderNumber = shipment.orderNumber;
  }
  if (shipment.note) {
    body.note = shipment.note;
  }

  const res = await fetchFn(SHIP24_TRACKERS_URL, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });

  const text = await res.text();
  let json: Record<string, unknown> | null = null;
  try {
    json = text ? (JSON.parse(text) as Record<string, unknown>) : null;
  } catch {
    json = null;
  }

  if (res.ok) {
    const data = json?.data as Record<string, unknown> | undefined;
    const tracker = data?.tracker as Record<string, unknown> | undefined;
    const trackerId = typeof tracker?.trackerId === "string" ? tracker.trackerId : undefined;
    await saveShip24Meta(kv, trackerId, shipment);
    return {
      trackingNumber: shipment.trackingNumber,
      title,
      ...(shipment.orderNumber ? { orderNumber: shipment.orderNumber } : {}),
      status: "registered",
      trackerId,
    };
  }

  const isDuplicate =
    res.status === 409 ||
    /already[\s_]*exist|duplicate/i.test(text);

  if (isDuplicate) {
    return {
      trackingNumber: shipment.trackingNumber,
      title,
      ...(shipment.orderNumber ? { orderNumber: shipment.orderNumber } : {}),
      status: "already_exists",
    };
  }

  return {
    trackingNumber: shipment.trackingNumber,
    title,
    ...(shipment.orderNumber ? { orderNumber: shipment.orderNumber } : {}),
    status: "error",
    error: `HTTP ${res.status}: ${text.slice(0, 200)}`,
  };
}

interface Ship24TrackerSummary {
  trackerId: string;
  trackingNumber?: string;
  shipmentReference?: string | null;
  courierCode?: string[];
  isSubscribed?: boolean;
}

export async function listShip24Shipments(
  apiKey: string,
  kv?: KvLike,
  fetchFn: typeof fetch = fetch
): Promise<UnifiedShipment[]> {
  const trackers: Ship24TrackerSummary[] = [];

  for (let page = 1; page <= 5; page++) {
    const res = await fetchFn(`${SHIP24_TRACKERS_URL}?page=${page}&isSubscribed=true`, {
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
    });
    if (!res.ok) {
      if (page === 1) {
        throw new Error(`Ship24 list trackers failed: HTTP ${res.status}`);
      }
      break;
    }
    const json = (await res.json()) as { data?: { trackers?: Ship24TrackerSummary[] } };
    const pageTrackers = (json.data?.trackers ?? []).filter((t) => t.isSubscribed !== false);
    trackers.push(...pageTrackers);
    if (pageTrackers.length < 40) break;
  }

  const results = await Promise.all(
    trackers.map(async (tracker): Promise<UnifiedShipment | null> => {
      const [res, metaRaw] = await Promise.all([
        fetchFn(`${SHIP24_TRACKERS_URL}/${tracker.trackerId}/results`, {
          headers: {
            Authorization: `Bearer ${apiKey}`,
            "Content-Type": "application/json",
          },
        }),
        kv ? kv.get(`${META_PREFIX}${tracker.trackerId}`) : Promise.resolve(null),
      ]);

      let meta: Ship24Meta = {};
      if (metaRaw) {
        try {
          meta = JSON.parse(metaRaw) as Ship24Meta;
        } catch {
          meta = {};
        }
      }

      let tracking: Record<string, unknown> = {};
      if (res.ok) {
        const json = (await res.json()) as { data?: { trackings?: Array<Record<string, unknown>> } };
        tracking = json.data?.trackings?.[0] ?? {};
      }

      const tObj = (tracking.tracker as Record<string, unknown> | undefined) ?? {};
      const sObj = (tracking.shipment as Record<string, unknown> | undefined) ?? {};
      const delivery = (sObj.delivery as Record<string, unknown> | undefined) ?? {};
      const stats = (tracking.statistics as Record<string, unknown> | undefined) ?? {};
      const timestamps = (stats.timestamps as Record<string, unknown> | undefined) ?? {};
      const rawEvents = Array.isArray(tracking.events)
        ? (tracking.events as Array<Record<string, unknown>>)
        : [];

      const events: ShipmentEvent[] = rawEvents.map((ev) => ({
        status: typeof ev.status === "string" ? ev.status : "",
        location:
          typeof ev.location === "string" && ev.location
            ? ev.location
            : typeof ev.trackingLocation === "string" && ev.trackingLocation
              ? ev.trackingLocation
              : null,
        occurrenceDatetime:
          typeof ev.occurrenceDatetime === "string" ? ev.occurrenceDatetime : null,
        courierCode: typeof ev.courierCode === "string" ? ev.courierCode : null,
      }));

      const latestEv = events[0];
      const trackingNumber =
        (typeof tObj.trackingNumber === "string" && tObj.trackingNumber) ||
        tracker.trackingNumber ||
        null;
      const shipmentReference =
        (typeof tObj.shipmentReference === "string" && tObj.shipmentReference) ||
        tracker.shipmentReference ||
        null;
      const status = (
        (typeof sObj.statusMilestone === "string" && sObj.statusMilestone) ||
        (typeof rawEvents[0]?.statusMilestone === "string" &&
          (rawEvents[0].statusMilestone as string)) ||
        "pending"
      ).toLowerCase();

      const deliveredAt =
        (typeof timestamps.deliveredDatetime === "string" && timestamps.deliveredDatetime) ||
        (typeof timestamps.delivered === "string" && timestamps.delivered) ||
        (status === "delivered" ? latestEv?.occurrenceDatetime ?? null : null);

      const eta =
        status === "delivered"
          ? null
          : (typeof delivery.estimatedDeliveryDate === "string" &&
              delivery.estimatedDeliveryDate) ||
            null;

      const rawCourier =
        (typeof rawEvents[0]?.courierName === "string" && (rawEvents[0].courierName as string)) ||
        (typeof rawEvents[0]?.courierCode === "string" && (rawEvents[0].courierCode as string)) ||
        (Array.isArray(tObj.courierCode) && typeof tObj.courierCode[0] === "string"
          ? tObj.courierCode[0]
          : null) ||
        (tracker.courierCode?.[0] ?? null);

      const refParts = splitReference(shipmentReference);
      const store = meta.store ?? refParts.store ?? null;
      const itemName = meta.itemName ?? refParts.itemName ?? trackingNumber ?? "Package";

      const carrier = prettyCourierName(rawCourier);

      return {
        source: "ship24",
        trackerId: tracker.trackerId,
        trackingNumber,
        orderNumber: meta.orderNumber ?? null,
        carrier,
        itemName,
        store,
        status,
        eta,
        lastLocation: latestEv?.location ?? null,
        trackingUrl: buildCarrierTrackingUrl(carrier, trackingNumber),
        deliveredAt,
        updatedAt: toUtcIso(latestEv?.occurrenceDatetime),
        events: events.slice(0, 5),
      };
    })
  );

  return results.filter((s): s is UnifiedShipment => s !== null);
}

export async function archiveShip24Tracker(
  apiKey: string,
  trackerId: string,
  fetchFn: typeof fetch = fetch
): Promise<boolean> {
  const res = await fetchFn(`${SHIP24_TRACKERS_URL}/${trackerId}`, {
    method: "PATCH",
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({ isSubscribed: false }),
  });
  return res.ok;
}
