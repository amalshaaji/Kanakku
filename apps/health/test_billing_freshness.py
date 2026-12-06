import json
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pytest
from scripts.check_billing_freshness import (
    HEALTH_STEP,
    MAX_RUNS,
    PROCESS_STEP,
    check_billing_freshness,
    main,
)

NOW = datetime(2026, 12, 6, 10, tzinfo=UTC)


def run(run_id=10, **changes):
    return {
        "id": run_id,
        "run_attempt": 2,
        "status": "completed",
        "conclusion": "success",
        "head_branch": "main",
        "event": "schedule",
        "path": ".github/workflows/billing.yml",
        **changes,
    }


def job(age=timedelta(minutes=15)):
    started = NOW - age
    return {
        "status": "completed",
        "conclusion": "success",
        "steps": [
            {
                "name": name,
                "status": "completed",
                "conclusion": "success",
                "started_at": (started + timedelta(seconds=index * 30)).isoformat(),
                "completed_at": (
                    started + timedelta(seconds=index * 30 + 20)
                ).isoformat(),
            }
            for index, name in enumerate((PROCESS_STEP, HEALTH_STEP))
        ],
    }


def reader(runs, jobs):
    def read(path):
        if path.startswith("workflows/"):
            return {"workflow_runs": runs}
        return {"jobs": jobs[path]}

    return read


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (timedelta(minutes=60), "fresh"),
        (timedelta(minutes=60, seconds=1), "stale"),
    ],
)
def test_freshness_uses_processing_start_instead_of_late_health_completion(
    age, expected
):
    record = job(age)
    record["steps"][1]["completed_at"] = NOW.isoformat()
    result = check_billing_freshness(
        reader([run()], {"runs/10/attempts/2/jobs?per_page=100": [record]}), now=NOW
    )
    assert result["status"] == expected


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("conclusion", ["skipped", "failure", "cancelled"])
def test_skipped_or_failed_processing_and_health_steps_never_count(index, conclusion):
    record = job()
    record["steps"][index]["conclusion"] = conclusion
    assert (
        check_billing_freshness(
            reader([run()], {"runs/10/attempts/2/jobs?per_page=100": [record]}), now=NOW
        )["status"]
        == "no_verified_maintenance"
    )


def test_steps_must_both_succeed_in_the_same_successful_job():
    processing, health, failed = job(), job(), job()
    processing["steps"] = processing["steps"][:1]
    health["steps"] = health["steps"][1:]
    failed["conclusion"] = "failure"
    assert (
        check_billing_freshness(
            reader(
                [run()],
                {"runs/10/attempts/2/jobs?per_page=100": [processing, health, failed]},
            ),
            now=NOW,
        )["status"]
        == "no_verified_maintenance"
    )


def test_manual_run_is_identified_and_current_attempt_is_checked():
    result = check_billing_freshness(
        reader(
            [run(event="workflow_dispatch", run_attempt=3)],
            {"runs/10/attempts/3/jobs?per_page=100": [job()]},
        ),
        now=NOW,
    )
    assert result["status"] == "fresh"
    assert result["event"] == "workflow_dispatch"  # Not proof of scheduled execution.


@pytest.mark.parametrize(
    "change",
    [
        {"head_branch": "other"},
        {"path": ".github/workflows/other.yml"},
        {"event": "pull_request"},
        {"status": "in_progress"},
        {"conclusion": "failure"},
    ],
)
def test_only_completed_main_billing_runs_qualify(change):
    assert (
        check_billing_freshness(reader([run(**change)], {}), now=NOW)["status"]
        == "no_verified_maintenance"
    )


@pytest.mark.parametrize(
    "stamp", ["invalid", "2026-12-06T09:45:00", "2099-01-01T00:00:00Z"]
)
def test_invalid_naive_or_future_step_dates_fail_closed(stamp):
    record = job()
    record["steps"][0]["started_at"] = stamp
    with pytest.raises(ValueError):
        check_billing_freshness(
            reader([run()], {"runs/10/attempts/2/jobs?per_page=100": [record]}), now=NOW
        )


def test_health_check_before_processing_finishes_is_rejected():
    record = job()
    record["steps"][1]["started_at"] = record["steps"][0]["started_at"]
    with pytest.raises(ValueError):
        check_billing_freshness(
            reader([run()], {"runs/10/attempts/2/jobs?per_page=100": [record]}), now=NOW
        )


def test_recent_rerun_of_old_work_cannot_hide_more_recent_processing():
    result = check_billing_freshness(
        reader(
            [run(12), run(10)],
            {
                "runs/12/attempts/2/jobs?per_page=100": [job(timedelta(hours=2))],
                "runs/10/attempts/2/jobs?per_page=100": [job()],
            },
        ),
        now=NOW,
    )
    assert result["run_id"] == 10
    assert result["status"] == "fresh"


def test_scan_is_bounded_and_no_runs_fail_closed():
    paths = []

    def read(path):
        paths.append(path)
        if path.startswith("workflows/"):
            return {"workflow_runs": [run(i + 1) for i in range(MAX_RUNS + 5)]}
        return {"jobs": []}

    assert check_billing_freshness(read, now=NOW)["status"] == "no_verified_maintenance"
    assert len(paths) == MAX_RUNS + 1
    assert (
        check_billing_freshness(reader([], {}), now=NOW)["status"]
        == "no_verified_maintenance"
    )


def test_api_failure_reports_no_token_or_response_text(capsys):
    with patch(
        "scripts.check_billing_freshness.github_reader",
        side_effect=RuntimeError("private-token and private response"),
    ):
        assert main() == 1
    assert json.loads(capsys.readouterr().out) == {"status": "verification_unavailable"}


@pytest.mark.parametrize("status", ["fresh", "stale", "no_verified_maintenance"])
def test_cli_returns_nonzero_for_missing_or_stale_maintenance(status, capsys):
    with (
        patch("scripts.check_billing_freshness.github_reader"),
        patch(
            "scripts.check_billing_freshness.check_billing_freshness",
            return_value={"status": status},
        ),
    ):
        assert main() == (0 if status == "fresh" else 1)
    assert json.loads(capsys.readouterr().out)["status"] == status
