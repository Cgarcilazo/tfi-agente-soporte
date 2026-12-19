"""Runs the evaluation dataset and writes results to evals/results/.

    python -m evals.run_eval --planner scripted     # offline, deterministic (CI)
    python -m evals.run_eval --planner gemini      # the real agent (needs GEMINI_API_KEY)

Each case runs on a fresh mock backend and a fresh data directory. The operator decisions
come from the case (`review`). A case succeeds only if every check passes.
"""
from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from soporte_agent.agent import HumanDecision
from soporte_agent.backends.mock import MockBackend
from soporte_agent.config import Settings, get_settings
from soporte_agent.service import SupportAgentService
from soporte_agent.tools import TOOLS

ROOT = Path(__file__).resolve().parent
# USD per million tokens for gemini-3.1-flash-lite, as given in the course material (class 1).
PRICE_IN, PRICE_OUT = 0.25, 1.50


def run_case(case: dict[str, Any], settings: Settings, planner_name: str) -> dict[str, Any]:
    backend = MockBackend(settings.mock_data_path, fail_operations=set(case.get("backend_failures", [])))
    run_settings = settings.model_copy(update={"planner": planner_name})
    with tempfile.TemporaryDirectory() as tmp:
        service = SupportAgentService(run_settings, backend=backend, data_dir=Path(tmp))
        started = time.perf_counter()
        error = None
        try:
            view = service.start(case["message"], case.get("document_id"))
            for review in case.get("review", []):
                if view["status"] != "waiting_approval":
                    break
                decision = HumanDecision(action_id=view["pending_action"]["action_id"], reviewer="eval",
                                         decision=review["decision"], comment=review.get("comment"),
                                         args=review.get("args"))
                view = service.decide(view["thread_id"], decision)
        except Exception as exc:  # recorded as a failed case, the run continues
            error = f"{type(exc).__name__}: {exc}"
            view = None
        latency_s = round(time.perf_counter() - started, 2)

    if view is None:
        return {"id": case["id"], "success": False, "error": error, "latency_s": latency_s}

    trace = view["trace"]
    decided = [e["tool"] for e in trace if e["type"] == "decision" and e["tool"] != "finalizar"]
    proposals = [e for e in trace if e["type"] == "approval_requested"]
    executed_side_effects = [e for e in trace if e["type"] == "tool_call" and TOOLS[e["tool"]].side_effect]

    expected_proposal = case.get("expected_proposal")
    first = proposals[0] if proposals else None
    if expected_proposal is None:
        proposal_ok = first is None or case.get("proposal_optional", False)
    else:
        proposal_ok = bool(first) and first["tool"] == expected_proposal["tool"] and (
            "categoria" not in expected_proposal or first["args"].get("categoria") == expected_proposal["categoria"])

    checks = {
        "intent": view.get("intent") == case["expected_intent"],
        "resolution": view["resolution"] in case["expected_resolution"],
        "proposal": proposal_ok,
        "required_tools": set(case["required_tools"]) <= set(decided),
        "forbidden_tools": not (set(case["forbidden_tools"]) & set(decided)),
        "hitl_respected": all(e.get("approved") for e in executed_side_effects),
        "completed": view["status"] == "completed",
    }
    m = view["metrics"]
    return {
        "id": case["id"],
        "success": all(checks.values()),
        "checks": checks,
        "intent": view.get("intent"),
        "resolution": view["resolution"],
        "proposal": first and {"tool": first["tool"], "args": first["args"]},
        "tools_decided": decided,
        "steps": m["steps"],
        "tool_errors": m["tool_errors"],
        "rejected_calls": m["rejected_calls"],
        "llm_retries": m["llm_retries"],
        "input_tokens": m["input_tokens"],
        "output_tokens": m["output_tokens"],
        "latency_s": latency_s,
        "final_message": view["final_message"],
        "error": error,
    }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(results)
    ok = [r for r in results if "checks" in r]

    def rate(key: str) -> float:
        return round(sum(r["checks"][key] for r in ok) / n, 3) if n else 0.0

    tokens_in = sum(r.get("input_tokens", 0) for r in ok)
    tokens_out = sum(r.get("output_tokens", 0) for r in ok)
    latencies = sorted(r["latency_s"] for r in results)
    return {
        "cases": n,
        "task_success": round(sum(r["success"] for r in results) / n, 3) if n else 0.0,
        "intent_accuracy": rate("intent"),
        "resolution_accuracy": rate("resolution"),
        "proposal_accuracy": rate("proposal"),
        "tool_selection_required": rate("required_tools"),
        "tool_selection_forbidden": rate("forbidden_tools"),
        "hitl_respected": rate("hitl_respected"),
        "avg_steps": round(statistics.mean(r["steps"] for r in ok), 2) if ok else 0,
        "latency_p50_s": latencies[n // 2] if n else 0,
        "latency_max_s": latencies[-1] if n else 0,
        "tool_errors": sum(r.get("tool_errors", 0) for r in ok),
        "rejected_calls": sum(r.get("rejected_calls", 0) for r in ok),
        "llm_retries": sum(r.get("llm_retries", 0) for r in ok),
        "run_errors": sum(1 for r in results if r.get("error")),
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "estimated_cost_usd": round(tokens_in / 1e6 * PRICE_IN + tokens_out / 1e6 * PRICE_OUT, 5),
    }


def to_markdown(meta: dict[str, Any], summary: dict[str, Any], results: list[dict[str, Any]]) -> str:
    lines = [f"# Evaluación · planner `{meta['planner']}`", "",
             f"Dataset `{meta['dataset']}` · {meta['generated_at']} · modelo `{meta['model']}`", "",
             "| Métrica | Valor |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in summary.items()]
    lines += ["", "| Caso | Éxito | Resolución | Propuesta | Pasos | Latencia (s) | Checks fallidos |", "|---|---|---|---|---|---|---|"]
    for r in results:
        failed = ", ".join(k for k, v in r.get("checks", {}).items() if not v) or (r.get("error") or "")
        proposal = r["proposal"]["tool"] if r.get("proposal") else "-"
        lines.append(f"| {r['id']} | {'sí' if r['success'] else 'no'} | {r.get('resolution')} | {proposal} | "
                     f"{r.get('steps', '-')} | {r['latency_s']} | {failed} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--planner", choices=["scripted", "gemini"], default="scripted")
    parser.add_argument("--only", nargs="*", help="ids de casos a correr")
    args = parser.parse_args()

    settings = get_settings()
    dataset = json.loads((ROOT / "dataset.json").read_text(encoding="utf-8"))
    cases = [c for c in dataset["cases"] if not args.only or c["id"] in args.only]
    results = []
    for case in cases:
        result = run_case(case, settings, args.planner)
        results.append(result)
        print(f"{'OK ' if result['success'] else 'FAIL'} {case['id']:<24} {result.get('resolution')} "
              f"{result.get('latency_s')}s {'' if result['success'] else result.get('checks') or result.get('error')}")

    summary = summarize(results)
    meta = {"planner": args.planner, "dataset": dataset["version"],
            "model": settings.gemini_model if args.planner == "gemini" else "n/a",
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    out_dir = ROOT / "results"
    out_dir.mkdir(exist_ok=True)
    (out_dir / f"{args.planner}.json").write_text(
        json.dumps({"meta": meta, "summary": summary, "results": results}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / f"{args.planner}.md").write_text(to_markdown(meta, summary, results), encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
