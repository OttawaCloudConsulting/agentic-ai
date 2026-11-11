#!/usr/bin/env bash
# check-models.sh — report which Claude models Claude Code can actually use on Amazon Bedrock.
#
# Usage:
#   bash scripts/providers/check-models.sh --account ID --profile NAME
#        [--regions r1,r2,...] [--prefix P] [--fallback-profile NAME] [--list-only]
#
#   --account ID          the account the profile must resolve to (asserted first; a valid
#                         profile on the wrong account would report the wrong entitlements)
#   --profile NAME        the AWS profile Claude Code uses for Bedrock. Entitlement is probed
#                         only under this identity: a probe under any other role proves nothing.
#   --regions LIST        comma-separated, checked in order (default: us-east-1)
#   --prefix P            inference-profile prefix (default: global.anthropic)
#   --fallback-profile N  used only to LIST profiles when --profile cannot; must resolve to
#                         the same account
#   --list-only           list, do not probe
#
# Listed is not entitled: a model can appear in list-inference-profiles and still refuse
# InvokeModel. Each listed profile is sent a 1-token request, which costs a fraction of a
# cent per model and region. The output ends with the models to pin in the provider
# settings (see docs/PROVIDERS.md).
#
# Exit: 0 all probes answered or denied cleanly, 1 a preflight or probe failure, 2 usage.
# Test seam: AWS_CLI (a command and its leading arguments; default aws).
# Bash 3.2 compatible.
set -euo pipefail

ACCOUNT="" PROFILE="" FALLBACK="" PREFIX="global.anthropic" REGIONS_CSV="us-east-1" LIST_ONLY=0
usage() { sed -n '4,16p' "$0" >&2; exit 2; }
while [[ $# -gt 0 ]]; do
  case "$1" in
    --account|--profile|--fallback-profile|--prefix|--regions)
      [[ $# -ge 2 && -n "$2" ]] || usage
      case "$1" in
        --account) ACCOUNT="$2" ;;
        --profile) PROFILE="$2" ;;
        --fallback-profile) FALLBACK="$2" ;;
        --prefix) PREFIX="$2" ;;
        --regions) REGIONS_CSV="$2" ;;
      esac
      shift 2 ;;
    --list-only) LIST_ONLY=1; shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage ;;
  esac
done
[[ -n "$ACCOUNT" && -n "$PROFILE" ]] || usage
[[ "$ACCOUNT" =~ ^[0-9]{12}$ ]] || { echo "--account must be a 12-digit account ID" >&2; exit 2; }
IFS=',' read -r -a REGIONS <<< "$REGIONS_CSV"

read -r -a AWS <<< "${AWS_CLI:-aws}"
command -v "${AWS[0]}" >/dev/null 2>&1 || { echo "aws CLI not found" >&2; exit 2; }
command -v jq >/dev/null 2>&1 || { echo "jq not found" >&2; exit 2; }

# A bearer token, ambient access keys or an ambient profile/region would probe a different
# identity; every call below also names its profile explicitly.
unset AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE AWS_REGION AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN

account_of() { "${AWS[@]}" sts get-caller-identity --profile "$1" --query Account --output text 2>/dev/null; }

list_profiles() {  # PROFILE REGION
  "${AWS[@]}" bedrock list-inference-profiles --profile "$1" --region "$2" --max-results 100 --output json 2>/dev/null \
    | jq -r --arg p "$PREFIX" '.inferenceProfileSummaries[]?
        | select(.inferenceProfileId | startswith($p)) | select(.status == "ACTIVE") | .inferenceProfileId' \
    | sort
}

echo "== preflight =="
acct="$(account_of "$PROFILE")" || acct=""
if [[ -z "$acct" ]]; then
  echo "FAILED: no credentials for profile $PROFILE" >&2
  echo "THEORY: SSO session expired or profile missing" >&2
  echo "PROPOSE: aws sso login --profile $PROFILE" >&2
  exit 1
fi
printf 'profile %s  account %s\n' "$PROFILE" "$acct"
if [[ "$acct" != "$ACCOUNT" ]]; then
  echo "FAILED: profile $PROFILE resolves to account $acct, not the expected $ACCOUNT" >&2
  exit 1
fi
printf 'regions %s\n' "${REGIONS[*]}"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/check-models.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT
STATE="$WORK/state"   # lines: region<TAB>short-id<TAB>OK|DENIED|ERROR|LISTED
: > "$STATE"
printf '%s' '{"anthropic_version":"bedrock-2023-05-31","max_tokens":1,"messages":[{"role":"user","content":"hi"}]}' > "$WORK/body"
errors=0

for region in "${REGIONS[@]}"; do
  echo
  echo "== region $region =="
  source_profile="$PROFILE"
  list_profiles "$PROFILE" "$region" > "$WORK/ids" || true
  if [[ ! -s "$WORK/ids" && -n "$FALLBACK" ]]; then
    facct="$(account_of "$FALLBACK")" || facct=""
    if [[ "$facct" == "$ACCOUNT" ]]; then
      echo "$PROFILE listed nothing; listing as $FALLBACK"
      source_profile="$FALLBACK"
      list_profiles "$FALLBACK" "$region" > "$WORK/ids" || true
    else
      echo "WARN: $FALLBACK resolves to account '${facct:-none}', not $ACCOUNT -- not used"
    fi
  fi
  if [[ ! -s "$WORK/ids" ]]; then
    echo "no $PREFIX inference profiles listed"
    continue
  fi
  printf '%s listed (source: %s)\n' "$(wc -l < "$WORK/ids" | tr -d ' ')" "$source_profile"

  while IFS= read -r id; do
    short="${id#"$PREFIX".}"
    if [[ "$LIST_ONLY" -eq 1 ]]; then
      printf '  LISTED  %s\n' "$id"; printf '%s\t%s\tLISTED\n' "$region" "$short" >> "$STATE"
      continue
    fi
    if "${AWS[@]}" bedrock-runtime invoke-model --profile "$PROFILE" --region "$region" --model-id "$id" \
        --content-type application/json --accept application/json \
        --body "fileb://$WORK/body" "$WORK/out" >/dev/null 2>"$WORK/err"; then
      printf '  OK      %s\n' "$id"; printf '%s\t%s\tOK\n' "$region" "$short" >> "$STATE"
    elif grep -q 'AccessDeniedException' "$WORK/err"; then
      printf '  DENIED  %s\n' "$id"; printf '%s\t%s\tDENIED\n' "$region" "$short" >> "$STATE"
    else
      printf '  ERROR   %s :: %s\n' "$id" "$(tr -d '\n' < "$WORK/err")"
      printf '%s\t%s\tERROR\n' "$region" "$short" >> "$STATE"
      errors=$((errors + 1))
    fi
  done < "$WORK/ids"
done

if [[ ! -s "$STATE" ]]; then
  echo
  echo "FAILED: no $PREFIX inference profiles listed in any region" >&2
  echo "THEORY: wrong prefix, or bedrock:ListInferenceProfiles denied" >&2
  exit 1
fi

state_of() { awk -F'\t' -v r="$1" -v s="$2" '$1 == r && $2 == s {print $3; exit}' "$STATE"; }
cut -f2 "$STATE" | sort -u > "$WORK/models"

echo
echo "== matrix (prefix $PREFIX) =="
printf '%-44s' "model"; for region in "${REGIONS[@]}"; do printf '%-16s' "$region"; done; echo
while IFS= read -r short; do
  printf '%-44s' "$short"
  for region in "${REGIONS[@]}"; do v="$(state_of "$region" "$short")"; printf '%-16s' "${v:--}"; done
  echo
done < "$WORK/models"
echo
echo "OK = answered a 1-token probe as $PROFILE. DENIED = listed but entitlement refused. - = not listed."

if [[ "$LIST_ONLY" -eq 1 ]]; then
  echo
  echo "--list-only: entitlement not probed. A listed model can still be denied."
  exit 0
fi

echo
echo "== pin these in the provider settings env (first usable region, in the order checked) =="
for family in OPUS SONNET HAIKU; do
  pat="$(printf '%s' "$family" | tr '[:upper:]' '[:lower:]')"
  hits=""
  while IFS= read -r short; do
    [[ "$short" == *"$pat"* ]] || continue
    for region in "${REGIONS[@]}"; do
      if [[ "$(state_of "$region" "$short")" == "OK" ]]; then hits="$hits $PREFIX.$short@$region"; break; fi
    done
  done < "$WORK/models"
  [[ -n "$hits" ]] && printf '  ANTHROPIC_DEFAULT_%s_MODEL  <- one of:%s\n' "$family" "$hits"
done

[[ "$errors" -eq 0 ]]
