#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

mpc=$(command -v mpc || true)
brew=$(command -v brew || true)
if [[ -z "$mpc" ]]; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error mpc not found"}'
  exit 1
fi

if ! command -v jq &>/dev/null; then
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Error jq not found"}'
  exit 1
fi

restart_cmd="${brew:-/opt/homebrew/bin/brew} services restart mpd"

# -f "%file%" asks MPC to return file name of the current track
mpd_status=$("$mpc" status -f "%file%" 2>&1)
if echo "$mpd_status" | grep -iq "error:"; then
  jq -n \
    --arg restart "$restart_cmd" \
    '{
      imagesymbol: "exclamationmark.triangle",
      text: "MPD error",
      menus: [
        {click: $restart, text: "Restart MPD", keyboard: "d", refresh: true}
      ]
    }'
  exit 0
fi

# if status doesn't contain [playing] or [paused] then mpd is stopped
if [[ "$mpd_status" =~ \[(playing|paused)\] ]]; then
  status="${BASH_REMATCH[1]}"
  title=$(echo "$mpd_status" | head -n 1)
  title=${title%.*} # remove file name extension
  title=${title#*/} # remove directory
  progress=$(echo "$mpd_status" | grep -Eo "[0-9]{1,2}:[0-9]{2}/[0-9]{1,2}:[0-9]{2}" || true)
  menu_text="$title $progress"

  # Current track position in playlist
  current_pos=$(echo "$mpd_status" | grep -Eo "#[0-9]+/[0-9]+" || true)
  current_pos=${current_pos#\#}
  current_pos=${current_pos%/*}
  current_pos=${current_pos:-0}
else
  status="stopped"
  menu_text="MPD Stopped"
  current_pos=0
fi

# Build playlist submenu items safely with jq
playlist_items=()
while IFS= read -r track; do
  [[ -z "$track" ]] && continue
  track_pos=$(echo "$track" | grep -Eo "\([0-9]+\)$" || true)
  track_pos=${track_pos#(}
  track_pos=${track_pos%)}
  checked=false
  if [[ "$current_pos" == "$track_pos" ]]; then
    checked=true
  fi
  playlist_items+=("$(jq -n -c \
    --arg mpc "$mpc" \
    --arg pos "$track_pos" \
    --arg text "${track%.*}" \
    --argjson checked "$checked" \
    '{click: [$mpc, "play", $pos], text: $text, checked: $checked}')")
done < <("$mpc" playlist -f "%file% (%position%)")

playlist_len=${#playlist_items[@]}
if ((playlist_len > 0)); then
  playlist_json=$(printf "%s\n" "${playlist_items[@]}" | jq -s '.')
else
  playlist_json='[]'
fi

# Build "Add Tracks" submenu items safely with jq (handles spaces in dir names)
add_items=("$(jq -n -c --arg mpc "$mpc" '{click: [$mpc, "add", "/"], text: "Add /"}')")
while IFS= read -r dir; do
  [[ -z "$dir" ]] && continue
  add_items+=("$(jq -n -c \
    --arg mpc "$mpc" \
    --arg dir "$dir" \
    '{click: [$mpc, "add", $dir], text: ("Add " + $dir)}')")
done < <("$mpc" lsdir)
add_json=$(printf "%s\n" "${add_items[@]}" | jq -s '.')

repeat=false
if echo "$mpd_status" | grep -Eoq "repeat: on"; then
  repeat=true
fi
single=false
if echo "$mpd_status" | grep -Eoq "single: on"; then
  single=true
fi

case "$status" in
playing) image_symbol="play.fill" ;;
paused) image_symbol="pause.fill" ;;
*) image_symbol="stop.fill" ;;
esac

jq -n \
  --arg image_symbol "$image_symbol" \
  --arg menu_text "$menu_text" \
  --arg status "$status" \
  --arg mpc "$mpc" \
  --arg restart "$restart_cmd" \
  --arg pos_label "Playlist Position: $current_pos/$playlist_len" \
  --argjson playlist "$playlist_json" \
  --argjson add_tracks "$add_json" \
  --argjson repeat "$repeat" \
  --argjson single "$single" \
  '{
    imagesymbol: $image_symbol,
    text: $menu_text,
    menus: ([
      {text: $pos_label, submenus: $playlist},
      {text: "-"}
    ] + (
      if $status == "stopped" then
        [{click: [$mpc, "play"], text: "Play", keyboard: "p", refresh: true}]
      else
        [
          {click: [$mpc, "toggle"], text: "Toggle", keyboard: "t", refresh: true},
          {click: [$mpc, "stop"], text: "Stop", keyboard: "s", refresh: true},
          {click: [$mpc, "next"], text: "Next Track", keyboard: "n", refresh: true},
          {click: [$mpc, "prev"], text: "Previous Track", keyboard: "p", refresh: true},
          {text: "-"},
          {click: [$mpc, "seek", "+5"], text: "Fast Forward 5s", keyboard: "f"},
          {click: [$mpc, "seek", "-5"], text: "Rewind 5s", keyboard: "r"},
          {click: [$mpc, "seek", "+10"], text: "Fast Forward 10s"},
          {click: [$mpc, "seek", "-10"], text: "Rewind 10s"}
        ]
      end
    ) + [
      {text: "-"},
      {click: [$mpc, "update"], text: "Update Database"},
      {text: "Add Tracks", submenus: $add_tracks},
      {click: [$mpc, "clear"], text: "Clear Playlist", refresh: true},
      {text: "-"},
      {click: [$mpc, "shuffle"], text: "Shuffle Playlist"},
      {click: [$mpc, "repeat"], text: "Repeat Mode", checked: $repeat, refresh: true},
      {click: [$mpc, "single"], text: "Single Mode", checked: $single, refresh: true},
      {text: "-"},
      {click: $restart, text: "Restart MPD", keyboard: "d", refresh: true}
    ])
  }'
