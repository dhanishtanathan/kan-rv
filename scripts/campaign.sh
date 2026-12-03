#!/usr/bin/env bash
# Run a set of kernel configurations over all benchmarks and log each run.
#
# Usage: campaign.sh PHASE TAG CONFIG [CONFIG ...]
#   CONFIG  VARIANT:TARGET:PROFILE[:LABEL]   e.g. scalar:spike:0  rvv:spike:0:rvv_it1
#           LABEL sets KAN_LABEL; KAN_EXTRA_CFLAGS_<LABEL> (if set) is passed
#           as KAN_EXTRA_CFLAGS for that configuration.
# Env:     BENCHES (default "airfoil wine toyfn"), LIMIT (default 0 = all),
#          KAN_TB (testbench binary for rtl runs).
# Output:  results/raw/<PHASE>/<TAG>/<label>_<bench>_<target>[_prof].log
#          results/raw/<PHASE>/<TAG>/runs.csv   (scripts/parse_bench.py)
# Refuses to run if the tag directory already exists (results/raw is
# append-only). A run that fails or mismatches is logged and the campaign
# continues; the exit code is the number of failed runs.
set -uo pipefail
PHASE="$1"; TAG="$2"; shift 2
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/.." && pwd)"
OUT="$REPO/results/raw/$PHASE/$TAG"
[ -e "$OUT" ] && { echo "refusing to overwrite $OUT"; exit 2; }
mkdir -p "$OUT"
BENCHES="${BENCHES:-airfoil wine toyfn}"
LIMIT="${LIMIT:-0}"
fails=0
t0=$(date +%s)
echo "campaign phase=$PHASE tag=$TAG start-utc=$(date -u +%FT%TZ) configs=$*" | tee "$OUT/campaign.log"
for cfg in "$@"; do
    IFS=: read -r VARIANT TARGET PROFILE LABEL <<< "$cfg"
    LABEL="${LABEL:-$VARIANT}"
    var="KAN_EXTRA_CFLAGS_${LABEL}"
    for B in $BENCHES; do
        name="${LABEL}_${B}_${TARGET}"; [ "$PROFILE" = 1 ] && name="${name}_prof"
        KAN_LABEL="$LABEL" KAN_EXTRA_CFLAGS="${!var:-}" \
            bash "$HERE/kernel_run.sh" "$VARIANT" "$B" "$TARGET" "$PROFILE" "$LIMIT" \
            > "$OUT/$name.log" 2>&1
        rc=$?
        [ $rc -ne 0 ] && fails=$((fails + 1))
        echo "$name exit=$rc $(grep -h '^KANRV\|^TOTAL\|^RUN' "$OUT/$name.log" | tr '\n' ' ')" | tee -a "$OUT/campaign.log"
    done
done
python3 "$HERE/parse_bench.py" "$OUT/runs.csv" "$OUT"/*_*.log 2>&1 | tee -a "$OUT/campaign.log"
echo "end-utc=$(date -u +%FT%TZ) wall-s=$(( $(date +%s) - t0 )) failed-runs=$fails" | tee -a "$OUT/campaign.log"
exit $fails
