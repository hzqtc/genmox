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

resp=$(curl -sS --max-time 15 -w "\n%{http_code}" \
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

notifier=$(command -v terminal-notifier || true)
notified_file="$script_dir/.notified.json"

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

# Notify once per (package, status) transition to out_for_delivery or delivered,
# tracked independently from .snapshot so unread notifications don't repeat.
if [[ -f "$notified_file" ]] && jq -e 'type == "object"' "$notified_file" &>/dev/null; then
  prev_notified=$(<"$notified_file")
  if [[ -n "$notifier" ]]; then
    while IFS=$'\t' read -r n_id n_status n_title n_url; do
      [[ -z "$n_id" ]] && continue
      if [[ "$n_status" == "delivered" ]]; then
        n_heading="Package Delivered"
      else
        n_heading="Out for Delivery"
      fi
      "$notifier" \
        -group "genmox-shipping-$n_id" \
        -title "$n_heading" \
        -message "$n_title" \
        -open "$n_url" \
        -sound Glass >/dev/null 2>&1 || true
    done < <(
      jq -r -n --argjson prev "$prev_notified" --argjson curr "$shipments" '
        $curr[] |
        (.trackerId // .trackingNumber // "") as $id |
        select($id != "" and (.status == "out_for_delivery" or .status == "delivered") and $prev[$id] != .status) |
        (if (.store // "") != "" and (.itemName // "") != "" then "\(.itemName) (\(.store))" else (.itemName // .trackingNumber // "Package") end) as $label |
        [$id, .status, $label, (.trackingUrl // "")] | @tsv
      '
    )
  fi
fi

# Record current statuses for active packages so future runs only alert on new transitions
echo "$shipments" | jq -c 'map(select((.trackerId // .trackingNumber // "") != "") | {(.trackerId // .trackingNumber): .status}) | add // {}' >"$notified_file"

today=$(date +%Y-%m-%d)
now_epoch=$(date +%s)
tz_str=$(date +%z)
tz_sign=${tz_str:0:1}
tz_hh=$((10#${tz_str:1:2}))
tz_mm=$((10#${tz_str:3:2}))
tz_offset=$(( (tz_hh * 3600 + tz_mm * 60) * (${tz_sign}1) ))

jq -n \
  --arg symbol "$symbol" \
  --arg today "$today" \
  --argjson now_epoch "$now_epoch" \
  --argjson tz_offset "$tz_offset" \
  --arg snapshot_tmp "$snapshot_file.tmp" \
  --arg snapshot "$snapshot_file" \
  --arg archive_sh "$archive_sh" \
  --argjson shipments "$shipments" \
  '
  def pretty_status:
    gsub("_"; " ") | split(" ") | map(if length > 0 then (.[:1] | ascii_upcase) + .[1:] else "" end) | join(" ");

  def format_eta:
    if . == null or . == "" then ""
    elif test("^[0-9]{4}-[0-9]{2}-[0-9]{2}") then
      (.[:10]) as $ymd |
      ((((($ymd + "T00:00:00Z") | fromdateiso8601) - (($today + "T00:00:00Z") | fromdateiso8601)) / 86400) | round) as $diff |
      if $diff == 0 then "ETA \($ymd) (today)"
      elif $diff == 1 then "ETA \($ymd) (tomorrow)"
      elif $diff > 1 then "ETA \($ymd) (in \($diff) days)"
      else "ETA \($ymd)" end
    else "ETA " + . end;

  def parse_iso_epoch:
    if . == null or . == "" then null
    else
      sub("\\.[0-9]+"; "") |
      if test("Z$") then (try fromdateiso8601 catch null)
      elif test("[+-][0-9]{2}:[0-9]{2}$") then
        capture("^(?<base>[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2})(?<sign>[+-])(?<hh>[0-9]{2}):(?<mm>[0-9]{2})$") as $m |
        ((try ($m.base + "Z" | fromdateiso8601) catch null) as $b |
         if $b == null then null
         else $b - ((if $m.sign == "-" then -1 else 1 end) * (($m.hh | tonumber) * 3600 + ($m.mm | tonumber) * 60)) end)
      elif test("^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}$") then
        ((try (. + "Z" | fromdateiso8601) catch null) as $b |
         if $b == null then null else $b - $tz_offset end)
      else null end
    end;

  def format_last_updated:
    if .source == "amazon" then ""
    else
      ((.events[0].occurrenceDatetime // null) | parse_iso_epoch) as $ts |
      if $ts == null then ""
      else
        ($now_epoch - $ts) as $diff |
        if $diff < 0 then ""
        elif $diff < 60 then "Last updated: just now"
        elif $diff < 3600 then "Last updated: \($diff / 60 | floor)m ago"
        elif $diff < 86400 then "Last updated: \($diff / 3600 | floor)h ago"
        else "Last updated: \($diff / 86400 | floor)d ago" end
      end
    end;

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
    (if .status == "delivered" and ((.deliveredAt // "") | test("^[0-9]{4}-[0-9]{2}-[0-9]{2}")) then .deliveredAt[:10] else "" end) as $del_date |
    (.lastLocation // "") as $loc |
    (.eta | format_eta) as $eta |
    (format_last_updated) as $updated |
    ([
      (if $carrier != "" and ($carrier | ascii_downcase) != ($badge | ascii_downcase) then $carrier else empty end),
      $st,
      (if $del_date != "" then $del_date else empty end),
      (if $loc != "" then $loc else empty end),
      (if $eta != "" then $eta else empty end),
      (if $updated != "" then $updated else empty end)
    ] | join(" · "));

  def to_menu_item:
    (display_badge) as $badge |
    (if .source == "ship24" then (.trackerId // "") else (.orderNumber // .trackingNumber // "") end) as $archive_id |
    ([
      (if (.trackingUrl // "") != "" then {text: "Open tracking", click: ["/usr/bin/open", .trackingUrl]} else empty end),
      (if (.trackingNumber // "") != "" then {text: "Copy tracking number", subtext: .trackingNumber, copy: .trackingNumber} else empty end),
      (if (.orderNumber // "") != "" and .orderNumber != .trackingNumber then {text: "Copy order number", subtext: .orderNumber, copy: .orderNumber} else empty end)
    ] + (
      if .status == "delivered" and $archive_id != "" then
        [{text: "-"}, {text: "Archive", click: [$archive_sh, (.source // "ship24"), $archive_id], refresh: true}]
      else
        []
      end
    )) as $sub |
    {
      text: display_title,
      subtext: format_subtext,
      imagecolor: (
        if .status == "delivered" then "#66CC99"
        elif (.status == "in_transit" or .status == "shipped" or .status == "out_for_delivery") then "#F2C94C"
        elif (.status == "exception" or .status == "failed_attempt") then "#FF9E6D"
        else "#909090"
        end
      ),
      click: ["/usr/bin/open", .trackingUrl]
    }
    + (if $badge != "" then {badge: $badge} else {} end)
    + (if ($sub | length) > 0 then {submenus: $sub} else {} end);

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
