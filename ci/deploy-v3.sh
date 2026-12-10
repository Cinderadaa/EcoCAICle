#!/bin/sh
# Invoked by the approved Jenkins deployment job; never during local validation.
set -eu
umask 077
deploy_directory=$1
release_directory=$2
release_tag=$3
image_repository=$4
backend_digest=$5
frontend_digest=$6
python3 -c 'import re,sys; assert re.fullmatch(r"b[1-9][0-9]*-[0-9a-f]{40}", sys.argv[1]), "Invalid immutable release tag"; assert all(re.fullmatch(r"sha256:[0-9a-f]{64}", x) for x in sys.argv[2:]), "Invalid image digest"' "$release_tag" "$backend_digest" "$frontend_digest"
revision=${release_tag#*-}
case "$image_repository" in
    ''|*[!A-Za-z0-9._/-]*|/*|*/|*..*) echo 'Invalid Harbor image repository.' >&2; exit 1 ;;
esac
export DOCKER_CONFIG="$release_directory/.docker"
trap 'rm -f "$DOCKER_CONFIG/config.json"' EXIT

# Dedicated V3 lock, including concurrent invocations from other Jenkins jobs.
exec 9>"$deploy_directory/deploy.lock"
flock -n 9 || { echo 'Another V3 deployment is running.' >&2; exit 1; }

# Infisical is the production source of truth. Never upload or source a local .env.
hook="$deploy_directory/render-infisical.sh"
test -x "$hook"
mkdir -p "$deploy_directory/runtime"
"$hook" "$deploy_directory/.env" "$deploy_directory/runtime/ai" >/dev/null 2>&1
export COMPOSE_DISABLE_ENV_FILE=1
export ECOAICLE_ENVIRONMENT=production
export BACKEND_IMAGE="$image_repository/eco3.backend@$backend_digest"
export FRONTEND_IMAGE="$image_repository/eco3.frontend@$frontend_digest"

python3 -c 'import pathlib, sys; p=pathlib.Path(sys.argv[1]); assert p.is_file() and not p.stat().st_mode & 0o077, "Infisical .env must be private"' "$deploy_directory/.env"
test -d "$deploy_directory/runtime/ai"
compose() {
    docker compose --project-name ecoaicle-v3 --env-file "$deploy_directory/.env" \
        -f "$release_directory/docker-compose.yml" "$@"
}

# Parse the resolved configuration without printing secrets. Reuse only the two
# pre-existing data volumes; backend remains private, frontend binds loopback.
compose config --format json | python3 -c '
import json, subprocess, sys
c=json.load(sys.stdin)
assert c["name"] == "ecoaicle-v3"
assert set(c["services"]) == {"backend", "frontend"}
b, f = c["services"]["backend"], c["services"]["frontend"]
assert b["image"]==__import__("os").environ["BACKEND_IMAGE"]
assert f["image"]==__import__("os").environ["FRONTEND_IMAGE"]
assert not b.get("ports"), "Backend must remain private"
ports=f.get("ports", [])
assert len(ports)==1 and ports[0].get("host_ip")=="127.0.0.1" and str(ports[0].get("published"))=="3002" and str(ports[0].get("target"))=="3002", "Frontend must bind loopback port 3002 only"
e=b["environment"]
assert e.get("ECOAICLE_ENVIRONMENT")=="production" and str(e.get("ECOAICLE_LOCAL_AUTH_ENABLED"))=="0"
assert str(e.get("ECOAICLE_ALLOW_SCHEMA_MIGRATIONS"))=="0", "Production releases must not auto-migrate persistent SQLite"
origin=e.get("ECOAICLE_ADMIN_ORIGIN", "")
assert origin.startswith("https://") and e.get("ECOAICLE_CORPORATE_OAUTH_CLIENT_ID")
assert e.get("ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI")==origin.rstrip("/")+"/auth/callback"
assert set(c["volumes"]) == {"backend_data", "sqlite_data"}
for key in ("backend_data","sqlite_data"):
    volume=c["volumes"][key]
    assert volume.get("external") is True and volume.get("name")
    subprocess.run(["docker","volume","inspect",volume["name"]],check=True,stdout=subprocess.DEVNULL)
for service in (b,f):
    assert all(v.get("type")!="volume" or v.get("source") in ("backend_data","sqlite_data") for v in service.get("volumes",[]))
'

compose pull
# Refuse deployment unless an operator has already performed the approved
# migration on the verified persistent database. This check is strictly read-only.
compose run --rm --no-deps --entrypoint python backend -c '
import os, sqlite3
from pathlib import Path
from urllib.parse import quote
p=Path(os.environ["ECOAICLE_DATABASE_PATH"]).resolve()
db=sqlite3.connect("file:"+quote(str(p),safe="/")+"?mode=ro",uri=True,timeout=5)
try:
    versions=[row[0] for row in db.execute("SELECT version FROM schema_migrations ORDER BY version")]
    assert versions==[1,2,3,4], "Production database must be explicitly migrated to schema v4 before rollout"
    assert db.execute("PRAGMA quick_check").fetchone()[0]=="ok"
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    location=os.environ["ECOCAICLE_LOCATION_ID"]
    active=db.execute("SELECT 1 FROM mapping_versions WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL AND config_json IS NOT NULL",(location,)).fetchone()
    assert active, "Published mapping snapshot missing; refusing startup bootstrap"
finally:
    db.close()
'
for image in "$BACKEND_IMAGE" "$FRONTEND_IMAGE"; do
    test "$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.version" }}' "$image")" = "$release_tag"
    test "$(docker image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image")" = "$revision"
done
compose up -d --no-build --wait --wait-timeout 180
printf '%s\n' "$release_tag" > "$deploy_directory/current-release.tmp"
mv "$deploy_directory/current-release.tmp" "$deploy_directory/current-release"
echo "V3 healthy: $release_tag (verify public HTTPS/SSO separately)."
