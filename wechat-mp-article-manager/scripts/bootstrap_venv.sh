#!/usr/bin/env bash
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_DIR="${SKILL_DIR}/.venv"

if [[ ! -d "${VENV_DIR}" ]]; then
  python3 -m venv "${VENV_DIR}"
fi

"${VENV_DIR}/bin/python" -m pip install --upgrade pip
"${VENV_DIR}/bin/python" -m pip install -r "${SKILL_DIR}/scripts/requirements.txt"

echo "[OK] venv ready at: ${VENV_DIR}"
echo "Run:"
echo "  ${VENV_DIR}/bin/python ${SKILL_DIR}/scripts/wechat_mp_draft_upload.py --help"
