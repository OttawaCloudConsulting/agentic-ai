#!/usr/bin/env bats
# tests/drift.bats — scripts/claude-toolkit/drift.sh classification and layout flags.
# Run: bats tests/drift.bats  (from project root)
# Requires: bats-core, jq, node, git

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
DRIFT="$REPO/scripts/claude-toolkit/drift.sh"
TK="$REPO/scripts/claude-toolkit/install.sh"

setup() {
  WS="$(mktemp -d)"
  WORK="$(mktemp -d)"
  bash "$TK" "$WS" >/dev/null
}

teardown() {
  rm -rf "$WS" "$WORK"
}

@test "a fresh install is all current and exits 0" {
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 0 ]
  [[ "$output" == *"stale=0 modified=0"* ]]
  [[ "$output" == *"flagged=0"* ]]
}

@test "the workspace's own files are unknown and never fail the report" {
  mkdir -p "$WS/.claude/skills/mine" "$WS/.claude/rules"
  printf -- '---\nname: mine\n---\nbody\n' > "$WS/.claude/skills/mine/SKILL.md"
  printf 'project rule\n' > "$WS/.claude/rules/team.local.md"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 0 ]
  [[ "$output" == *"unknown         .claude/skills/mine/SKILL.md"* ]]
  [[ "$output" == *"unknown         .claude/rules/team.local.md"* ]]
}

@test "a local edit is modified and fails the report" {
  printf '# edit\n' >> "$WS/.claude/scripts/gcommit"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"modified        .claude/scripts/gcommit"* ]]
}

@test "an accepted local edit is reported but does not fail" {
  printf '# edit\n' >> "$WS/.claude/scripts/gcommit"
  bash "$TK" --accept-local "$WS" >/dev/null
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 0 ]
  [[ "$output" == *"accepted-local  .claude/scripts/gcommit"* ]]
}

@test "an accepted file edited again is modified and fails" {
  printf '# edit 1\n' >> "$WS/.claude/scripts/gcommit"
  bash "$TK" --accept-local "$WS" >/dev/null
  printf '# edit 2\n' >> "$WS/.claude/scripts/gcommit"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"modified        .claude/scripts/gcommit  (edited again after --accept-local)"* ]]
}

@test "with a manifest entry, an old upstream version planted locally is modified, not stale" {
  local src="" old="" sha f
  while IFS= read -r f; do
    while IFS= read -r sha; do
      git -C "$REPO" show "$sha:$f" > "$WORK/old" 2>/dev/null || continue
      if ! cmp -s "$WORK/old" "$REPO/$f"; then src="$f"; old="$sha"; break 2; fi
    done < <(git -C "$REPO" log --format=%H -- "$f")
  done < <(git -C "$REPO" ls-files skills/project/build)
  [ -n "$src" ] || skip "no older differing version in history"
  git -C "$REPO" show "$old:$src" > "$WS/.claude/skills/build/${src#skills/project/build/}"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"modified        .claude/skills/build/${src#skills/project/build/}"* ]]
}

@test "a file equal to an older committed version is stale, naming the commit" {
  local src="" old="" sha f
  while IFS= read -r f; do
    while IFS= read -r sha; do
      git -C "$REPO" show "$sha:$f" > "$WORK/old" 2>/dev/null || continue
      if ! cmp -s "$WORK/old" "$REPO/$f"; then src="$f"; old="$sha"; break 2; fi
    done < <(git -C "$REPO" log --format=%H -- "$f")
  done < <(git -C "$REPO" ls-files skills/project/build)
  [ -n "$src" ] || skip "no older differing version in history"
  # remove the manifest so drift falls back to history, as for a hand-copied install
  rm -f "$WS/.claude/.toolkit-manifest.json"
  git -C "$REPO" show "$old:$src" > "$WS/.claude/skills/build/${src#skills/project/build/}"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"stale           .claude/skills/build/${src#skills/project/build/}  (matches $(git -C "$REPO" log -1 --format=%h "$old")"* ]]
}

@test "a nested SKILL.md is flagged" {
  mkdir -p "$WS/.claude/skills/project/milestone"
  cp "$REPO/skills/project/milestone/SKILL.md" "$WS/.claude/skills/project/milestone/SKILL.md"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"nested-skill    .claude/skills/project/milestone/SKILL.md"* ]]
}

@test "a backup rule is flagged" {
  mkdir -p "$WS/.claude/rules"
  printf 'old\n' > "$WS/.claude/rules/agent-delegation.original.md"
  printf 'old\n' > "$WS/.claude/rules/x.bak.md"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"rule-backup     .claude/rules/agent-delegation.original.md"* ]]
  [[ "$output" == *"rule-backup     .claude/rules/x.bak.md"* ]]
}

@test "a skill whose frontmatter name differs from its directory is flagged" {
  mkdir -p "$WS/.claude/skills/d3-viz"
  printf -- '---\nname: d3js-visualization\n---\nbody\n' > "$WS/.claude/skills/d3-viz/SKILL.md"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"name-mismatch   .claude/skills/d3-viz/SKILL.md  (frontmatter name 'd3js-visualization')"* ]]
}

@test "the report never writes to the workspace" {
  printf '# edit\n' >> "$WS/.claude/scripts/gcommit"
  cp -R "$WS" "$WORK/snap"
  bash "$DRIFT" "$WS" >/dev/null || true
  diff -r "$WORK/snap" "$WS"
}

@test "usage errors exit 2" {
  run bash "$DRIFT"
  [ "$status" -eq 2 ]
  run bash "$DRIFT" "$WORK/missing"
  [ "$status" -eq 2 ]
}

@test "parity with the installer: a changed frontmatter override is stale until reinstalled" {
  printf '{"skillFrontmatter":{"build":{"disable-model-invocation":false}}}' > "$WS/.claude/toolkit.config.json"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 1 ]
  [[ "$output" == *"stale           .claude/skills/build/SKILL.md  (source or configured overrides changed since install)"* ]]
  bash "$TK" "$WS" >/dev/null
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 0 ]
}

@test "parity with the installer: a hand-applied override equal to the configured one is current" {
  printf '{"skillFrontmatter":{"build":{"disable-model-invocation":false}}}' > "$WS/.claude/toolkit.config.json"
  sed -i 's/^disable-model-invocation: true$/disable-model-invocation: false/' "$WS/.claude/skills/build/SKILL.md"
  run bash "$DRIFT" "$WS"
  [ "$status" -eq 0 ]
  # and the installer agrees: nothing to update, nothing kept
  run bash "$TK" "$WS"
  [ "$status" -eq 0 ]
  [[ "$output" == *"unchanged build"* ]]
}
