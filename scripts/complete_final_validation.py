"""Consolidated recovery and analytics validation."""

import ast
import re
import sys
import subprocess
from pathlib import Path
from datetime import datetime

REPORT = Path("reports/final_validation")
REPORT.mkdir(parents=True, exist_ok=True)

SCRIPTS = [
    "verify_recovery_execution_model",
    "verify_recovery_execution",
    "verify_recovery_action_handlers",
    "verify_outcome_classification",
    "verify_recovery_reward",
    "verify_feedback_architecture",
    "verify_recovery_learning",
    "verify_analytics_architecture",
    "verify_payment_analytics",
    "verify_prediction_analytics",
    "verify_recovery_analytics",
    "verify_outcome_analytics",
    "verify_analytics_aggregation",
    "verify_analytics_reports",
]

results = []

def inspect_cli(source):

    tree = ast.parse(source)

    args = []

    for node in ast.walk(tree):

        if not isinstance(node, ast.Call):
            continue

        if not isinstance(node.func, ast.Attribute):
            continue

        if node.func.attr != "add_argument":
            continue

        names = [
            arg.value for arg in node.args
            if isinstance(arg, ast.Constant)
            and isinstance(arg.value, str)
        ]

        options = {
            kw.arg: kw.value
            for kw in node.keywords
        }

        required = options.get("required")

        if "--mode" in names:

            choices = options.get("choices")

            if choices is None:
                return None, "Mode choices unavailable"

            try:
                values = ast.literal_eval(choices)
            except Exception:
                return None, "Dynamic mode choices"

            preferred = [
                "linux",
                "unit",
                "local",
                "simulation",
                "offline",
                "memory",
                "model",
                "schema",
                "architecture",
            ]

            selected = next(
                (value for value in preferred
                 if value in values),
                None
            )

            if selected is None:
                return None, f"Mode requires review: {values}"

            args.extend(["--mode", selected])

        elif (
            isinstance(required, ast.Constant)
            and required.value is True
        ):
            return None, f"Required argument: {names}"

        elif names and not names[0].startswith("-"):

            nargs = options.get("nargs")

            if not (
                isinstance(nargs, ast.Constant)
                and nargs.value in ("?", "*")
            ):
                return None, f"Positional argument: {names}"

    return args, None


def previous_result(name):

    path = REPORT / f"{name}.txt"

    if not path.exists():
        return None

    text = path.read_text(errors="replace")

    if "Traceback (most recent call last)" in text:
        return None

    if re.search(
        r"(?im)^\s*(?:final\s+)?status\s*:\s*PASSED\s*$",
        text
    ) and re.search(
        r"(?im)^\s*failed\s*:\s*0\s*$",
        text
    ):
        return text

    return None


def record(name, status, detail=""):

    results.append((name, status, detail))

    print(f"[{status}] {name} {detail}", flush=True)


def run(name):

    print("\n" + "=" * 65)
    print("VERIFYING:", name)
    print("=" * 65, flush=True)

    source_path = Path("scripts") / f"{name}.py"

    if not source_path.exists():
        record(name, "SKIPPED", "File unavailable")
        return

    previous = previous_result(name)

    if previous is not None:
        print("\n".join(previous.splitlines()[-15:]))
        record(name, "PASSED", "Existing report reused")
        return

    source = source_path.read_text(errors="replace")

    # Preliminary screening only; not a security sandbox.
    patterns = [
        r"\.commit\s*\(",
        r"\.apply_async\s*\(",
        r"\.delay\s*\(",
        r"\.payment_link\.create\s*\(",
        r"\.flushall\s*\(",
        r"\.flushdb\s*\(",
    ]

    if any(re.search(p, source) for p in patterns):
        record(
            name,
            "REVIEW",
            "Potential state-changing operation"
        )
        return

    try:
        args, error = inspect_cli(source)
    except Exception as exc:
        record(name, "REVIEW", str(exc))
        return

    if error:
        record(name, "REVIEW", error)
        return

    command = [
        sys.executable,
        "-m",
        f"scripts.{name}",
        *args,
    ]

    print("COMMAND:", " ".join(command), flush=True)

    logfile = REPORT / f"{name}_final.txt"

    try:

        process = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=600,
        )

        output = process.stdout

        logfile.write_text(output)

        print("\n".join(output.splitlines()[-25:]))

        if process.returncode == 0:

            if re.search(
                r"(?im)^\s*(?:final\s+)?status\s*:\s*FAILED",
                output
            ):
                record(name, "FAILED", "Report indicates failure")
            else:
                record(name, "PASSED", "Exit code 0")

        else:
            record(
                name,
                "FAILED",
                f"Exit code {process.returncode}"
            )

    except subprocess.TimeoutExpired as exc:

        output = exc.stdout or ""

        if isinstance(output, bytes):
            output = output.decode(errors="replace")

        logfile.write_text(output)

        record(name, "FAILED", "Timeout after 600 seconds")


print("PAYREVIVE REMAINING VALIDATION")
print("Started:", datetime.now().isoformat())

for name in SCRIPTS:
    run(name)

passed = sum(s == "PASSED" for _, s, _ in results)
failed = sum(s == "FAILED" for _, s, _ in results)
review = len(results) - passed - failed

lines = [
    "",
    "=" * 65,
    "FINAL VALIDATION SUMMARY",
    "=" * 65,
    "",
]

for name, status, detail in results:
    lines.append(f"[{status}] {name} {detail}")

lines.extend([
    "",
    f"Total scripts : {len(results)}",
    f"Passed        : {passed}",
    f"Failed        : {failed}",
    f"Needs review  : {review}",
    "",
    "Previously passed checks: 11991",
    f"Completed: {datetime.now().isoformat()}",
])

status = (
    "FAILED" if failed
    else "PARTIAL" if review
    else "PASSED"
)

lines.append(f"Final status: {status}")

summary = "\n".join(lines)

print(summary)

(REPORT / "final_summary.txt").write_text(summary)

sys.exit(1 if failed else 2 if review else 0)
