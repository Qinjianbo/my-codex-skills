#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 ]]; then
  echo "Usage: $0 <post-title>"
  exit 1
fi

TITLE="$1"

ARCHIVES="public/archives/index.html"
if [[ ! -f "$ARCHIVES" ]]; then
  echo "Not found: $ARCHIVES (run hugo build first)"
  exit 1
fi

if command -v rg >/dev/null 2>&1; then
  LINE="$(rg -F -- "aria-label=\"post link to ${TITLE}\"" "$ARCHIVES" | head -n 1 || true)"
else
  LINE="$(grep -F -- "aria-label=\"post link to ${TITLE}\"" "$ARCHIVES" | head -n 1 || true)"
fi

if [[ -z "${LINE}" ]]; then
  echo "No match found for title: ${TITLE}"
  exit 2
fi

# Extract href="...".
URL="$(printf '%s\n' "$LINE" | sed -n 's/.*href=\"\\([^\"]*\\)\".*/\\1/p')"

if [[ -z "${URL}" ]]; then
  echo "Matched title but failed to extract URL from line:"
  echo "$LINE"
  exit 3
fi

echo "$URL"
