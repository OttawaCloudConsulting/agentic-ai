#!/usr/bin/env bats
# tests/installer-deny.bats — deny baseline merge and optional hooks of the
# defensive-protocol installer.
# Run: bats tests/installer-deny.bats  (from project root)
# Requires: bats-core, jq, python3

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
DP="$REPO/scripts/defensive-protocol/install.sh"
BASE="$REPO/scripts/defensive-protocol/settings/deny-baseline.json"

setup() { TARGET="$(mktemp -d)"; }
teardown() { rm -rf "$TARGET"; }

denies() { jq '.permissions.deny // [] | length' "$1"; }
has_deny() { jq -e --arg r "$2" '(.permissions.deny // []) | index($r) != null' "$1" >/dev/null; }

@test "a plain install writes the core set to settings.local.json only" {
  bash "$DP" "$TARGET"
  [ "$(denies "$TARGET/.claude/settings.local.json")" -eq "$(jq '.sets.core | length' "$BASE")" ]
  has_deny "$TARGET/.claude/settings.local.json" "Bash(git push --force*)"
  [ "$(denies "$TARGET/.claude/settings.json")" -eq 0 ]
}

@test "--deny none writes no deny rules" {
  bash "$DP" --deny none "$TARGET"
  [ ! -f "$TARGET/.claude/settings.local.json" ] || [ "$(denies "$TARGET/.claude/settings.local.json")" -eq 0 ]
}

@test "--deny core,iac writes both sets" {
  bash "$DP" --deny core,iac "$TARGET"
  [ "$(denies "$TARGET/.claude/settings.local.json")" -eq "$(jq '[.sets.core[], .sets.iac[]] | unique | length' "$BASE")" ]
  has_deny "$TARGET/.claude/settings.local.json" "Bash(terragrunt state rm*)"
}

@test "--deny-target shared writes the sets to settings.json" {
  bash "$DP" --deny core --deny-target shared "$TARGET"
  has_deny "$TARGET/.claude/settings.json" "Bash(codex review --uncommitted*)"
  [ ! -f "$TARGET/.claude/settings.local.json" ] || [ "$(denies "$TARGET/.claude/settings.local.json")" -eq 0 ]
}

@test "an unknown set fails the install" {
  run bash "$DP" --deny core,nope "$TARGET"
  [ "$status" -eq 1 ]
  [[ "$output" == *"unknown set"* ]]
}

@test "a reinstall is a no-op and a removed deny stays removed until --force" {
  bash "$DP" "$TARGET"
  local f="$TARGET/.claude/settings.local.json"
  cp "$f" "$TARGET/snap.json"
  bash "$DP" "$TARGET"
  cmp -s "$f" "$TARGET/snap.json"
  jq '.permissions.deny -= ["Bash(git add .)"]' "$f" > "$TARGET/x" && mv "$TARGET/x" "$f"
  run bash "$DP" "$TARGET"
  [ "$status" -eq 0 ]
  [[ "$output" == *"not re-added"* ]]
  ! has_deny "$f" "Bash(git add .)"
  bash "$DP" --force "$TARGET"
  has_deny "$f" "Bash(git add .)"
}

@test "allow entries that a deny shadows are reported" {
  mkdir -p "$TARGET/.claude"
  printf '{"permissions":{"allow":["Bash(terragrunt state *)","Bash(git push --force origin x)","Bash(ls *)"]}}' \
    > "$TARGET/.claude/settings.local.json"
  run bash "$DP" --deny core,iac "$TARGET"
  [ "$status" -eq 0 ]
  [[ "$output" == *"Bash(git push --force origin x) is dead"* ]]
  [[ "$output" == *"Bash(terragrunt state *) is partly shadowed"* ]]
  [[ "$output" != *"Bash(ls *)"* ]]
}

@test "protected paths generate root-anchored Edit denies in settings.local.json" {
  mkdir -p "$TARGET/.claude"
  printf '{"hardBlock":{"protectedPaths":["config/prod-*"]}}' > "$TARGET/.claude/toolkit.config.json"
  bash "$DP" --deny-target shared "$TARGET"
  has_deny "$TARGET/.claude/settings.local.json" "Edit(/config/prod-*/**)"
  has_deny "$TARGET/.claude/settings.local.json" "Edit(/config/prod-*)"
  # Write(...) / NotebookEdit(...) path rules are accepted but never matched; Edit covers them
  ! has_deny "$TARGET/.claude/settings.local.json" "Write(/config/prod-*/**)"
  ! has_deny "$TARGET/.claude/settings.json" "Edit(/config/prod-*/**)"
}

@test "a protected glob with an exemption under its prefix gets no path deny" {
  mkdir -p "$TARGET/.claude"
  printf '{"hardBlock":{"protectedPaths":["config/*"],"protectedPathExemptions":["config/shared/*"]}}' \
    > "$TARGET/.claude/toolkit.config.json"
  bash "$DP" "$TARGET"
  ! has_deny "$TARGET/.claude/settings.local.json" "Edit(/config/*/**)"
}

@test "--with plan-doc-guard and aws-session-check install and register their hooks" {
  bash "$DP" --with plan-doc-guard --with aws-session-check "$TARGET"
  [ -f "$TARGET/scripts/defensive-protocol/hooks/plan-doc-guard.sh" ]
  [ -f "$TARGET/scripts/defensive-protocol/hooks/aws-session-check.sh" ]
  jq -e '[.hooks.PreToolUse[] | select(.matcher == "Write") | .hooks[].command | select(contains("plan-doc-guard.sh"))] | length == 1' \
    "$TARGET/.claude/settings.json" >/dev/null
  jq -e '[.hooks.SessionStart[] | .hooks[].command | select(contains("aws-session-check.sh"))] | length == 1' \
    "$TARGET/.claude/settings.json" >/dev/null
}

@test "without --with the optional hooks are not installed" {
  bash "$DP" "$TARGET"
  [ ! -f "$TARGET/scripts/defensive-protocol/hooks/plan-doc-guard.sh" ]
  ! grep -q 'aws-session-check' "$TARGET/.claude/settings.json"
}

@test "both hard-block registrations block on hook failure (onFailure)" {
  bash "$DP" "$TARGET"
  [ "$(jq '[.hooks.PreToolUse[].hooks[] | select(.command | contains("hard-block.sh")) | select(.onFailure == "block")] | length' \
        "$TARGET/.claude/settings.json")" -eq 2 ]
  [ "$(jq '[.hooks.PreToolUse[].hooks[] | select(.command | contains("high-risk-gate.sh")) | select(has("onFailure"))] | length' \
        "$TARGET/.claude/settings.json")" -eq 0 ]
}

@test "every core rule leaves ordinary commands alone (prefix boundaries)" {
  local cmds=("git commit --allow-empty -m x" "git commit --amend" "git commit -m x" "git add -p"
              "git add src/a.py" "git push --follow-tags" "git push origin main" "chmod 644 f"
              "chmod -R go-w d" "codex review --commit abc" "git commit --allow-empty-message -m ''")
  local rule pat c
  while IFS= read -r rule; do
    pat="${rule#Bash(}"; pat="${pat%)}"
    for c in "${cmds[@]}"; do
      if [[ "$pat" == *"*" ]]; then
        [[ "$c" != "${pat%\*}"* ]] || { echo "core rule $rule matches ordinary command: $c" >&2; return 1; }
      else
        [[ "$c" != "$pat" ]] || { echo "core rule $rule matches ordinary command: $c" >&2; return 1; }
      fi
    done
  done < <(jq -r '.sets.core[]' "$BASE")
}

@test "protectedPaths anchoring: x and /x are project-rooted, //x is absolute, a file gets a plain rule" {
  mkdir -p "$TARGET/.claude"
  printf '{"hardBlock":{"protectedPaths":["/live/prod","//srv/shared/*",".claude/toolkit.config.json"]}}' \
    > "$TARGET/.claude/toolkit.config.json"
  bash "$DP" "$TARGET"
  local f="$TARGET/.claude/settings.local.json"
  has_deny "$f" "Edit(/live/prod/**)"
  has_deny "$f" "Edit(//srv/shared/*/**)"
  has_deny "$f" "Edit(/.claude/toolkit.config.json)"
}

@test "a path deny no longer generated is reported, not deleted" {
  mkdir -p "$TARGET/.claude"
  printf '{"hardBlock":{"protectedPaths":["config/*"]}}' > "$TARGET/.claude/toolkit.config.json"
  bash "$DP" "$TARGET"
  has_deny "$TARGET/.claude/settings.local.json" "Edit(/config/*/**)"
  printf '{"hardBlock":{"protectedPaths":["config/*"],"protectedPathExemptions":["config/shared/*"]}}' \
    > "$TARGET/.claude/toolkit.config.json"
  run bash "$DP" "$TARGET"
  [ "$status" -eq 0 ]
  [[ "$output" == *"Edit(/config/*/**) is no longer generated"* ]]
  has_deny "$TARGET/.claude/settings.local.json" "Edit(/config/*/**)"
  # once the user removes it, the record is dropped and nothing is reported
  jq '.permissions.deny -= ["Edit(/config/*/**)", "Edit(/config/*)"]' "$TARGET/.claude/settings.local.json" > "$TARGET/x"
  mv "$TARGET/x" "$TARGET/.claude/settings.local.json"
  bash "$DP" "$TARGET" >/dev/null 2>&1
  run bash "$DP" "$TARGET"
  [[ "$output" != *"no longer generated"* ]]
}
