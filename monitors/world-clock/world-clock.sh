#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

time_zones=("$@")
if [ ${#time_zones[@]} -eq 0 ]; then
  echo '{"text": "No timezones specified"}'
  exit 1
fi

time_in_zone() {
  local timezone=$1
  TZ="$timezone" date +"%I:%M%p"
}

date_in_zone() {
  local timezone=$1
  TZ="$timezone" date +"%b %d"
}

city_name() {
  local timezone=$1
  echo "${timezone#*/}" | tr _ ' '
}

# "5:34:50 AM" => "5:34AM"
format_time() {
  echo "$1" | sed -E 's/:[0-9]{2} (AM|PM)$/\1/'
}

# "5:34:50 AM" => seconds since epoch
to_epoch() {
  local tz="$1"
  local time="$2"
  if [[ "$OSTYPE" == "darwin"* ]]; then
    # macOS (BSD date)
    TZ="$tz" date -j -f "%I:%M:%S %p" "$time" +%s
  else
    # Linux (GNU date)
    TZ="$tz" date -d "$time" +%s
  fi
}

now_epoch() {
  local tz="$1"
  TZ="$tz" date +%s
}

# Format timezone into menu items in JSON
menu_item_for_zone() {
  local timezone=$1
  local time date city geocoding_response lat lng sun_response sunrise sunset utc_offset
  time=$(time_in_zone "$timezone")
  date=$(date_in_zone "$timezone")
  city=$(city_name "$timezone")

  geocoding_response=$(curl -s "https://nominatim.openstreetmap.org/search?city=${city// /+}&format=json&limit=1")
  lat=$(echo "$geocoding_response" | jq -r '.[0].lat')
  lng=$(echo "$geocoding_response" | jq -r '.[0].lon')

  sun_response=$(curl -s "https://api.sunrisesunset.io/json?lat=$lat&lng=$lng")
  sunrise=$(echo "$sun_response" | jq -r '.results.sunrise')
  sunset=$(echo "$sun_response" | jq -r '.results.sunset')
  utc_offset=$(echo "$sun_response" | jq -r '.results.utc_offset')

  local sunrise_fmt sunset_fmt sunrise_sec sunset_sec sunlight_secs sunlight_hours sunlight_mins subtext
  sunrise_fmt=$(format_time "$sunrise")
  sunset_fmt=$(format_time "$sunset")

  sunrise_sec=$(to_epoch "$timezone" "$sunrise")
  sunset_sec=$(to_epoch "$timezone" "$sunset")
  sunlight_secs=$((sunset_sec - sunrise_sec))
  sunlight_hours=$((sunlight_secs / 3600))
  sunlight_mins=$(((sunlight_secs % 3600) / 60))
  subtext="Sun: ↑$sunrise_fmt ↓$sunset_fmt (${sunlight_hours}h${sunlight_mins}m)"

  local utc_offset_hours utc_offset_mins badge now_sec daynight
  utc_offset_hours=$((utc_offset / 60))
  utc_offset_mins=$((utc_offset % 60))
  if ((utc_offset < 0)); then
    badge="${utc_offset_hours}h"
  else
    badge="+${utc_offset_hours}h"
  fi
  if ((utc_offset_mins > 0)); then
    badge+="${utc_offset_mins}m"
  fi

  now_sec=$(now_epoch "$timezone")
  if ((now_sec >= sunrise_sec && now_sec <= sunset_sec)); then
    daynight="day"
    badge+=" ☀️ $date"
  else
    daynight="night"
    badge+=" 🌙 $date"
  fi

  jq -n -c \
    --arg url "https://time.is/${city// /_}" \
    --arg text "$time $city" \
    --arg subtext "$subtext" \
    --arg badge "$badge" \
    --arg daynight "$daynight" \
    '{
      click: ["/usr/bin/open", $url],
      text: $text,
      subtext: $subtext,
      badge: $badge,
      daynight: $daynight
    }'
}

export SHELL=/bin/bash
export -f menu_item_for_zone time_in_zone date_in_zone city_name format_time to_epoch now_epoch
menu_item_jsons=$(parallel -k menu_item_for_zone ::: "${time_zones[@]}")

# Convert to json array
menu_items=$(printf "%s\n" "${menu_item_jsons[@]}" | jq -s '.')

first_item_text=$(echo "$menu_items" | jq -r '.[0].text // ""')
first_item_daynight=$(echo "$menu_items" | jq -r '.[0].daynight // ""')
if [[ "$first_item_daynight" == "day" ]]; then
  image_symbol="sun.max"
elif [[ "$first_item_daynight" == "night" ]]; then
  image_symbol="moon"
else
  image_symbol="clock"
fi

jq -n \
  --arg imagesymbol "$image_symbol" \
  --arg text "$first_item_text" \
  --argjson menus "$menu_items" \
  '{imagesymbol: $imagesymbol, menus: $menus, text: $text}'
