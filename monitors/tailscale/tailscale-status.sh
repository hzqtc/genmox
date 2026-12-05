#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

tailscale=$(command -v tailscale || true)

if [[ -z "$tailscale" ]]; then
  echo '{
    "imagesymbol": "exclamationmark.triangle",
    "text": "",
    "tooltip": "Tailscale CLI not found",
    "menus": [{"text": "Tailscale CLI not found", "imagecolor": "#FF9E6D"}]
  }'
  exit 1
fi

if ! command -v jq &>/dev/null; then
  echo '{
    "imagesymbol": "exclamationmark.triangle",
    "text": "",
    "tooltip": "jq not found",
    "menus": [{"text": "Error: jq not found", "imagecolor": "#FF9E6D"}]
  }'
  exit 1
fi

status_json=$("$tailscale" status --json 2>/dev/null)
if [[ $? -ne 0 || -z "$status_json" ]] || ! echo "$status_json" | jq -e . &>/dev/null; then
  jq -n \
    --arg up_cmd "$tailscale up --timeout=5s" \
    '{
      imagesymbol: "exclamationmark.triangle",
      text: "",
      tooltip: "Tailscale: Daemon not running",
      menus: [
        {text: "Daemon not running", imagecolor: "#FF9E6D"},
        {text: "Connect", click: $up_cmd, refresh: true}
      ]
    }'
  exit 0
fi

backend_state=$(echo "$status_json" | jq -r '.BackendState // "Unknown"')
self_name=$(echo "$status_json" | jq -r '(.Self.DNSName // "" | split(".")[0] // "") as $dns | if $dns != "" then $dns else (.Self.HostName // "") end')
if [[ -z "$self_name" ]]; then
  self_name=$(hostname -s 2>/dev/null || echo "This Device")
fi
ip=$(echo "$status_json" | jq -r '.Self.TailscaleIPs[0] // ""')

script_dir="$(cd "$(dirname "$0")" && pwd)"
peers_cache="$script_dir/.peers-cache.json"

peers_json=$(echo "$status_json" | jq '
  .Peer // {} | to_entries | map(.value)
  | map({
      name: ((.DNSName // "" | split(".")[0] // "") as $dns | if $dns != "" then $dns else (.HostName // .TailscaleIPs[0] // "Unknown") end),
      ip: (.TailscaleIPs[0] // ""),
      online: (.Online // false),
      exit_node: (.ExitNode // false)
    })
')

if [[ $(echo "$peers_json" | jq 'length') -gt 0 ]]; then
  echo "$peers_json" >"$peers_cache"
elif [[ -f "$peers_cache" ]] && jq -e 'type == "array"' "$peers_cache" &>/dev/null; then
  peers_json=$(<"$peers_cache")
fi

is_running=false
if [[ "$backend_state" == "Running" ]]; then
  is_running=true
fi

peer_menus=$(echo "$peers_json" | jq --argjson running "$is_running" '
  (if $running then sort_by((.online | not), (.name | ascii_downcase)) else sort_by(.name | ascii_downcase) end) as $peers
  | if ($peers | length) > 0 then
      [{text: "-"}, {text: "Peers", sectionheader: true}]
      + ($peers | map(
          ([
            (if .ip != "" then {text: "Copy IP", subtext: .ip, copy: .ip} else empty end),
            (if .name != "" then {text: "Copy hostname", subtext: .name, copy: .name} else empty end)
          ]) as $sub |
          {
            text: .name,
            imagecolor: (if $running and .online then "#66CC99" else "#636366" end),
            badge: (if $running then (if .exit_node then "Exit Node" elif .online then "Online" else "Offline" end) else "Offline" end)
          }
          + (if .ip != "" then {subtext: .ip} else {} end)
          + (if ($sub | length) > 0 then {submenus: $sub} else {} end)
        ))
    else
      []
    end
')

up_cmd="$tailscale up --timeout=5s"
down_cmd="$tailscale down"

case "$backend_state" in
Running)
  symbol="network"
  status_badge="Connected"
  status_color="#66CC99"
  subtext="$ip"
  tooltip="Tailscale: Connected${ip:+ ($ip)}"
  up_click=""
  down_click="$down_cmd"
  ;;
Stopped)
  symbol="network.slash"
  status_badge="Disconnected"
  status_color="#636366"
  subtext=""
  tooltip="Tailscale: Disconnected"
  up_click="$up_cmd"
  down_click=""
  ;;
*)
  symbol="exclamationmark.triangle"
  status_badge="$backend_state"
  status_color="#FF9E6D"
  subtext=""
  tooltip="Tailscale: $backend_state"
  up_click="$up_cmd"
  down_click="$down_cmd"
  ;;
esac

jq -n \
  --arg symbol "$symbol" \
  --arg tooltip "$tooltip" \
  --arg self_name "$self_name" \
  --arg status_badge "$status_badge" \
  --arg status_color "$status_color" \
  --arg subtext "$subtext" \
  --arg up_click "$up_click" \
  --arg down_click "$down_click" \
  --argjson peer_menus "$peer_menus" \
  '{
    imagesymbol: $symbol,
    text: "",
    tooltip: $tooltip,
    menus: ([
      ({text: $self_name, imagecolor: $status_color, badge: $status_badge}
        + (if $subtext != "" then {subtext: $subtext, copy: $subtext} else {} end))
    ]
      + (if $up_click != "" then [{text: "Connect", click: $up_click, refresh: true}] else [] end)
      + (if $down_click != "" then [{text: "Disconnect", click: $down_click, refresh: true}] else [] end)
      + $peer_menus)
  }'
