#!/usr/bin/env python3
"""Start the jobs of a workflow run again when GitHub had no machine for them.

Usage: retry_waiting_jobs.py RUN_ID

GitHub gives up on a job that no machine has picked up within 15 minutes, which happens with its
Macs. The run then counts as failed although nothing in it was tested. This starts those jobs
again until a machine takes each one. It stops at a job that failed by itself, and when the
branch has a newer run.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.parse
from collections.abc import Callable

RESTARTS = 8  # Two hours, at 15 minutes each.
Api = Callable[..., dict]


def api(path: str, *options: str) -> dict:
    repository = os.environ["GITHUB_REPOSITORY"]
    result = subprocess.run(["gh", "api", *options, f"repos/{repository}/actions/{path}"],
                            stdout=subprocess.PIPE, text=True, check=True)
    return json.loads(result.stdout or "{}")


def got_no_machine(job: dict) -> bool:
    return job["conclusion"] == "cancelled" and not job["runner_name"]


def retry(run_id: int, call: Api = api, sleep: Callable[[float], None] = time.sleep) -> str:
    """Start [run_id]'s waiting jobs again until each has a machine. Returns why it stopped."""
    while True:
        run = call(f"runs/{run_id}")
        jobs = call(f"runs/{run_id}/jobs?per_page=100")["jobs"]
        if run["status"] != "completed":
            if all(job["runner_name"] or job["status"] == "completed" for job in jobs):
                return "Every job has a machine."
            sleep(60)
            continue
        problems = [job for job in jobs if job["conclusion"] not in ("success", "skipped")]
        if not problems:
            return "Every job passed."
        failed = [job["name"] for job in problems if not got_no_machine(job)]
        if failed:
            return "Not started again, because of: " + ", ".join(failed)
        branch = urllib.parse.quote(run["head_branch"], safe="")
        newest = call(f"workflows/{run['workflow_id']}/runs?branch={branch}&per_page=1")["workflow_runs"]
        if newest and newest[0]["id"] != run["id"]:
            return "The branch has a newer run."
        # GitHub's own count: a restarted run that ends like this may start this workflow anew.
        attempt = run["run_attempt"]
        names = ", ".join(job["name"] for job in problems)
        if attempt > RESTARTS:
            raise SystemExit(f"Still no machine after {attempt} attempts: {names}")
        print(f"Attempt {attempt + 1}: starting again {names}", flush=True)
        call(f"runs/{run_id}/rerun-failed-jobs", "-X", "POST")
        sleep(60)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        raise SystemExit(__doc__)
    print(retry(int(sys.argv[1])))
