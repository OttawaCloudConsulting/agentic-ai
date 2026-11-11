#!/usr/bin/env bats
# tests/check-models.bats — scripts/providers/check-models.sh against a fake aws CLI
# (AWS_CLI seam). No network call is made.
# Run: bats tests/check-models.bats  (from project root)
# Requires: bats-core, jq

REPO="$(cd "$BATS_TEST_DIRNAME/.." && pwd)"
CM="$REPO/scripts/providers/check-models.sh"

setup() {
  D="$(mktemp -d)"
  # fake aws: the account comes from FAKE_ACCOUNT; two profiles are listed; the opus one is denied
  cat > "$D/aws" <<'FAKE'
case "$1 $2" in
  "sts get-caller-identity")
    [[ " $* " == *" --profile p "* ]] || { echo "no explicit --profile" >&2; exit 255; }
    [[ -z "${AWS_ACCESS_KEY_ID:-}" ]] || { echo "ambient keys leaked" >&2; exit 255; }
    [[ -n "${FAKE_ACCOUNT:-}" ]] && echo "$FAKE_ACCOUNT" || exit 255 ;;
  "bedrock list-inference-profiles")
    printf '%s' '{"inferenceProfileSummaries":[
      {"inferenceProfileId":"global.anthropic.claude-opus-x","status":"ACTIVE"},
      {"inferenceProfileId":"global.anthropic.claude-sonnet-x","status":"ACTIVE"},
      {"inferenceProfileId":"global.anthropic.claude-haiku-x","status":"INACTIVE"},
      {"inferenceProfileId":"us.anthropic.claude-sonnet-x","status":"ACTIVE"}]}' ;;
  "bedrock-runtime invoke-model")
    for a in "$@"; do [[ "$a" == *opus* ]] && { echo "An error occurred (AccessDeniedException)" >&2; exit 254; }; done
    exit 0 ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
FAKE
}

teardown() { rm -rf "$D"; }

cm() { AWS_CLI="bash $D/aws" run bash "$CM" "$@"; }

@test "--account and --profile are required" {
  cm --profile p
  [ "$status" -eq 2 ]
  cm --account 123456789012
  [ "$status" -eq 2 ]
  cm --account notanid --profile p
  [ "$status" -eq 2 ]
}

@test "missing credentials fail the preflight" {
  FAKE_ACCOUNT="" cm --account 123456789012 --profile p
  [ "$status" -eq 1 ]
  [[ "$output" == *"no credentials for profile p"* ]]
}

@test "the wrong account fails the preflight before any probe" {
  FAKE_ACCOUNT=999999999999 cm --account 123456789012 --profile p
  [ "$status" -eq 1 ]
  [[ "$output" == *"resolves to account 999999999999, not the expected 123456789012"* ]]
  [[ "$output" != *"== region"* ]]
}

@test "listed is not entitled: a denied model is reported, an answering one is pinned" {
  FAKE_ACCOUNT=123456789012 cm --account 123456789012 --profile p --regions us-east-1,eu-west-1
  [ "$status" -eq 0 ]
  [[ "$output" == *"DENIED  global.anthropic.claude-opus-x"* ]]
  [[ "$output" == *"OK      global.anthropic.claude-sonnet-x"* ]]
  [[ "$output" != *"claude-haiku-x"* ]]      # INACTIVE is not listed
  [[ "$output" != *"us.anthropic"* ]]         # other prefixes are not listed
  [[ "$output" == *"ANTHROPIC_DEFAULT_SONNET_MODEL  <- one of: global.anthropic.claude-sonnet-x@us-east-1"* ]]
  [[ "$output" != *"ANTHROPIC_DEFAULT_OPUS_MODEL"* ]]
}

@test "--list-only lists without probing" {
  FAKE_ACCOUNT=123456789012 cm --account 123456789012 --profile p --list-only
  [ "$status" -eq 0 ]
  [[ "$output" == *"LISTED  global.anthropic.claude-opus-x"* ]]
  [[ "$output" == *"entitlement not probed"* ]]
}

@test "ambient access keys are not used: every call names the profile" {
  AWS_ACCESS_KEY_ID=AKIAEXAMPLE FAKE_ACCOUNT=123456789012 cm --account 123456789012 --profile p --list-only
  [ "$status" -eq 0 ]
}
