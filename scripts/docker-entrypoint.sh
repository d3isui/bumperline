#!/bin/sh
# Container start: make the data volume's folders (a new, empty volume or a bind-mounted folder has none yet), then
# start the server. Runs as the container's user, which needs to be able to write to /data.
set -e
DATA="${BUMPERLINE_DATA:-/data}"
if ! mkdir -p "$DATA/tvapp" "$DATA/keys" "$DATA/tools" "$DATA/home" 2>/dev/null || [ ! -w "$DATA" ]; then
  echo "Bumperline can't write to $DATA (running as user $(id -u), group $(id -g))." >&2
  echo "Give that user the folder (e.g. sudo chown -R $(id -u):$(id -g) /path/to/your/data), or set 'user:' in" >&2
  echo "docker-compose.yml to the user that owns it." >&2
  exit 1
fi
# files left by a container that ran as another user (often root): the server couldn't save over them
stuck=$(find "$DATA" -maxdepth 2 ! -writable 2>/dev/null | head -3)
if [ -n "$stuck" ]; then
  echo "Warning: user $(id -u) can't change some files in $DATA, so saving settings may fail:" >&2
  echo "$stuck" | sed 's/^/  /' >&2
  echo "Fix: sudo chown -R $(id -u):$(id -g) /path/to/your/data (the folder mounted as $DATA)" >&2
fi
[ -f "$DATA/tvapp/README.txt" ] || cp /app/web/app.dist/README.txt "$DATA/tvapp/" 2>/dev/null || true
exec "$@"
