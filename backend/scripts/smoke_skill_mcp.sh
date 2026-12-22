#!/usr/bin/env bash
# Smoke test: skill zip install/replace/toggle/delete + MCP CRUD/validation.
set -e
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
BACKEND_DIR=$(dirname "$SCRIPT_DIR")
DATA_DIR=${GANTRY_DATA_DIR:-$BACKEND_DIR/data}
BASE=http://localhost:8000/api
J='Content-Type: application/json'
TOKEN=$(curl -s -X POST $BASE/auth/login -H "$J" -d '{"username":"admin","password":"admin123456"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
AUTH="Authorization: Bearer $TOKEN"

# build test zips
python3 - <<'EOF'
import zipfile
md = b"---\nname: demo-skill\ndescription: A demo skill for testing\n---\n\n# Demo\nDo demo things.\n"
with zipfile.ZipFile("/tmp/skill-ok.zip", "w") as z:
    z.writestr("demo-skill/SKILL.md", md)
    z.writestr("demo-skill/helper.py", b"print('hi')\n")
with zipfile.ZipFile("/tmp/skill-bad.zip", "w") as z:
    z.writestr("readme.txt", b"no skill md here")
md2 = md.replace(b"A demo skill for testing", b"Replaced description v2")
with zipfile.ZipFile("/tmp/skill-v2.zip", "w") as z:
    z.writestr("SKILL.md", md2)
EOF

echo "--- install valid zip (expect demo-skill):"
curl -s -X POST $BASE/skills -H "$AUTH" -F "file=@/tmp/skill-ok.zip" | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d["name"], "|", d["description"])'
echo "--- zip without SKILL.md (expect 422):"
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/skills -H "$AUTH" -F "file=@/tmp/skill-bad.zip"
echo "--- same-name replace (expect v2 description):"
curl -s -X POST $BASE/skills -H "$AUTH" -F "file=@/tmp/skill-v2.zip" | python3 -c 'import sys,json;print(json.load(sys.stdin)["description"])'
SID=$(curl -s $BASE/skills -H "$AUTH" | python3 -c 'import sys,json;print(json.load(sys.stdin)[0]["id"])')
echo "--- enabled view symlink:"
ls -l "$DATA_DIR/skills-enabled/" | grep demo-skill | head -1
echo "--- disable (expect view empty):"
curl -s -o /dev/null -w '%{http_code}\n' -X PATCH "$BASE/skills/$SID?enabled=false" -H "$AUTH"
ls "$DATA_DIR/skills-enabled/" | wc -l
echo "--- delete skill:"
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE $BASE/skills/$SID -H "$AUTH"
test ! -d "$DATA_DIR/skills/demo-skill" && echo "skill dir removed"

echo "--- MCP create streamable_http:"
MID=$(curl -s -X POST $BASE/mcp-servers -H "$J" -H "$AUTH" -d '{"name":"demo-mcp","transport":"streamable_http","config_json":{"url":"http://localhost:9999/mcp"}}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
echo "id=$MID"
echo "--- MCP stdio disabled (expect 422):"
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/mcp-servers -H "$J" -H "$AUTH" -d '{"name":"bad","transport":"stdio","config_json":{}}'
echo "--- MCP bad url (expect 422):"
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/mcp-servers -H "$J" -H "$AUTH" -d '{"name":"bad2","transport":"sse","config_json":{"url":"ftp://x"}}'
echo "--- MCP duplicate name (expect 409):"
curl -s -o /dev/null -w '%{http_code}\n' -X POST $BASE/mcp-servers -H "$J" -H "$AUTH" -d '{"name":"demo-mcp","transport":"streamable_http","config_json":{"url":"http://localhost:9999/mcp"}}'
echo "--- MCP test unreachable (expect ok=false):"
curl -s -X POST $BASE/mcp-servers/$MID/test -H "$AUTH" | python3 -c 'import sys,json;print("ok:",json.load(sys.stdin)["ok"])'
echo "--- MCP toggle + delete:"
curl -s -o /dev/null -w '%{http_code}\n' -X PATCH $BASE/mcp-servers/$MID -H "$J" -H "$AUTH" -d '{"enabled":false}'
curl -s -o /dev/null -w '%{http_code}\n' -X DELETE $BASE/mcp-servers/$MID -H "$AUTH"
rm -f /tmp/skill-ok.zip /tmp/skill-bad.zip /tmp/skill-v2.zip
echo SM_DONE