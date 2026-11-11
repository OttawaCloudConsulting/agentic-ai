#!/usr/bin/env bats
# tests/installer-common.bats — install manifest, local-edit protection, config,
# frontmatter overrides and settings idempotency (scripts/lib/install-common.sh).
# Run: bats tests/installer-common.bats  (from project root)
# Requires: bats-core, jq, node, python3, git

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
TK="$REPO/scripts/claude-toolkit/install.sh"
DP="$REPO/scripts/defensive-protocol/install.sh"

setup() {
  TARGET="$(mktemp -d)"
  WORK="$(mktemp -d)"
}

teardown() {
  rm -rf "$TARGET" "$WORK"
}

manifest() { printf '%s' "$TARGET/.claude/.toolkit-manifest.json"; }

# A non-git copy of the library, so a test can change an "upstream" file.
make_lib() {
  LIB="$WORK/lib"
  mkdir -p "$LIB/scripts" "$LIB/skills"
  cp -R "$REPO/scripts/lib" "$REPO/scripts/claude-toolkit" "$REPO/scripts/defensive-protocol" "$LIB/scripts/"
  cp -R "$REPO/rules" "$LIB/rules"
  cp -R "$REPO/subagents" "$LIB/subagents"
  local s
  for s in project architecture-doc research narrative; do cp -R "$REPO/skills/$s" "$LIB/skills/$s"; done
}

# ── Manifest and idempotency ──────────────────────────────────────────────────

@test "fresh install writes a manifest entry per installed file" {
  bash "$TK" "$TARGET"
  [ -f "$(manifest)" ]
  jq -e '.version == 1' "$(manifest)" >/dev/null
  jq -e '.files[".claude/scripts/gcommit"] | .installer == "claude-toolkit" and .state == "installed"
         and (.written_sha256 | length) == 64 and .source_path == "scripts/claude-toolkit/gcommit"' \
    "$(manifest)" >/dev/null
  jq -e '.files[".claude/skills/build/SKILL.md"]' "$(manifest)" >/dev/null
  [ -f "$TARGET/.claude/toolkit.config.json" ]
}

@test "second run changes nothing in the target tree" {
  bash "$TK" "$TARGET"
  bash "$DP" "$TARGET"
  cp -R "$TARGET" "$WORK/snap"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 0 ]
  run bash "$DP" "$TARGET"
  [ "$status" -eq 0 ]
  diff -r "$WORK/snap" "$TARGET"
}

@test "both installers share one manifest without clobbering entries" {
  bash "$TK" "$TARGET"
  bash "$DP" "$TARGET"
  jq -e '.files[".claude/scripts/gcommit"].installer == "claude-toolkit"' "$(manifest)" >/dev/null
  jq -e '.files[".claude/rules/defensive-protocol-v2-anti-slop.md"].installer == "defensive-protocol"' "$(manifest)" >/dev/null
}

@test "an existing toolkit.config.json is never overwritten" {
  mkdir -p "$TARGET/.claude"
  printf '{"hardBlock":{"protectedPaths":["x/**"]}}\n' > "$TARGET/.claude/toolkit.config.json"
  bash "$TK" "$TARGET"
  [ "$(jq -r '.hardBlock.protectedPaths[0]' "$TARGET/.claude/toolkit.config.json")" = "x/**" ]
}

@test "a malformed toolkit.config.json stops the install" {
  mkdir -p "$TARGET/.claude"
  printf '{ nope' > "$TARGET/.claude/toolkit.config.json"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 1 ]
  [[ "$output" == *"toolkit.config.json"* ]]
}

# ── Local-edit protection ─────────────────────────────────────────────────────

@test "a locally edited hook survives reinstall: .upstream written, exit 3" {
  bash "$TK" "$TARGET"
  printf '// local edit\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 3 ]
  [[ "$output" == *"LOCALLY MODIFIED"* ]]
  grep -q '// local edit' "$TARGET/.claude/hooks/lint-md-on-edit.js"
  cmp -s "$REPO/scripts/claude-toolkit/hooks/lint-md-on-edit.js" "$TARGET/.claude/hooks/lint-md-on-edit.js.upstream"
}

@test "--accept-local keeps the edit and exits 0; later plain runs keep it too" {
  bash "$TK" "$TARGET"
  printf '// local edit\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  run bash "$TK" --accept-local "$TARGET"
  [ "$status" -eq 0 ]
  jq -e '.files[".claude/hooks/lint-md-on-edit.js"].state == "accepted-local"' "$(manifest)" >/dev/null
  run bash "$TK" "$TARGET"
  [ "$status" -eq 0 ]
  grep -q '// local edit' "$TARGET/.claude/hooks/lint-md-on-edit.js"
}

@test "--force overwrites a local edit and clears .upstream" {
  bash "$TK" "$TARGET"
  printf '// local edit\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 3 ]
  run bash "$TK" --force "$TARGET"
  [ "$status" -eq 0 ]
  cmp -s "$REPO/scripts/claude-toolkit/hooks/lint-md-on-edit.js" "$TARGET/.claude/hooks/lint-md-on-edit.js"
  [ ! -e "$TARGET/.claude/hooks/lint-md-on-edit.js.upstream" ]
  jq -e '.files[".claude/hooks/lint-md-on-edit.js"].state == "installed"' "$(manifest)" >/dev/null
}

@test "accepted-local: an upstream change keeps the edit and refreshes .upstream" {
  make_lib
  bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  printf '// local edit\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  bash "$LIB/scripts/claude-toolkit/install.sh" --accept-local "$TARGET"
  printf '// upstream change\n' >> "$LIB/scripts/claude-toolkit/hooks/lint-md-on-edit.js"
  run bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  [ "$status" -eq 0 ]
  grep -q '// local edit' "$TARGET/.claude/hooks/lint-md-on-edit.js"
  ! grep -q '// upstream change' "$TARGET/.claude/hooks/lint-md-on-edit.js"
  grep -q '// upstream change' "$TARGET/.claude/hooks/lint-md-on-edit.js.upstream"
}

@test "accepted-local: a further edit needs --accept-local again" {
  bash "$TK" "$TARGET"
  printf '// edit 1\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  bash "$TK" --accept-local "$TARGET"
  printf '// edit 2\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 3 ]
}

@test "accepted-local: a file brought back to upstream returns to installed" {
  bash "$TK" "$TARGET"
  cp "$TARGET/.claude/hooks/lint-md-on-edit.js" "$WORK/orig"
  printf '// local edit\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  bash "$TK" --accept-local "$TARGET"
  cp "$WORK/orig" "$TARGET/.claude/hooks/lint-md-on-edit.js"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 0 ]
  [ ! -e "$TARGET/.claude/hooks/lint-md-on-edit.js.upstream" ]
  jq -e '.files[".claude/hooks/lint-md-on-edit.js"].state == "installed"' "$(manifest)" >/dev/null
}

@test "an untouched file is updated when upstream changes" {
  make_lib
  bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  printf '// upstream change\n' >> "$LIB/scripts/claude-toolkit/hooks/lint-md-on-edit.js"
  run bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  [ "$status" -eq 0 ]
  [[ "$output" == *"updated   .claude/hooks/lint-md-on-edit.js"* ]]
  grep -q '// upstream change' "$TARGET/.claude/hooks/lint-md-on-edit.js"
}

@test "a locally edited skill file is kept; consumer-added skill files are untouched" {
  bash "$TK" "$TARGET"
  printf '\nlocal\n' >> "$TARGET/.claude/skills/build/SKILL.md"
  printf 'mine\n' > "$TARGET/.claude/skills/build/NOTES.md"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 3 ]
  [[ "$output" == *"modified  build"* ]]
  [ -f "$TARGET/.claude/skills/build/SKILL.md.upstream" ]
  [ "$(cat "$TARGET/.claude/skills/build/NOTES.md")" = "mine" ]
}

@test "dp2 installer protects a locally edited rule" {
  bash "$DP" "$TARGET"
  printf '\nlocal rule edit\n' >> "$TARGET/.claude/rules/defensive-protocol-v2-anti-slop.md"
  run bash "$DP" "$TARGET"
  [ "$status" -eq 3 ]
  grep -q 'local rule edit' "$TARGET/.claude/rules/defensive-protocol-v2-anti-slop.md"
  # .upstream never ends in .md, so it can never load as a rule
  [ -f "$TARGET/.claude/rules/defensive-protocol-v2-anti-slop.md.upstream" ]
}

# ── First run without a manifest ──────────────────────────────────────────────

@test "first run: a file equal to an older upstream version is updated" {
  # Find any installed skill file with a committed version that differs from the
  # working tree, plant that old version in the target, and expect an update.
  local src="" old="" sha f
  while IFS= read -r f; do
    while IFS= read -r sha; do
      git -C "$REPO" show "$sha:$f" > "$WORK/old" 2>/dev/null || continue
      if ! cmp -s "$WORK/old" "$REPO/$f"; then src="$f"; old="$sha"; break 2; fi
    done < <(git -C "$REPO" log --format=%H -- "$f")
  done < <(git -C "$REPO" ls-files skills/project/build)
  [ -n "$src" ] || skip "no older differing version in history"
  local dst="$TARGET/.claude/skills/build/${src#skills/project/build/}"
  mkdir -p "$(dirname "$dst")"
  git -C "$REPO" show "$old:$src" > "$dst"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 0 ]
  cmp -s "$REPO/$src" "$dst"
}

@test "first run: an unknown edit is kept and reported" {
  mkdir -p "$TARGET/.claude/scripts"
  printf '#!/usr/bin/env bash\necho hand-rolled\n' > "$TARGET/.claude/scripts/gcommit"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 3 ]
  grep -q 'hand-rolled' "$TARGET/.claude/scripts/gcommit"
  [ -f "$TARGET/.claude/scripts/gcommit.upstream" ]
}

@test "first run from a non-git library: only an exact match counts as unmodified" {
  make_lib
  mkdir -p "$TARGET/.claude/hooks"
  cp "$LIB/scripts/claude-toolkit/hooks/lint-md-on-edit.js" "$TARGET/.claude/hooks/"
  printf '// old\n' > "$TARGET/.claude/hooks/block-heredoc-commit.js"
  run bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  [ "$status" -eq 3 ]
  jq -e '.files[".claude/hooks/lint-md-on-edit.js"].source_commit == "unknown"' "$(manifest)" >/dev/null
  grep -q '// old' "$TARGET/.claude/hooks/block-heredoc-commit.js"
}

# ── Frontmatter overrides ─────────────────────────────────────────────────────

@test "a skill frontmatter override is applied, recorded, and stable on re-run" {
  mkdir -p "$TARGET/.claude"
  # the shipped value is true; override it to false so the assertion proves application
  grep -q '^disable-model-invocation: true$' "$REPO/skills/project/build/SKILL.md"
  printf '{"skillFrontmatter":{"build":{"disable-model-invocation":false}}}\n' > "$TARGET/.claude/toolkit.config.json"
  bash "$TK" "$TARGET"
  local skill="$TARGET/.claude/skills/build/SKILL.md"
  [ "$(grep -c '^disable-model-invocation:' "$skill")" -eq 1 ]
  grep -q '^disable-model-invocation: false$' "$skill"
  # the rest of the frontmatter survives
  grep -q '^name: build$' "$skill"
  jq -e '.files[".claude/skills/build/SKILL.md"].overrides == ["disable-model-invocation=false"]' "$(manifest)" >/dev/null
  run bash "$TK" "$TARGET"
  [ "$status" -eq 0 ]
  [[ "$output" == *"unchanged build"* ]]
}

@test "an override replaces a multi-line frontmatter value" {
  mkdir -p "$TARGET/.claude"
  printf '{"skillFrontmatter":{"build":{"description":"short"}}}\n' > "$TARGET/.claude/toolkit.config.json"
  bash "$TK" "$TARGET"
  local skill="$TARGET/.claude/skills/build/SKILL.md"
  grep -q '^description: "short"$' "$skill"
  # the frontmatter still closes and the body follows
  [ "$(grep -c '^---$' "$skill")" -ge 2 ]
}

@test "an override replaces a zero-indent block list without leaving its items behind" {
  make_lib
  python3 -I - "$LIB/skills/project/build/SKILL.md" <<'PY'
import sys
p = sys.argv[1]
t = open(p).read()
t = t.replace("---\n", "---\nallowed-tools:\n- Read\n- Grep\n", 1)
open(p, "w").write(t)
PY
  mkdir -p "$TARGET/.claude"
  printf '{"skillFrontmatter":{"build":{"allowed-tools":["Bash"]}}}\n' > "$TARGET/.claude/toolkit.config.json"
  bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  local skill="$TARGET/.claude/skills/build/SKILL.md"
  grep -q '^allowed-tools: \["Bash"\]$' "$skill"
  ! grep -q '^- Read$' "$skill"
  ! grep -q '^- Grep$' "$skill"
  grep -q '^name: build$' "$skill"
}

# ── Settings idempotency ──────────────────────────────────────────────────────

@test "a hook already in settings.local.json is not added to settings.json" {
  mkdir -p "$TARGET/.claude"
  jq -n '{hooks:{PreToolUse:[{matcher:"Bash",hooks:[{type:"command",
          command:"# cc-toolkit-heredoc-block v1\nnode \"$CLAUDE_PROJECT_DIR/.claude/hooks/block-heredoc-commit.js\""}]}]}}' \
    > "$TARGET/.claude/settings.local.json"
  bash "$TK" "$TARGET"
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("cc-toolkit-heredoc-block"))] | length' \
        "$TARGET/.claude/settings.json")" -eq 0 ]
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("cc-toolkit-heredoc-block"))] | length' \
        "$TARGET/.claude/settings.local.json")" -eq 1 ]
}

@test "an unmarked hook in settings.local.json is migrated there, not duplicated" {
  mkdir -p "$TARGET/.claude"
  jq -n '{hooks:{PostToolUse:[{matcher:"Edit|Write",hooks:[{type:"command",
          command:"node /abs/path/.claude/hooks/lint-md-on-edit.js"}]}]}}' \
    > "$TARGET/.claude/settings.local.json"
  bash "$TK" "$TARGET"
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("lint-md-on-edit.js"))] | length' \
        "$TARGET/.claude/settings.local.json")" -eq 1 ]
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("lint-md-on-edit.js"))] | length' \
        "$TARGET/.claude/settings.json")" -eq 0 ]
  jq -e '[.. | objects | .command? // empty | select(type=="string" and contains("cc-toolkit-lint-md v1"))] | length == 1' \
    "$TARGET/.claude/settings.local.json" >/dev/null
}

@test "dp2: a v1 relative-path entry is migrated to one v2 CLAUDE_PROJECT_DIR entry" {
  mkdir -p "$TARGET/.claude"
  jq -n '{hooks:{PreToolUse:[{matcher:"Bash",hooks:[{type:"command",timeout:5,
          command:"# dp2-chmod-block v1\nbash scripts/defensive-protocol/hooks/chmod-block.sh"}]}]}}' \
    > "$TARGET/.claude/settings.json"
  bash "$DP" "$TARGET"
  local s="$TARGET/.claude/settings.json"
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("chmod-block.sh"))] | length' "$s")" -eq 1 ]
  jq -e '[.. | objects | .command? // empty
          | select(type=="string" and contains("# dp2-chmod-block v2")
                   and contains("bash \"$CLAUDE_PROJECT_DIR/scripts/defensive-protocol/hooks/chmod-block.sh\""))]
         | length == 1' "$s" >/dev/null
}

@test "dp2: an absolute-path hand-wired entry is migrated" {
  mkdir -p "$TARGET/.claude"
  jq -n '{hooks:{PreToolUse:[{matcher:"Bash",hooks:[{type:"command",
          command:"bash /abs/ws/scripts/defensive-protocol/hooks/high-risk-gate.sh"}]}]}}' \
    > "$TARGET/.claude/settings.json"
  bash "$DP" "$TARGET"
  local s="$TARGET/.claude/settings.json"
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("high-risk-gate.sh"))] | length' "$s")" -eq 1 ]
  ! grep -q '/abs/ws/' "$s"
}

@test "dp2: an unrelated hook with the same script basename survives" {
  mkdir -p "$TARGET/.claude"
  jq -n '{hooks:{PreToolUse:[{matcher:"Edit",hooks:[{type:"command",
          command:"bash /other-product/hooks/pre-write.sh"}]}]}}' \
    > "$TARGET/.claude/settings.json"
  bash "$DP" "$TARGET"
  grep -q '/other-product/hooks/pre-write.sh' "$TARGET/.claude/settings.json"
}

@test "dp2: v2 in settings.json and v1 in settings.local.json leave one entry in total" {
  bash "$DP" "$TARGET"
  jq -n '{hooks:{PreToolUse:[{matcher:"Bash",hooks:[{type:"command",
          command:"# dp2-chmod-block v1\nbash scripts/defensive-protocol/hooks/chmod-block.sh"}]}]}}' \
    > "$TARGET/.claude/settings.local.json"
  bash "$DP" "$TARGET"
  local n
  n=$(cat "$TARGET/.claude/settings.json" "$TARGET/.claude/settings.local.json" \
      | jq -s '[.[] | .. | objects | .command? // empty | select(type=="string" and contains("chmod-block.sh"))] | length')
  [ "$n" -eq 1 ]
}

@test "dp2: every hook command is anchored at CLAUDE_PROJECT_DIR" {
  bash "$DP" "$TARGET"
  local s="$TARGET/.claude/settings.json"
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("defensive-protocol/hooks/"))] | length' "$s")" -eq 7 ]
  [ "$(jq '[.. | objects | .command? // empty | select(type=="string" and contains("defensive-protocol/hooks/")
           and (contains("\"$CLAUDE_PROJECT_DIR/scripts/defensive-protocol/hooks/") | not))] | length' "$s")" -eq 0 ]
}

# ── Bundle copied out on its own ──────────────────────────────────────────────

@test "a copy of scripts/claude-toolkit taken on its own refuses to install" {
  cp -R "$REPO/scripts/claude-toolkit" "$WORK/claude-toolkit"
  run bash "$WORK/claude-toolkit/install.sh" "$TARGET"
  [ "$status" -eq 1 ]
  [[ "$output" == *"full checkout of the library"* ]]
  [ ! -d "$TARGET/.claude/scripts" ]
}

@test "a symlinked target file is never written through (library source stays intact)" {
  make_lib
  mkdir -p "$TARGET/.claude/skills/build"
  printf '{"skillFrontmatter":{"build":{"disable-model-invocation":false}}}' > "$TARGET/.claude/toolkit.config.json"
  ln -s "$LIB/skills/project/build/SKILL.md" "$TARGET/.claude/skills/build/SKILL.md"
  cp "$LIB/skills/project/build/SKILL.md" "$WORK/orig"
  run bash "$LIB/scripts/claude-toolkit/install.sh" "$TARGET"
  [ "$status" -eq 3 ]
  cmp -s "$WORK/orig" "$LIB/skills/project/build/SKILL.md"
  [ -L "$TARGET/.claude/skills/build/SKILL.md" ]
  [ -f "$TARGET/.claude/skills/build/SKILL.md.upstream" ] && [ ! -L "$TARGET/.claude/skills/build/SKILL.md.upstream" ]
}

@test "a symlink at <file>.upstream is replaced, not written through" {
  bash "$TK" "$TARGET"
  printf '// edit\n' >> "$TARGET/.claude/hooks/lint-md-on-edit.js"
  printf 'outside\n' > "$WORK/outside"
  ln -s "$WORK/outside" "$TARGET/.claude/hooks/lint-md-on-edit.js.upstream"
  run bash "$TK" "$TARGET"
  [ "$status" -eq 3 ]
  [ "$(cat "$WORK/outside")" = "outside" ]
  [ ! -L "$TARGET/.claude/hooks/lint-md-on-edit.js.upstream" ]
}

@test "a gitignored file inside a skill is never installed" {
  local cfg="$REPO/skills/narrative/scripts/repo_config.json"
  [ ! -e "$cfg" ] || skip "a maintainer repo_config.json exists; not touching it"
  git -C "$REPO" check-ignore -q "$cfg" || skip "repo_config.json is not gitignored"
  printf '{"mode":"subdirs"}\n' > "$cfg"
  run bash "$TK" --with narrative-hook "$TARGET"
  rm -f "$cfg"
  [ "$status" -eq 0 ]
  [ -f "$TARGET/.claude/skills/narrative/scripts/check_narrative.py" ]
  [ ! -e "$TARGET/.claude/skills/narrative/scripts/repo_config.json" ]
}

@test "installed files are group- and world-readable and not executable" {
  bash "$TK" "$TARGET" >/dev/null
  bash "$DP" "$TARGET" >/dev/null
  local f bad=0
  while IFS= read -r -d '' f; do
    [[ "$f" == *.toolkit-manifest.json || "$f" == */settings*.json ]] && continue
    if [[ "$(stat -c %a "$f" 2>/dev/null || stat -f %Lp "$f")" != 644 ]]; then echo "mode: $f" >&2; bad=1; fi
  done < <(find "$TARGET/.claude/scripts" "$TARGET/.claude/hooks" "$TARGET/.claude/skills" "$TARGET/.claude/agents" \
             "$TARGET/.claude/rules" "$TARGET/scripts/defensive-protocol" -type f -print0)
  [ "$bad" -eq 0 ]
}
