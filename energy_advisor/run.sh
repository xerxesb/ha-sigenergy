#!/command/with-contenv bash
set -e
# Pasted tokens sometimes arrive with spaces, line breaks or null bytes between characters: strip them.
export CLAUDE_CODE_OAUTH_TOKEN="$(python3 -c 'import json;t=json.load(open("/data/options.json")).get("oauth_token","");print("".join(c for c in t if not c.isspace() and c != chr(0)))')"
export ADVISOR_MODEL="$(jq -r '.model' /data/options.json)"
export ADVISOR_TIMEOUT="$(jq -r '.timeout' /data/options.json)"
if [ -z "$CLAUDE_CODE_OAUTH_TOKEN" ]; then
  echo "[advisor] No oauth_token set. On a computer with Claude Code run: claude setup-token, then paste the token into this add-on's Configuration tab."
fi
cd /data
exec python3 /advisor.py
