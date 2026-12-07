#!/usr/bin/env bash
# Puts a Bumperline Docker image through its paces on this machine, without touching an install you already run
# (its own containers, volume and port: 18420).
#
#   bash scripts/docker-test.sh                                   the published image (ghcr.io/d3isui/bumperline)
#   bash scripts/docker-test.sh bumperline:local                  one you built (docker build -t bumperline:local .)
#   bash scripts/docker-test.sh IMAGE --platform linux/arm64 --quick     the ARM image, through emulation
#   bash scripts/docker-test.sh IMAGE --gpu                       also try the graphics card (/dev/dri or NVIDIA)
#
# Checks: it starts on a new volume and through a published port; time zone; the setup check sees what Docker
# changes (inside-Docker address, no TZ, BUMPERLINE_URL, host networking); the self-test inside the container
# (ffmpeg, HDR, a folder channel, Stats for Nerds, report, backup); health; restart from the admin page; a clean
# docker stop; settings and the signing key surviving a new container; a data folder it can't write; --user.
# Needs docker, plus curl for the port checks. Exits 1 if anything failed.
set -u
IMAGE=${1:-ghcr.io/d3isui/bumperline:latest}
[ $# -gt 0 ] && shift
PLATFORM=() QUICK=0 GPU=0
while [ $# -gt 0 ]; do
  case "$1" in
    --platform) PLATFORM=(--platform "$2"); shift 2 ;;
    --quick) QUICK=1; shift ;;
    --gpu) GPU=1; shift ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
done
HERE=$(cd "$(dirname "$0")" && pwd)
PORT=18420
N=bltest
VOL=bltest-data
WORK=$(mktemp -d)
PASSES=0 FAILS=0 FAILED=""
pass() { echo "PASS  $*"; PASSES=$((PASSES + 1)); }
fail() { echo "FAIL  $*"; FAILS=$((FAILS + 1)); FAILED="$FAILED; $1"; }
check() { if eval "$2"; then pass "$1"; else fail "$1" "${3:-}"; fi; }
gone() { docker rm -f "$@" >/dev/null 2>&1 || true; }
asroot() { docker run --rm "${PLATFORM[@]}" --user 0 --entrypoint sh -v "$WORK:/w" "$IMAGE" -c "$1"; }
cleanup() {
  gone $N ${N}2 ${N}3
  docker volume rm -f $VOL >/dev/null 2>&1 || true
  asroot "rm -rf /w/*" >/dev/null 2>&1 || true
  rm -rf "$WORK" 2>/dev/null || true
}
trap cleanup EXIT
SLOW=1; [ ${#PLATFORM[@]} -gt 0 ] && SLOW=4          # emulated: everything takes longer

# the server answers inside the container (no curl needed on this machine)
up() {
  local i
  for i in $(seq 1 $((60 * SLOW))); do
    docker exec "$1" python -c "import os,urllib.request;urllib.request.urlopen('http://127.0.0.1:%s/api/tvapp/hello' % os.environ.get('BUMPERLINE_PORT','8420'),timeout=5)" >/dev/null 2>&1 && return 0
    [ "$(docker inspect -f '{{.State.Running}}' "$1" 2>/dev/null)" = "true" ] || return 1
    sleep 2
  done
  return 1
}
# GET an API path inside the container; prints the JSON
get() { docker exec "$1" python -c "import os,sys,urllib.request;sys.stdout.write(urllib.request.urlopen('http://127.0.0.1:%s/api/$2' % os.environ.get('BUMPERLINE_PORT','8420'),timeout=120).read().decode())"; }
post() {
  local body=${3:-}
  [ -n "$body" ] || body='{}'
  docker exec "$1" python -c "import os,sys,urllib.request;r=urllib.request.Request('http://127.0.0.1:%s/api/$2' % os.environ.get('BUMPERLINE_PORT','8420'),data=sys.argv[1].encode(),method='POST',headers={'Content-Type':'application/json'});sys.stdout.write(urllib.request.urlopen(r,timeout=60).read().decode())" "$body"
}
# one setup check by id: "status|detail"
diag() { get "$1" diag/checks | docker exec -i "$1" python -c "import json,sys;c=[x for x in json.load(sys.stdin)['checks'] if x['id']=='$2'];print(c[0]['status']+'|'+c[0]['detail'] if c else 'none|')"; }
start() { gone "$1"; docker run -d --name "$@" >/dev/null; }

echo "== Image: $IMAGE ${PLATFORM[*]}"
docker pull "${PLATFORM[@]}" "$IMAGE" >/dev/null 2>&1 || echo "(not pulled: using the local copy)"
docker image inspect "$IMAGE" >/dev/null 2>&1 || { echo "FAIL  no such image: $IMAGE"; exit 1; }
docker run --rm "${PLATFORM[@]}" --entrypoint sh "$IMAGE" -c 'echo "      $(uname -m), $(ffmpeg -hide_banner -version | head -1), $(python --version)"; dpkg-query -W -f "      \${Package} \${Version}\n" "intel-media-va-driver*" mesa-va-drivers vainfo 2>/dev/null || true'

echo "== 1. A new volume, a published port"
start $N "${PLATFORM[@]}" -p $PORT:8420 -e TZ=America/Chicago -v $VOL:/data "$IMAGE"
if ! up $N; then fail "starts"; docker logs $N 2>&1 | tail -30; exit 1; fi
pass "starts"
if command -v curl >/dev/null; then
  check "reachable through the published port" "curl -sf --max-time 10 http://127.0.0.1:$PORT/api/tvapp/hello | grep -q bumperline"
fi
check "time zone from TZ" "[ \"\$(docker exec $N date +%Z)\" = CST ] || [ \"\$(docker exec $N date +%Z)\" = CDT ]"
check "runs as user 1000" "[ \"\$(docker exec $N id -u)\" = 1000 ]"
check "data folders made" "docker exec $N sh -c 'test -d /data/tvapp -a -d /data/keys -a -d /data/tools -a -f /data/config.json'"
a=$(diag $N address); echo "      address check: $a"
check "warns that a bridge address only works inside Docker" 'echo "$a" | grep -q "^warn|.*inside Docker"'
check "update page says how to update in Docker" "get $N update | grep -q '\"docker\": true'"
echo "== 2. The self-test inside the container"
docker cp "$HERE/docker_selftest.py" $N:/tmp/docker_selftest.py
if [ $QUICK = 1 ]; then docker exec $N python /tmp/docker_selftest.py --quick; else docker exec $N python /tmp/docker_selftest.py; fi
check "self-test" "[ $? = 0 ]"

if [ $QUICK = 0 ]; then
  echo "== 3. Health, restart, stop"
  h=""
  for i in $(seq 1 45); do h=$(docker inspect -f '{{.State.Health.Status}}' $N); [ "$h" = healthy ] && break; sleep 4; done
  check "Docker health check: healthy" '[ "$h" = healthy ]'
  post $N server/restart >/dev/null 2>&1
  sleep 3
  check "restart from the admin page comes back" "up $N"
  check "…without Docker restarting the container" "[ \"\$(docker inspect -f '{{.RestartCount}}' $N)\" = 0 ]"
  docker exec $N sh -c 'echo test > /data/keys/selftest.keystore'
  t0=$(date +%s)
  docker stop -t 30 $N >/dev/null
  t=$(($(date +%s) - t0)); code=$(docker inspect -f '{{.State.ExitCode}}' $N)
  echo "      docker stop took ${t}s, exit code $code"
  check "stops cleanly within Docker's 10 seconds" "[ $t -lt 10 ]"
  check "…with a clean exit code" "[ $code = 0 ] || [ $code = 143 ]"
  docker logs $N 2>&1 | grep -iE "traceback|exception" | head -5

  echo "== 4. A new container on the same volume"
  start $N "${PLATFORM[@]}" -p $PORT:8420 -e TZ=America/Chicago -v $VOL:/data "$IMAGE"
  check "starts again" "up $N"
  check "settings kept" "get $N settings | grep -q '\"stats_for_nerds\": true'"
  check "channels kept" "get $N channels | grep -q Selftest"
  check "signing key folder kept" "docker exec $N test -f /data/keys/selftest.keystore"
  gone $N

  echo "== 5. Addresses"
  start $N "${PLATFORM[@]}" -p $PORT:8420 -v $VOL:/data -e BUMPERLINE_URL=http://192.168.1.50:8420 "$IMAGE"
  up $N
  a=$(diag $N address); echo "      address check: $a"
  check "BUMPERLINE_URL is used" 'echo "$a" | grep -q "^ok|http://192.168.1.50:8420"'
  t=$(diag $N timezone); echo "      time zone check: $t"
  check "no TZ: the setup check says so" 'echo "$t" | grep -q "^warn|"'
  gone $N
  start $N "${PLATFORM[@]}" --network host -e BUMPERLINE_PORT=$PORT -e TZ=America/Chicago -v $VOL:/data "$IMAGE"
  if up $N; then
    a=$(diag $N address); echo "      address check (host networking): $a"
    check "host networking: a real address" 'echo "$a" | grep -q "^ok|"'
    command -v curl >/dev/null && check "host networking: reachable" "curl -sf --max-time 10 http://127.0.0.1:$PORT/api/tvapp/hello | grep -q bumperline"
  else
    fail "host networking starts" "(Docker Desktop: turn on host networking in Settings → Resources → Network)"
  fi
  gone $N

  echo "== 6. The data folder's owner"
  mkdir -p "$WORK/rootdata" "$WORK/otheruser" "$WORK/leftover"
  asroot "chown 0:0 /w/rootdata && chmod 755 /w/rootdata && chown 4321:4321 /w/otheruser && chown 1000:1000 /w/leftover && touch /w/leftover/config.json && chown 0:0 /w/leftover/config.json && chmod 644 /w/leftover/config.json"
  gone ${N}2; docker run -d --name ${N}2 "${PLATFORM[@]}" -v "$WORK/rootdata:/data" "$IMAGE" >/dev/null
  sleep $((5 * SLOW))
  check "a folder it can't write: it stops and says why" "[ \"\$(docker inspect -f '{{.State.Running}}' ${N}2)\" = false ] && docker logs ${N}2 2>&1 | grep -q \"can't write to /data\""
  gone ${N}2
  start ${N}2 "${PLATFORM[@]}" --user 4321:4321 -v "$WORK/otheruser:/data" "$IMAGE"
  check "--user with the folder's owner works" "up ${N}2"
  gone ${N}2
  start ${N}3 "${PLATFORM[@]}" -v "$WORK/leftover:/data" "$IMAGE"
  sleep $((5 * SLOW))
  check "warns about files left by another user" "docker logs ${N}3 2>&1 | grep -q \"can't change some files\""
  gone ${N}3
fi

if [ $GPU = 1 ]; then
  echo "== 7. Graphics card"
  if [ -e /dev/dri ]; then
    groups=$(stat -c '%g' /dev/dri/render* 2>/dev/null | sort -u | sed 's/^/--group-add /' | tr '\n' ' ')
    # shellcheck disable=SC2086
    start $N "${PLATFORM[@]}" --device /dev/dri $groups -v $VOL:/data "$IMAGE"
    up $N
    post $N settings '{"video_encoder":"h264_vaapi"}' >/dev/null
    sleep 2
    e=$(diag $N encoder); echo "      encoder check: $e"
    check "VAAPI encoder (Intel/AMD) works" 'echo "$e" | grep -q "^ok|"'
    post $N settings '{"video_encoder":"libx264"}' >/dev/null
    gone $N
  else
    echo "      no /dev/dri on this machine: Intel/AMD not tried"
  fi
  if command -v nvidia-smi >/dev/null; then
    start $N "${PLATFORM[@]}" --gpus all -e NVIDIA_DRIVER_CAPABILITIES=all -v $VOL:/data "$IMAGE"
    if up $N; then
      post $N settings '{"video_encoder":"h264_nvenc"}' >/dev/null
      sleep 2
      e=$(diag $N encoder); echo "      encoder check: $e"
      check "NVENC encoder (NVIDIA) works" 'echo "$e" | grep -q "^ok|"'
      post $N settings '{"video_encoder":"libx264"}' >/dev/null
    else
      fail "starts with --gpus all" "(is the NVIDIA Container Toolkit installed?)"
    fi
    gone $N
  else
    echo "      no nvidia-smi on this machine: NVIDIA not tried"
  fi
fi

echo
echo "$PASSES passed, $FAILS failed${FAILED:+: ${FAILED#; }}"
[ $FAILS = 0 ]
