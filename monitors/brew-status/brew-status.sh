#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

brew=$(command -v brew || true)
notifier=$(command -v terminal-notifier || true)
script_dir="$(cd "$(dirname "$0")" && pwd)"
brew_upgrade="$script_dir/brew-upgrade.as"
brew_cleanup="$script_dir/brew-cleanup.as"
notified_file="/tmp/genmox-brew-notified"
update_interval=1800

if [[ -z "$brew" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error brew not found"}'
  exit 1
fi

if ! command -v jq &>/dev/null; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error jq not found"}'
  exit 1
fi

# Update brew at most once every 30 minutes (using Homebrew's own FETCH_HEAD mtime)
brew_fetch_head="$("$brew" --repository 2>/dev/null)/.git/FETCH_HEAD"
now=$(date +%s)
last_update=0
if [[ -f "$brew_fetch_head" ]]; then
  last_update=$(stat -f %m "$brew_fetch_head" 2>/dev/null || echo 0)
fi
if ((now - last_update >= update_interval)); then
  "$brew" update >/dev/null 2>&1
fi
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

# Homebrew services submenu (if any services are managed)
services_json=$(env -u TMUX "$brew" services list --json 2>/dev/null)
if ! jq -e 'type == "array"' >/dev/null 2>&1 <<<"$services_json"; then
  services_json='[]'
fi

# Resolve real status for root LaunchDaemons (brew services reports them as "none" without sudo)
if jq -e 'any(.[]; .user == "root" and (.status == "none" or .status == "unknown"))' >/dev/null 2>&1 <<<"$services_json"; then
  root_statuses='{}'
  while IFS= read -r svc_name; do
    [[ -z "$svc_name" ]] && continue
    ld_out=$(launchctl print "system/sh.brew.$svc_name" 2>/dev/null || launchctl print "system/homebrew.mxcl.$svc_name" 2>/dev/null)
    if [[ -n "$ld_out" ]]; then
      if grep -qE '^[[:space:]]*state = running$' <<<"$ld_out"; then
        root_statuses=$(jq --arg k "$svc_name" '. + {($k): "started"}' <<<"$root_statuses")
      else
        root_statuses=$(jq --arg k "$svc_name" '. + {($k): "stopped"}' <<<"$root_statuses")
      fi
    fi
  done < <(jq -r '.[] | select(.user == "root" and (.status == "none" or .status == "unknown")) | .name' <<<"$services_json")
  services_json=$(jq --argjson rs "$root_statuses" 'map(if $rs[.name] then .status = $rs[.name] else . end)' <<<"$services_json")
fi

# Reclaimable size for Clean up badge (matches brew-cleanup.as)
cleanup_size=$(HOMEBREW_NO_COLOR=1 "$brew" cleanup --prune=all -n 2>/dev/null \
  | sed -nE 's/.*This operation would free approximately (.+) of disk space\..*/\1/p' \
  | tail -n 1)

footer_menus=$(jq -n \
  --arg brew "$brew" \
  --arg cleanup "$brew_cleanup" \
  --arg cleanup_size "$cleanup_size" \
  --argjson services "$services_json" \
  '
  ($services | length) as $total |
  (if $total > 0 then
    ([$services[] | select(.status == "started")] | length) as $running |
    ([$services[] | select(.status == "error")] | length) as $errored |
    (if $errored > 0 then
      "\($errored) error" + (if $errored == 1 then "" else "s" end)
    else
      "\($running)/\($total)"
    end) as $svc_badge |
    [{
      text: ("Services (" + $svc_badge + ")"),
      submenus: [
        $services[] | . as $s |
        (if $s.status == "started" then
          {imagesymbol: "circle.fill", imagecolor: "#22C55E", state: "running"}
        elif $s.status == "error" then
          {imagesymbol: "exclamationmark.circle.fill", imagecolor: "#EF4444", state: (if $s.exit_code != null then "error (\($s.exit_code))" else "error" end)}
        elif ($s.status == "none" or $s.status == "stopped") then
          {imagesymbol: "circle", imagecolor: "#9CA3AF", state: "stopped"}
        else
          {imagesymbol: "circle.dashed", imagecolor: "#F59E0B", state: ($s.status // "unknown")}
        end) as $meta |
        {
          text: ($s.name + " (" + $meta.state + ")"),
          imagesymbol: $meta.imagesymbol,
          imagecolor: $meta.imagecolor,
          submenus: (
            if $s.user == "root" then (
              if $s.status == "started" then [
                {text: "Copy sudo restart", copy: ("sudo brew services restart " + $s.name)},
                {text: "Copy sudo stop", copy: ("sudo brew services stop " + $s.name)}
              ] else [
                {text: "Copy sudo start", copy: ("sudo brew services start " + $s.name)},
                {text: "Copy sudo restart", copy: ("sudo brew services restart " + $s.name)}
              ] end
            ) elif $s.status == "started" then [
              {text: "Restart", click: ["/usr/bin/env", "-u", "TMUX", $brew, "services", "restart", $s.name], refresh: true},
              {text: "Stop", click: ["/usr/bin/env", "-u", "TMUX", $brew, "services", "stop", $s.name], refresh: true}
            ] else [
              {text: "Start", click: ["/usr/bin/env", "-u", "TMUX", $brew, "services", "start", $s.name], refresh: true},
              {text: "Restart", click: ["/usr/bin/env", "-u", "TMUX", $brew, "services", "restart", $s.name], refresh: true}
            ] end
          )
        }
      ]
    }]
  else [] end) as $service_menus |
  [{text: "-"}] + $service_menus + [
    {text: (if $cleanup_size != "" then "Clean up (" + $cleanup_size + ")" else "Clean up" end), click: $cleanup}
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
  def pkg_item($name; $old; $new; $info):
    ($old + " → " + $new) as $full |
    ($old | split(",")[0]) as $old_base |
    ($new | split(",")[0]) as $new_base |
    (if ($old_base != $new_base) then
      ($old_base + " → " + $new_base)
    else
      $full
    end) as $ver |
    {
      text: ($name + " (" + $ver + ")"),
      subtext: ($info.desc // "")
    }
    + (if $ver != $full then {tooltip: $full} else {} end)
    + (if ($info.homepage // "") != "" then {click: ["/usr/bin/open", $info.homepage]} else {} end);
  ($finfo.formulae // [] | map({(.name): .}) | add // {}) as $fmap |
  ($cinfo.casks // [] | map({(.token): .}) | add // {}) as $cmap |
  [
    $outdated.formulae[] | . as $o | ($fmap[$o.name] // {}) as $i |
    select($i.installed[-1].installed_on_request != false) |
    pkg_item($o.name; ($o.installed_versions[-1] // ""); ($o.current_version // ""); $i)
  ] as $explicit_formula_items |
  [
    $outdated.formulae[] | . as $o | ($fmap[$o.name] // {}) as $i |
    select($i.installed[-1].installed_on_request == false) |
    pkg_item($o.name; ($o.installed_versions[-1] // ""); ($o.current_version // ""); $i)
  ] as $dep_formula_items |
  [
    $outdated.casks[] | . as $o | ($cmap[$o.name] // {}) as $i |
    pkg_item($o.name; ($o.installed_versions[-1] // ""); ($o.current_version // ""); $i)
  ] as $cask_items |
  [
    (if ($explicit_formula_items | length) > 0 then [{text: "Formulae", sectionheader: true}] + $explicit_formula_items else empty end),
    (if ($dep_formula_items | length) > 0 then [{text: "Dependencies", sectionheader: true}] + $dep_formula_items else empty end),
    (if ($cask_items | length) > 0 then [{text: "Casks", sectionheader: true}] + $cask_items else empty end)
  ] |
  reduce .[] as $section ([]; if length == 0 then $section else . + [{text: "-"}] + $section end)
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
