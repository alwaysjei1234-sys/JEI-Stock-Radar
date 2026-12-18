import unittest
import json
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from scripts.market_feed_watchdog import assess

TZ = ZoneInfo("Asia/Taipei")
NOW = datetime(2026,11,16,9,1,tzinfo=TZ)


def feed(day="2026-11-16", time="08:55"):
    return {"schema":1,"data_date":"2026-11-13",
            "market":{"status_updated_at":f"{day} {time}",
                      "live_valid":False,"historical_readonly":True}}


class MarketFeedWatchdogTests(unittest.TestCase):
    def callback_allowed(self, source='JEI Daily Brief and Optional LINE', **changes):
        workflow=(Path(__file__).resolve().parents[1]/'.github/workflows/recover-stale-market-feed.yml').read_text()
        callbacks=workflow.split('  workflow_run:',1)[1].split('  workflow_dispatch:',1)[0]
        sources=json.loads(callbacks.split('    workflows:',1)[1].splitlines()[0].strip())
        if source not in sources:return False
        job=workflow.split('  recover:',1)[1]
        expression=' '.join(job.split('    if: >-',1)[1].split('    # Only an eligible',1)[0].split())
        context={'github.event_name':'workflow_run',
                 'github.event.workflow_run.name':source,
                 'github.event.workflow_run.conclusion':'success',
                 'github.event.workflow_run.head_branch':'main',
                 'github.event.workflow_run.head_repository.full_name':'trusted/repo',
                 'github.event.workflow_run.event':'schedule',
                 'github.repository':'trusted/repo'}
        context.update(changes)
        for key in sorted(context,key=len,reverse=True):expression=expression.replace(key,repr(context[key]))
        return bool(eval(expression.replace('&&',' and ').replace('||',' or '),{'__builtins__':{}},{}))

    def test_scheduled_brief_completion_can_wake_real_noon_stall(self):
        # Replay the observed 12/11 12:18 scheduled brief + 09:03 feed.
        stalled=feed('2026-12-11','09:03')
        self.assertTrue(self.callback_allowed())
        self.assertEqual(assess(stalled,datetime(2026,12,11,12,18,tzinfo=TZ)),
                         (True,'feed_check_stalled_195m'))
        self.assertFalse(assess(feed('2026-12-11','12:15'),
                               datetime(2026,12,11,12,18,tzinfo=TZ))[0])

    def test_brief_callback_cannot_loop_or_accept_untrusted_origin(self):
        for change in ({'github.event.workflow_run.event':'workflow_run'},
                       {'github.event.workflow_run.event':'push'},
                       {'github.event.workflow_run.event':'workflow_dispatch'},
                       {'github.event.workflow_run.event':'pull_request'},
                       {'github.event.workflow_run.conclusion':'failure'},
                       {'github.event.workflow_run.conclusion':'cancelled'},
                       {'github.event.workflow_run.head_branch':'feature'},
                       {'github.event.workflow_run.head_repository.full_name':'foreign/repo'},
                       {'github.event_name':'pull_request'}):
            with self.subTest(change=change):self.assertFalse(self.callback_allowed(**change))
        self.assertFalse(self.callback_allowed('Unrelated workflow'))

    def test_existing_research_push_and_audit_schedule_callbacks_remain(self):
        self.assertTrue(self.callback_allowed('JEI Research Engine Tests',
                        **{'github.event.workflow_run.event':'push'}))
        self.assertTrue(self.callback_allowed('JEI Compute Provenance Audit (GitHub Actions)'))
        self.assertFalse(self.callback_allowed('JEI Compute Provenance Audit (GitHub Actions)',
                         **{'github.event.workflow_run.event':'push'}))

    def test_failed_scheduled_audit_can_wake_observed_stall(self):
        self.assertTrue(self.callback_allowed(
            'JEI Compute Provenance Audit (GitHub Actions)',
            **{'github.event.workflow_run.conclusion':'failure'}))
        self.assertEqual(assess(feed('2026-12-18','09:22'),
                               datetime(2026,12,18,12,2,tzinfo=TZ)),
                         (True,'feed_check_stalled_160m'))
        self.assertFalse(assess(feed('2026-12-18','12:00'),
                               datetime(2026,12,18,12,2,tzinfo=TZ))[0])

    def test_failed_audit_exception_keeps_origin_and_event_guards(self):
        audit='JEI Compute Provenance Audit (GitHub Actions)'
        failed={'github.event.workflow_run.conclusion':'failure'}
        for source in ('JEI Daily Brief and Optional LINE','JEI Research Engine Tests'):
            with self.subTest(source=source):
                self.assertFalse(self.callback_allowed(source,**failed))
        for change in (
                {'github.event.workflow_run.event':'push'},
                {'github.event.workflow_run.event':'workflow_dispatch'},
                {'github.event.workflow_run.event':'workflow_run'},
                {'github.event.workflow_run.event':'pull_request'},
                {'github.event.workflow_run.conclusion':'cancelled'},
                {'github.event.workflow_run.conclusion':'timed_out'},
                {'github.event.workflow_run.conclusion':'action_required'},
                {'github.event.workflow_run.head_branch':'feature'},
                {'github.event.workflow_run.head_repository.full_name':'foreign/repo'},
                {'github.event_name':'pull_request'}):
            with self.subTest(change=change):
                self.assertFalse(self.callback_allowed(audit,**(failed|change)))

    def test_previous_day_monitor_triggers_without_claiming_live(self):
        expected, reason=assess(feed("2026-11-13","23:47"),NOW)
        self.assertTrue(expected)
        self.assertEqual(reason,"feed_last_checked_on_previous_day")

    def test_preopen_missing_0845_schedule_triggers_fallback(self):
        needed,reason=assess(feed("2026-11-16","05:53"),
                             datetime(2026,11,16,8,51,tzinfo=TZ))
        self.assertTrue(needed)
        self.assertIn("stalled",reason)

    def test_recent_preopen_checked_at_is_good_even_historical_source(self):
        needed, reason=assess(feed(),NOW)
        self.assertFalse(needed)
        self.assertIn("recent", reason)
        # The watchdog never upgrades an old close into valid live ticks:
        self.assertFalse(feed()["market"]["live_valid"])

    def test_exact_freshness_boundary_and_one_minute_over(self):
        expected, _=assess(feed(time="08:45"), NOW)
        self.assertFalse(expected)
        expected, _=assess(feed(time="08:44"), NOW)
        self.assertTrue(expected)

    def test_live_feed_frozen_since_0925_triggers_recovery_at_noon(self):
        stalled = feed("2026-11-17", "09:25")
        stalled["data_date"] = "2026-11-17"
        stalled["market"].update(live_valid=True, live_count=1315, live_coverage_pct=66.6)
        needed, reason = assess(stalled, datetime(2026, 11, 17, 12, 11, tzinfo=TZ))
        self.assertTrue(needed)
        self.assertEqual(reason, "feed_check_stalled_166m")

    def test_future_timestamp_is_not_accepted(self):
        expected,reason=assess(feed(time="09:05"),NOW)
        self.assertTrue(expected)
        self.assertEqual(reason,"future_dated_feed_check_timestamp")

    def test_missing_malformed_stamps_are_a_failure(self):
        for value in (None,"bad","2026-11-16 99:99",123):
            data=feed()
            data["market"]["status_updated_at"]=value
            data["market"].pop("last_checked_at",None)
            with self.subTest(value=value):
                needed,_=assess(data,NOW)
                self.assertTrue(needed)

    def test_no_refresh_on_weekend_and_offhours(self):
        for clock in (datetime(2026,11,15,9,0,tzinfo=TZ),
                      datetime(2026,11,16,8,29,tzinfo=TZ),
                      datetime(2026,11,16,20,0,tzinfo=TZ)):
            with self.subTest(clock=clock):
                needed,_=assess(feed("2026-11-13","05:53"),clock)
                self.assertFalse(needed)

    def test_market_holiday_disables_recovery(self):
        needed,reason=assess(feed(),datetime(2026,12,25,9,15,tzinfo=TZ))
        self.assertFalse(needed)
        self.assertEqual(reason,"verified_exchange_closure")

    def test_untrusted_json_fails_closed(self):
        for data in (None,{},[],{"market":{}},{"market":None}):
            with self.subTest(data=data):
                needed,_=assess(data,NOW)
                self.assertTrue(needed)

    def test_utc_converted_to_taipei(self):
        utc=datetime.fromisoformat("2026-11-16T01:01:00+00:00")
        self.assertEqual(assess(feed(),NOW),assess(feed(),utc))

    def test_naive_clock_rejected(self):
        with self.assertRaisesRegex(ValueError,"timezone"):
            assess(feed(),datetime(2026,11,16,9,1))


if __name__=="__main__":
    unittest.main()
