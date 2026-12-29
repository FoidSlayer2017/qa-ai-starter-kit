"""AI-assisted QA Bug Report Generator.

Runs the REST API unittest suite, parses failures, and produces a structured
Markdown bug report (reports/bug_report.md). Supports optional Gemini API
enrichment via GEMINI_API_KEY env var while working 100% offline by default.

Usage:
    python ai_bug_reporter/reporter.py
    python ai_bug_reporter/reporter.py --bug-mode
"""

from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import os
import sys
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


KNOWN_HEURISTICS: dict[str, dict[str, str]] = {
    "test_add_to_cart_rejects_negative_quantity": {
        "severity": "Critical",
        "priority": "P0",
        "title": "POST /api/cart accepts negative item quantity",
        "steps": (
            "1. Send `POST /api/cart` with JSON `{\"session_id\": \"s-neg\", \"product_id\": 2, \"quantity\": -3}`.\n"
            "2. Inspect HTTP status code and returned `total_kzt`."
        ),
        "expected": "HTTP 400 Bad Request with clear validation error (`quantity must be a positive integer`).",
        "root_cause": "Missing lower-bound input validation on `quantity` in `_handle_add_to_cart` allows negative values to corrupt cart totals.",
        "fix": "Validate `isinstance(quantity, int) and not isinstance(quantity, bool) and quantity > 0` before updating cart state.",
        "curl": "curl -i -X POST http://127.0.0.1:8080/api/cart -H 'Content-Type: application/json' -d '{\"session_id\":\"s-neg\",\"product_id\":2,\"quantity\":-3}'",
    },
    "test_add_to_cart_missing_product_id_returns_400_not_500": {
        "severity": "High",
        "priority": "P1",
        "title": "POST /api/cart returns HTTP 500 when product_id is missing",
        "steps": (
            "1. Send `POST /api/cart` with JSON `{\"session_id\": \"s-missing\", \"quantity\": 1}` (no `product_id`).\n"
            "2. Observe unhandled server error response."
        ),
        "expected": "HTTP 400 Bad Request explaining that `product_id` is required.",
        "root_cause": "Handler passes `None` directly into integer conversion / lookup without checking presence and type first.",
        "fix": "Add explicit schema guard for `product_id` before lookup and return HTTP 400 on missing or invalid fields.",
        "curl": "curl -i -X POST http://127.0.0.1:8080/api/cart -H 'Content-Type: application/json' -d '{\"session_id\":\"s-missing\",\"quantity\":1}'",
    },
    "test_checkout_total_matches_cart_exact": {
        "severity": "Critical",
        "priority": "P0",
        "title": "POST /api/checkout overcharges customer by +2,500 KZT",
        "steps": (
            "1. Add 2x USB-C Hub (14,500 KZT each) to cart for session `s-pay`.\n"
            "2. Send `POST /api/checkout` with `{\"session_id\": \"s-pay\"}`.\n"
            "3. Compare `total_kzt` against expected 29,000 KZT."
        ),
        "expected": "`total_kzt` equals sum of cart line items (`29000` KZT).",
        "root_cause": "Checkout calculation injects an undocumented `+2500` KZT surcharge not reflected in cart preview or contract.",
        "fix": "Remove silent surcharge or expose delivery fee explicitly in both cart preview and order schema.",
        "curl": "curl -i -X POST http://127.0.0.1:8080/api/checkout -H 'Content-Type: application/json' -d '{\"session_id\":\"s-pay\"}'",
    },
    "test_add_to_cart_exceeds_stock": {
        "severity": "High",
        "priority": "P1",
        "title": "POST /api/cart allows ordering beyond available stock",
        "steps": (
            "1. Send `POST /api/cart` with `{\"session_id\": \"s-stock\", \"product_id\": 4, \"quantity\": 999}`.\n"
            "2. Observe HTTP status code (product #4 only has stock=8)."
        ),
        "expected": "HTTP 409 Conflict (`Insufficient stock`).",
        "root_cause": "Cart update skips inventory availability check against `product['stock']`.",
        "fix": "Reject updates where `current_qty + quantity > product['stock']` with HTTP 409 Conflict.",
        "curl": "curl -i -X POST http://127.0.0.1:8080/api/cart -H 'Content-Type: application/json' -d '{\"session_id\":\"s-stock\",\"product_id\":4,\"quantity\":999}'",
    },
}


def optional_gemini_summary(failure_blob: str) -> str | None:
    """Optional live AI summary if GEMINI_API_KEY is configured by the user."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.5-flash:generateContent?key={api_key}"
    )
    prompt = (
        "You are a Senior QA Automation Engineer. Summarize the following test failures "
        "in 4 concise bullet points (release risk + triage order):\n\n" + failure_blob[:4000]
    )
    req = urllib.request.Request(
        url,
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}]}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        return payload["candidates"][0]["content"]["parts"][0]["text"]
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError):
        return None


def build_report(result: unittest.TestResult, bug_mode: bool) -> str:
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    issues: list[tuple[str, str, str]] = []
    for test, tb in result.failures:
        issues.append(("FAILURE", test.id().split(".")[-1], tb))
    for test, tb in result.errors:
        issues.append(("ERROR", test.id().split(".")[-1], tb))

    passed = result.testsRun - len(issues)
    lines = [
        "# Automated QA Bug Report",
        "",
        f"- **Generated:** {now}",
        f"- **Server Mode:** `{'BUG_MODE=1 (defect simulation)' if bug_mode else 'normal'}`",
        f"- **Total Tests:** {result.testsRun} | **Passed:** {passed} | **Failed/Errors:** {len(issues)}",
        "",
    ]

    if not issues:
        lines.extend([
            "## Release Verdict: PASS",
            "",
            "All automated API checks succeeded with zero regressions.",
        ])
        return "\n".join(lines) + "\n"

    lines.extend([
        "## Release Verdict: BLOCKED",
        "",
        f"Detected **{len(issues)} defect(s)** requiring fix before deployment.",
        "",
    ])

    ai_text = optional_gemini_summary("\n".join(f"{t}: {tb}" for _, t, tb in issues))
    if ai_text:
        lines.extend(["## AI Triage Summary (Live Gemini)", "", ai_text, ""])

    lines.append("## Detailed Findings")
    lines.append("")

    for idx, (kind, test_name, tb) in enumerate(issues, start=1):
        meta = KNOWN_HEURISTICS.get(test_name)
        last_line = [ln.strip() for ln in tb.strip().splitlines() if ln.strip()][-1]
        if meta:
            lines.extend([
                f"### BUG-{idx:03d}: {meta['title']}",
                "",
                f"| Field | Value |",
                f"|---|---|",
                f"| Severity | **{meta['severity']}** |",
                f"| Priority | **{meta['priority']}** |",
                f"| Test Case | `{test_name}` ({kind}) |",
                "",
                "**Steps to Reproduce**",
                meta["steps"],
                "",
                f"**Expected Result:** {meta['expected']}",
                "",
                f"**Actual Result:** `{last_line}`",
                "",
                f"**Root Cause Analysis:** {meta['root_cause']}",
                "",
                f"**Suggested Fix:** {meta['fix']}",
                "",
                "**Quick Repro (`curl`)**",
                "```bash",
                meta["curl"],
                "```",
                "",
            ])
        else:
            lines.extend([
                f"### BUG-{idx:03d}: Regression in `{test_name}`",
                "",
                f"- **Type:** {kind}",
                f"- **Actual Result:** `{last_line}`",
                "",
                "<details><summary>Traceback</summary>",
                "",
                "```text",
                tb.strip(),
                "```",
                "</details>",
                "",
            ])

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run API tests and generate Markdown bug report")
    parser.add_argument("--bug-mode", action="store_true", help="Enable simulated defects")
    parser.add_argument("--out", default=str(ROOT / "reports" / "bug_report.md"))
    args = parser.parse_args()

    os.environ["BUG_MODE"] = "1" if args.bug_mode else "0"
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"))
    stream = io.StringIO()
    runner = unittest.TextTestRunner(stream=stream, verbosity=2)
    result = runner.run(suite)

    report = build_report(result, bug_mode=args.bug_mode)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")

    print(stream.getvalue())
    print(f"Report written to: {out_path}")
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    raise SystemExit(main())
