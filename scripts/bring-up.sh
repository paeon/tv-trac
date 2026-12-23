#!/usr/bin/env bash
# bring-up.sh — mount powered-on drives and restart the TV-Trac container.
#
# After powering on your removable/backup drives (or waking the Kodi/SMB host),
# run this to (re)mount them and recreate the container so its bind mounts see
# the drives. The Pi boots cleanly without the drives (nofail); this script
# brings them online afterwards.
#
# Usage:
#   chmod +x scripts/bring-up.sh
#   ./scripts/bring-up.sh
set -euo pipefail

# --- Config ---------------------------------------------------------------
STACK_DIR="${STACK_DIR:-/opt/stacks/tv-trac}"   # dir containing docker-compose.yml
APP_URL="${APP_URL:-http://localhost:8000}"

# Mountpoints to report on (one per line). `mount -a` does the actual mounting
# from /etc/fstab; this list only reports status. Add every drive here.
MOUNTS=(
  /media/tony/data1        # main USB data drive
  /media/tony/koditv       # Kodi SMB share
  /media/tony/kodimovies   # Kodi SMB share
)
# --------------------------------------------------------------------------

echo "==> Mounting fstab entries that are now available…"
sudo mount -a || true

echo
echo "==> Drive status:"
missing=0
for m in "${MOUNTS[@]}"; do
  if mountpoint -q "$m" 2>/dev/null; then
    printf "  OK   %s\n" "$m"
  else
    printf "  MISS %s   (powered on? Kodi reachable?)\n" "$m"
    missing=$((missing + 1))
  fi
done

if [ "$missing" -gt 0 ]; then
  echo
  echo "  $missing drive(s) not mounted — the app will still start, but those"
  echo "  destinations will show 'not mounted' on the Files page."
fi

echo
echo "==> Recreating the container so it sees the current mounts…"
cd "$STACK_DIR"
docker compose up -d --force-recreate

echo
echo "==> Waiting for the app…"
for _ in $(seq 1 30); do
  if curl -fsS -o /dev/null "$APP_URL/" 2>/dev/null; then
    break
  fi
  sleep 1
done

echo
echo "==> Files-page root status:"
curl -s "$APP_URL/api/files/roots" || true
echo
echo
echo "Done."
