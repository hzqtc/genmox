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
  local head_sha=""
  local remote_branch=""
  local ahead=0
  local behind=0
  local has_staged=0
  local has_unstaged=0
  local untracked=0
  local insertions=0
  local deletions=0

  cd "$repo" || exit 0

  # --- Single git status call for HEAD, upstream, ahead/behind, dirty & untracked ---
  local line
  while IFS= read -r line; do
    case "$line" in
      "# branch.oid "*)
        local oid="${line#\# branch.oid }"
        [[ "$oid" != "(initial)" ]] && head_sha="$oid"
        ;;
      "# branch.upstream "*)
        remote_branch="${line#\# branch.upstream }"
        ;;
      "# branch.ab "*)
        local ab="${line#\# branch.ab }"
        local a="${ab%% *}"
        local b="${ab##* }"
        ahead="${a#+}"
        behind="${b#-}"
        ;;
      "? "*)
        ((untracked++))
        ;;
      "1 "*|"2 "*|"u "*)
        local xy="${line:2:2}"
        [[ "${xy:0:1}" != "." ]] && has_staged=1
        [[ "${xy:1:1}" != "." ]] && has_unstaged=1
        ;;
    esac
  done < <(git status --porcelain=v2 --branch 2>/dev/null)

  # --- Only run diff --shortstat when tracked files actually changed ---
  if ((has_unstaged)); then
    local unstaged
    unstaged=$(git diff --shortstat 2>/dev/null)
    if [[ "$unstaged" =~ ([0-9]+)\ insertion ]]; then insertions=$((insertions + BASH_REMATCH[1])); fi
    if [[ "$unstaged" =~ ([0-9]+)\ deletion ]]; then deletions=$((deletions + BASH_REMATCH[1])); fi
  fi
  if ((has_staged)); then
    local staged
    staged=$(git diff --shortstat --cached 2>/dev/null)
    if [[ "$staged" =~ ([0-9]+)\ insertion ]]; then insertions=$((insertions + BASH_REMATCH[1])); fi
    if [[ "$staged" =~ ([0-9]+)\ deletion ]]; then deletions=$((deletions + BASH_REMATCH[1])); fi
  fi

  local repo_key="${repo//[^A-Za-z0-9_.-]/_}"

  # --- Periodic background remote fetch (every 5 minutes) ---
  if [[ -n "$remote_branch" ]]; then
    local fetch_stamp="$CACHE_DIR/${repo_key}.fetch"
    local last_fetch=0
    if [[ -f "$fetch_stamp" ]]; then
      last_fetch=$(<"$fetch_stamp")
    fi
    if ((NOW - last_fetch >= REMOTE_FETCH_INTERVAL)); then
      echo "$NOW" >"$fetch_stamp"
      git remote update -p &>/dev/null &
    fi
  fi

  # --- Cached metadata (commit stats, primary language, remote URL) ---
  local config_mtime=0
  if [[ -f ".git/config" ]]; then
    config_mtime=$(stat -f %m ".git/config" 2>/dev/null || echo 0)
  fi

  local meta_cache="$CACHE_DIR/${repo_key}.meta"
  local c_sha="" c_ex_mtime="" c_cfg_mtime="" c_commits="" c_last_ts="" c_lang="" c_url=""
  if [[ -f "$meta_cache" ]]; then
    IFS=$'\t' read -r c_sha c_ex_mtime c_cfg_mtime c_commits c_last_ts c_lang c_url <"$meta_cache"
  fi

  local total_commits="0"
  local last_commit_unix="0"
  local primary_lang=""
  local remote_url=""
  local meta_dirty=0

  if [[ -n "$head_sha" ]]; then
    if [[ "$c_sha" == "$head_sha" && -n "$c_commits" && -n "$c_last_ts" ]]; then
      total_commits="$c_commits"
      last_commit_unix="$c_last_ts"
    else
      total_commits=$(git rev-list --count HEAD 2>/dev/null || echo 0)
      last_commit_unix=$(git log -1 --format=%ct 2>/dev/null || echo 0)
      meta_dirty=1
    fi

    if [[ "$c_sha" == "$head_sha" && "$c_ex_mtime" == "$EXCLUDE_MTIME" ]]; then
      primary_lang="$c_lang"
    else
      meta_dirty=1
    fi
  fi

  if [[ -z "$head_sha" || "$c_sha" != "$head_sha" || "$c_ex_mtime" != "$EXCLUDE_MTIME" ]]; then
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
  fi

  if [[ "$config_mtime" != "0" && "$c_cfg_mtime" == "$config_mtime" ]]; then
    remote_url="$c_url"
  else
    remote_url=$(git config --get remote.origin.url 2>/dev/null || echo "")
    if [[ "$remote_url" == git@* ]]; then
      remote_url="${remote_url#git@}"
      remote_url="https://${remote_url/://}"
      remote_url="${remote_url%.git}"
    elif [[ "$remote_url" == http* ]]; then
      remote_url="${remote_url%.git}"
    fi
    meta_dirty=1
  fi

  if ((meta_dirty)) && [[ -n "$head_sha" ]]; then
    printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
      "$head_sha" "$EXCLUDE_MTIME" "$config_mtime" \
      "$total_commits" "$last_commit_unix" "$primary_lang" "$remote_url" >"$meta_cache"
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
    local time_since_last_commit
    time_since_last_commit=$(format_duration "$((NOW - last_commit_unix))")
    subtext="$total_commits commits; last commit $time_since_last_commit"
  else
    subtext="No commits yet"
  fi

  if [[ -n "$remote_url" ]]; then
    click="/usr/bin/open $remote_url"
  fi

  # Emit tab-separated fields (assembled into JSON in one jq call at the end).
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' \
    "$text" "$remote_url" "$primary_lang" "$subtext" "$color" "${last_commit_unix:-0}" "$repo"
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

# --- Refresh GitHub GraphQL cache in the background at most once per 5 minutes ---
GITHUB_CACHE="$CACHE_DIR/github.json"
GITHUB_REFRESH_INTERVAL="${GITHUB_REFRESH_INTERVAL:-300}"
gh_stale=1
if [[ -f "$GITHUB_CACHE" ]]; then
  gh_mtime=$(stat -f %m "$GITHUB_CACHE" 2>/dev/null || echo 0)
  ((NOW - gh_mtime < GITHUB_REFRESH_INTERVAL)) && gh_stale=0
fi

if ((gh_stale)) && command -v gh &>/dev/null && command -v python3 &>/dev/null; then
  gh_slugs=()
  while IFS=$'\t' read -r _ r_url _ _ _ _ _; do
    if [[ "$r_url" =~ ^https://github\.com/([^/]+/[^/]+)$ ]]; then
      gh_slugs+=("${BASH_REMATCH[1]}")
    fi
  done < <(cat "$tmp_out"/*.tsv)
  if ((${#gh_slugs[@]} > 0)); then
    python3 "$script_dir/github_cache.py" "${gh_slugs[@]}" &>/dev/null &
  fi
fi

gh_json='{"repos":{}}'
if [[ -f "$GITHUB_CACHE" ]] && jq -e '.repos | type == "object"' "$GITHUB_CACHE" &>/dev/null; then
  gh_json=$(<"$GITHUB_CACHE")
fi

cat "$tmp_out"/*.tsv | jq -Rs --argjson gh "$gh_json" '
  def trunc($n): if length <= $n then . else .[:$n - 1] + "…" end;
  def gh_slug($url):
    if ($url | startswith("https://github.com/")) then
      ($url | sub("^https://github\\.com/"; "") | ascii_downcase)
    else "" end;
  def ci_item($ci):
    if $ci == null then []
    else
      (if $ci.state == "SUCCESS" then {label: "CI: Passing", sym: "checkmark.circle.fill", col: "#66CC99"}
       elif ($ci.state == "FAILURE" or $ci.state == "ERROR") then {label: "CI: Failing", sym: "xmark.circle.fill", col: "#FF6B6B"}
       elif ($ci.state == "PENDING" or $ci.state == "EXPECTED") then {label: "CI: Running", sym: "clock.fill", col: "#F59E0B"}
       else {label: ("CI: " + $ci.state), sym: "questionmark.circle", col: "#909090"} end) as $st |
      [{
        text: $st.label,
        imagesymbol: $st.sym,
        imagecolor: $st.col,
        click: ["/usr/bin/open", $ci.url]
      } + (if ($ci.name // "") != "" then {subtext: $ci.name} else {} end)]
    end;
  def build_submenus($url; $path; $info):
    (if $url != "" then [{text: (if ($url | startswith("https://github.com/")) then "Open on GitHub" else "Open Remote" end), click: ["/usr/bin/open", $url]}] else [] end)
    + [{text: "Open in Finder", click: ["/usr/bin/open", $path]}]
    + (if $info == null then [] else
        [{text: "-"}]
        + ci_item($info.ci)
        + (if $info.release != null then
            [{text: ("Release: " + $info.release.tag), click: ["/usr/bin/open", $info.release.url]}
             + (if ($info.release.date // "") != "" then {subtext: $info.release.date} else {} end)]
           else [] end)
        + [{text: ("★ " + ($info.stars | tostring) + "  ·  ⑂ " + ($info.forks | tostring))}]
        + [{text: "-"}]
        + [{text: "Pull Requests", badge: ($info.pr_count | tostring), click: ["/usr/bin/open", ($url + "/pulls")]}]
        + (($info.prs // []) | map({
            text: ("#" + (.number | tostring) + " " + (.title | trunc(38))),
            click: ["/usr/bin/open", .url]
          } + (if .draft then {badge: "Draft"} else {} end)))
        + [{text: "Issues", badge: ($info.issue_count | tostring), click: ["/usr/bin/open", ($url + "/issues")]}]
        + (($info.issues // []) | map({
            text: ("#" + (.number | tostring) + " " + (.title | trunc(38))),
            click: ["/usr/bin/open", .url]
          }))
      end);

  split("\n") | map(select(length > 0)) |
  map(
    split("\t") |
    (.[1] // "") as $url |
    (.[6] // "") as $path |
    (gh_slug($url)) as $slug |
    (if $slug != "" then $gh.repos[$slug] else null end) as $info |
    {
      text: .[0],
      badge: .[2],
      subtext: .[3],
      imagecolor: .[4],
      last_commit: ((.[5] // "0") | tonumber),
      submenus: build_submenus($url; $path; $info)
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
