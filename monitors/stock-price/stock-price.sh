#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

# This script depends on https://jqlang.org/ and https://www.gnu.org/software/parallel/

# Get a free key on https://finnhub.io/
API_KEY_FILE="$(dirname "$0")/.finnhub-key"
if [ ! -f "$API_KEY_FILE" ]; then
  echo '{"text": "API key file not found"}'
  exit 1
fi
API_KEY=$(<"$API_KEY_FILE")

symbols=("$@")
if [ ${#symbols[@]} -eq 0 ]; then
  echo '{"text": "No tickers specified"}'
  exit 1
fi

LOGO_DIR="/tmp/genmox-stock-logos"
mkdir -p "$LOGO_DIR"

# Fetch and cache company logo PNG from Finnhub profile2 once per symbol
ensure_logo() {
  local symbol="$1"
  local logo_file="${LOGO_DIR}/${symbol}.png"
  if [[ -s "$logo_file" ]]; then
    echo "$logo_file"
    return
  fi

  local profile_url="https://finnhub.io/api/v1/stock/profile2?symbol=${symbol}"
  local logo_url
  logo_url=$(curl -sS --max-time 10 -H "X-Finnhub-Token: $API_KEY" "$profile_url" 2>/dev/null | jq -r '.logo // ""' 2>/dev/null || true)
  if [[ -n "$logo_url" && "$logo_url" == http* ]]; then
    local tmp_file="${logo_file}.tmp.$$"
    if curl -sSL --max-time 10 "$logo_url" -o "$tmp_file" 2>/dev/null && [[ -s "$tmp_file" ]]; then
      mv -f "$tmp_file" "$logo_file"
      echo "$logo_file"
      return
    fi
    rm -f "$tmp_file"
  fi
  echo ""
}

# Get stock quote and format into a json string
stock_quote() {
  local symbol="$1"
  # API doc: https://finnhub.io/docs/api/quote
  local url="https://finnhub.io/api/v1/quote?symbol=${symbol}"
  local json
  json=$(curl -sS --max-time 10 -H "X-Finnhub-Token: $API_KEY" "$url" 2>/dev/null)
  local logo
  logo=$(ensure_logo "$symbol")

  if [[ -n "$json" ]] && echo "$json" | jq -e '(.c | type) == "number" and .c > 0' &>/dev/null; then
    echo "$json" | jq -c --arg symbol "$symbol" --arg logo "$logo" '{
      ok: true,
      symbol: $symbol,
      logo: $logo,
      price: .c,
      change: (.d // 0),
      change_percent: (.dp // 0),
      open: (.o // 0),
      prev_close: (.pc // 0)
    }'
  else
    jq -n -c --arg symbol "$symbol" --arg logo "$logo" '{ok: false, symbol: $symbol, logo: $logo}'
  fi
}

# Format quote json into a menu item
quote_menu_item() {
  local json="$1"

  local ok symbol logo price change change_percent open prev_close
  ok=$(echo "$json" | jq -r '.ok')
  symbol=$(echo "$json" | jq -r '.symbol')
  logo=$(echo "$json" | jq -r '.logo // ""')
  local url="https://www.google.com/search?q=${symbol}+stock"

  if [[ "$ok" != "true" ]]; then
    jq -n -c \
      --arg symbol "$symbol" \
      --arg logo "$logo" \
      --arg url "$url" \
      '{click: ["/usr/bin/open", $url], text: ($symbol + " —"), subtext: "Quote unavailable"}
        + (if $logo != "" then {image: $logo} else {} end)'
    return
  fi

  price=$(echo "$json" | jq -r '.price')
  change=$(echo "$json" | jq -r '.change')
  change_percent=$(echo "$json" | jq -r '.change_percent')
  open=$(echo "$json" | jq -r '.open')
  prev_close=$(echo "$json" | jq -r '.prev_close')

  local quote subtext arrow abs_change abs_pct change_str change_color
  if [[ -n "$logo" ]]; then
    quote=$(printf "\$%.2f " "$price")
    subtext=$(printf "%s · Prev close: \$%.2f Open: \$%.2f" "$symbol" "$prev_close" "$open")
  else
    quote=$(printf "%s \$%.2f " "$symbol" "$price")
    subtext=$(printf "Previous close: \$%.2f Open: \$%.2f" "$prev_close" "$open")
  fi

  abs_change="${change#-}"
  abs_pct="${change_percent#-}"
  if [[ "$change" == -* ]]; then
    arrow="↓"
    change_color="#E04F4F"
  else
    arrow="↑"
    change_color="#2E9E5B"
  fi
  change_str=$(printf "%s\$%.2f (%.2f%%)" "$arrow" "$abs_change" "$abs_pct")

  jq -n -c \
    --arg url "$url" \
    --arg quote "$quote" \
    --arg change_str "$change_str" \
    --arg change_color "$change_color" \
    --arg subtext "$subtext" \
    --arg logo "$logo" \
    '{
      click: ["/usr/bin/open", $url],
      text: [{text: $quote}, {text: $change_str, color: $change_color}],
      subtext: $subtext
    } + (if $logo != "" then {image: $logo} else {} end)'
}

# Export for parallel to use
export SHELL=/bin/bash
export -f ensure_logo
export -f stock_quote
export API_KEY
export LOGO_DIR

cache_file="/tmp/genmox-stock-cache.json"

# Parallel removes '\n' so converting results to an array
quote_jsons=()
any_ok=false
while IFS= read -r line; do
  [[ -z "$line" ]] && continue
  quote_jsons+=("$line")
  if [[ "$(echo "$line" | jq -r '.ok')" == "true" ]]; then
    any_ok=true
  fi
done < <(parallel -k stock_quote ::: "${symbols[@]}")

if [[ "$any_ok" != "true" ]]; then
  if [[ -f "$cache_file" ]] && jq -e '.menus' "$cache_file" &>/dev/null; then
    jq '.tooltip = "Stock prices (cached — offline)"' "$cache_file"
    exit 0
  fi
  echo '{"imagesymbol":"exclamationmark.triangle","text":"Stocks error","menus":[{"text":"Failed to fetch quotes","imagecolor":"#FF9E6D"}]}'
  exit 1
fi

menu_item_json=()
for quote_json in "${quote_jsons[@]}"; do
  menu_item_json+=("$(quote_menu_item "$quote_json")")
done

menu_items=$(printf "%s\n" "${menu_item_json[@]}" | jq -s '.')

first_symbol=$(echo "${quote_jsons[0]}" | jq -r '.symbol')
first_price=$(echo "${quote_jsons[0]}" | jq -r '.price // ""')
if [[ -n "$first_price" && "$first_price" != "null" ]]; then
  bar_text=$(printf "%s \$%.2f" "$first_symbol" "$first_price")
else
  bar_text="${first_symbol} —"
fi
change=$(echo "${menu_item_json[0]}" | jq -r 'if (.text | type) == "array" then (.text[1].text // "") else "" end')
tooltip="${bar_text}${change:+ $change}"

output=$(jq -n \
  --argjson menus "$menu_items" \
  --arg text "$bar_text" \
  --arg tooltip "$tooltip" \
  '{"menus": $menus, "text": $text, "tooltip": $tooltip}')
printf '%s\n' "$output" | tee "$cache_file"
