"""Read-only signal that billing processing and its health check actually ran."""

import json
import os
from datetime import UTC, datetime, timedelta

from scripts.check_backup_freshness import MAX_RUNS, github_reader

MAX_AGE = timedelta(minutes=60)
PROCESS_STEP = "Process and reconcile billing"
HEALTH_STEP = "Check billing freshness and uncertain requests"


def check_billing_freshness(read, *, now=None):
    now = now or datetime.now(UTC)
    if now.utcoffset() is None:
        raise ValueError("Monitoring requires a timezone-aware clock.")
    runs = read(
        f"workflows/billing.yml/runs?branch=main&status=success&per_page={MAX_RUNS}"
    )["workflow_runs"]
    newest = None
    for run in runs[:MAX_RUNS]:
        if (
            run.get("status") != "completed"
            or run.get("conclusion") != "success"
            or run.get("head_branch") != "main"
            or run.get("event") not in {"schedule", "workflow_dispatch"}
            or run.get("path") != ".github/workflows/billing.yml"
        ):
            continue
        run_id, attempt = run["id"], run["run_attempt"]
        if (
            type(run_id) is not int
            or type(attempt) is not int
            or min(run_id, attempt) < 1
        ):
            raise ValueError("Invalid workflow attempt metadata.")
        jobs = read(f"runs/{run_id}/attempts/{attempt}/jobs?per_page=100")["jobs"]
        for job in jobs:
            if job.get("status") != "completed" or job.get("conclusion") != "success":
                continue
            steps = []
            for name in (PROCESS_STEP, HEALTH_STEP):
                matches = [
                    step for step in job.get("steps", []) if step.get("name") == name
                ]
                if len(matches) != 1:
                    break
                step = matches[0]
                if (
                    step.get("status") != "completed"
                    or step.get("conclusion") != "success"
                ):
                    break
                steps.append(step)
            if len(steps) != 2:
                continue
            times = [
                datetime.fromisoformat(step[key])
                for step in steps
                for key in ("started_at", "completed_at")
            ]
            if any(stamp.utcoffset() is None for stamp in times) or not (
                times[0] <= times[1] <= times[2] <= times[3] <= now
            ):
                raise ValueError("Invalid billing verification timestamps.")
            # A late completion or rerun cannot refresh old processing work.
            if newest is None or times[0] > newest["processing_started_at"]:
                newest = {
                    "processing_started_at": times[0],
                    "health_checked_at": times[3],
                    "run_id": run_id,
                    "event": run["event"],
                }
    if newest is None:
        return {"status": "no_verified_maintenance", "max_age_minutes": 60}
    started = newest.pop("processing_started_at")
    checked = newest.pop("health_checked_at")
    age = now - started
    return {
        **newest,
        "status": "fresh" if age <= MAX_AGE else "stale",
        "processing_started_at": started.isoformat(),
        "health_checked_at": checked.isoformat(),
        "age_minutes": round(age.total_seconds() / 60, 3),
        "max_age_minutes": 60,
    }


def main():
    try:
        result = check_billing_freshness(
            github_reader(
                os.environ.get("GITHUB_REPOSITORY", ""),
                os.environ.get("GITHUB_TOKEN", ""),
            )
        )
    except Exception:
        # Provider/API errors and read-only token values must not enter logs.
        print(json.dumps({"status": "verification_unavailable"}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "fresh" else 1


if __name__ == "__main__":
    raise SystemExit(main())
