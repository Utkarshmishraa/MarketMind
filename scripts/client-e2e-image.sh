# shellcheck shell=bash
# T-1921 (build once, test the artifact): sourced by scripts/client-e2e.sh when CLIENT_E2E_IMAGE is set. Serves the client
# e2e specs from the BUILT web image (the image the deploy ships), the same way `next start` serves a local build:
#  * the image's own command (node next start), read-only, every capability dropped, capped at deploy/ops.conf
#    GATE_IMAGE_WEB_MB (run-gate.sh keeps the gate's scope + this container inside GATE_MEMORY_MAX), published on a free
#    127.0.0.1 port only;
#  * the backends dead as with `next start` (port 9): the compose service names resolve to the container's own loopback,
#    where nothing listens except the Orchestrator stub (scripts/e2e-orchestrator-stub.sh's fixture, T-1208) on the
#    decisions port of deploy/docker/services.json,
#    run from the same image in the web container's network;
#  * the machine role and build stamp fixtures of client-e2e.sh (MARKETMIND_ROLE=live, MARKETMIND_BUILD_SHA).
#   start_image_server <client-dir> <image> <log-dir>   sets PLAYWRIGHT_BASE_URL (exported) and SERVER_LOG
#   stop_image_server                                   removes both containers (logs kept in <log-dir>)
# GATE_DOCKER: the docker client (default `docker`); mm.ps1 gate passes the Windows docker.exe (WSL interop).

IMG_DOCKER="${GATE_DOCKER:-docker}"
IMG_NAME=""

img_docker() { "$IMG_DOCKER" "$@" | tr -d '\r'; return "${PIPESTATUS[0]}"; }

start_image_server() {
  local c="$1" image="$2" logdir="$3" mb cpus port url oport
  # the stub listens where the web image looks for the Orchestrator: the decisions port (deploy/docker/services.json)
  oport="$(node -e 'const s=require(process.argv[1]).services.find(x=>x.name==="decisions");console.log(s&&s.port||"")'              "$c/../../deploy/docker/services.json" 2>/dev/null)"
  case "$oport" in ''|*[!0-9]*) echo "[FAIL] client e2e — no decisions port in deploy/docker/services.json"; return 1 ;; esac
  SERVER_LOG="$logdir/web-image.log"
  mb="$(heavy__conf GATE_IMAGE_WEB_MB 768)"
  case "$mb" in ''|*[!0-9]*) echo "[FAIL] client e2e — GATE_IMAGE_WEB_MB '$mb' is not a number of MB"; return 1 ;; esac
  # one CPU per Playwright worker (at least 2): `next start` in the gate had the scope's CPUs, the @timing specs need them
  cpus="${PW_WORKERS:-4}"; [ "$cpus" -lt 2 ] && cpus=2
  img_docker image inspect "$image" >/dev/null 2>&1 || { echo "[FAIL] client e2e — the built web image $image is missing"; return 1; }
  IMG_NAME="mm-gate-web-$(date +%s)-$$"
  local hosts=() h
  for h in server decisions trades market-data live-signals ai; do hosts+=(--add-host "$h:127.0.0.1"); done
  if ! img_docker run --detach --name "$IMG_NAME" --publish 127.0.0.1::3000 \
      --memory "$(( mb - 64 ))m" --memory-swap "$(( mb - 64 ))m" --cpus "$cpus" --pids-limit 512 \
      --read-only --tmpfs /tmp:rw,noexec,nosuid,size=64m,uid=1000,gid=1000 \
      --tmpfs /opt/mia/web/.next/cache:rw,nosuid,size=128m,uid=1000,gid=1000 \
      --cap-drop ALL --security-opt no-new-privileges:true "${hosts[@]}" \
      -e NEXT_TELEMETRY_DISABLED=1 -e AI_PORT=9 -e ORCHESTRATOR_PORT=9 -e TRACKER_PORT=9 -e MARKETMIND_ROLE=live \
      -e MARKETMIND_BUILD_SHA="${MARKETMIND_BUILD_SHA:-e2e0b1d5}" \
      -e SERVER_INTERNAL_URL=http://127.0.0.1:9 -e TRACKER_INTERNAL_URL=http://127.0.0.1:9 \
      -e INSIGHT_DATA_INTERNAL_URL=http://127.0.0.1:9 -e COLLECTOR_INTERNAL_URL=http://127.0.0.1:9 \
      -e ORCHESTRATOR_INTERNAL_URL="http://127.0.0.1:$oport" \
      "$image" >"$logdir/web-image.id" 2>"$SERVER_LOG"; then
    echo "[FAIL] client e2e — the web image $image did not start"; tail -5 "$SERVER_LOG"; stop_image_server; return 1
  fi
  # the Orchestrator stub (the same file and fixture as scripts/e2e-orchestrator-stub.sh) in the web container's network
  if ! img_docker create --name "$IMG_NAME-stub" --network "container:$IMG_NAME" --memory 64m --memory-swap 64m \
        --cap-drop ALL --security-opt no-new-privileges:true -e ORCHESTRATOR_STUB_PORT="$oport" --tmpfs /tmp:rw,size=1m \
        "$image" node /stub/tests/e2e/support/orchestrator-stub.cjs /tmp/stub.port >/dev/null 2>>"$SERVER_LOG" \
     || ! tar -C "$c" --transform 's,^,stub/,' -cf - tests/e2e/support/orchestrator-stub.cjs tests/fixtures/config-context.json \
          | img_docker cp - "$IMG_NAME-stub:/" 2>>"$SERVER_LOG" \
     || ! img_docker start "$IMG_NAME-stub" >/dev/null 2>>"$SERVER_LOG"; then
    echo "[FAIL] client e2e — no Orchestrator stub beside the web image"; tail -5 "$SERVER_LOG"; stop_image_server; return 1
  fi
  port="$(img_docker port "$IMG_NAME" 3000/tcp | sed -n 's/^127\.0\.0\.1:\([0-9][0-9]*\)$/\1/p' | head -1)"
  [ -n "$port" ] || { echo "[FAIL] client e2e — the web image published no loopback port"; stop_image_server; return 1; }
  url="http://127.0.0.1:$port"
  export PLAYWRIGHT_BASE_URL="$url"
  local _ ready=0
  for _ in $(seq 1 120); do
    if node -e "fetch(process.env.PLAYWRIGHT_BASE_URL+'/dashboard').then(r=>process.exit(r.status<500?0:1),()=>process.exit(1))" 2>/dev/null; then ready=1; break; fi
    [ "$(img_docker inspect -f '{{.State.Running}}' "$IMG_NAME" 2>/dev/null)" = true ] || break
    sleep 0.5
  done
  if [ "$ready" != 1 ]; then
    echo "[FAIL] client e2e — the web image did not serve $url"; img_docker logs "$IMG_NAME" 2>&1 | tail -15; stop_image_server; return 1
  fi
  echo "client e2e: serving the built image $image ($(img_docker image inspect -f '{{.Id}}' "$image" 2>/dev/null)) at $url" >>"$SERVER_LOG"
  return 0
}

stop_image_server() {
  [ -n "$IMG_NAME" ] || return 0
  img_docker logs "$IMG_NAME" >>"$SERVER_LOG" 2>&1
  img_docker logs "$IMG_NAME-stub" >>"$SERVER_LOG" 2>&1
  img_docker rm --force "$IMG_NAME-stub" "$IMG_NAME" >/dev/null 2>&1
  IMG_NAME=""
  return 0
}
