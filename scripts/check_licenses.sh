#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PY="${VENV_PY:-$REPO_ROOT/backend/.venv/bin/python}"
PIP_LICENSES="${PIP_LICENSES:-$REPO_ROOT/backend/.venv/bin/pip-licenses}"

"$VENV_PY" - "$PIP_LICENSES" <<'PY'
import json, re, subprocess, sys

pip_licenses = sys.argv[1]
data = json.loads(subprocess.check_output([pip_licenses, "--format=json"], text=True))
dev_only = {
    "pytest", "iniconfig", "pluggy", "packaging", "colorama", "httpx", "httpcore", "h11",
    "datamodel-code-generator", "argcomplete", "black", "genson", "inflect", "isort",
    "jinja2", "markupsafe", "typeguard", "pip-licenses", "prettytable", "wcwidth",
    "kloppy", "lxml", "psutil", "charset-normalizer", "soupsieve", "beautifulsoup4",
}
forbidden_names = {"ultralytics", "boxmot"}
bad = []
for row in data:
    name = row["Name"].lower()
    if name in forbidden_names:
        bad.append(f"{row['Name']} (forbidden AGPL package)")
    if name in dev_only:
        continue
    lic = row.get("License", "")
    permissive = re.search(r"MIT|Apache|BSD|PSF|ISC|MPL|Unlicense|Zlib|Python Software Foundation", lic, re.I)
    copyleft = re.search(r"AGPL|GPL|Non-Commercial|NC-SA|NC-ND|CC-BY-NC", lic, re.I)
    if copyleft and not permissive:
        bad.append(f"{row['Name']} ({lic})")
if bad:
    raise SystemExit("Forbidden runtime Python licenses: " + ", ".join(bad))
print(f"Python runtime license check PASSED ({len(data)} packages inspected, 0 forbidden).")
PY

if [ -d "$REPO_ROOT/frontend/node_modules" ]; then
  (cd "$REPO_ROOT/frontend" && npx license-checker --summary --failOn "GPL;AGPL")
fi
