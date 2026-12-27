"""Jobs that GitHub had no machine for are started again; real failures are not."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import retry_waiting_jobs  # noqa: E402

LINUX = {"name": "Linux", "status": "completed", "conclusion": "success", "runner_name": "runner 1"}
NO_MAC = {"name": "Mac", "status": "completed", "conclusion": "cancelled", "runner_name": ""}


class GitHub:
    """One workflow run. [attempts] holds its Mac job after each start."""

    def __init__(self, *attempts: dict, newest: int = 7) -> None:
        self.attempts = list(attempts)
        self.newest = newest
        self.starts = 1
        self.waits = 0

    def __call__(self, path: str, *options: str) -> dict:
        job = self.attempts[min(self.starts, len(self.attempts)) - 1]
        if path == "runs/7/rerun-failed-jobs" and options == ("-X", "POST"):
            self.starts += 1
            return {}
        if path == "runs/7":
            return {"id": 7, "status": job["status"], "workflow_id": 3, "head_branch": "main", "run_attempt": self.starts}
        if path == "runs/7/jobs?per_page=100":
            return {"jobs": [LINUX, job]}
        if path == "workflows/3/runs?branch=main&per_page=1":
            return {"workflow_runs": [{"id": self.newest}]}
        raise AssertionError(path)

    def sleep(self, _seconds: float) -> None:
        self.waits += 1


class RetryTests(unittest.TestCase):
    def retry(self, github: GitHub) -> str:
        return retry_waiting_jobs.retry(7, github, github.sleep)

    def test_a_job_without_a_machine_is_started_until_it_gets_one(self) -> None:
        running = {**NO_MAC, "status": "in_progress", "conclusion": None, "runner_name": "Mac 5"}
        github = GitHub(NO_MAC, NO_MAC, running)
        self.assertEqual(self.retry(github), "Every job has a machine.")
        self.assertEqual(github.starts, 3)

    def test_a_job_that_still_waits_is_left_waiting(self) -> None:
        github = GitHub(NO_MAC, {**NO_MAC, "status": "queued", "conclusion": None})
        done = {**NO_MAC, "conclusion": "success", "runner_name": "Mac 5"}

        def sleep(_seconds: float) -> None:
            github.waits += 1
            if github.waits == 5:
                github.attempts[1] = done

        self.assertEqual(retry_waiting_jobs.retry(7, github, sleep), "Every job passed.")
        self.assertEqual((github.starts, github.waits), (2, 5))

    def test_a_real_failure_is_not_started_again(self) -> None:
        for job in ({**NO_MAC, "conclusion": "failure", "runner_name": "Mac 5"},
                    {**NO_MAC, "runner_name": "Mac 5"}):  # Cancelled by a person, or by its time limit.
            github = GitHub(job)
            self.assertIn("Mac", self.retry(github))
            self.assertEqual(github.starts, 1)

    def test_an_older_run_does_not_replace_the_newest(self) -> None:
        github = GitHub(NO_MAC, newest=8)
        self.assertEqual(self.retry(github), "The branch has a newer run.")
        self.assertEqual(github.starts, 1)

    def test_it_gives_up_in_the_end(self) -> None:
        github = GitHub(NO_MAC)
        for _workflow_run in range(2):  # The last attempt can start the workflow for the same run again.
            with self.assertRaises(SystemExit):
                self.retry(github)
            self.assertEqual(github.starts, 1 + retry_waiting_jobs.RESTARTS)


if __name__ == "__main__":
    unittest.main()
