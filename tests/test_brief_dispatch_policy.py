import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from scripts.brief_dispatch_policy import select_policy

TZ=ZoneInfo('Asia/Taipei')
NOW=datetime(2026,11,5,19,6,tzinfo=TZ)
MESSAGE='verify(line): dispatch 2026-11-05 close with immutable outbox'

class BriefBuildTriggerTests(unittest.TestCase):
    def test_morning_build_only_callbacks_refresh_morning_without_line(self):
        # 12/14 09:06 recovery rebuilt close/pending and left the 12/12
        # morning report untouched. Rebuilding an edition never grants send.
        clock=datetime(2026,12,14,9,6,tzinfo=TZ)
        origins=[(name,'push') for name in (
            'JEI Research Engine Tests','JEI Stalled Market Feed Recovery',
            'JEI Compute Provenance Audit (GitHub Actions)','Update JEI Market Feed')]
        origins += [('JEI Stalled Market Feed Recovery','workflow_run'),
                    ('Update JEI Market Feed','schedule')]
        for name,event in origins:
            with self.subTest(name=name,event=event):
                self.assertEqual(select_policy('workflow_run','','','true','',clock,
                    workflow_name=name,workflow_event=event,
                    workflow_conclusion='success',workflow_branch='main'),
                    ('morning',False))

    def test_build_only_edition_respects_window_and_trusted_origin(self):
        origin=dict(workflow_name='JEI Stalled Market Feed Recovery',
                    workflow_event='workflow_run',workflow_conclusion='success',
                    workflow_branch='main')
        for hour,minute,edition in ((8,54,'close'),(8,55,'morning'),
                                    (13,29,'morning'),(13,30,'close'),(19,0,'close')):
            clock=datetime(2026,12,14,hour,minute,tzinfo=TZ)
            with self.subTest(clock=clock):
                self.assertEqual(select_policy('workflow_run','','','true','',clock,
                                              **origin),(edition,False))
        clock=datetime(2026,12,14,9,6,tzinfo=TZ)
        for changes in ({'workflow_name':'Unrelated workflow'},
                        {'workflow_event':'pull_request'},
                        {'workflow_event':'workflow_dispatch'},
                        {'workflow_branch':'feature'},
                        {'workflow_conclusion':'failure'}):
            with self.subTest(changes=changes):
                self.assertEqual(select_policy('workflow_run','','','true','',clock,
                    **{**origin,**changes}),('close',False))
        self.assertEqual(select_policy('workflow_run','','','true','',
            datetime(2026,12,13,9,6,tzinfo=TZ),**origin),('close',False))

    def test_recovery_policy_builds_today_morning_from_previous_close_archive(self):
        from scripts.build_daily_brief import generate
        clock=datetime(2026,12,14,9,6,tzinfo=TZ)
        edition,send=select_policy('workflow_run','','','true','',clock,
            workflow_name='JEI Stalled Market Feed Recovery',workflow_event='workflow_run',
            workflow_conclusion='success',workflow_branch='main')
        archive={'schema':1,'kind':'official_daily_close','days':{
            '2026-12-11':{str(1000+i):float(10+i) for i in range(500)}}}
        feed={'data_date':'2026-12-14','market':{'mode':'盤中即時'},
              'risk':{'label':'DO_NOT_REUSE_INTRADAY_RISK'},
              'attack':[{'name':'DO_NOT_REUSE_INTRADAY_PICK'}]}
        report=generate(edition,clock,feed,{},archive=archive,
                        us_fn=lambda _:[],global_fn=lambda _:[],news_fn=lambda _:[])
        self.assertEqual((report['edition'],report['status'],report['date']),
                         ('morning','ready','2026-12-14'))
        self.assertEqual(report['source_date'],'2026-12-11')
        self.assertNotIn('DO_NOT_REUSE',str(report))
        self.assertFalse(send)

    def build_allowed(self, **overrides):
        """Evaluate the actual job expression, with inert event values only."""
        from pathlib import Path
        workflow=Path('.github/workflows/jei-daily-brief.yml').read_text()
        job=workflow.split('  generate:',1)[1]
        expression=' '.join(job.split('    if: >-',1)[1].split('    runs-on:',1)[0].split())
        context={
            'github.event_name':'workflow_run',
            'github.event.workflow_run.event':'push',
            'github.event.workflow_run.name':'JEI Research Engine Tests',
            'github.event.workflow_run.head_branch':'main',
            'github.event.workflow_run.head_repository.full_name':'trusted/repo',
            'github.event.workflow_run.conclusion':'success',
            'github.repository':'trusted/repo',
        }
        context.update(overrides)
        for key in sorted(context,key=len,reverse=True):
            expression=expression.replace(key,repr(context[key]))
        expression=expression.replace('&&',' and ').replace('||',' or ')
        return bool(eval(expression,{'__builtins__':{}},{}))

    def test_chained_recovery_refreshes_pending_close_without_authorizing_line(self):
        # Actual 12/11 recovery 48760935223 was workflow_run, main, success.
        origin={'github.event.workflow_run.event':'workflow_run',
                'github.event.workflow_run.name':'JEI Stalled Market Feed Recovery'}
        self.assertTrue(self.build_allowed(**origin),
                        'Completed trusted recovery must rebuild the pending public brief')
        from scripts import build_daily_brief as brief
        clock=datetime(2026,12,11,19,3,tzinfo=TZ)
        feed={'data_date':'2026-12-11','updated_at':'2026-12-11 18:09',
              'risk':{'as_of':'2026-12-11'},
              'market':{'mode':'盤中即時','stale':False,'close_count':1951,
                        'market_data_as_of':'2026-12-11'}}
        self.assertEqual(brief.generate('close',clock,feed,{})['status'],'pending')
        feed['market']['mode']='今日收盤'
        self.assertEqual(brief.generate('close',clock,feed,{})['status'],'ready')
        for hour in (9,19):
            self.assertFalse(select_policy('workflow_run','','close','true','',
                clock.replace(hour=hour),workflow_name=origin['github.event.workflow_run.name'],
                workflow_event='workflow_run',workflow_conclusion='success',
                workflow_branch='main')[1], 'Build-only recovery must not send LINE')

    def test_chained_recovery_requires_exact_source_and_trusted_provenance(self):
        origin={'github.event.workflow_run.event':'workflow_run',
                'github.event.workflow_run.name':'JEI Stalled Market Feed Recovery'}
        for change in ({'github.event.workflow_run.name':name} for name in (
                'JEI Research Engine Tests','JEI Compute Provenance Audit (GitHub Actions)',
                'JEI Daily Brief and Optional LINE','Unrelated workflow')):
            self.assertFalse(self.build_allowed(**{**origin,**change}))
        for change in ({'github.event.workflow_run.conclusion':'failure'},
                       {'github.event.workflow_run.conclusion':'cancelled'},
                       {'github.event.workflow_run.head_branch':'feature'},
                       {'github.event.workflow_run.head_repository.full_name':'foreign/repo'},
                       {'github.event.workflow_run.event':'pull_request'},
                       {'github.event.workflow_run.event':'workflow_dispatch'},
                       {'github.event_name':'pull_request'}):
            with self.subTest(change=change):
                self.assertFalse(self.build_allowed(**{**origin,**change}))

    def test_verified_main_push_completion_rebuilds_without_line(self):
        self.assertTrue(self.build_allowed(), 'Verified main recovery must refresh the public brief')
        for source in ('JEI Research Engine Tests','JEI Stalled Market Feed Recovery',
                       'JEI Compute Provenance Audit (GitHub Actions)','Update JEI Market Feed'):
            with self.subTest(source=source):
                for clock in (NOW.replace(hour=9), NOW.replace(hour=21)):
                    edition,send=select_policy('workflow_run','','close','true','',clock,
                        workflow_name=source,workflow_event='push',
                        workflow_conclusion='success',workflow_branch='main')
                    self.assertFalse(send, 'Public rebuild must not authorize a LINE push')

    def test_build_rejects_pr_chains_failed_and_foreign_completions(self):
        for overrides in (
            {'github.event_name':'pull_request'},
            {'github.event.workflow_run.event':'pull_request'},
            {'github.event.workflow_run.event':'workflow_run'},
            {'github.event.workflow_run.event':'workflow_dispatch'},
            {'github.event.workflow_run.head_branch':'feature/unsafe'},
            {'github.event.workflow_run.head_repository.full_name':'foreign/repo'},
            {'github.event.workflow_run.conclusion':'failure'},
            {'github.event.workflow_run.conclusion':'cancelled'},
        ):
            with self.subTest(overrides=overrides):
                self.assertFalse(self.build_allowed(**overrides))

    def test_existing_scheduled_and_explicit_build_entries_remain_available(self):
        self.assertTrue(self.build_allowed(**{'github.event.workflow_run.event':'schedule'}))
        for event in ('push','schedule','workflow_dispatch'):
            with self.subTest(event=event):
                self.assertTrue(self.build_allowed(**{'github.event_name':event}))

    def test_feed_updater_completion_is_subscribed(self):
        from pathlib import Path
        workflow=Path('.github/workflows/jei-daily-brief.yml').read_text()
        callbacks=workflow.split('  workflow_run:',1)[1].split('  pull_request:',1)[0]
        self.assertIn('- Update JEI Market Feed',callbacks)
        for event in ('push','schedule'):
            edition,send=select_policy('workflow_run','','close','true','',NOW,
                workflow_name='Update JEI Market Feed',workflow_event=event,
                workflow_conclusion='success',workflow_branch='main')
            self.assertFalse(send, 'Feed updates are build-only, even when scheduled')

class BriefDispatchPolicyTests(unittest.TestCase):
    def select(self,**overrides):
        args=dict(event='push',schedule='',selected='',manual_send='false',head_message='',now=NOW)
        args.update(overrides)
        return select_policy(**args)

    def test_exact_one_day_verified_close_dispatch_can_run(self):
        self.assertEqual(self.select(head_message=MESSAGE),('close',True))

    def test_one_day_dispatch_expires_and_never_runs_before_close(self):
        for now in [NOW.replace(day=4),NOW.replace(day=6),NOW.replace(hour=8),NOW.replace(hour=13,minute=29)]:
            with self.subTest(now=now):self.assertEqual(self.select(head_message=MESSAGE,now=now),('close',False))

    def test_near_match_and_unrelated_pushes_never_send(self):
        for message in ['',MESSAGE+' extra','fix(line): dispatch close','verify(line): dispatch 2026-11-06 close with immutable outbox']:
            with self.subTest(message=message):self.assertEqual(self.select(head_message=message),('close',False))

    def test_commit_override_requires_push_event(self):
        self.assertEqual(self.select(event='pull_request',head_message=MESSAGE),('close',False))

    def test_existing_schedules_keep_editions_and_send_policy(self):
        for cron in ['55 0 * * 1-5','10 1 * * 1-5','25 1 * * 1-5']:
            self.assertEqual(self.select(event='schedule',schedule=cron,now=NOW.replace(hour=9,minute=30)),('morning',True))
        for cron in ['10 10 * * 1-5','40 10 * * 1-5','10 11 * * 1-5']:
            self.assertEqual(self.select(event='schedule',schedule=cron,now=NOW.replace(hour=20,minute=0)),('close',True))
        self.assertEqual(self.select(event='schedule',schedule='30 7 * * 1-5'),('close',False))

    def test_unknown_schedule_and_spoofed_manual_value_do_not_send(self):
        self.assertEqual(self.select(event='schedule',schedule='unknown',manual_send='true'),('close',False))
        self.assertEqual(self.select(schedule='10 10 * * 1-5',manual_send='true'),('close',False))

    def test_existing_manual_dispatch_requires_explicit_true(self):
        self.assertEqual(self.select(event='workflow_dispatch',selected='morning',manual_send='true'),('morning',True))
        self.assertEqual(self.select(event='workflow_dispatch',selected='morning',manual_send='false'),('morning',False))

    def test_invalid_edition_is_rejected(self):
        with self.assertRaises(ValueError):self.select(selected='secret')

    def test_missing_timezone_is_rejected(self):
        with self.assertRaises(ValueError):self.select(head_message=MESSAGE,now=NOW.replace(tzinfo=None))

    def test_observed_delayed_close_does_not_send_after_midnight(self):
        observed=datetime(2026,11,6,1,58,19,tzinfo=TZ)
        for cron in ['10 10 * * 1-5','40 10 * * 1-5','10 11 * * 1-5']:
            with self.subTest(cron=cron):
                self.assertEqual(self.select(event='schedule',schedule=cron,now=observed),('close',False))

    def test_each_schedule_requires_its_own_local_start_time(self):
        cases=[('55 0 * * 1-5','morning',8,55),('10 1 * * 1-5','morning',9,10),
               ('25 1 * * 1-5','morning',9,25),('10 10 * * 1-5','close',18,10),
               ('40 10 * * 1-5','close',18,40),('10 11 * * 1-5','close',19,10)]
        from datetime import timedelta
        for cron,edition,hour,minute in cases:
            start=NOW.replace(hour=hour,minute=minute)
            with self.subTest(cron=cron):
                self.assertEqual(self.select(event='schedule',schedule=cron,now=start-timedelta(minutes=1)),(edition,False))
                self.assertEqual(self.select(event='schedule',schedule=cron,now=start),(edition,True))

    def test_morning_schedule_expires_at_market_close(self):
        for cron in ['55 0 * * 1-5','10 1 * * 1-5','25 1 * * 1-5']:
            with self.subTest(cron=cron):
                self.assertEqual(self.select(event='schedule',schedule=cron,now=NOW.replace(hour=13,minute=29)),('morning',True))
                for hour,minute in [(13,30),(19,0),(23,59)]:
                    self.assertEqual(self.select(event='schedule',schedule=cron,now=NOW.replace(hour=hour,minute=minute)),('morning',False))

    def test_delayed_weekday_schedule_does_not_send_on_weekend(self):
        for day in [7,8]:
            for cron,edition in [('55 0 * * 1-5','morning'),('10 10 * * 1-5','close')]:
                with self.subTest(day=day,cron=cron):
                    self.assertEqual(self.select(event='schedule',schedule=cron,now=NOW.replace(day=day,hour=9 if edition=='morning'else 20,minute=30)),(edition,False))

    def test_schedule_uses_taipei_clock_for_utc_input(self):
        from datetime import timezone
        overnight=datetime(2026,11,5,17,58,tzinfo=timezone.utc)
        self.assertEqual(self.select(event='schedule',schedule='10 10 * * 1-5',now=overnight),('close',False))
        morning=datetime(2026,11,6,0,55,tzinfo=timezone.utc)
        self.assertEqual(self.select(event='schedule',schedule='55 0 * * 1-5',now=morning),('morning',True))

    def test_independent_scheduled_workflow_can_recover_missed_morning_line(self):
        for source in ('JEI Research Engine Tests', 'JEI Stalled Market Feed Recovery',
                       'JEI Compute Provenance Audit (GitHub Actions)'):
            with self.subTest(source=source):
                extra=dict(event='workflow_run',workflow_name=source,
                           workflow_event='schedule',workflow_conclusion='success',
                           workflow_branch='main')
                self.assertEqual(self.select(now=NOW.replace(hour=9,minute=25),**extra),
                                 ('morning',True))
                self.assertEqual(self.select(now=NOW.replace(hour=13,minute=29),**extra),
                                 ('morning',True))
                self.assertEqual(self.select(now=NOW.replace(hour=13,minute=30),**extra),
                                 ('close',False))
                self.assertEqual(self.select(now=NOW.replace(hour=18,minute=9),**extra),
                                 ('close',False))
                self.assertEqual(self.select(now=NOW.replace(hour=18,minute=10),**extra),
                                 ('close',True))
                self.assertEqual(self.select(now=NOW.replace(hour=23,minute=59),**extra),
                                 ('close',True))

    def test_fallback_rejects_untrusted_or_failed_workflow_origin(self):
        allowed=dict(event='workflow_run',workflow_name='JEI Research Engine Tests',
                     workflow_event='schedule',workflow_conclusion='success',
                     workflow_branch='main',now=NOW.replace(hour=9,minute=30))
        for override in (
            {'workflow_name':'JEI Smoke Tests'},
            {'workflow_event':'pull_request'},
            {'workflow_event':'workflow_run'},
            {'workflow_conclusion':'failure'},
            {'workflow_conclusion':'cancelled'},
            {'workflow_branch':'feature/any'},
            {'workflow_branch':''},
        ):
            with self.subTest(override=override):
                self.assertEqual(self.select(**(allowed|override)),('close',False))
        # A trusted main push may rebuild morning, but still cannot send LINE.
        self.assertEqual(self.select(**(allowed|{'workflow_event':'push'})),
                         ('morning',False))

    def test_fallback_rejects_closed_days_and_overnight_late_completions(self):
        source=dict(event='workflow_run',workflow_name='JEI Research Engine Tests',
                    workflow_event='schedule',workflow_conclusion='success',
                    workflow_branch='main')
        for clock in (NOW.replace(day=7,hour=9,minute=30),
                      NOW.replace(month=12,day=25,hour=9,minute=30),
                      NOW.replace(day=6,hour=1,minute=30),
                      NOW.replace(hour=8,minute=54)):
            with self.subTest(clock=clock):
                self.assertEqual(self.select(now=clock,**source),('close',False))

    def test_fallback_workflow_wiring_is_guarded_and_sources_are_scheduled(self):
        from pathlib import Path
        workflow=Path('.github/workflows/jei-daily-brief.yml').read_text(encoding='utf-8')
        self.assertIn('workflow_run:',workflow)
        self.assertIn('JEI Research Engine Tests',workflow)
        self.assertIn('JEI Stalled Market Feed Recovery',workflow)
        self.assertIn("github.event.workflow_run.event == 'schedule'",workflow)
        self.assertIn("github.event.workflow_run.head_branch == 'main'",workflow)
        self.assertIn("github.event.workflow_run.conclusion == 'success'",workflow)
        for name in ('NAME','EVENT','CONCLUSION','BRANCH'):
            self.assertIn('UPSTREAM_WORKFLOW_'+name+':',workflow)
        research=Path('.github/workflows/research-tests.yml').read_text(encoding='utf-8')
        recovery=Path('.github/workflows/recover-stale-market-feed.yml').read_text(encoding='utf-8')
        self.assertIn('name: JEI Research Engine Tests',research)
        self.assertIn("cron: '0 * * * *'",research)
        self.assertIn('name: JEI Stalled Market Feed Recovery',recovery)
        self.assertIn("schedule:",recovery)

    def test_same_day_late_close_keeps_existing_dispatch_path(self):
        for cron in ['10 10 * * 1-5','40 10 * * 1-5','10 11 * * 1-5']:
            self.assertEqual(self.select(event='schedule',schedule=cron,now=NOW.replace(hour=23,minute=59)),('close',True))

    def test_compute_clock_rejects_non_scheduled_or_non_main_completions(self):
        origin=dict(event='workflow_run',
                    workflow_name='JEI Compute Provenance Audit (GitHub Actions)',
                    workflow_event='schedule',workflow_conclusion='success',
                    workflow_branch='main',now=NOW.replace(day=20,hour=18,minute=25))
        self.assertEqual(self.select(**origin),('close',True))
        for override in ({'workflow_event':'push'},{'workflow_event':'pull_request'},
                         {'workflow_event':'workflow_run'},{'workflow_conclusion':'failure'},
                         {'workflow_branch':'feature/any'},
                         {'now':NOW.replace(day=21,hour=18,minute=25)},
                         {'now':NOW.replace(day=20,hour=1,minute=25)}):
            with self.subTest(override=override):
                self.assertEqual(self.select(**(origin|override)),('close',False))

    def test_compute_fallback_wiring_uses_trusted_current_main(self):
        from pathlib import Path
        workflow=Path('.github/workflows/jei-daily-brief.yml').read_text()
        compute=Path('.github/workflows/jei-colab-audit.yml').read_text()
        self.assertIn('- JEI Compute Provenance Audit (GitHub Actions)',workflow)
        self.assertIn('github.event.workflow_run.head_repository.full_name == github.repository',workflow)
        generate=workflow.split('  generate:',1)[1]
        self.assertIn('ref: main',generate)
        self.assertIn("cron: '37 * * * *'",compute)

    def test_compute_completion_freezes_and_deduplicates_same_day_close(self):
        import json
        import tempfile
        from pathlib import Path
        from unittest.mock import MagicMock, patch
        from urllib.error import HTTPError
        from scripts import line_outbox as outbox, send_line_brief as sender
        from scripts.publish_line_status import merge_status
        now=NOW.replace(day=20,hour=18,minute=25)
        edition,eligible=self.select(event='workflow_run',now=now,
            workflow_name='JEI Compute Provenance Audit (GitHub Actions)',
            workflow_event='schedule',workflow_conclusion='success',workflow_branch='main')
        self.assertTrue(eligible)
        report={'date':now.date().isoformat(),'edition':edition,'status':'ready',
                'title':'Verified close','blocks':[]}
        self.assertTrue(sender.can_send(report,edition,now,'true','test-token','U'+'a'*32)[0])
        self.assertFalse(sender.can_send(report,edition,now,'false','test-token','U'+'a'*32)[0])
        self.assertFalse(sender.can_send(report|{'date':'2026-11-19'},edition,now,
                                        'true','test-token','U'+'a'*32)[0])
        accepted=MagicMock();accepted.__enter__.return_value=accepted
        accepted.status=200;accepted.headers={'x-line-request-id':'original'}
        duplicate=HTTPError(sender.PUSH,409,'conflict',
                            {'x-line-accepted-request-id':'original'},None)
        receipts=[]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'outbox.json'
            outbox.freeze({edition:report},edition,now,path,{})
            with patch.object(sender,'quota_ok',return_value=True), \
                 patch.object(sender,'open_line_request',side_effect=[accepted,duplicate]) as network:
                for _ in range(2):
                    receipt={'date':report['date'],'edition':edition,
                             'checked_at':now.isoformat(),'delivery_confirmed':False}
                    sender.push(report,edition,'test-token','U'+'a'*32,receipt,
                                message_payload=outbox.load(path,report['date'],edition))
                    receipts.append(receipt)
            requests=[call.args[0] for call in network.call_args_list]
            self.assertEqual(requests[0].data,requests[1].data)
            self.assertEqual(requests[0].get_header('X-line-retry-key'),
                             requests[1].get_header('X-line-retry-key'))
        public=merge_status({},receipts[-1],'123',now)
        self.assertEqual([r['status'] for r in receipts],['accepted','already_accepted'])
        self.assertTrue(public['editions'][edition]['api_accepted'])
        self.assertFalse(public['editions'][edition]['delivery_confirmed'])
        self.assertNotIn('test-token',json.dumps(public))
        self.assertNotIn('U'+'a'*32,json.dumps(public))
