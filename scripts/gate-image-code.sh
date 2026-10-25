#!/usr/bin/env bash
# T-1921 (build once, test the artifact): every Python file inside the built service images is byte-identical to this
# commit's file (the code the gate's Python suites test). The images are read in a throw-away container each (no
# network, capped), the files are checked against the commit's tree with sha256sum; an image file the commit does not
# have, or a different one, fails. The web image is tested whole by the client e2e (scripts/client-e2e-image.sh).
#   bash scripts/gate-image-code.sh <commit tree dir> <image tag>      prints [PASS|FAIL] built images ship this commit's code
# GATE_DOCKER: the docker client (mm.ps1 gate passes the Windows docker.exe). Services: deploy/docker/services.json.
set -uo pipefail
W="${1:?usage: gate-image-code.sh <tree dir> <tag>}"; TAG="${2:?usage: gate-image-code.sh <tree dir> <tag>}"
D="${GATE_DOCKER:-docker}"
LABEL="built images ship this commit's code"
services="$(python3 -c 'import json,sys; print(" ".join(s["name"] + ("=aiad" if any(o.startswith("aiad/") for o in s.get("owns", [])) else "=mia") for s in json.load(open(sys.argv[1]))["services"] if s["name"] != "web"))' "$W/deploy/docker/services.json")" \
  || { echo "[FAIL] $LABEL — cannot read deploy/docker/services.json"; exit 1; }
[ -n "$services" ] || { echo "[FAIL] $LABEL — no services in deploy/docker/services.json"; exit 1; }
# What runs in each image: mia/ from /opt/mia (PYTHONPATH); aiad from its source copy /opt/aiad (without setuptools'
# build/ scratch) and from the package pip installed into site-packages (checked against the commit's src/aiad).
LIST='find . -name "*.py" -type f -not -path "*/__pycache__/*" -not -path "./build/*" | LC_ALL=C sort | xargs -r sha256sum'
CMD_mia="cd /opt/mia && $LIST"
SITE='"$(python -c '"'"'import importlib.util as u; print(list(u.find_spec("aiad").submodule_search_locations)[0])'"'"')"'
CMD_aiad="cd /opt/aiad && $LIST && cd $SITE && $LIST | sed 's#  \./#  ./src/aiad/#'"
bad=0; n=0; out=""
for entry in $services; do
  svc="${entry%%=*}"; app="${entry#*=}"; img="marketmind/$svc:$TAG"; cmd="CMD_$app"
  list="$("$D" run --rm --network none --memory 256m --cpus 1 --entrypoint sh "$img" -c "${!cmd}" 2>&1 | tr -d '\r')"
  rc=$?
  if [ "$rc" != 0 ] || ! printf '%s\n' "$list" | grep -qE '^[0-9a-f]{64}  \./'; then
    echo "  $svc: cannot list the Python files of $img (exit $rc): $(printf '%s' "$list" | tail -1)"; bad=$((bad + 1)); continue
  fi
  if ! out="$(cd "$W/$app" && printf '%s\n' "$list" | sha256sum --check --quiet --strict - 2>&1)"; then
    echo "  $svc: $img differs from the commit:"; printf '%s\n' "$out" | head -10 | sed 's/^/    /'; bad=$((bad + 1)); continue
  fi
  n=$((n + $(printf '%s\n' "$list" | grep -c .)))
done
if [ "$bad" -gt 0 ]; then echo "[FAIL] $LABEL — $bad image(s) differ from the commit"; exit 1; fi
echo "[PASS] $LABEL — $n Python files in $(printf '%s\n' $services | grep -c .) images match the commit"
