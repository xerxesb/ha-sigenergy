#!/command/with-contenv bash
set -e
export CLAUDE_CODE_OAUTH_TOKEN="$(jq -r '.oauth_token' /data/options.json)"
export ADVISOR_MODEL="$(jq -r '.model' /data/options.json)"
export ADVISOR_TIMEOUT="$(jq -r '.timeout' /data/options.json)"
if [ -z "$CLAUDE_CODE_OAUTH_TOKEN" ]; then
  echo "[advisor] No oauth_token set. On a computer with Claude Code run: claude setup-token, then paste the token into this add-on's Configuration tab."
fi
cd /data
exec python3 /advisor.py
