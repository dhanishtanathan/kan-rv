#!/usr/bin/env bash
# Phase 1: train benchmarks, export tables, CP-1.1 float-match check.
# Usage: phase1_train.sh TAG   (results/raw is append-only; TAG names the run)
# Evidence: results/raw/phase1/phase1_train_<TAG>.log, cp1_1_float_match_<TAG>.csv
set -uo pipefail
TAG="${1:?usage: phase1_train.sh TAG}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$REPO/results/raw/phase1"
mkdir -p "$OUT"
export TQDM_DISABLE=1
source "$REPO/.venv/bin/activate"
cd "$REPO"
{
    echo "=== Phase 1 training + CP-1.1 ($TAG) ==="
    echo "start-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    t0=$(date +%s)
    python --version
    python -c "import torch, kan; print('torch', torch.__version__)"
    python sw/mapping/train_benchmarks.py --tag "$TAG"
    rc=$?
    echo "end-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)  wall-s: $(( $(date +%s) - t0 ))  trainer exit: $rc"
} 2>&1 | tee "$OUT/phase1_train_${TAG}.log"
