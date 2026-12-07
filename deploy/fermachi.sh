#!/usr/bin/env bash
# Redeploy Energy360 to https://energy360.204-168-247-249.sslip.io (Fermachi server).
# Ships the committed HEAD (the repo is private, so the server does not git pull),
# plus the locally built frontend/dist, then restarts the app.
# Manual fallback; normally every push to main deploys itself (.github/workflows/deploy.yml).
set -euo pipefail
cd "$(dirname "$0")/.."
HOST=forge@204.168.247.249
REV=$(git rev-parse --short HEAD)
[ -z "$(git status --porcelain -- backend e360 frontend/src requirements.txt)" ] || { echo "Commit your changes first"; exit 1; }
python frontend/build.py >/dev/null
(cd web && npm ci --silent && npm run build >/dev/null)
git archive --format=tar HEAD | ssh $HOST "mkdir -p ~/apps/energy360 && cd ~/apps/energy360 && tar xf - && echo $REV > REVISION"
COPYFILE_DISABLE=1 tar cf - -C frontend dist | ssh $HOST "cd ~/apps/energy360/frontend && tar xf - 2>/dev/null"
COPYFILE_DISABLE=1 tar cf - -C web out | ssh $HOST "mkdir -p ~/apps/energy360/web && cd ~/apps/energy360/web && rm -rf out && tar xf - 2>/dev/null"
ssh $HOST 'cd ~/apps/energy360 && ~/.local/bin/uv pip install -q --python .venv/bin/python -r requirements.txt'
ssh $HOST 'sudo -n /usr/bin/supervisorctl restart energy360'
sleep 3; curl -s -o /dev/null -w "live: %{http_code} ($REV)\n" https://energy360.204-168-247-249.sslip.io/
