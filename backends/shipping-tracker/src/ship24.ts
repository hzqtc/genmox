import type { ExtractedShipment } from "./parser";

export interface RegisterResult {
  trackingNumber: string;
  description: string;
  status: "registered" | "already_exists" | "error";
  trackerId?: string;
  error?: string;
}

const SHIP24_TRACKERS_URL = "https://api.ship24.com/public/v1/trackers";

export async function registerShip24Tracker(
  apiKey: string,
  shipment: ExtractedShipment,
  fetchFn: typeof fetch = fetch
): Promise<RegisterResult> {
  const res = await fetchFn(SHIP24_TRACKERS_URL, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${apiKey}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      trackingNumber: shipment.trackingNumber,
      shipmentReference: shipment.description,
    }),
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
      description: shipment.description,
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
      description: shipment.description,
      status: "already_exists",
    };
  }

  return {
    trackingNumber: shipment.trackingNumber,
    description: shipment.description,
    status: "error",
    error: `HTTP ${res.status}: ${text.slice(0, 200)}`,
  };
}
