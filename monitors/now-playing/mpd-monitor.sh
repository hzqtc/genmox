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
if ! mpd_status=$("$mpc" status -f "%file%" 2>&1); then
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
  title=${title%.*}   # remove file name extension
  title=${title##*/}  # remove directory path
  title=${title#* - } # remove Artist ("<artist> - <song>")
  progress=$(echo "$mpd_status" | grep -Eo "[0-9]+:[0-9]{2}(:[0-9]{2})?/[0-9]+:[0-9]{2}(:[0-9]{2})?" || true)
  menu_text="$progress"
  tooltip="$title${progress:+ ($progress)}"

  # Current track position in playlist
  current_pos=$(echo "$mpd_status" | grep -Eo "#[0-9]+/[0-9]+" || true)
  current_pos=${current_pos#\#}
  current_pos=${current_pos%/*}
  current_pos=${current_pos:-0}
else
  status="stopped"
  title=""
  menu_text=""
  tooltip="MPD: Stopped"
  current_pos=0
fi

# Build playlist submenu items in a single jq invocation
playlist_json=$("$mpc" playlist -f $'%position%\t%file%' | jq -R -s \
  --arg mpc "$mpc" \
  --arg cur "$current_pos" \
  'split("\n") | map(select(length > 0)) | map(
    split("\t") | {
      click: [$mpc, "play", .[0]],
      text: ((.[1] // "") | sub("\\.[^./]+$"; "")),
      checked: (.[0] == $cur),
      refresh: true
    }
  )')
playlist_len=$(echo "$playlist_json" | jq 'length')

# Build "Add Tracks" submenu items in a single jq invocation
add_json=$("$mpc" lsdir | jq -R -s \
  --arg mpc "$mpc" \
  '[{click: [$mpc, "add", "/"], text: "Add /", refresh: true}] + (
    split("\n") | map(select(length > 0)) | map({
      click: [$mpc, "add", .],
      text: ("Add " + .),
      refresh: true
    })
  )')

# Build "Load Playlist" submenu items if any saved playlists exist
saved_playlists_json=$("$mpc" lsplaylists 2>/dev/null | jq -R -s \
  --arg mpc "$mpc" \
  'split("\n") | map(select(length > 0)) | map({
    click: ["/bin/sh", "-c", ($mpc + " clear && " + $mpc + " load \"$1\" && " + $mpc + " play"), "_", .],
    text: .,
    refresh: true
  })')

repeat=false
if echo "$mpd_status" | grep -Eoq "repeat: on"; then
  repeat=true
fi
random=false
if echo "$mpd_status" | grep -Eoq "random: on"; then
  random=true
fi
single=false
if echo "$mpd_status" | grep -Eoq "single: on"; then
  single=true
fi
volume=""
if [[ "$mpd_status" =~ volume:[[:space:]]*([0-9]+)% ]]; then
  volume="${BASH_REMATCH[1]}"
fi

case "$status" in
playing) image_symbol="play.circle.fill" ;;
paused) image_symbol="pause.circle" ;;
*) image_symbol="music.note" ;;
esac

jq -n \
  --arg image_symbol "$image_symbol" \
  --arg menu_text "$menu_text" \
  --arg tooltip "$tooltip" \
  --arg status "$status" \
  --arg title "$title" \
  --arg mpc "$mpc" \
  --arg restart "$restart_cmd" \
  --arg pos_label "Track $current_pos/$playlist_len" \
  --argjson playlist "$playlist_json" \
  --argjson add_tracks "$add_json" \
  --argjson saved_playlists "$saved_playlists_json" \
  --argjson repeat "$repeat" \
  --argjson random "$random" \
  --argjson single "$single" \
  --arg volume "$volume" \
  '{
    imagesymbol: $image_symbol,
    text: $menu_text,
    tooltip: $tooltip,
    menus: ([
      (if $title != "" then
        {
          text: (if ($title | length) > 40 then ($title[0:39] + "…") else $title end),
          subtext: $pos_label,
          submenus: $playlist
        } + (if ($title | length) > 40 then {tooltip: $title} else {} end)
      else
        {
          text: ("Playlist: " + (($playlist | length) | tostring) + (if ($playlist | length) == 1 then " track" else " tracks" end)),
          submenus: $playlist
        }
      end),
      {text: "-"}
    ] + (
      if $status == "stopped" then
        [{click: [$mpc, "play"], text: "Play", keyboard: "p", refresh: true}]
      else
        [
          {click: [$mpc, "toggle"], text: (if $status == "playing" then "Pause" else "Play" end), keyboard: "t", refresh: true},
          {click: [$mpc, "stop"], text: "Stop", keyboard: "s", refresh: true},
          {click: [$mpc, "next"], text: "Next Track", keyboard: "n", refresh: true},
          {click: [$mpc, "prev"], text: "Previous Track", keyboard: "p", refresh: true},
          {
            text: "Seek",
            submenus: [
              {click: [$mpc, "seek", "+5"], text: "Forward 5s", keyboard: "f", refresh: true},
              {click: [$mpc, "seek", "-5"], text: "Rewind 5s", keyboard: "b", refresh: true},
              {text: "-"},
              {click: [$mpc, "seek", "+10"], text: "Forward 10s", refresh: true},
              {click: [$mpc, "seek", "-10"], text: "Rewind 10s", refresh: true},
              {text: "-"},
              {click: [$mpc, "seek", "+30"], text: "Forward 30s", refresh: true},
              {click: [$mpc, "seek", "-30"], text: "Rewind 30s", refresh: true}
            ]
          }
        ]
      end
    ) + [
      {text: "-"},
      {click: [$mpc, "update"], text: "Update Database"},
      {text: "Add Tracks", submenus: $add_tracks}
    ] + (
      if ($saved_playlists | length) > 0 then
        [{text: "Load Playlist", submenus: $saved_playlists}]
      else
        []
      end
    ) + [
      {click: [$mpc, "clear"], text: "Clear Playlist", refresh: true},
      {text: "-"},
      {click: [$mpc, "shuffle"], text: "Shuffle Playlist", refresh: true},
      {click: [$mpc, "repeat"], text: "Repeat Mode", checked: $repeat, refresh: true},
      {click: [$mpc, "random"], text: "Random Mode", checked: $random, refresh: true},
      {click: [$mpc, "single"], text: "Single Mode", checked: $single, refresh: true}
    ] + (
      if $volume != "" then
        [
          {
            text: "Volume",
            badge: ($volume + "%"),
            submenus: [
              {click: [$mpc, "volume", "+10"], text: "Volume +10%", refresh: true},
              {click: [$mpc, "volume", "-10"], text: "Volume -10%", refresh: true},
              {text: "-"},
              {click: [$mpc, "volume", "100"], text: "100%", checked: ($volume == "100"), refresh: true},
              {click: [$mpc, "volume", "75"], text: "75%", checked: ($volume == "75"), refresh: true},
              {click: [$mpc, "volume", "50"], text: "50%", checked: ($volume == "50"), refresh: true},
              {click: [$mpc, "volume", "25"], text: "25%", checked: ($volume == "25"), refresh: true},
              {click: [$mpc, "volume", "0"], text: "Mute (0%)", checked: ($volume == "0"), refresh: true}
            ]
          }
        ]
      else
        []
      end
    ) + [
      {text: "-"},
      {click: $restart, text: "Restart MPD", keyboard: "d", refresh: true}
    ])
  }'
