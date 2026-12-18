#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="2348ea38-5805-419b-bf25-a98f66aebd06"
APP_NAME="devmentor-ai"
REFLEX_BIN="${REFLEX_BIN:-.venv/bin/reflex}"

if [[ "$(git branch --show-current)" != "deploy/reflex-cloud" ]]; then
  echo "Switch to deploy/reflex-cloud before deploying." >&2
  exit 2
fi
if [[ ! -x "$REFLEX_BIN" ]]; then
  echo "Reflex CLI not found at $REFLEX_BIN; use the existing workspace .venv." >&2
  exit 2
fi

python_bin=".venv/bin/python"
"$python_bin" scripts/prepare_reflex_cloud_env.py

# Resolve the account and free project from the control plane before uploading.
# Only the user's verified 1 CPU / 1.024 GB Free project with an empty slot is accepted.
whoami_json="$("$REFLEX_BIN" cloud whoami --json)"
projects_json="$("$REFLEX_BIN" cloud project list --json)"
apps_json="$("$REFLEX_BIN" cloud apps list --project "$PROJECT_ID" --json)"
vmtypes_json="$("$REFLEX_BIN" cloud vmtypes --json)"
"$python_bin" - "$PROJECT_ID" "$APP_NAME" "$whoami_json" "$projects_json" "$apps_json" "$vmtypes_json" <<'PY'
import json
import sys

project_id, app_name, whoami_text, projects_text, apps_text, vmtypes_text = sys.argv[1:]
try:
    whoami = json.loads(whoami_text)
    projects = json.loads(projects_text)
    apps = json.loads(apps_text)
    vmtypes = json.loads(vmtypes_text)
except json.JSONDecodeError as exc:
    raise SystemExit("Reflex Cloud returned invalid account data; no deployment was uploaded.") from exc

if whoami.get("tier", "").lower() != "free":
    raise SystemExit("The authenticated Reflex account is not Free; deployment stopped.")
if not isinstance(projects, list):
    raise SystemExit("Could not verify project quota; no deployment was uploaded.")
project = next((item for item in projects if item.get("id") == project_id), None)
if not project:
    raise SystemExit("The configured Reflex project is not available to the authenticated account.")
tier = project.get("tier", {})
if (tier.get("name", "").lower() != "free"
        or float(tier.get("cpu_quota", 0)) < 1.0
        or float(tier.get("ram_quota", 0)) < 1.024
        or int(tier.get("deployment_quota", 0)) < 1):
    raise SystemExit("Free project quota or deployment slot is unavailable; no deployment was uploaded.")
matching = [item for item in apps if item.get("name") == app_name]
if apps and (len(apps) != 1 or len(matching) != 1):
    raise SystemExit("The project contains another app or an ambiguous app entry. Deployment stopped to avoid replacing it.")
if not matching and int(project.get("deployment_count", 0)) >= int(tier.get("deployment_quota", 0)):
    raise SystemExit("The free deployment slot is already occupied by another app; deployment stopped.")
machine = next((item for item in vmtypes if item.get("id") == "c1m1"), None)
if not machine or float(machine.get("cpu", 0)) != 1 or float(machine.get("ram", 0)) != 1.024:
    raise SystemExit("The c1m1 1 CPU / 1.024 GB machine is not currently available; no deployment was uploaded.")
print("Verified: authenticated Free account, target project, c1m1 quota, and either an empty deployment slot or this app's own slot.")
PY

# Explicit exclusions keep local state out even if ignored files are present.
exclude_args=()
for path in \
  data data/chroma data/audit_history.sqlite3 data/workspace_identity.sqlite3 \
  codementor/rag_lab/uploads alembic/env.old .git .venv tests eval evaluation docs \
  README.md codementor.db .env .env.production .env.reflex-cloud
do
  if [[ -e "$path" ]]; then
    exclude_args+=(--exclude-from-backend "$path")
  fi
done
exec "$REFLEX_BIN" deploy \
  --config cloud.yml \
  --app-name "$APP_NAME" \
  --project "$PROJECT_ID" \
  --vmtype c1m1 \
  --region sin \
  "${exclude_args[@]}" \
  --description "Original Reflex app; ephemeral storage; external hosted AI is consent gated"
