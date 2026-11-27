#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

brew=$(command -v brew || true)
parallel=$(command -v parallel || true)
notifier=$(command -v terminal-notifier || true)
script_dir="$(cd "$(dirname "$0")" && pwd)"
brew_upgrade="$script_dir/brew-upgrade.as"
brew_cleanup="$script_dir/brew-cleanup.as"

if [[ -z "$brew" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error brew not found"}'
  exit 1
fi

if [[ -z "$parallel" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error parallel not found"}'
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
  jq -n \
    --arg cleanup "$brew_cleanup" \
    '{
      imagesymbol: "circle",
      text: "",
      menus: [
        {text: "Up to date"},
        {text: "Clean up", click: $cleanup}
      ]
    }'
  exit 0
fi

get_pkg_menuitem() {
  local name="$1"
  local brew_info
  brew_info=$("$brew" info --json=v2 "$name")
  local formulae
  formulae=$(echo "$brew_info" | jq -c '.formulae[0]')
  local cask
  cask=$(echo "$brew_info" | jq -c '.casks[0]')

  local desc="" url="" current_version="" new_version=""
  if [[ "$formulae" != "null" ]]; then
    desc=$(echo "$formulae" | jq -r '.desc // ""')
    url=$(echo "$formulae" | jq -r '.homepage // ""')
    current_version=$(echo "$formulae" | jq -r '.installed[0].version // ""')
    new_version=$(echo "$formulae" | jq -r '.versions.stable // ""')
    local new_revision
    new_revision=$(echo "$formulae" | jq -r '.revision // 0')
    if ((new_revision > 0)); then
      new_version+="_$new_revision"
    fi
  elif [[ "$cask" != "null" ]]; then
    desc=$(echo "$cask" | jq -r '.desc // ""')
    url=$(echo "$cask" | jq -r '.homepage // ""')
    current_version=$(echo "$cask" | jq -r '.installed // ""')
    new_version=$(echo "$cask" | jq -r '.version // ""')
  fi

  jq -n -c \
    --arg name "$name" \
    --arg desc "$desc" \
    --arg badge "$current_version → $new_version" \
    --arg url "$url" \
    '{text: $name, subtext: $desc, badge: $badge}
      + (if $url != "" then {click: ["/usr/bin/open", $url]} else {} end)'
}

export SHELL=/bin/bash
export brew
export -f get_pkg_menuitem

pkg_menuitems=$(echo "$pkgs" | "$parallel" -k get_pkg_menuitem | jq -s '.')

jq -n \
  --arg upgrade "$brew_upgrade" \
  --argjson pkg_menus "$pkg_menuitems" \
  '{
    imagesymbol: "circle.fill",
    text: "",
    menus: ([
      {click: $upgrade, text: "Upgrade all", refresh: true},
      {text: "-"}
    ] + $pkg_menus)
  }'

if [[ -n "$notifier" ]]; then
  "$notifier" \
    -group "homebrew-outdated-pkgs" \
    -title "Newer formula available" \
    -message "$pkgs" \
    -sound Glass \
    -sender com.apple.Terminal >/dev/null 2>&1
fi
