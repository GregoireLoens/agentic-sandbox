#!/usr/bin/env bash
# Utilise exclusivement une copie temporaire, un volume neuf et le port local 39148.
set -euo pipefail
cd "$(dirname "$0")/.."
tmp=$(mktemp -d)
cp -r Dockerfile .dockerignore runtime sandbox settings.py engine.py control.py dev.py bootstrap.py sandbox.example.yaml VERSION "$tmp"
cd "$tmp"
export PORT=39148
name="web-agent-$(id -u)-$(pwd -P | sha256sum | cut -c1-12)"
cleanup() {
    ./sandbox down
    if docker volume inspect "$name-opencode" >/dev/null 2>&1; then
        ./sandbox reset opencode <<< "$name-opencode"
    fi
    docker image rm "$name:local" >/dev/null 2>&1 || true
    rm -rf "$tmp"
}
trap cleanup EXIT

./sandbox config | grep 'host_port: 39148'
for value in 'network: {mode: open}' 'network: {allow_https: ["*.org"]}' \
    'network: {mode: restricted, mode: offline}' 'resources: {cpus: true}' \
    'preview: {app_port: 22}' 'unknown: null'; do
    echo "$value" > sandbox.yaml
    if ./sandbox up; then exit 1; fi
done
echo 'preview: {app_port: 5173}' > sandbox.yaml
./sandbox config | grep 'base_url: http://127.0.0.1:5173'
./sandbox build | tail -2
docker run -d --name "$name" --runtime=runsc --network none --user "$(id -u):$(id -g)" \
    --tmpfs "/home/agent:uid=$(id -u),gid=$(id -g)" "$name:local" sleep infinity
docker exec "$name" sh -ec '
    mkdir -p ~/.config/opencode ~/.local/state/opencode ~/.local/share/opencode
    echo fake > ~/.config/opencode/fixture
    echo obsolete > ~/.local/state/opencode/service.json
    echo corrupted > ~/.local/share/opencode/opencode.db
'
if ./sandbox migrate opencode >migration.log 2>&1; then exit 1; fi
grep 'not a database' migration.log
docker exec "$name" python3 -c '
import sqlite3
from pathlib import Path
p = Path.home()/".local/share/opencode/opencode.db"
p.unlink()
with sqlite3.connect(p) as db:
    db.execute("CREATE TABLE fixture (id INTEGER)")
'
./sandbox migrate opencode
if ./sandbox migrate opencode; then exit 1; fi
./sandbox down
./sandbox up
./sandbox up
./sandbox run sh -ec '
    grep fake "$XDG_CONFIG_HOME/opencode/fixture"
    test ! -e "$XDG_STATE_HOME/opencode/service.json"
    test -e "$XDG_DATA_HOME/opencode/opencode.db"
    echo sentinel > "$XDG_DATA_HOME/marker"
    npm init -y >/dev/null
    npm i --fetch-retries=0 -D -E @playwright/test@1.66.0
    curl -fsS https://registry.npmjs.org/-/ping
    ! curl -fsS https://example.org
    ! curl --noproxy "*" -fsS --connect-timeout 2 https://registry.npmjs.org
'
docker stop "$name-relay"
if ./sandbox run curl -fsS --max-time 4 https://registry.npmjs.org; then exit 1; fi
./sandbox run python3 -c '
import socket
for target in ["172.17.0.1", "192.168.1.1", "169.254.169.254", "1.1.1.1", "2606:4700:4700::1111"]:
    try:
        socket.create_connection((target,443), timeout=1)
    except OSError as err:
        print(target, err)
    else:
        raise SystemExit("Sortie directe inattendue")
'
./sandbox init-test
cat >workspace/index.html <<'HTML'
<button onclick="this.textContent='OK'">Go</button>
HTML
cat >workspace/click.spec.js <<'JS'
const {test, expect} = require('@playwright/test');
test('clic local', async ({page}) => {
  await page.goto('/');
  await page.click('button');
  expect(await page.textContent('button')).toBe('OK');
});
test('échec attendu', async ({page}) => {
  await page.goto('/');
  expect(await page.textContent('button')).toBe('KO');
});
JS
./sandbox down
cat >>sandbox.yaml <<'YAML'
network: {mode: offline}
opencode: {storage: ephemeral}
YAML
./sandbox up
./sandbox run sh -ec '
    test ! -e "$XDG_DATA_HOME/marker"
    test -z "${HTTPS_PROXY:-}"
    ! curl -fsS --connect-timeout 2 https://registry.npmjs.org
'
./sandbox run python3 -m http.server 5173 &
curl -fsS --retry 5 --retry-connrefused "http://127.0.0.1:$PORT/" | grep button
./sandbox test -g 'clic local'
if ./sandbox test -g 'échec attendu' > failure.log 2>&1; then exit 1; fi
grep '1 failed' failure.log
test -s workspace/playwright-report/index.html
find workspace/test-results -size +0 -name '*.png' | grep png
find workspace/test-results -size +0 -name 'trace.zip' | grep zip
./sandbox down
echo 'network: {allow_https: []}' > sandbox.yaml
./sandbox up
./sandbox run sh -ec 'test -z "${HTTPS_PROXY:-}"; grep sentinel "$XDG_DATA_HOME/marker"'
echo 'Intégration OK'
