#!/usr/bin/env bash
# Push the committed HEAD to a Hugging Face Docker Space (docs/DEPLOY.md).
# Usage: scripts/deploy_hf_space.sh <hf-user>/<space-name>
# Token: $HF_TOKEN, else the one saved by `hf auth login`
# (~/.cache/huggingface/token). Needs a token with write access.
# Only git-tracked files of what the image needs are sent; the Space gets a
# fresh single-commit history (the repo's own history is not pushed).
set -euo pipefail
space="${1:?usage: HF_TOKEN=... $0 <user>/<space>}"
HF_TOKEN="${HF_TOKEN:-$(cat "${HF_HOME:-$HOME/.cache/huggingface}/token" 2>/dev/null || true)}"
: "${HF_TOKEN:?no token: set HF_TOKEN or run 'hf auth login'}"

# Create the Space (Docker SDK, free CPU) if it doesn't exist yet.
code=$(curl -s -o /dev/null -w "%{http_code}" -X POST https://huggingface.co/api/repos/create \
  -H "Authorization: Bearer ${HF_TOKEN}" -H "Content-Type: application/json" \
  -d "{\"type\":\"space\",\"name\":\"${space#*/}\",\"sdk\":\"docker\",\"private\":false}")
case "$code" in 200|409) ;; *) echo "creating the Space failed (HTTP $code)"; exit 1;; esac
root="$(git rev-parse --show-toplevel)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

git -C "$root" archive HEAD Dockerfile .dockerignore backend frontend simulation \
  | tar -x -C "$tmp"
rm -rf "$tmp/frontend/e2e" "$tmp/backend/tests"
cat > "$tmp/README.md" <<'MD'
---
title: StationOS
emoji: 📦
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
short_description: Delivery-station operations twin with decision support
---

# StationOS — hosted demo

A simulated delivery station (synthetic data only) with decision-support
agents. Source: https://github.com/vishnupb123/logisticstationOS
MD

cd "$tmp"
git init -q -b main
git add -A
git -c user.name="StationOS deploy" -c user.email="deploy@localhost" \
  commit -q -m "Deploy $(git -C "$root" rev-parse --short HEAD)"
git push -q --force "https://user:${HF_TOKEN}@huggingface.co/spaces/${space}" main
echo "Pushed. Build log: https://huggingface.co/spaces/${space}?logs=build"
echo "App:            https://${space/\//-}.hf.space"
