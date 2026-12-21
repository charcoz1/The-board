#!/bin/sh
# Wait until the live site serves cache number $1 (up to 6 minutes).
U=${BOARD_URL:-https://the-board-production-22952572.up.railway.app}
N=$1
[ -n "$N" ] || { echo "usage: wait_live.sh <cache number>" >&2; exit 2; }
i=0
while [ $i -lt 24 ]; do
  if curl -s -m 10 "$U/" | grep -q "engine.js?v=$N"; then echo "live: v$N after about $((i * 15))s"; exit 0; fi
  i=$((i + 1)); sleep 15
done
echo "NOT live after 6 minutes: check the Railway build log" >&2; exit 1
