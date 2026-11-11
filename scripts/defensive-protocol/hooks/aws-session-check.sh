#!/usr/bin/env bash
# aws-session-check.sh — optional SessionStart hook: print the AWS SSO token expiry for the
# active profile, and AWS_PROFILE.
# Reads local files only; no network call. Always exits 0: a SessionStart hook cannot block the
# session, and an expired token is not a reason to block. See rules/environment-preflight.md.
#
# Which token: the active profile is AWS_PROFILE, else "default", looked up in
# ${AWS_CONFIG_FILE:-~/.aws/config}. The AWS CLI names the cache file after the SHA-1 of the
# profile's sso_session name (sso-session profiles) or of its sso_start_url (legacy profiles),
# so that exact file is read. Without a resolvable SSO profile it falls back to the newest
# cache file holding an access token, and says so.
#
# Register (settings.json):
#   "SessionStart": [{"matcher": "*", "hooks": [{"type": "command", "timeout": 5,
#     "command": "bash \"$CLAUDE_PROJECT_DIR/scripts/defensive-protocol/hooks/aws-session-check.sh\""}]}]
set -uo pipefail

cache_dir="${AWS_SSO_CACHE_DIR:-$HOME/.aws/sso/cache}"
config="${AWS_CONFIG_FILE:-$HOME/.aws/config}"
profile="${AWS_PROFILE:-default}"

if command -v python3 >/dev/null 2>&1; then
  python3 -I - "$config" "$profile" "$cache_dir" "$HOME" <<'PY' && exit 0
import configparser, datetime, glob, hashlib, json, os, sys

config, profile, cache_dir, home = sys.argv[1:5]
show = lambda p: p.replace(home, "~", 1) if home and p.startswith(home) else p

def expiry(path):
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None, None
    if "accessToken" not in data:
        return None, None
    raw = data.get("expiresAt")
    if not raw:
        return "unknown", None
    try:
        when = datetime.datetime.fromisoformat(raw.replace("Z", "+00:00").replace("UTC", "+00:00"))
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        return raw, when <= datetime.datetime.now(datetime.timezone.utc)
    except ValueError:
        return raw, None

def state(expired):
    return " (EXPIRED — run aws sso login)" if expired else ""

key = None
cp = configparser.RawConfigParser()
try:
    cp.read(config, encoding="utf-8")
except configparser.Error:
    cp = None
if cp is not None:
    section = "default" if profile == "default" else "profile " + profile
    if cp.has_section(section):
        if cp.has_option(section, "sso_session"):
            key = cp.get(section, "sso_session").strip()
        elif cp.has_option(section, "sso_start_url"):
            key = cp.get(section, "sso_start_url").strip()

if key:
    path = os.path.join(cache_dir, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")
    raw, expired = expiry(path)
    if raw is None:
        print("aws-session: profile %s: no SSO access token cached (%s)" % (profile, show(path)))
    else:
        print("aws-session: profile %s: SSO token expiresAt=%s%s" % (profile, raw, state(expired)))
else:
    newest = None
    for path in sorted(glob.glob(os.path.join(cache_dir, "*.json")), key=os.path.getmtime, reverse=True):
        raw, expired = expiry(path)
        if raw is not None:
            newest = (raw, expired)
            break
    if newest is None:
        print("aws-session: no SSO access token in %s" % show(cache_dir))
    else:
        print("aws-session: profile %s has no SSO settings in %s; newest SSO token expiresAt=%s%s "
              "(may belong to another session)" % (profile, show(config), newest[0], state(newest[1])))
PY
fi

# python3 missing or failed: the coarse fallback.
token=""
if [[ -d "$cache_dir" ]]; then
  while IFS= read -r f; do
    if grep -q '"accessToken"' "$f" 2>/dev/null; then token="$f"; break; fi
  done < <(ls -t "$cache_dir"/*.json 2>/dev/null)
fi
if [[ -z "$token" ]]; then
  echo "aws-session: no SSO access token in ${cache_dir/#$HOME/~}"
elif command -v jq >/dev/null 2>&1; then
  expires="$(jq -r '.expiresAt // empty' "$token" 2>/dev/null)"
  echo "aws-session: newest SSO token expiresAt=${expires:-unknown} (may not be AWS_PROFILE's session if several exist)"
else
  echo "aws-session: SSO token present; jq not found, expiry unread"
fi
exit 0
