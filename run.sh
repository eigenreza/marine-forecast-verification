#!/usr/bin/env sh
# Run the project on Linux or macOS: ./run.sh <command>
#   setup     create .venv, install the package and the web dependencies
#   test      lint and unit tests
#   daily     the daily run (ingest, collocate, verify, correct, publish to data/published/site)
#   weekly    retrain, promotion decision, drift report, publish
#   backfill  replay a period: ./run.sh backfill 2026-11-01 2026-11-20
#   api       start the API on http://localhost:8000 (docs at /docs)
#   web       build the site and preview it with the local data on http://localhost:4173
set -eu
cd "$(dirname "$0")"
PY=.venv/bin/python

log() {
  mkdir -p data/work/logs/scheduled
  echo "data/work/logs/scheduled/$1_$(date -u +%Y-%m-%d).log"
}

case "${1:-help}" in
  setup)
    [ -x "$PY" ] || python3.12 -m venv .venv
    "$PY" -m pip install --upgrade pip
    "$PY" -m pip install -e ".[dev]"
    (cd web && npm ci)
    ;;
  test)
    "$PY" -m ruff check src tests
    "$PY" -m pytest -q -m "not network"
    ;;
  daily) "$PY" -m mfv.cli daily >>"$(log daily)" 2>&1 ;;
  weekly) "$PY" -m mfv.cli weekly >>"$(log weekly)" 2>&1 ;;
  backfill) "$PY" -m mfv.cli backfill --start "$2" --end "$3" ;;
  api) MFV_DATA_SOURCE="$PWD/data/published/site" "$PY" -m uvicorn mfv.api.app:app --port 8000 ;;
  web)
    cd web && npm run build
    mkdir -p .preview && cp -r dist/. .preview/
    [ -e .preview/data ] || ln -s ../../data/published/site/data .preview/data
    npx vite preview --outDir .preview --port 4173
    ;;
  *) sed -n '2,9p' "$0" ;;
esac
