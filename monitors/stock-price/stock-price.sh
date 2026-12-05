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

# Get stock quote and format into a json string
stock_quote() {
  local symbol="$1"
  # API doc: https://finnhub.io/docs/api/quote
  local url="https://finnhub.io/api/v1/quote?symbol=${symbol}"
  local json
  json=$(curl -sS --max-time 10 -H "X-Finnhub-Token: $API_KEY" "$url" 2>/dev/null)

  if [[ -n "$json" ]] && echo "$json" | jq -e '(.c | type) == "number" and .c > 0' &>/dev/null; then
    echo "$json" | jq -c --arg symbol "$symbol" '{
      ok: true,
      symbol: $symbol,
      price: .c,
      change: (.d // 0),
      change_percent: (.dp // 0),
      open: (.o // 0),
      prev_close: (.pc // 0)
    }'
  else
    jq -n -c --arg symbol "$symbol" '{ok: false, symbol: $symbol}'
  fi
}

# Format quote json into a menu item
quote_menu_item() {
  local json="$1"

  local ok symbol price change change_percent open prev_close
  ok=$(echo "$json" | jq -r '.ok')
  symbol=$(echo "$json" | jq -r '.symbol')
  local url="https://www.google.com/search?q=${symbol}+stock"

  if [[ "$ok" != "true" ]]; then
    jq -n -c \
      --arg symbol "$symbol" \
      --arg url "$url" \
      '{click: ["/usr/bin/open", $url], text: ($symbol + " —"), subtext: "Quote unavailable", imagecolor: "#909090"}'
    return
  fi

  price=$(echo "$json" | jq -r '.price')
  change=$(echo "$json" | jq -r '.change')
  change_percent=$(echo "$json" | jq -r '.change_percent')
  open=$(echo "$json" | jq -r '.open')
  prev_close=$(echo "$json" | jq -r '.prev_close')

  local quote subtext badge color
  quote=$(printf "%s \$%.2f" "$symbol" "$price")
  subtext=$(printf "Previous close: \$%.2f Open: \$%.2f" "$prev_close" "$open")
  badge=$(printf "%+.2f (%+.2f%%)" "$change" "$change_percent")
  if [[ "$change" == -* ]]; then
    color="#FF9E6D"
  else
    color="#66CC99"
  fi

  jq -n -c \
    --arg url "$url" \
    --arg text "$quote" \
    --arg subtext "$subtext" \
    --arg badge "$badge" \
    --arg color "$color" \
    '{click: ["/usr/bin/open", $url], text: $text, subtext: $subtext, badge: $badge, imagecolor: $color}'
}

# Export for parallel to use
export SHELL=/bin/bash
export -f stock_quote
export API_KEY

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

text=$(echo "${menu_item_json[0]}" | jq -r '.text')
change=$(echo "${menu_item_json[0]}" | jq -r '.badge // ""')
if [[ "$change" == -* ]]; then
  symbol="chart.line.downtrend.xyaxis"
else
  symbol="chart.line.uptrend.xyaxis"
fi
output=$(jq -n \
  --argjson menus "$menu_items" \
  --arg text "$text" \
  --arg symbol "$symbol" \
  '{"menus": $menus, "text": $text, "imagesymbol": $symbol}')
printf '%s\n' "$output" | tee "$cache_file"
