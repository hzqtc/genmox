#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

script_dir="$(cd "$(dirname "$0")" && pwd)"
env_file="$script_dir/.env"
snapshot_file="$script_dir/.snapshot"
archive_sh="$script_dir/archive.sh"

if [[ -f "$env_file" ]]; then
  # shellcheck disable=SC1090
  source "$env_file"
fi

if ! command -v jq &>/dev/null; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"","tooltip":"jq not found","menus":[{"text":"Error: jq not found","imagecolor":"#FF9E6D"}]}'
  exit 1
fi

if [[ -z "${WORKER_URL:-}" || -z "${API_TOKEN:-}" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"","tooltip":"Shipping monitor not configured","menus":[{"text":"Set WORKER_URL and API_TOKEN in monitors/shipping/.env","imagecolor":"#FF9E6D"}]}'
  exit 1
fi

resp=$(curl -sS -w "\n%{http_code}" \
  -H "Authorization: Bearer $API_TOKEN" \
  "${WORKER_URL%/}/shipments" 2>/dev/null)
http_code=$(echo "$resp" | tail -n 1)
body=$(echo "$resp" | sed '$d')

if [[ "$http_code" != "200" ]] || ! echo "$body" | jq -e '.shipments' &>/dev/null; then
  jq -n --arg msg "Shipping API error (HTTP ${http_code:-0})" '{
    imagesymbol: "exclamationmark.triangle",
    text: "",
    tooltip: $msg,
    menus: [{text: $msg, imagecolor: "#FF9E6D"}]
  }'
  exit 1
fi

shipments=$(echo "$body" | jq -c '.shipments // []')

# Compare snapshot to toggle filled/outline box icon on updates
prev_snapshot=""
if [[ -f "$snapshot_file" ]]; then
  prev_snapshot=$(<"$snapshot_file")
fi
new_snapshot=$(echo "$shipments" | jq -c '[.[] | {id: (.trackerId // .trackingNumber), status, lastLocation, eta}]')
echo "$new_snapshot" >"$snapshot_file.tmp"

if [[ "$new_snapshot" != "$prev_snapshot" ]]; then
  symbol="shippingbox.fill"
else
  symbol="shippingbox"
fi

jq -n \
  --arg symbol "$symbol" \
  --arg snapshot_tmp "$snapshot_file.tmp" \
  --arg snapshot "$snapshot_file" \
  --arg archive_sh "$archive_sh" \
  --argjson shipments "$shipments" \
  '
  def pretty_status:
    gsub("_"; " ") | split(" ") | map(if length > 0 then (.[:1] | ascii_upcase) + .[1:] else "" end) | join(" ");

  def format_eta:
    if . == null or . == "" then ""
    elif test("^[0-9]{4}-[0-9]{2}-[0-9]{2}") then "ETA " + .[:10]
    else "ETA " + . end;

  def display_title:
    if (.itemName // "") != "" then .itemName
    elif (.store // "") != "" then .store
    else (.trackingNumber // "Package") end;

  def display_badge:
    if (.store // "") != "" then .store
    elif (.carrier // "") != "" then .carrier
    else "" end;

  def format_subtext:
    (display_badge) as $badge |
    (.carrier // "") as $carrier |
    (.status | pretty_status) as $st |
    (.lastLocation // "") as $loc |
    (.eta | format_eta) as $eta |
    ([
      (if $carrier != "" and ($carrier | ascii_downcase) != ($badge | ascii_downcase) then $carrier else empty end),
      $st,
      (if $loc != "" then $loc else empty end),
      (if $eta != "" then $eta else empty end)
    ] | join(" · "));

  def to_menu_item:
    (display_badge) as $badge |
    {
      text: display_title,
      subtext: format_subtext,
      imagecolor: (
        if .status == "delivered" then "#909090"
        elif .status == "out_for_delivery" then "#66CC99"
        elif (.status == "exception" or .status == "failed_attempt") then "#FF9E6D"
        else "#6CA6FF"
        end
      ),
      click: ["/usr/bin/open", .trackingUrl]
    }
    + (if $badge != "" then {badge: $badge} else {} end);

  ($shipments | map(select(.status != "delivered"))) as $pending |
  ($shipments | map(select(.status == "delivered"))) as $delivered |
  (
    (if ($pending | length) > 0 then [{text: "In progress", sectionheader: true}] + ($pending | map(to_menu_item)) else [] end)
    + (if ($pending | length) > 0 and ($delivered | length) > 0 then [{text: "-"}] else [] end)
    + (if ($delivered | length) > 0 then [{text: "Delivered", sectionheader: true}] + ($delivered | map(to_menu_item)) else [] end)
    + (if ($delivered | length) > 0 then [{text: "-"}, {text: "Archive delivered", click: [$archive_sh], refresh: true}] else [] end)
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
