#!/usr/bin/env bash
# One command: installs what is needed, then connects everything. Safe to run again.
# All ISKCON logins stay in ~/.config/iskcon-autopost, so logins for other projects are never touched.
set -euo pipefail
cd "$(dirname "$0")"
need=()
for c in git gh python3; do command -v "$c" >/dev/null || need+=("$c"); done
if ((${#need[@]})); then
  echo "Installing: ${need[*]} (your laptop password may be asked)"
  sudo apt-get update -q && sudo apt-get install -y "${need[@]}"
fi
BASE="$HOME/.config/iskcon-autopost"
mkdir -p "$BASE" && chmod 700 "$BASE"
export GH_CONFIG_DIR="$BASE/gh" GIT_CONFIG_GLOBAL="$BASE/gitconfig" GH_BROWSER=true BROWSER=true
export DBUS_SESSION_BUS_ADDRESS="disabled:"   # keeps gh away from the shared password store
unset GH_TOKEN GITHUB_TOKEN CLOUDFLARE_API_TOKEN CLOUDFLARE_ACCOUNT_ID || true
touch "$GIT_CONFIG_GLOBAL"
PLAIN=""   # older versions of gh always work this way and do not know the word
gh auth login --help 2>/dev/null | grep -q -- --insecure-storage && PLAIN="--insecure-storage"
WANT="${ISKCON_GITHUB:-iskconmbnr}"
while true; do
  who="$(gh api user --jq .login 2>/dev/null || true)"
  [ "$who" = "$WANT" ] && break
  if [ -n "$who" ]; then echo; echo "That is the GitHub account '$who', but this project belongs to '$WANT'. Please log in again."; fi
  rm -rf "$GH_CONFIG_DIR"
  echo
  echo "--- GitHub login ---"
  echo "In the Chrome window where GitHub shows '$WANT', open:  https://github.com/login/device"
  echo "Then type the code shown below there."
  gh auth login -h github.com -p https --web -s workflow $PLAIN || { echo "Login did not finish. Trying again..."; sleep 2; }
done
gh auth setup-git -h github.com
echo "GitHub: $WANT ✅"
exec python3 setup.py
