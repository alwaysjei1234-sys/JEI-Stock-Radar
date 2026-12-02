"""No strategy result may be promoted when a genuine signal day is missing."""
import copy
import unittest
from tools.jei_strategy_evolution_ci_gate import classify


def scenario():
    report = {
        "status": "BLOCKED_COHORT_INTEGRITY",
        "source_official_day": "2026-12-01",
        "independent_oos_verified": False,
        "real_execution_verified": False,
        "automatic_promotions": False,
        "uses_future_to_select_policy": False,
        "cohort_integrity": {
            "status": "BLOCKED",
            "reason": "missing_or_conflicting_sealed_daily_cohort",
            "trading_day": "2026-12-01",
        },
    }
    ledger = {
        "schema": 1, "mode": "immutable_asof_pick_archive",
        "picks": [{"id": "2026-11-30:attack:2330", "day": "2026-11-30"}],
    }
    prices = {
        "schema": 1, "kind": "official_daily_close",
        "days": {
            "2026-11-30": {str(i): 100.0 for i in range(1000, 1600)},
            "2026-12-01": {str(i): 101.0 for i in range(1000, 1600)},
        }
    }
    return report, ledger, prices


class EvolutionCIGateTests(unittest.TestCase):
    def test_missing_signal_day_is_explicitly_blocked_not_approved(self):
        r, l, p = scenario()
        self.assertEqual(
            classify(1, r, l, p),
            "BLOCKED_MISSING_FROZEN_SIGNALS_NO_STRATEGY_CONCLUSION",
        )
        self.assertEqual(r["status"], "BLOCKED_COHORT_INTEGRITY")
        self.assertIs(r["automatic_promotions"], False)

    def test_unexpected_corruption_always_fails(self):
        original = scenario()
        for change in (
            ("reason", "prospective_outcome_not_reproducible_from_closes"),
            ("reason", "recomputed_or_repriced_frozen_pick"),
            ("reason", "missing_or_unexpected_official_session"),
            ("status", "PASS"),
        ):
            r, l, p = copy.deepcopy(original)
            r["cohort_integrity"][change[0]] = change[1]
            with self.subTest(change=change), self.assertRaises(ValueError):
                classify(1, r, l, p)

    def test_report_must_not_relabel_failed_strategies_as_success(self):
        r, l, p = scenario()
        for key in (
            "automatic_promotions", "independent_oos_verified",
            "real_execution_verified", "uses_future_to_select_policy",
        ):
            bad = copy.deepcopy(r)
            bad[key] = True
            with self.subTest(key=key), self.assertRaises(ValueError):
                classify(1, bad, l, p)
        for code in (0, 2, 3, 124):
            with self.subTest(code=code), self.assertRaises(ValueError):
                classify(code, r, l, p)

    def test_dated_archive_and_actual_missing_signal_required(self):
        r, l, p = scenario()
        with self.assertRaises(ValueError):
            classify(1, r, {**l, "picks": [{"day": "2026-12-01"}]}, p)
        with self.assertRaises(ValueError):
            classify(1, r, {**l, "empty_sessions": [{"day": "2026-12-01"}]}, p)
        incomplete = copy.deepcopy(p)
        incomplete["days"]["2026-12-01"] = {"2330": 101.0}
        with self.assertRaises(ValueError):
            classify(1, r, l, incomplete)
        new_day = copy.deepcopy(p)
        new_day["days"]["2026-12-02"] = {str(i): 100 for i in range(1000, 1600)}
        with self.assertRaises(ValueError):
            classify(1, r, l, new_day)

    def test_clean_result_needs_real_integrity_pass(self):
        r, l, p = scenario()
        r["status"] = "PROSPECTIVE_OBSERVATIONS_EXIST_NOT_VALIDATED_TRADES"
        r["cohort_integrity"] = {"status": "PASS", "reason": "all_official_days_sealed"}
        self.assertEqual(classify(0, r, l, p), "RESEARCH_OBSERVATIONS_ONLY")
        r["cohort_integrity"]["status"] = "BLOCKED"
        with self.assertRaises(ValueError):
            classify(0, r, l, p)


if __name__ == "__main__":
    unittest.main()
