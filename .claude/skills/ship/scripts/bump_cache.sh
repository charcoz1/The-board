#!/bin/sh
# Bump the static cache-buster (?v=N -> ?v=N+1) everywhere it is pinned. Prints the new number.
set -e
cd "$(git rev-parse --show-toplevel)"
OLD=$(grep -oh 'engine\.js?v=[0-9]*' dashboard/static/index.html | head -1 | sed 's/.*v=//')
[ -n "$OLD" ] || { echo "could not find the current cache number" >&2; exit 1; }
NEW=$((OLD + 1))
for f in dashboard/static/index.html dashboard/static/*.js tests/*.py; do
  LC_ALL=C sed -i.bak "s/?v=$OLD/?v=$NEW/g" "$f" && rm -f "$f.bak"
done
echo "$NEW"
