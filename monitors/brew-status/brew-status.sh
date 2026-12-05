#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

brew=$(command -v brew || true)
notifier=$(command -v terminal-notifier || true)
script_dir="$(cd "$(dirname "$0")" && pwd)"
brew_upgrade="$script_dir/brew-upgrade.as"
brew_cleanup="$script_dir/brew-cleanup.as"
notified_file="/tmp/genmox-brew-notified"

if [[ -z "$brew" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error brew not found"}'
  exit 1
fi

if ! command -v jq &>/dev/null; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error jq not found"}'
  exit 1
fi

# Update brew and check for outdated packages
"$brew" update >/dev/null 2>&1
pkgs=$("$brew" outdated --quiet)

if [[ -z "$pkgs" ]]; then
  rm -f "$notified_file"
  jq -n \
    --arg cleanup "$brew_cleanup" \
    '{
      imagesymbol: "circle",
      text: "",
      tooltip: "Homebrew: Up to date",
      menus: [
        {text: "Up to date"},
        {text: "Clean up", click: $cleanup}
      ]
    }'
  exit 0
fi

pkg_array=()
while IFS= read -r p; do
  [[ -n "$p" ]] && pkg_array+=("$p")
done <<<"$pkgs"

brew_info=$("$brew" info --json=v2 "${pkg_array[@]}" 2>/dev/null)
pkg_menuitems=$(echo "$brew_info" | jq '
  [
    (.formulae // [] | .[] | {
      text: .name,
      subtext: (.desc // ""),
      badge: ((.installed[0].version // "") + " → " + (.versions.stable // "") + (if (.revision // 0) > 0 then "_" + (.revision | tostring) else "" end))
    } + (if (.homepage // "") != "" then {click: ["/usr/bin/open", .homepage]} else {} end)),
    (.casks // [] | .[] | {
      text: .token,
      subtext: (.desc // ""),
      badge: ((.installed // "") + " → " + (.version // ""))
    } + (if (.homepage // "") != "" then {click: ["/usr/bin/open", .homepage]} else {} end))
  ]
')

count=${#pkg_array[@]}
tooltip="Homebrew: $count update$( ((count == 1)) || echo s ) available"

jq -n \
  --arg upgrade "$brew_upgrade" \
  --arg tooltip "$tooltip" \
  --argjson pkg_menus "$pkg_menuitems" \
  '{
    imagesymbol: "circle.fill",
    text: "",
    tooltip: $tooltip,
    menus: ([
      {click: $upgrade, text: "Upgrade all", refresh: true},
      {text: "-"}
    ] + $pkg_menus)
  }'

prev_pkgs=""
if [[ -f "$notified_file" ]]; then
  prev_pkgs=$(<"$notified_file")
fi
if [[ -n "$notifier" && "$pkgs" != "$prev_pkgs" ]]; then
  "$notifier" \
    -group "homebrew-outdated-pkgs" \
    -title "Newer formula available" \
    -message "$pkgs" \
    -sound Glass \
    -sender com.apple.Terminal >/dev/null 2>&1
  printf '%s' "$pkgs" >"$notified_file"
fi
