#!/usr/bin/env bash
# End-to-end smoke test: SSE pipeline, model-switch lock, manual stop.
# Uses an unroutable base_url so the model call hangs until stopped.
set -e
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BACKEND_DIR=$(dirname "$SCRIPT_DIR")
BASE=http://localhost:8000/api
J='Content-Type: application/json'

TOKEN=$(curl -s -X POST $BASE/auth/register -H "$J" \
  -d '{"username":"smokeuser","password":"smoke123456"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
AUTH="Authorization: Bearer $TOKEN"

CFG1=$(curl -s -X POST $BASE/model-configs -H "$J" -H "$AUTH" -d '{
  "kind":"chat","name":"smoke-hang","base_url":"http://10.255.255.1:81/v1",
  "api_key":"sk-fake","model_name":"fake-model","is_default":true,
  "params_json":{"timeout":60,"max_retries":0}}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
CFG2=$(curl -s -X POST $BASE/model-configs -H "$J" -H "$AUTH" -d '{
  "kind":"chat","name":"smoke-other","base_url":"http://10.255.255.1:81/v1",
  "api_key":"sk-fake","model_name":"fake-model"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

CONV=$(curl -s -X POST $BASE/conversations -H "$J" -H "$AUTH" -d '{}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')

curl -s -N -X POST $BASE/conversations/$CONV/chat -H "$J" -H "$AUTH" \
  -d '{"content":"hello"}' > /tmp/smoke-sse.txt &
SSE_PID=$!
sleep 3

echo "--- switch model during run (expect 409):"
curl -s -o /dev/null -w '%{http_code}\n' -X PATCH $BASE/conversations/$CONV \
  -H "$J" -H "$AUTH" -d "{\"model_config_id\":$CFG2}"

echo "--- run status (expect running):"
curl -s $BASE/conversations/$CONV/run -H "$AUTH" | python3 -c 'import sys,json;print(json.load(sys.stdin)["status"])'

echo "--- stop (expect 204):"
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/conversations/$CONV/stop -H "$AUTH"
sleep 2
kill $SSE_PID 2>/dev/null || true

echo "--- SSE events received:"
grep -o '"type": "[a-z_]*"' /tmp/smoke-sse.txt | sort | uniq -c

echo "--- assistant message status (expect stopped):"
curl -s $BASE/conversations/$CONV/messages -H "$AUTH" | python3 -c '
import sys,json
msgs=json.load(sys.stdin)
print([ (m["role"],m["status"]) for m in msgs ])'

echo "--- switch model after stop (expect 200):"
curl -s -o /dev/null -w '%{http_code}\n' -X PATCH $BASE/conversations/$CONV \
  -H "$J" -H "$AUTH" -d "{\"model_config_id\":$CFG2}"

echo "--- cleanup"
curl -s -o /dev/null -X DELETE $BASE/conversations/$CONV -H "$AUTH"
curl -s -o /dev/null -X DELETE $BASE/model-configs/$CFG1 -H "$AUTH"
curl -s -o /dev/null -X DELETE $BASE/model-configs/$CFG2 -H "$AUTH"
cd "$BACKEND_DIR" && .venv/bin/python -c "
import sqlite3
conn = sqlite3.connect('data/app.db')
conn.execute(\"DELETE FROM users WHERE username='smokeuser'\")
conn.commit()
print('users left:', conn.execute('SELECT COUNT(*) FROM users').fetchone()[0])"
echo SMOKE_DONE