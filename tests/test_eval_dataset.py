"""The evaluation dataset runs end to end with the reference policy (offline, no API keys)."""
from __future__ import annotations

import json
from pathlib import Path

from evals.run_eval import run_case, summarize

DATASET = json.loads((Path(__file__).resolve().parents[1] / "evals" / "dataset.json").read_text(encoding="utf-8"))


def test_reference_policy_passes_every_case(settings):
    results = [run_case(case, settings, "scripted") for case in DATASET["cases"]]
    failed = {r["id"]: r.get("checks") or r.get("error") for r in results if not r["success"]}
    assert not failed, failed
    summary = summarize(results)
    assert summary["task_success"] == 1.0 and summary["hitl_respected"] == 1.0
