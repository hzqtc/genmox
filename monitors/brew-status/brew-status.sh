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
export HOMEBREW_NO_AUTO_UPDATE=1

outdated_json=$("$brew" outdated --json=v2 2>/dev/null)
if ! jq -e '.formulae and .casks' >/dev/null 2>&1 <<<"$outdated_json"; then
  outdated_json='{"formulae":[],"casks":[]}'
fi

formula_names=()
while IFS= read -r p; do
  [[ -n "$p" ]] && formula_names+=("$p")
done < <(jq -r '.formulae[].name' <<<"$outdated_json")

cask_names=()
while IFS= read -r p; do
  [[ -n "$p" ]] && cask_names+=("$p")
done < <(jq -r '.casks[].name' <<<"$outdated_json")

formula_count=${#formula_names[@]}
cask_count=${#cask_names[@]}
count=$((formula_count + cask_count))

# Cache size for Clean up badge
cache_dir=$("$brew" --cache 2>/dev/null)
cache_size=""
if [[ -n "$cache_dir" && -d "$cache_dir" ]]; then
  cache_size=$(du -sh "$cache_dir" 2>/dev/null | awk '{print $1}')
fi

footer_menus=$(jq -n \
  --arg cleanup "$brew_cleanup" \
  --arg cache_size "$cache_size" \
  '[
    {text: "-"},
    ({text: "Clean up", click: $cleanup} + (if $cache_size != "" then {badge: $cache_size} else {} end)),
    {text: "Check for updates", click: ["/usr/bin/true"], refresh: true}
  ]')

if ((count == 0)); then
  rm -f "$notified_file"
  jq -n \
    --argjson footer "$footer_menus" \
    '{
      imagesymbol: "mug",
      text: "",
      tooltip: "Homebrew: Up to date",
      menus: ([{text: "Up to date"}] + $footer)
    }'
  exit 0
fi

formula_info='{"formulae":[]}'
if ((formula_count > 0)); then
  raw_formula_info=$("$brew" info --json=v2 --formula "${formula_names[@]}" 2>/dev/null)
  if jq -e '.formulae' >/dev/null 2>&1 <<<"$raw_formula_info"; then
    formula_info="$raw_formula_info"
  fi
fi

cask_info='{"casks":[]}'
if ((cask_count > 0)); then
  raw_cask_info=$("$brew" info --json=v2 --cask "${cask_names[@]}" 2>/dev/null)
  if jq -e '.casks' >/dev/null 2>&1 <<<"$raw_cask_info"; then
    cask_info="$raw_cask_info"
  fi
fi

pkg_menuitems=$(jq -n \
  --argjson outdated "$outdated_json" \
  --argjson finfo "$formula_info" \
  --argjson cinfo "$cask_info" \
  '
  ($finfo.formulae // [] | map({(.name): .}) | add // {}) as $fmap |
  ($cinfo.casks // [] | map({(.token): .}) | add // {}) as $cmap |
  [
    $outdated.formulae[] | . as $o | ($fmap[$o.name] // {}) as $i | {
      text: $o.name,
      subtext: ($i.desc // ""),
      badge: (($o.installed_versions[-1] // "") + " → " + ($o.current_version // ""))
    } + (if ($i.homepage // "") != "" then {click: ["/usr/bin/open", $i.homepage]} else {} end)
  ] as $formula_items |
  [
    $outdated.casks[] | . as $o | ($cmap[$o.name] // {}) as $i | {
      text: $o.name,
      subtext: ($i.desc // ""),
      badge: (($o.installed_versions[-1] // "") + " → " + ($o.current_version // ""))
    } + (if ($i.homepage // "") != "" then {click: ["/usr/bin/open", $i.homepage]} else {} end)
  ] as $cask_items |
  (if ($formula_items | length) > 0 then [{text: "Formulae", sectionheader: true}] + $formula_items else [] end) +
  (if ($formula_items | length) > 0 and ($cask_items | length) > 0 then [{text: "-"}] else [] end) +
  (if ($cask_items | length) > 0 then [{text: "Casks", sectionheader: true}] + $cask_items else [] end)
')

tooltip="Homebrew: $count update$( ((count == 1)) || echo s ) available"

jq -n \
  --arg upgrade "$brew_upgrade" \
  --arg tooltip "$tooltip" \
  --arg count "$count" \
  --argjson pkg_menus "$pkg_menuitems" \
  --argjson footer "$footer_menus" \
  '{
    imagesymbol: "mug.fill",
    text: $count,
    tooltip: $tooltip,
    menus: ([
      {click: $upgrade, text: "Upgrade all"},
      {text: "-"}
    ] + $pkg_menus + $footer)
  }'

pkgs=$(jq -r '(.formulae[].name), (.casks[].name)' <<<"$outdated_json")
if ((cask_count == 0)); then
  notif_title="Newer formula$( ((formula_count == 1)) || echo e ) available"
elif ((formula_count == 0)); then
  notif_title="Newer cask$( ((cask_count == 1)) || echo s ) available"
else
  notif_title="Homebrew updates available"
fi

prev_pkgs=""
if [[ -f "$notified_file" ]]; then
  prev_pkgs=$(<"$notified_file")
fi
if [[ -n "$notifier" && "$pkgs" != "$prev_pkgs" ]]; then
  "$notifier" \
    -group "homebrew-outdated-pkgs" \
    -title "$notif_title" \
    -message "$pkgs" \
    -sound Glass \
    -sender com.apple.Terminal >/dev/null 2>&1
  printf '%s' "$pkgs" >"$notified_file"
fi
