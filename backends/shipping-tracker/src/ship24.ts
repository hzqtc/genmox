import type { ExtractedShipment } from "./parser";

export interface RegisterResult {
  trackingNumber: string;
  title: string;
  orderNumber?: string;
  status: "registered" | "already_exists" | "error";
  trackerId?: string;
  error?: string;
}

const SHIP24_TRACKERS_URL = "https://api.ship24.com/public/v1/trackers";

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
    default:
      return undefined;
  }
}

export async function registerShip24Tracker(
  apiKey: string,
  shipment: ExtractedShipment,
  fetchFn: typeof fetch = fetch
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
    return {
      trackingNumber: shipment.trackingNumber,
      title,
      ...(shipment.orderNumber ? { orderNumber: shipment.orderNumber } : {}),
      status: "registered",
      trackerId: typeof tracker?.trackerId === "string" ? tracker.trackerId : undefined,
    };
  }

  // Ship24 returns 400/409 with tracker_already_exists if already registered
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
