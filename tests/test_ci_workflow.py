# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: Copyright (C) 2026 Tobias Heinrich
"""ci.yml: the single check "Gate" stands for every test job, so no job may be missing from it."""
import re
from pathlib import Path

CI = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
JOBS = dict(re.findall(r"(?ms)^  ([a-z0-9-]+):\n(    .*?)(?=^  [a-z0-9-]+:\n|\Z)", CI.split("\njobs:\n", 1)[1]))


def _condition(job):
    return re.search(r"(?m)^    if: (.*)$", JOBS[job]).group(1)


def test_gate_waits_for_every_job_that_a_pull_request_runs():
    manual = {j for j in JOBS if _condition(j).startswith("github.event_name == 'workflow_dispatch'")}
    assert manual == {"testpaket", "exe-smoke"}
    needs = set(re.search(r"(?m)^    needs: \[(.*)\]$", JOBS["gate"]).group(1).split(", "))
    assert needs == set(JOBS) - manual - {"gate"}


def test_gate_runs_even_when_a_job_failed():
    # without always() a red job would leave the gate "skipped", which GitHub counts as passed
    assert _condition("gate").startswith("always() && ")
