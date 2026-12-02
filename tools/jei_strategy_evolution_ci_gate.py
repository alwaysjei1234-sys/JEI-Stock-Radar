"""CI adapter for OPTIONAL research comparison only.

The core cohort audit exits nonzero on an unsealed trading day. A genuinely
missing archived SIGNAL day must continue to block any strategy conclusion,
but must not prevent independently validated existing pick outcomes from
being published. Accept exactly that documented non-result; all other errors
remain CI failures. No reported status is changed or promoted.
"""
import argparse
import json
import math
from datetime import date
from pathlib import Path


def _canonical_day(value):
    if not isinstance(value, str) or len(value) != 10:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def classify(cli_exit, report, ledger, archive):
    integrity = report.get("cohort_integrity") if isinstance(report, dict) else None
    if not isinstance(integrity, dict):
        raise ValueError("missing_cohort_integrity_report")
    if (report.get("independent_oos_verified") is not False
            or report.get("real_execution_verified") is not False
            or report.get("automatic_promotions") is not False
            or report.get("uses_future_to_select_policy") is not False):
        raise ValueError("unsafe_strategy_qualification_claim")
    if cli_exit == 0:
        if (integrity.get("status") not in ("PASS", "PASS_PRE_EFFECTIVE_DAY")
                or not isinstance(report.get("status"), str)
                or report["status"].startswith(("INVALID_", "BLOCKED_"))):
            raise ValueError("successful_cli_with_failed_integrity")
        return "RESEARCH_OBSERVATIONS_ONLY"
    if cli_exit != 1 or report.get("status") != "BLOCKED_COHORT_INTEGRITY":
        raise ValueError("unexpected_research_exit_or_status")
    # Preserve the explicit strategy BLOCKED report, but distinguish a real
    # absent signal snapshot from a corrupted or conflicting signal ledger.
    if (integrity.get("status") != "BLOCKED"
            or integrity.get("reason") != "missing_or_conflicting_sealed_daily_cohort"):
        raise ValueError("unexpected_cohort_integrity_failure")
    day = integrity.get("trading_day")
    if not _canonical_day(day):
        raise ValueError("invalid_unsealed_date")
    if (not isinstance(ledger, dict)
            or ledger.get("mode") != "immutable_asof_pick_archive"
            or not isinstance(ledger.get("picks"), list)
            or not isinstance(ledger.get("empty_sessions", []), list)):
        raise ValueError("invalid_frozen_ledger")
    if any(not isinstance(p, dict) for p in ledger["picks"]):
        raise ValueError("invalid_frozen_signal")
    if any(not isinstance(e, dict) for e in ledger.get("empty_sessions", [])):
        raise ValueError("invalid_empty_session_record")
    if any(p.get("day") == day for p in ledger["picks"]):
        raise ValueError("conflicting_sealed_daily_signals")
    if any(e.get("day") == day for e in ledger.get("empty_sessions", [])):
        raise ValueError("conflicting_empty_session_attestation")
    if (not isinstance(archive, dict)
            or archive.get("schema") != 1
            or archive.get("kind") != "official_daily_close"
            or not isinstance(archive.get("days"), dict)):
        raise ValueError("invalid_official_archive")
    valid_days = []
    for stamp, quotes in archive["days"].items():
        if not _canonical_day(stamp) or not isinstance(quotes, dict):
            continue
        valid = sum(type(value) in (int, float) and math.isfinite(value) and value > 0
                    for value in quotes.values())
        if valid >= 500:
            valid_days.append(stamp)
    if day not in valid_days or report.get("source_official_day") != max(valid_days, default=None):
        raise ValueError("unverified_or_mismatched_archive")
    return "BLOCKED_MISSING_FROZEN_SIGNALS_NO_STRATEGY_CONCLUSION"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli-exit", type=int, required=True)
    parser.add_argument("--input", default="audit-output/strategy_evolution.json")
    parser.add_argument("--ledger", default="remote/pick_history.json")
    parser.add_argument("--prices", default="remote/daily_prices.json")
    args = parser.parse_args()
    try:
        report = json.loads(Path(args.input).read_text(encoding="utf-8"))
        ledger = json.loads(Path(args.ledger).read_text(encoding="utf-8"))
        archive = json.loads(Path(args.prices).read_text(encoding="utf-8"))
        outcome = classify(args.cli_exit, report, ledger, archive)
    except (OSError, ValueError, TypeError) as exc:
        print("JEI strategy research gate FAILED: " + str(exc))
        return 1
    if outcome.startswith("BLOCKED_"):
        print("::warning title=Strategy research blocked::An official-close day has no "
              "verified frozen recommendations. Research output stays BLOCKED; "
              "no strategy promotion, wins or OOS claim is authorized.")
    print("JEI_STRATEGY_RESEARCH_GATE=" + outcome)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
