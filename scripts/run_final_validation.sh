#!/usr/bin/env bash

set -uo pipefail

REPORT_DIR="reports/final_validation"

mkdir -p "$REPORT_DIR"

SUMMARY="$REPORT_DIR/summary.txt"

: > "$SUMMARY"

passed=0
failed=0
skipped=0

run_check() {
    local module="$1"
    local name="${module##*.}"
    local logfile="$REPORT_DIR/${name}.txt"
    local help_output
    local status
    local args=()

    echo
    echo "================================================"
    echo "RUNNING: $name"
    echo "================================================"

    if [[ ! -f "${module//.//}.py" ]]; then
        echo "[SKIPPED] $name : file unavailable" | tee -a "$SUMMARY"
        skipped=$((skipped + 1))
        return
    fi

    # Conservative screening for potentially state-changing operations.
    if grep -Eq \
        '\.commit[[:space:]]*\(|\.apply_async[[:space:]]*\(|\.delay[[:space:]]*\(|\.payment_link\.create[[:space:]]*\(|\.flushall[[:space:]]*\(|\.flushdb[[:space:]]*\(' \
        "${module//.//}.py"; then

        echo "[SKIPPED] $name : requires isolation review" | tee -a "$SUMMARY"
        skipped=$((skipped + 1))
        return
    fi

    help_output=$(python -m "$module" --help 2>&1)
    status=$?

    if [[ "$status" -ne 0 ]]; then
        printf '%s\n' "$help_output" > "$logfile"

        echo "[FAILED] $name : startup/help error" | tee -a "$SUMMARY"
        failed=$((failed + 1))
        return
    fi

    if ! grep -qi 'usage:' <<< "$help_output"; then
        printf '%s\n' "$help_output" > "$logfile"

        echo "[REVIEW] $name : no standard CLI help" | tee -a "$SUMMARY"
        skipped=$((skipped + 1))
        return
    fi

    if grep -q -- '--mode' <<< "$help_output"; then
        if grep -qi 'linux' <<< "$help_output"; then
            args+=(--mode linux)
        else
            echo "[SKIPPED] $name : unsupported mode" | tee -a "$SUMMARY"
            skipped=$((skipped + 1))
            return
        fi
    fi

    python -m "$module" "${args[@]}" > "$logfile" 2>&1

    status=$?

    tail -n 12 "$logfile"

    if [[ "$status" -eq 0 ]]; then
        echo "[PASSED] $name" | tee -a "$SUMMARY"
        passed=$((passed + 1))
    else
        echo "[FAILED] $name : exit $status" | tee -a "$SUMMARY"
        failed=$((failed + 1))
    fi
}

echo "PAYREVIVE FINAL VALIDATION"
echo "Started: $(date)"

# PART 3.2 — Recovery context and decisions

run_check scripts.verify_recovery_context
run_check scripts.verify_recovery_decision

# PART 3.3 — Recovery execution

run_check scripts.verify_recovery_execution_model
run_check scripts.verify_recovery_execution
run_check scripts.verify_recovery_action_handlers

# PART 3.4 — Outcomes and rewards

run_check scripts.verify_outcome_classification
run_check scripts.verify_recovery_reward

# PART 3.5 — Feedback and learning

run_check scripts.verify_feedback_architecture
run_check scripts.verify_recovery_learning

# PART 4 — Analytics and reports

run_check scripts.verify_analytics_architecture
run_check scripts.verify_payment_analytics
run_check scripts.verify_prediction_analytics
run_check scripts.verify_recovery_analytics
run_check scripts.verify_outcome_analytics
run_check scripts.verify_analytics_aggregation
run_check scripts.verify_analytics_reports

echo
echo "================================================"

{
    echo "FINAL VALIDATION SUMMARY"
    echo "================================================"
    echo "Total scripts : $((passed + failed + skipped))"
    echo "Passed        : $passed"
    echo "Failed        : $failed"
    echo "Skipped       : $skipped"
    echo "Completed     : $(date)"

    if [[ "$failed" -gt 0 ]]; then
        echo "Status        : FAILED"
    elif [[ "$skipped" -gt 0 ]]; then
        echo "Status        : PARTIAL"
    else
        echo "Status        : PASSED"
    fi

} | tee -a "$SUMMARY"

echo "Report: $SUMMARY"

if [[ "$failed" -gt 0 ]]; then
    exit 1
elif [[ "$skipped" -gt 0 ]]; then
    exit 2
fi

exit 0
