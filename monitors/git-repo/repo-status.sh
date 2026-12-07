#!/usr/bin/env bash

export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

tokei="tokei"
script_dir="$(cd "$(dirname "$0")" && pwd)"
TOKEI_EXCLUDE_FILE="${TOKEI_EXCLUDE_FILE:-$script_dir/tokei-exclude.txt}"

for cmd in git jq "$tokei"; do
  if ! command -v "$cmd" &>/dev/null; then
    echo "Missing command: $cmd" >&2
    exit 1
  fi
done

if [ -z "$1" ]; then
  echo "Usage: repo-status.sh /path/to/repos/parent/dir"
  exit 1
fi

DIR="$1"
CACHE_DIR="/tmp/genmox-repo-cache"
mkdir -p "$CACHE_DIR"
NOW=$(date +%s)
REMOTE_FETCH_INTERVAL="${REMOTE_FETCH_INTERVAL:-300}"

EXCLUDE_MTIME=0
if [[ -f "$TOKEI_EXCLUDE_FILE" ]]; then
  EXCLUDE_MTIME=$(stat -f %m "$TOKEI_EXCLUDE_FILE" 2>/dev/null || echo 0)
fi

format_duration() {
  local seconds="$1"
  local weeks=$((seconds / 604800))
  local days=$(((seconds % 604800) / 86400))
  local hours=$(((seconds % 86400) / 3600))

  if ((weeks > 0)); then
    ((weeks == 1)) && echo "1 week ago" || echo "$weeks weeks ago"
  elif ((days > 0)); then
    ((days == 1)) && echo "1 day ago" || echo "$days days ago"
  elif ((hours > 0)); then
    ((hours == 1)) && echo "1 hour ago" || echo "$hours hours ago"
  else
    echo "just now"
  fi
}

repo_status() {
  local repo="$1"
  local name="${repo##*/}"
  local local_branch=""
  local remote_branch=""
  local ahead=0
  local behind=0
  local insertions=0
  local deletions=0
  local total_commits="0"
  local last_commit_unix="0"
  local time_since_last_commit=""
  local primary_lang=""

  cd "$repo" || exit 0

  # --- Accumulate uncommitted (staged + unstaged) changes ---
  local unstaged staged
  unstaged=$(git diff --shortstat 2>/dev/null)
  staged=$(git diff --shortstat --cached 2>/dev/null)

  if [[ "$unstaged" =~ ([0-9]+)\ insertion ]]; then insertions=$((insertions + BASH_REMATCH[1])); fi
  if [[ "$unstaged" =~ ([0-9]+)\ deletion ]]; then deletions=$((deletions + BASH_REMATCH[1])); fi
  if [[ "$staged" =~ ([0-9]+)\ insertion ]]; then insertions=$((insertions + BASH_REMATCH[1])); fi
  if [[ "$staged" =~ ([0-9]+)\ deletion ]]; then deletions=$((deletions + BASH_REMATCH[1])); fi

  local untracked=0
  while IFS= read -r _; do
    ((untracked++))
  done < <(git ls-files --others --exclude-standard 2>/dev/null)

  local repo_key="${repo//[^A-Za-z0-9_.-]/_}"

  # --- Check upstream status (cache remote fetch for 5 minutes) ---
  local fetch_stamp="$CACHE_DIR/${repo_key}.fetch"
  local_branch=$(git symbolic-ref --short HEAD 2>/dev/null)
  if [[ -n "$local_branch" ]]; then
    remote_branch=$(git rev-parse --abbrev-ref "$local_branch@{u}" 2>/dev/null)
  fi
  if [[ -n "$remote_branch" ]]; then
    local last_fetch=0
    if [[ -f "$fetch_stamp" ]]; then
      last_fetch=$(<"$fetch_stamp")
    fi
    if ((NOW - last_fetch >= REMOTE_FETCH_INTERVAL)); then
      echo "$NOW" >"$fetch_stamp"
      git remote update -p &>/dev/null &
    fi
    read -r ahead behind <<<"$(git rev-list --left-right --count "$local_branch...$remote_branch" 2>/dev/null)"
    ahead=${ahead:-0}
    behind=${behind:-0}
  fi

  # --- Commit stats ---
  local head_sha=""
  if read -r head_sha last_commit_unix <<<"$(git log -1 --format='%H %ct' 2>/dev/null)" && [[ -n "$head_sha" ]]; then
    total_commits=$(git rev-list --count HEAD 2>/dev/null || echo 0)
    time_since_last_commit=$(format_duration "$((NOW - last_commit_unix))")
  fi

  # --- Code stats (cache primary language per HEAD commit + exclude config mtime) ---
  local lang_cache="$CACHE_DIR/${repo_key}.lang"
  local cache_key="${head_sha}:${EXCLUDE_MTIME}"
  local cached_key=""
  if [[ -n "$head_sha" && -f "$lang_cache" ]]; then
    read -r cached_key primary_lang <"$lang_cache"
  fi
  if [[ -z "$head_sha" || "$cached_key" != "$cache_key" ]]; then
    local exclude_args=()
    if [[ -f "$TOKEI_EXCLUDE_FILE" ]]; then
      while IFS= read -r pattern || [[ -n "$pattern" ]]; do
        pattern="${pattern%%#*}"
        pattern="${pattern#"${pattern%%[![:space:]]*}"}"
        pattern="${pattern%"${pattern##*[![:space:]]}"}"
        [[ -n "$pattern" ]] && exclude_args+=(-e "$pattern")
      done <"$TOKEI_EXCLUDE_FILE"
    fi
    primary_lang=$("$tokei" . --output json "${exclude_args[@]}" |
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

  # --- Calculate output values ---
  local text="" subtext="" click="" color=""

  if ((insertions > 0 || deletions > 0 || untracked > 0)); then
    local diff_summary=""
    if ((insertions > 0 || deletions > 0)); then
      diff_summary="+$insertions / -$deletions"
    fi
    if ((untracked > 0)); then
      diff_summary="${diff_summary:+$diff_summary, }$untracked untracked"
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

  if [[ "$total_commits" != "0" ]]; then
    subtext="$total_commits commits; last commit $time_since_last_commit"
  else
    subtext="No commits yet"
  fi

  local remote_url
  remote_url=$(git config --get remote.origin.url 2>/dev/null || echo "")
  if [[ "$remote_url" == git@* ]]; then
    remote_url="${remote_url#git@}"
    remote_url="https://${remote_url/:/\/}"
    remote_url="${remote_url%.git}"
  elif [[ "$remote_url" == http* ]]; then
    remote_url="${remote_url%.git}"
  fi
  if [[ -n "$remote_url" ]]; then
    click="/usr/bin/open $remote_url"
  fi

  # Emit tab-separated fields (assembled into JSON in one jq call at the end).
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$text" "$click" "$primary_lang" "$subtext" "$color" "${last_commit_unix:-0}"
}

# --- Find Git directories and process in parallel with bash background jobs ---
tmp_out=$(mktemp -d "${TMPDIR:-/tmp}/genmox-git.XXXXXX")
trap 'rm -rf "$tmp_out"' EXIT

idx=0
for repo in "${DIR%/}"/*; do
  [[ -d "$repo/.git" ]] || continue
  repo_status "$repo" >"$tmp_out/$idx.tsv" &
  ((idx++))
done
wait

if ((idx == 0)); then
  printf '{"imagesymbol":"arrow.triangle.branch","text":"","menus":[]}\n'
  exit 0
fi

cat "$tmp_out"/*.tsv | jq -Rs '
  split("\n") | map(select(length > 0)) |
  map(
    split("\t") | {
      text: .[0],
      click: .[1],
      badge: .[2],
      subtext: .[3],
      imagecolor: .[4],
      last_commit: ((.[5] // "0") | tonumber)
    }
  ) |
  sort_by(-.last_commit) as $menus |
  {
    imagesymbol: (
      if ($menus | all(.text | test("Up to date|No remote repo set")))
      then "arrow.triangle.branch"
      else "arrow.triangle.pull"
      end
    ),
    text: "",
    menus: $menus
  }
'
