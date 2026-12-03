#!/usr/bin/env bash
# Phase 1 verification: CP-1.3 property tests, then CP-1.2 Q-format sweep.
# Usage: phase1_verify.sh TAG   (results/raw is append-only; TAG names the run)
# Evidence: results/raw/phase1/cp1_3_pytest_<TAG>.log,
#           cp1_2_qsweep_<TAG>.csv, phase1_qsweep_<TAG>.log
set -uo pipefail
TAG="${1:?usage: phase1_verify.sh TAG}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT="$REPO/results/raw/phase1"
mkdir -p "$OUT"
source "$REPO/.venv/bin/activate"
cd "$REPO"

{
    echo "=== CP-1.3 property tests ($TAG) ==="
    echo "start-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    t0=$(date +%s)
    python -m pytest sw/golden/tests -v -p no:cacheprovider
    rc=$?
    echo "end-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)  wall-s: $(( $(date +%s) - t0 ))  pytest exit: $rc"
} 2>&1 | tee "$OUT/cp1_3_pytest_${TAG}.log"

{
    echo "=== CP-1.2 Q-format sweep ($TAG) ==="
    echo "start-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    t0=$(date +%s)
    python sw/golden/qsweep.py --tag "$TAG" --rec-f "${REC_F:-26,28,30}"
    rc=$?
    echo "end-utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)  wall-s: $(( $(date +%s) - t0 ))  exit: $rc"
} 2>&1 | tee "$OUT/phase1_qsweep_${TAG}.log"
