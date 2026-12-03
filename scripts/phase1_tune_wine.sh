#!/usr/bin/env bash
# Phase 1: Wine hyperparameter search (validation folds from the training
# split only; the test split is never touched). Usage: phase1_tune_wine.sh TAG
# Evidence: results/raw/phase1/wine_tuning_<TAG>.{csv,log}
set -euo pipefail
TAG="${1:?usage: phase1_tune_wine.sh TAG}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG="$REPO/results/raw/phase1/wine_tuning_${TAG}.log"
source "$REPO/.venv/bin/activate"
cd "$REPO"
export TQDM_DISABLE=1
{
    echo "=== Phase 1 Wine tuning ($TAG) ==="
    echo "start-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    t0=$(date +%s)
    rc=0
    python sw/mapping/tune_wine.py --tag "$TAG" "${@:2}" || rc=$?
    echo "end-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)  wall-s: $(( $(date +%s) - t0 ))  exit: $rc"
} 2>&1 | tee "$LOG"
