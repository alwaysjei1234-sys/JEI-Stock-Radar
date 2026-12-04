"""Outcome price freshness must not imply immutable signal coverage."""
import copy
import json
from pathlib import Path
import unittest
from datetime import datetime
from scripts.update_pick_validation import compile_report, update, TZ, freeze_picks
from test_pick_validation import archive, feed, DATES

class SignalCoverageTests(unittest.TestCase):
    def test_old_frozen_signals_disclose_three_unsealed_sessions(self):
        source=archive(4)
        dates=['2026-11-30','2026-12-01','2026-12-02','2026-12-03']
        prices={**source,'days':dict(zip(dates,source['days'].values()))}
        rows=freeze_picks(feed(dates[0]),prices['days'][dates[0]],dates[0])
        before=copy.deepcopy(rows)
        report=compile_report(rows,prices,'2026-12-04 08:00')
        coverage=report['signal_coverage']
        self.assertEqual(coverage['latest_frozen_pick_day'],'2026-11-30')
        self.assertEqual(coverage['latest_sealed_session_day'],'2026-11-30')
        self.assertEqual(coverage['missing_sessions'],dates[1:])
        self.assertEqual(coverage['status'],'incomplete')
        self.assertEqual(rows,before)

    def test_price_gap_and_signal_gap_stay_missing_not_losses(self):
        prices=archive(5);rows=freeze_picks(feed(),prices['days'][DATES[0]],DATES[0])
        prices['days'].pop(DATES[1]);before=copy.deepcopy(rows)
        report=compile_report(rows,prices,'2026-10-19 20:00')
        coverage=report['signal_coverage']
        self.assertIn(DATES[1],coverage['missing_sessions'])
        self.assertEqual(rows,before)
        self.assertTrue(all(p['day']==DATES[0] for p in report['picks']))

    def test_verified_empty_sessions_are_sealed_without_inventing_picks(self):
        prices=archive(3);day=DATES[0]
        prior={'schema':1,'picks':freeze_picks(feed(),prices['days'][day],day)}
        for day in DATES[1:3]:
            current=feed(day)
            for group in ('attack','next','monster','tomorrow_monster','future_monster'):current[group]=[]
            prior,report,captured=update(current,prices,prior,datetime.fromisoformat(day+'T16:00:00+08:00'))
            self.assertTrue(captured)
        self.assertEqual(len(prior['picks']),10)
        self.assertEqual(report['signal_coverage']['status'],'complete')
        self.assertEqual(report['signal_coverage']['missing_sessions'],[])
        self.assertEqual(report['signal_coverage']['latest_frozen_pick_day'],DATES[0])
        self.assertEqual(report['signal_coverage']['latest_sealed_session_day'],DATES[2])

    def test_empty_ledger_does_not_claim_continuous_signal_history(self):
        report=compile_report([],archive(3),'2026-10-15 16:00')
        self.assertEqual(report['signal_coverage']['status'],'unavailable')
        self.assertIsNone(report['signal_coverage']['latest_sealed_session_day'])

if __name__=='__main__':unittest.main()
