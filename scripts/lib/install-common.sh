# shellcheck shell=bash
# shellcheck disable=SC2034,SC2016  # globals are read by the sourcing installer; jq programs are single-quoted
# scripts/lib/install-common.sh — shared by every installer in this library.
# Sourced, never executed. Requires jq; python3 only when frontmatter overrides
# are configured in .claude/toolkit.config.json.
#
# What it provides:
#   - an install manifest (.claude/.toolkit-manifest.json) recording, per
#     installed file, the hash written, the source and the library commit;
#   - local-modification protection: a file edited since it was installed is
#     never overwritten. The new upstream version is written beside it as
#     <file>.upstream and the installer exits 3, unless --accept-local or --force;
#   - the project config file (.claude/toolkit.config.json), created once from
#     a template and never overwritten;
#   - frontmatter overrides (skillFrontmatter.<skill>, agents.<name>) applied
#     after copy and recorded in the manifest;
#   - hook merging that is idempotent across settings.json AND settings.local.json.
#
# Every git call runs against the library (git -C "$IC_LIB"), never the target.
# Bash 3.2 compatible: no associative arrays, no mapfile.

IC_TARGET=""
IC_INSTALLER=""
IC_LIB=""
IC_LIB_GIT=0
IC_COMMIT="unknown"
IC_MODE="normal"           # normal | accept-local | force
IC_MANIFEST=""
IC_CONFIG=""
IC_WORK=""
IC_ENTRIES=""
IC_QUIET=0
IC_LAST_STATUS=""
IC_CONFLICTS=()
IC_HELD=()
_IC_TMP_SETTINGS=""

ic_die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }

ic_cleanup() {
  [[ -n "$IC_WORK" ]] && rm -rf "$IC_WORK"
  [[ -n "$_IC_TMP_SETTINGS" ]] && rm -f "$_IC_TMP_SETTINGS"
  return 0
}

# ic_parse_mode_flag FLAG — returns 0 and sets IC_MODE when FLAG is a mode flag.
ic_parse_mode_flag() {
  case "$1" in
    --accept-local) IC_MODE="accept-local"; return 0 ;;
    --force)        IC_MODE="force";        return 0 ;;
  esac
  return 1
}

# ic_lib_init LIBRARY_ROOT — library facts only (no target); used by ic_init and drift.sh.
ic_lib_init() {
  IC_LIB="$(cd "$1" && pwd -P)" || ic_die "library root not found: $1"
  IC_LIB_GIT=0
  IC_COMMIT="unknown"
  # Use git history only when the library root is itself the top of a work tree;
  # a bundle copied inside some other repository must not consult that repo.
  local top
  top="$(git -C "$IC_LIB" rev-parse --show-toplevel 2>/dev/null || true)"
  if [[ -n "$top" && "$(cd "$top" && pwd -P)" == "$IC_LIB" ]]; then
    IC_LIB_GIT=1
    IC_COMMIT="$(git -C "$IC_LIB" rev-parse HEAD 2>/dev/null || echo unknown)"
  fi
}

# ic_init TARGET INSTALLER_NAME LIBRARY_ROOT
ic_init() {
  IC_TARGET="$1"
  IC_INSTALLER="$2"
  ic_lib_init "$3"
  IC_MANIFEST="$IC_TARGET/.claude/.toolkit-manifest.json"
  IC_CONFIG="$IC_TARGET/.claude/toolkit.config.json"
  mkdir -p "$IC_TARGET/.claude"

  if [[ -f "$IC_MANIFEST" ]] && ! jq -e '(.files // null) | type == "object"' "$IC_MANIFEST" >/dev/null 2>&1; then
    ic_die "$IC_MANIFEST is not a valid toolkit manifest. Repair or remove it before re-running."
  fi

  IC_WORK="$(mktemp -d "${TMPDIR:-/tmp}/ic-install.XXXXXX")" || ic_die "mktemp failed"
  IC_ENTRIES="$IC_WORK/entries.jsonl"
  : > "$IC_ENTRIES"
  trap ic_cleanup EXIT
}

ic_hash() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$@" | cut -d' ' -f1
  else
    shasum -a 256 "$@" | cut -d' ' -f1
  fi
}

# ic_historical_match SRC_REL HASH — 0 if HASH equals any committed version of SRC_REL;
# the matching commit is left in IC_MATCH_COMMIT (newest match wins).
IC_MATCH_COMMIT=""
ic_historical_match() {
  local src_rel="$1" hash="$2" sha
  IC_MATCH_COMMIT=""
  [[ "$IC_LIB_GIT" -eq 1 ]] || return 1
  while IFS= read -r sha; do
    [[ -n "$sha" ]] || continue
    if [[ "$(git -C "$IC_LIB" show "$sha:$src_rel" 2>/dev/null | ic_hash -)" == "$hash" ]]; then
      IC_MATCH_COMMIT="$sha"
      return 0
    fi
  done < <(git -C "$IC_LIB" log --format=%H -- "$src_rel" 2>/dev/null)
  return 1
}

# ── Config ────────────────────────────────────────────────────────────────────

ic_ensure_config() {
  local template="$IC_LIB/scripts/lib/toolkit.config.template.json"
  if [[ ! -f "$IC_CONFIG" ]]; then
    [[ -f "$template" ]] || ic_die "config template missing: $template"
    cp "$template" "$IC_CONFIG"
    printf '==> Config:  created .claude/toolkit.config.json\n'
  elif ! jq -e 'type == "object"' "$IC_CONFIG" >/dev/null 2>&1; then
    ic_die "$IC_CONFIG is not a JSON object. Repair it before re-running."
  fi
}

# ic_config_obj SECTION NAME — prints the compact JSON object .SECTION[NAME], or nothing.
ic_config_obj() {
  [[ -f "$IC_CONFIG" ]] || return 0
  jq -c --arg s "$1" --arg n "$2" '.[$s][$n] // empty | select(type == "object" and length > 0)' "$IC_CONFIG"
}

# ic_apply_frontmatter FILE OVERRIDES_JSON — set top-level YAML frontmatter keys.
ic_apply_frontmatter() {
  command -v python3 >/dev/null 2>&1 \
    || ic_die "python3 is required to apply frontmatter overrides from toolkit.config.json"
  python3 -I - "$1" "$2" <<'PY'
import json, re, sys
path, overrides = sys.argv[1], json.loads(sys.argv[2])
text = open(path, encoding="utf-8").read()
if not text.startswith("---\n"):
    sys.exit("no YAML frontmatter in " + path)
m = re.search(r"^---[ \t]*$", text[4:], re.M)
if not m:
    sys.exit("unterminated YAML frontmatter in " + path)
end = 4 + m.start()
head, rest = text[4:end].rstrip("\n").split("\n"), text[end:]

def scalar(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if v is None:
        return "null"
    return json.dumps(v)  # JSON strings, numbers, lists and maps are valid YAML flow

for key, value in overrides.items():
    if not re.fullmatch(r"[A-Za-z0-9_-]+", key):
        sys.exit("invalid frontmatter key: " + key)
    out, i, found = [], 0, False
    while i < len(head):
        line = head[i]
        if re.match(re.escape(key) + r"\s*:", line):
            found = True
            out.append(key + ": " + scalar(value))
            i += 1
            # drop the old value's continuation lines (indented, or blank inside a block)
            while i < len(head):
                nxt = head[i]
                if nxt.startswith((" ", "\t", "- ")) or nxt == "-":
                    i += 1
                    continue
                if nxt == "":
                    j = i
                    while j < len(head) and head[j] == "":
                        j += 1
                    if j < len(head) and head[j].startswith((" ", "\t", "- ")):
                        i = j
                        continue
                break
            continue
        out.append(line)
        i += 1
    if not found:
        out.append(key + ": " + scalar(value))
    head = out
open(path, "w", encoding="utf-8").write("---\n" + "\n".join(head) + "\n" + rest)
PY
}

# ── File install with local-modification protection ──────────────────────────

# _ic_put SRC DEST — write DEST atomically through a temp file in its directory; mv replaces
# a symlink at DEST instead of writing through it.
_ic_put() {
  local tmp
  tmp="$(mktemp "$(dirname "$2")/.ic-put.XXXXXX")" || ic_die "mktemp failed in $(dirname "$2")"
  # mktemp creates 0600; installed files are ordinary readable files (never executable)
  if ! { cp "$1" "$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "$2"; }; then
    rm -f "$tmp"
    ic_die "could not write $2"
  fi
}

# ic_install_file SRC_REL DST LABEL [OVERRIDES_JSON]
#   SRC_REL is relative to the library root. Sets IC_LAST_STATUS to one of:
#   added, updated, unchanged, modified (conflict, kept), kept-local (accepted).
ic_install_file() {
  local src_rel="$1" dst="$2" label="$3" ov="${4:-}"
  local src="$IC_LIB/$src_rel"
  local rel="${dst#"$IC_TARGET"/}"
  local new="$IC_WORK/new"
  local ov_list='[]' src_hash new_hash cur="" entry="" state="" written="" accepted=""
  local status="" record="" rec_accepted=""

  [[ -f "$src" ]] || ic_die "Source file missing: $src"
  cp "$src" "$new"
  if [[ -n "$ov" ]]; then
    ic_apply_frontmatter "$new" "$ov" || exit 1
    ov_list="$(jq -c 'to_entries | map("\(.key)=\(.value | tojson)")' <<< "$ov")"
  fi
  src_hash="$(ic_hash "$src")"
  new_hash="$(ic_hash "$new")"

  if [[ -f "$IC_MANIFEST" ]]; then
    entry="$(jq -c --arg p "$rel" '.files[$p] // empty' "$IC_MANIFEST")"
  fi
  if [[ -n "$entry" ]]; then
    state="$(jq -r '.state // "installed"' <<< "$entry")"
    written="$(jq -r '.written_sha256 // ""' <<< "$entry")"
    accepted="$(jq -r '.accepted_sha256 // ""' <<< "$entry")"
  fi

  mkdir -p "$(dirname "$dst")"
  [[ -e "$dst" ]] && cur="$(ic_hash "$dst")"

  local conflict=0
  if [[ -L "$dst" ]]; then
    # a symlink is a local arrangement: never write through it (it may point at the
    # library source or outside the target); treat it as locally modified
    conflict=1
  elif [[ ! -e "$dst" ]]; then
    status="added"; record="write"
  elif [[ "$state" == "accepted-local" ]]; then
    if [[ "$cur" == "$new_hash" ]]; then
      # the accepted file now equals upstream again: back to a normal install
      status="unchanged"; record="same"
    elif [[ "$IC_MODE" == "force" ]]; then
      status="updated"; record="write"
    elif [[ "$cur" == "$accepted" || "$IC_MODE" == "accept-local" ]]; then
      status="kept-local"; record="accept"
    else
      conflict=1
    fi
  elif [[ -n "$entry" && "$cur" == "$written" ]]; then
    if [[ "$cur" == "$new_hash" ]]; then status="unchanged"; record="same"; else status="updated"; record="write"; fi
  elif [[ "$cur" == "$new_hash" ]]; then
    status="unchanged"; record="same"
  elif [[ -z "$entry" ]] && { [[ "$cur" == "$src_hash" ]] || ic_historical_match "$src_rel" "$cur"; }; then
    status="updated"; record="write"
  else
    conflict=1
  fi

  if [[ "$conflict" -eq 1 ]]; then
    case "$IC_MODE" in
      force)        status="updated";    record="write" ;;
      accept-local) status="kept-local"; record="accept" ;;
      *)            status="modified";   record="upstream" ;;
    esac
  fi

  case "$record" in
    write)
      _ic_put "$new" "$dst"
      rm -f "$dst.upstream"
      written="$new_hash"; state="installed"
      ;;
    same)
      rm -f "$dst.upstream"
      written="$new_hash"; state="installed"
      ;;
    accept)
      state="accepted-local"; rec_accepted="$cur"
      if [[ "$cur" != "$new_hash" ]]; then
        _ic_put "$new" "$dst.upstream"
        IC_HELD+=("$rel")
      else
        rm -f "$dst.upstream"
      fi
      ;;
    upstream)
      _ic_put "$new" "$dst.upstream"
      IC_CONFLICTS+=("$rel")
      ;;
  esac

  if [[ "$record" != "upstream" ]]; then
    jq -nc --arg p "$rel" --arg i "$IC_INSTALLER" --arg s "$src_rel" --arg sh "$src_hash" \
      --arg w "$written" --arg c "$IC_COMMIT" --argjson o "$ov_list" --arg st "$state" \
      --arg a "$rec_accepted" \
      '{path: $p, installer: $i, source_path: $s, source_sha256: $sh, written_sha256: $w,
        source_commit: $c, overrides: $o, state: $st}
       + (if $a != "" then {accepted_sha256: $a} else {} end)' >> "$IC_ENTRIES"
  fi

  IC_LAST_STATUS="$status"
  if [[ "$IC_QUIET" -eq 0 ]]; then
    printf '==> %-14s  %-9s %s\n' "$label" "$status" "$rel"
  fi
}

# _ic_list_dir SRC_REL_DIR FIND_ARGS... -- EXCLUDED_SUBDIR... — NUL-separated paths relative to
# the skill directory. In a git checkout, only files git would ship (tracked, or untracked and
# not ignored), so a maintainer's ignored local files are never installed; otherwise find.
_ic_list_dir() {
  local src_rel_dir="$1"; shift
  local fargs=() ex=()
  while [[ $# -gt 0 && "$1" != "--" ]]; do fargs+=("$1"); shift; done
  [[ "${1:-}" == "--" ]] && shift
  ex=("$@")
  if [[ "$IC_LIB_GIT" -eq 1 ]]; then
    local p rel skip e
    while IFS= read -r -d '' p; do
      rel="${p#"$src_rel_dir"/}"
      skip=0
      for e in ${ex[@]+"${ex[@]}"}; do [[ "$rel" == "$e"/* ]] && skip=1; done
      [[ "$skip" -eq 0 && -f "$IC_LIB/$p" ]] && printf '%s\0' "$rel"
    done < <(git -C "$IC_LIB" ls-files -z -co --exclude-standard -- "$src_rel_dir" | LC_ALL=C sort -z)
  else
    (cd "$IC_LIB/$src_rel_dir" && find "${fargs[@]}" | LC_ALL=C sort -z)
  fi
}

# ic_install_dir SRC_REL_DIR DST_DIR NAME [EXCLUDED_SUBDIR...]
#   Installs every file of a skill bundle (per-file protection; files the consumer
#   added inside DST_DIR are never touched). SKILL.md gets skillFrontmatter.NAME.
ic_install_dir() {
  local src_rel_dir="$1" dst_dir="$2" name="$3"
  shift 3
  local srcdir="$IC_LIB/$src_rel_dir"
  [[ -f "$srcdir/SKILL.md" ]] || ic_die "Not a skill bundle (no SKILL.md): $srcdir"

  local existed=0 ov f n_mod=0 n_chg=0 n_kept=0
  [[ -d "$dst_dir" ]] && existed=1
  ov="$(ic_config_obj skillFrontmatter "$name")"

  local find_args=(.)
  if [[ $# -gt 0 ]]; then
    find_args+=("(")
    local ex first=1
    for ex in "$@"; do
      [[ "$first" -eq 1 ]] || find_args+=(-o)
      find_args+=(-path "./$ex"); first=0
    done
    find_args+=(")" -prune -o)
  fi
  find_args+=(-type f -print0)

  while IFS= read -r -d '' f; do
    f="${f#./}"
    case "$f" in */__pycache__/*|__pycache__/*|*.pyc|.DS_Store|*/.DS_Store) continue ;; esac
    local o=""
    [[ "$f" == "SKILL.md" ]] && o="$ov"
    IC_QUIET=1 ic_install_file "$src_rel_dir/$f" "$dst_dir/$f" "Skill" "$o"
    case "$IC_LAST_STATUS" in
      modified)       n_mod=$((n_mod + 1)) ;;
      kept-local)     n_kept=$((n_kept + 1)) ;;
      added|updated)  n_chg=$((n_chg + 1)) ;;
    esac
  done < <(_ic_list_dir "$src_rel_dir" "${find_args[@]}" -- "$@")

  local summary
  if [[ "$n_mod" -gt 0 ]]; then
    summary="modified"
  elif [[ "$existed" -eq 0 ]]; then
    summary="added"
  elif [[ "$n_chg" -gt 0 ]]; then
    summary="updated"
  elif [[ "$n_kept" -gt 0 ]]; then
    summary="kept-local"
  else
    summary="unchanged"
  fi
  printf '==> %-14s  %-9s %s\n' "Skill" "$summary" "$name"
}

# ic_finish — merge manifest entries, print the summary, exit 3 on unresolved local edits.
ic_finish() {
  if [[ -s "$IC_ENTRIES" ]]; then
    local base="$IC_WORK/base.json" merged="$IC_WORK/merged.json"
    if [[ -f "$IC_MANIFEST" ]]; then cp "$IC_MANIFEST" "$base"; else printf '{"version":1,"files":{}}' > "$base"; fi
    jq -S --slurpfile e "$IC_ENTRIES" \
      '.version = 1 | .files = ((.files // {}) + ($e | map({key: .path, value: (del(.path))}) | from_entries))' \
      "$base" > "$merged" || ic_die "could not update the manifest"
    if [[ ! -f "$IC_MANIFEST" ]] || ! cmp -s "$merged" "$IC_MANIFEST"; then
      _IC_TMP_SETTINGS="$(mktemp "$IC_TARGET/.claude/.toolkit-manifest.json.XXXXXX")" || ic_die "mktemp failed"
      cp "$merged" "$_IC_TMP_SETTINGS" || ic_die "could not write the manifest"
      mv "$_IC_TMP_SETTINGS" "$IC_MANIFEST" || ic_die "could not write the manifest"
      _IC_TMP_SETTINGS=""
    fi
  fi

  local f
  if [[ ${#IC_HELD[@]} -gt 0 ]]; then
    printf '\n==> Kept accepted local edits (upstream version written beside each as <file>.upstream):\n'
    for f in "${IC_HELD[@]}"; do printf '      %s\n' "$f"; done
  fi
  if [[ ${#IC_CONFLICTS[@]} -gt 0 ]]; then
    printf '\nLOCALLY MODIFIED — not overwritten (upstream version written beside each as <file>.upstream):\n' >&2
    for f in "${IC_CONFLICTS[@]}"; do printf '      %s\n' "$f" >&2; done
    if [[ "$IC_LIB_GIT" -eq 0 ]]; then
      printf 'This library copy has no git history, so an old unedited copy also shows here;\n' >&2
      printf 'for files you never edited, --force is the right flag.\n' >&2
    fi
    printf 'Merge what you need from the .upstream files, then re-run with:\n' >&2
    printf '  --accept-local  keep your versions (recorded; future upgrades keep them too)\n' >&2
    printf '  --force         overwrite them with the upstream versions\n' >&2
    exit 3
  fi
  return 0
}

# ── Settings and hooks ────────────────────────────────────────────────────────

# ic_settings_files — the settings files that exist in the target, shared first.
ic_settings_files() {
  local f
  for f in "$IC_TARGET/.claude/settings.json" "$IC_TARGET/.claude/settings.local.json"; do
    [[ -f "$f" ]] && printf '%s\n' "$f"
  done
  return 0
}

# ic_settings_ensure FILE — create as {} if absent; fail on invalid JSON.
ic_settings_ensure() {
  local f="$1"
  if [[ ! -f "$f" ]]; then
    printf '{}' > "$f"
    printf '==> %s: created\n' "$(basename "$f")"
  elif ! jq empty "$f" >/dev/null 2>&1; then
    printf 'ERROR: %s is not valid JSON.\n' "$f" >&2
    printf '       Fix or remove the file before re-running.\n' >&2
    exit 1
  fi
}

ic_hook_present() {
  local marker="$1" f
  while IFS= read -r f; do
    jq -e --arg m "$marker" \
      '[.. | objects | .command? // empty | select(type == "string" and contains($m))] | length > 0' \
      "$f" >/dev/null 2>&1 && return 0
  done < <(ic_settings_files)
  return 1
}

_ic_unmarked_in() {
  local f="$1" script_name="$2" marker="$3" keep="${4:-}"
  jq -e --arg s "$script_name" --arg m "$marker" --arg k "$keep" \
    '[.. | objects | .command? // empty
      | select(type == "string" and contains($s) and (contains($m) | not)
               and (($k != "") and contains($k) | not))] | length > 0' \
    "$f" >/dev/null 2>&1
}

_ic_assert_hook_shape() {
  local f="$1" event="$2"
  if ! jq -e '(.hooks // {}) | type == "object"' "$f" >/dev/null 2>&1; then
    printf 'ERROR: %s has a ".hooks" key that is not an object.\n' "$f" >&2
    printf '       Repair it (or remove the key) before re-running.\n' >&2
    exit 1
  fi
  if ! jq -e --arg e "$event" '(.hooks[$e] // []) | type == "array"' "$f" >/dev/null 2>&1; then
    printf 'ERROR: %s has ".hooks.%s" set to a %s; an array is required.\n' \
      "$f" "$event" \
      "$(jq -r --arg e "$event" '.hooks[$e] | type' "$f" 2>/dev/null || echo 'value of unexpected type')" >&2
    printf '       Repair it (or remove the key) before re-running.\n' >&2
    exit 1
  fi
}

_ic_jq_inplace() {
  local f="$1"; shift
  _IC_TMP_SETTINGS="$(mktemp "$(dirname "$f")/$(basename "$f").XXXXXX")" || ic_die "mktemp failed"
  if jq "$@" "$f" > "$_IC_TMP_SETTINGS"; then
    mv "$_IC_TMP_SETTINGS" "$f"
    _IC_TMP_SETTINGS=""
  else
    rm -f "$_IC_TMP_SETTINGS"; _IC_TMP_SETTINGS=""
    ic_die "jq failed while editing $f"
  fi
}

# ic_merge_hook MARKER EVENT MATCHER CMD TIMEOUT STATUS_MSG SCRIPT_NAME LABEL [KEEP] [EXTRA_JSON]
#   EXTRA_JSON (optional) is merged into the hook object, for example {"onFailure":"block"}.
#   First, in BOTH settings files, every entry whose command contains SCRIPT_NAME
#   but not MARKER (hand-wired, or an older marker version) is removed, so a legacy
#   entry never stays active beside the current one. Then, if MARKER is present
#   in either file, nothing is added; otherwise the hook is added to the file a
#   legacy entry was removed from, else to settings.json. A run with nothing to
#   change rewrites no file. STATUS_MSG may be empty (no statusMessage is written).
#   SCRIPT_NAME should be specific (for example "defensive-protocol/hooks/x.sh"):
#   it is a substring match. KEEP (optional) is a substring that exempts an entry from
#   the sweep: a second registration of the same script under its own marker.
ic_merge_hook() {
  local marker="$1" event="$2" matcher="$3" cmd="$4" timeout="$5" status_msg="$6" script_name="$7" label="$8"
  local keep="${9:-}" extra="${10:-}"
  [[ -n "$extra" ]] || extra='{}'
  local dest="$IC_TARGET/.claude/settings.json" f migrated=0

  while IFS= read -r f; do
    if _ic_unmarked_in "$f" "$script_name" "$marker" "$keep"; then
      _ic_jq_inplace "$f" --arg s "$script_name" --arg m "$marker" --arg k "$keep" '
        if .hooks then
          .hooks |= with_entries(
            .value |= [ .[]
              | .hooks = ((.hooks // [])
                          | map(select(((.command // "")
                                        | (contains($s) and (contains($m) | not)
                                           and (($k != "") and contains($k) | not))) | not)))
              | select((.hooks | length) > 0) ]
          )
        else . end'
      dest="$f"; migrated=1
    fi
  done < <(ic_settings_files)

  if ic_hook_present "$marker"; then
    if [[ "$migrated" -eq 1 ]]; then
      printf '==> Hook  already installed: %s (removed a legacy entry)\n' "$label"
    else
      printf '==> Hook  already installed: %s\n' "$label"
    fi
    return
  fi

  _ic_assert_hook_shape "$dest" "$event"
  _ic_jq_inplace "$dest" --arg event "$event" --arg matcher "$matcher" --arg cmd "$cmd" \
     --argjson timeout "$timeout" --arg msg "$status_msg" --argjson extra "$extra" '
    .hooks          = (.hooks // {}) |
    .hooks[$event]  = (.hooks[$event] // []) |
    .hooks[$event] += [{ matcher: $matcher,
                         hooks: [{ type: "command", command: $cmd, timeout: $timeout }
                                 + (if $msg != "" then {statusMessage: $msg} else {} end)
                                 + $extra] }]'

  if [[ "$migrated" -eq 1 ]]; then
    printf '==> Hook  migrated: %s (%s)\n' "$label" "$(basename "$dest")"
  else
    printf '==> Hook  added: %s\n' "$label"
  fi
}
