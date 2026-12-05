#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

export parallel="parallel"
export tokei="tokei"
script_dir="$(cd "$(dirname "$0")" && pwd)"
export TOKEI_EXCLUDE_FILE="${TOKEI_EXCLUDE_FILE:-$script_dir/tokei-exclude.txt}"

for cmd in git jq "$parallel" "$tokei"; do
  if ! command -v "$cmd" &>/dev/null; then
    echo "Missing command: $cmd" >&2
    exit 1
  fi
done

format_duration() {
  local seconds="$1"

  local weeks=$((seconds / 604800))
  local days=$(((seconds % 604800) / 86400))
  local hours=$(((seconds % 86400) / 3600))

  pluralize() {
    local n=$1
    local word=$2
    [[ "$n" == "1" ]] && echo "$n $word" || echo "$n ${word}s"
  }

  local duration=""
  if ((weeks > 0)); then
    duration="$(pluralize ${weeks} week)"
  elif ((days > 0)); then
    duration="$(pluralize ${days} day)"
  elif ((hours > 0)); then
    duration="$(pluralize ${hours} hour)"
  fi

  if [[ -z "$duration" ]]; then
    echo "just now"
  else
    echo "$duration ago"
  fi
}

repo_status() {
  local repo="$1"
  local name=$(basename "$repo")
  local local_branch=""
  local remote_branch=""
  local ahead=0
  local behind=0
  local insertions=0
  local deletions=0
  local total_commits=""
  local time_since_last_commit=""
  local primary_lang=""

  cd "$repo" || exit

  # --- Accumulate uncommitted (staged + unstaged) changes ---
  parse_diff() {
    local stat="$1"
    local ins=$(echo "$stat" | grep -o '[0-9]\+ insertion\(s\)\?' | grep -o '[0-9]\+' || echo 0)
    local del=$(echo "$stat" | grep -o '[0-9]\+ deletion\(s\)\?' | grep -o '[0-9]\+' || echo 0)
    echo $((ins)) $((del))
  }

  unstaged=$(git diff --shortstat 2>/dev/null)
  staged=$(git diff --shortstat --cached 2>/dev/null)

  read -r ins1 del1 <<<"$(parse_diff "$unstaged")"
  read -r ins2 del2 <<<"$(parse_diff "$staged")"

  insertions=$((ins1 + ins2))
  deletions=$((del1 + del2))
  local untracked
  untracked=$(git ls-files --others --exclude-standard 2>/dev/null | wc -l | tr -d ' ')
  untracked=${untracked:-0}

  local cache_dir="/tmp/genmox-repo-cache"
  mkdir -p "$cache_dir"
  local repo_key="${repo//[^A-Za-z0-9_.-]/_}"
  local now
  now=$(date +%s)

  # --- Check upstream status (cache remote fetch for 5 minutes) ---
  local remote_fetch_interval="${REMOTE_FETCH_INTERVAL:-300}"
  local fetch_stamp="$cache_dir/${repo_key}.fetch"
  local_branch=$(git symbolic-ref --short HEAD 2>/dev/null)
  remote_branch=$(git rev-parse --abbrev-ref "$local_branch@{u}" 2>/dev/null)
  if [[ -n "$remote_branch" ]]; then
    local last_fetch=0
    if [[ -f "$fetch_stamp" ]]; then
      last_fetch=$(<"$fetch_stamp")
    fi
    if ((now - last_fetch >= remote_fetch_interval)); then
      git remote update -p &>/dev/null
      echo "$now" >"$fetch_stamp"
    fi
    read -r ahead behind <<<"$(git rev-list --left-right --count "$local_branch...$remote_branch" 2>/dev/null)"
    ahead=${ahead:-0}
    behind=${behind:-0}
  fi

  # --- Commits stats ---
  total_commits=$(git rev-list --count HEAD 2>/dev/null || echo 0)
  local head_sha=""
  if [[ "$total_commits" != "0" ]]; then
    head_sha=$(git rev-parse HEAD 2>/dev/null || echo "")
    # Time since last commit
    last_commit_unix=$(git log -1 --format=%ct)
    seconds_since_last_commit=$((now - last_commit_unix))
    time_since_last_commit=$(format_duration "$seconds_since_last_commit")
  fi

  # --- Code stats (cache primary language per HEAD commit + exclude config mtime) ---
  local lang_cache="$cache_dir/${repo_key}.lang"
  local exclude_mtime=0
  if [[ -f "${TOKEI_EXCLUDE_FILE:-}" ]]; then
    exclude_mtime=$(stat -f %m "$TOKEI_EXCLUDE_FILE" 2>/dev/null || echo 0)
  fi
  local cache_key="${head_sha}:${exclude_mtime}"
  local cached_key=""
  if [[ -n "$head_sha" && -f "$lang_cache" ]]; then
    read -r cached_key primary_lang <"$lang_cache"
  fi
  if [[ -z "$head_sha" || "$cached_key" != "$cache_key" ]]; then
    local exclude_args=()
    if [[ -f "${TOKEI_EXCLUDE_FILE:-}" ]]; then
      while IFS= read -r pattern || [[ -n "$pattern" ]]; do
        pattern="${pattern%%#*}"
        pattern="${pattern#"${pattern%%[![:space:]]*}"}"
        pattern="${pattern%"${pattern##*[![:space:]]}"}"
        [[ -n "$pattern" ]] && exclude_args+=(-e "$pattern")
      done <"$TOKEI_EXCLUDE_FILE"
    fi
    tokei_json=$($tokei . --output json "${exclude_args[@]}")
    primary_lang=$(echo "$tokei_json" |
      jq -r '
        del(.Total) | to_entries | map(select(.value.code > 0)) |
        (map(select(.key | IN("JSON", "YAML", "TOML", "Markdown", "Plain Text", "XML", "SVG", "INI") | not))) as $code_langs |
        (if ($code_langs | length) > 0 then $code_langs else . end) |
        if length == 0 then "" else max_by(.value.code).key end
      ')
    if [[ -n "$head_sha" ]]; then
      printf '%s %s\n' "$cache_key" "$primary_lang" >"$lang_cache"
    fi
  fi

  # --- Calculate output values---
  local badge=""
  local text=""
  local subtext=""
  local click=""
  local color=""

  # text shows uncommitted changes and remote sync status
  if ((insertions > 0 || deletions > 0 || untracked > 0)); then
    local diff_parts=()
    if ((insertions > 0 || deletions > 0)); then
      diff_parts+=("+$insertions / -$deletions")
    fi
    if ((untracked > 0)); then
      diff_parts+=("$untracked untracked")
    fi
    local diff_summary="${diff_parts[0]}"
    if ((${#diff_parts[@]} > 1)); then
      diff_summary="${diff_parts[0]}, ${diff_parts[1]}"
    fi
    local sync_suffix=""
    if [[ -n "$remote_branch" ]] && ((ahead > 0 || behind > 0)); then
      sync_suffix=" · $ahead ahead / $behind behind"
    fi
    text="$name: Uncommitted ($diff_summary)$sync_suffix"
    color="#FF9E6D"
  elif [[ -n "$remote_branch" ]]; then
    if ((ahead > 0 || behind > 0)); then
      text="$name: Out of sync ($ahead ahead / $behind behind)"
      color="#E9C7FF"
    else
      text="$name: Up to date"
      color="#66CC99"
    fi
  else
    text="$name: No remote repo set"
    color="#909090"
  fi

  # subtext shows commit stats
  if [[ "$total_commits" != "0" ]]; then
    subtext="$total_commits commits; last commit $time_since_last_commit"
  else
    subtext="No commits yet"
  fi

  # badge shows the primary language
  badge="$primary_lang"

  # Click opens the remote repo url
  remote_url=$(git config --get remote.origin.url || echo "")
  if [[ "$remote_url" == git@* ]]; then
    remote_url="https://${remote_url#git@}"
    remote_url="${remote_url/:/\/}"
    remote_url="${remote_url%.git}"
  elif [[ "$remote_url" == http* ]]; then
    remote_url="${remote_url%.git}"
  fi

  if [[ -n "$remote_url" ]]; then
    click="/usr/bin/open $remote_url"
  else
    click=""
  fi

  # --- Output as JSON ---
  # last_commit key is only used for sorting would be ignored by genmox
  jq -n --arg text "$text" \
    --arg click "$click" \
    --arg badge "$badge" \
    --arg subtext "$subtext" \
    --arg color "$color" \
    --argjson last_commit "${last_commit_unix:-0}" \
    '{text: $text, click: $click, badge: $badge, subtext: $subtext, imagecolor: $color, last_commit: $last_commit}'
}

export SHELL=/bin/bash
export -f repo_status
export -f format_duration

# --- Find Git directories and process in parallel ---
if [ -z "$1" ]; then
  echo "Usage: repo-status.sh /path/to/repos/parent/dir"
  exit 1
fi
DIR="$1"
menu_items=$(find "$DIR" -mindepth 1 -maxdepth 1 -type d -exec test -d '{}/.git' \; -print |
  $parallel repo_status |
  jq -s 'sort_by(-.last_commit)')

all_up_to_date=$(echo "$menu_items" | jq 'all(.[]; (.text | test("Up to date|No remote repo set")))')
if [[ "$all_up_to_date" == "true" ]]; then
  symbol="arrow.triangle.branch"
else
  symbol="arrow.triangle.pull"
fi

jq -n --arg symbol "$symbol" --argjson menus "$menu_items" \
  '{imagesymbol: $symbol, text: "", menus: $menus}'
