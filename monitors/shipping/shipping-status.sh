#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
export SHELL=/bin/bash

script_dir="$(cd "$(dirname "$0")" && pwd)"
env_file="$script_dir/.env"
snapshot_file="$script_dir/.snapshot"

if [[ -f "$env_file" ]]; then
  # shellcheck disable=SC1090
  source "$env_file"
fi

SHIP24_API_BASE="${SHIP24_API_BASE:-https://api.ship24.com}"
ARCHIVE_DAYS="${ARCHIVE_DAYS:-7}"

if ! command -v jq &>/dev/null; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"","tooltip":"jq not found","menus":[{"text":"Error: jq not found","imagecolor":"#FF9E6D"}]}'
  exit 1
fi

if ! command -v parallel &>/dev/null; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"","tooltip":"parallel not found","menus":[{"text":"Error: parallel not found","imagecolor":"#FF9E6D"}]}'
  exit 1
fi

if [[ -z "${SHIP24_API_KEY:-}" && -z "${WORKER_URL:-}" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"","tooltip":"Shipping monitor not configured","menus":[{"text":"Set SHIP24_API_KEY / WORKER_URL in monitors/shipping/.env","imagecolor":"#FF9E6D"}]}'
  exit 1
fi

now_epoch=$(date +%s)
cutoff_epoch=$((now_epoch - ARCHIVE_DAYS * 86400))

# --- 1. Fetch Ship24 packages ---
ship24_packages='[]'
if [[ -n "${SHIP24_API_KEY:-}" ]]; then
  trackers_json='[]'
  for page in 1 2 3 4 5; do
    resp=$(curl -sS -w "\n%{http_code}" \
      -H "Authorization: Bearer $SHIP24_API_KEY" \
      -H "Content-Type: application/json" \
      "$SHIP24_API_BASE/public/v1/trackers?page=$page&isSubscribed=true" 2>/dev/null)
    http_code=$(echo "$resp" | tail -n 1)
    body=$(echo "$resp" | sed '$d')

    if [[ "$http_code" != "200" ]] || ! echo "$body" | jq -e . &>/dev/null; then
      if ((page == 1)); then
        jq -n --arg msg "Ship24 API error (HTTP ${http_code:-0})" '{
          imagesymbol: "exclamationmark.triangle",
          text: "",
          tooltip: $msg,
          menus: [{text: $msg, imagecolor: "#FF9E6D"}]
        }'
        exit 1
      fi
      break
    fi

    page_items=$(echo "$body" | jq -c '.data.trackers // []')
    count=$(echo "$page_items" | jq 'length')
    if ((count == 0)); then
      break
    fi
    trackers_json=$(jq -s '.[0] + .[1]' <(echo "$trackers_json") <(echo "$page_items"))
    if ((count < 40)); then
      break
    fi
  done

  tracker_ids=$(echo "$trackers_json" | jq -r '.[] | select(.isSubscribed != false) | .trackerId // empty')
  if [[ -n "$tracker_ids" ]]; then
    fetch_tracker_result() {
      local tracker_id="$1"
      local resp
      resp=$(curl -sS \
        -H "Authorization: Bearer $SHIP24_API_KEY" \
        -H "Content-Type: application/json" \
        "$SHIP24_API_BASE/public/v1/trackers/$tracker_id/results" 2>/dev/null)
      echo "$resp" | jq -c '.data.trackings[0] // empty' 2>/dev/null || true
    }

    export SHIP24_API_KEY SHIP24_API_BASE
    export -f fetch_tracker_result

    raw_trackings=$(echo "$tracker_ids" | parallel -j 4 -k fetch_tracker_result | jq -s '.')

    ship24_packages=$(echo "$raw_trackings" | jq --argjson cutoff "$cutoff_epoch" '
      def parse_iso:
        if type == "string" and length >= 19 then
          (sub("\\.[0-9]+Z$"; "Z") | sub("\\+[0-9]{2}:[0-9]{2}$"; "Z") | (try fromdateiso8601 catch 0))
        else 0 end;

      def pretty_milestone:
        gsub("_"; " ") | split(" ") | map(if length > 0 then (.[:1] | ascii_upcase) + .[1:] else "" end) | join(" ");

      def pretty_courier:
        if . == null or . == "" then ""
        elif test("^us-post$"; "i") then "USPS"
        elif test("^(ups|usps|dhl)$"; "i") then ascii_upcase
        elif test("^fedex$"; "i") then "FedEx"
        elif test("^(ontrac|lasership)$"; "i") then "OnTrac"
        else . end;

      map(
        (.tracker // {}) as $t |
        (.shipment // {}) as $s |
        ((.events // [])[0] // {}) as $ev |
        (.statistics.timestamps // {}) as $ts |
        (($s.statusMilestone // $ev.statusMilestone // "pending") | ascii_downcase) as $milestone |
        (($ts.deliveredDatetime // $ts.delivered // (if $milestone == "delivered" then $ev.occurrenceDatetime else null end)) | parse_iso) as $delivered_ts |
        {
          id: ($t.trackerId // $t.trackingNumber // ""),
          tracking_number: ($t.trackingNumber // ""),
          description: (
            if ($t.title // "") != "" then $t.title
            elif ($t.shipmentReference // "") != "" then $t.shipmentReference
            else ($t.trackingNumber // "Package") end
          ),
          milestone: $milestone,
          status_label: ($milestone | pretty_milestone),
          location: ($ev.location // $ev.trackingLocation // ""),
          courier: (($ev.courierName // $ev.courierCode // "") | pretty_courier),
          tracking_url: ("https://www.ship24.com/tracking/" + ($t.trackingNumber // "")),
          delivered_ts: $delivered_ts
        }
      )
      | map(select(
          .tracking_number != "" and
          (.milestone != "delivered" or .delivered_ts == 0 or .delivered_ts >= $cutoff)
        ))
    ')
  fi
fi

# --- 2. Fetch Amazon orders from Cloudflare Worker ---
amazon_packages='[]'
if [[ -n "${WORKER_URL:-}" && -n "${API_TOKEN:-}" ]]; then
  amz_resp=$(curl -sS -w "\n%{http_code}" \
    -H "Authorization: Bearer $API_TOKEN" \
    "${WORKER_URL%/}/amazon" 2>/dev/null)
  amz_code=$(echo "$amz_resp" | tail -n 1)
  amz_body=$(echo "$amz_resp" | sed '$d')

  if [[ "$amz_code" == "200" ]] && echo "$amz_body" | jq -e '.orders' &>/dev/null; then
    amazon_packages=$(echo "$amz_body" | jq '
      def pretty_milestone:
        gsub("_"; " ") | split(" ") | map(if length > 0 then (.[:1] | ascii_upcase) + .[1:] else "" end) | join(" ");

      (.orders // []) | map({
        id: ("amz:" + .orderId),
        tracking_number: .orderId,
        description: (.description // ("Amazon Order " + .orderId)),
        milestone: ((.milestone // "ordered") | ascii_downcase),
        status_label: ((.milestone // "ordered") | ascii_downcase | pretty_milestone),
        location: (.statusDetail // ""),
        courier: "Amazon",
        tracking_url: (.trackingUrl // ("https://www.amazon.com/gp/your-account/order-details?orderID=" + .orderId))
      })
    ')
  fi
fi

packages=$(jq -s '.[0] + .[1]' <(echo "$ship24_packages") <(echo "$amazon_packages"))

# Compare snapshot to toggle filled/outline box icon on updates
prev_snapshot=""
if [[ -f "$snapshot_file" ]]; then
  prev_snapshot=$(<"$snapshot_file")
fi
new_snapshot=$(echo "$packages" | jq -c '[.[] | {id, milestone, location}]')
echo "$new_snapshot" >"$snapshot_file.tmp"

if [[ "$new_snapshot" != "$prev_snapshot" ]]; then
  symbol="shippingbox.fill"
else
  symbol="shippingbox"
fi

archive_sh="$script_dir/archive.sh"

jq -n \
  --arg symbol "$symbol" \
  --arg snapshot_tmp "$snapshot_file.tmp" \
  --arg snapshot "$snapshot_file" \
  --arg archive_sh "$archive_sh" \
  --argjson packages "$packages" \
  '
  def to_menu_item:
    {
      text: .description,
      subtext: (if .location != "" then "\(.status_label) - \(.location)" else .status_label end),
      imagecolor: (
        if .milestone == "delivered" then "#909090"
        elif .milestone == "out_for_delivery" then "#66CC99"
        elif (.milestone == "exception" or .milestone == "failed_attempt") then "#FF9E6D"
        else "#6CA6FF"
        end
      ),
      click: ["/usr/bin/open", .tracking_url]
    }
    + (if .courier != "" then {badge: .courier} else {} end);

  ($packages | map(select(.milestone != "delivered"))) as $pending |
  ($packages | map(select(.milestone == "delivered"))) as $delivered |
  ($delivered | map(.id) | map(select(. != ""))) as $delivered_ids |
  (
    (if ($pending | length) > 0 then [{text: "In progress", sectionheader: true}] + ($pending | map(to_menu_item)) else [] end)
    + (if ($pending | length) > 0 and ($delivered | length) > 0 then [{text: "-"}] else [] end)
    + (if ($delivered | length) > 0 then [{text: "Delivered", sectionheader: true}] + ($delivered | map(to_menu_item)) else [] end)
    + (if ($delivered_ids | length) > 0 then [{text: "-"}, {text: "Archive delivered", click: ([$archive_sh] + $delivered_ids), refresh: true}] else [] end)
    + (if ($pending | length) == 0 and ($delivered | length) == 0 then [{text: "No active packages"}] else [] end)
  ) as $menus |
  {
    imagesymbol: $symbol,
    text: "",
    tooltip: "Shipping: \($pending | length) in progress, \($delivered | length) delivered",
    menus: $menus,
    menuopen: ["/bin/mv", $snapshot_tmp, $snapshot]
  }
  '
