"""Historical labels follow block content when strategy warnings are inserted."""
import copy
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo
from scripts.build_daily_brief import generate
from test_strategy_brief_integration import data

class HistoricalBriefLabelTests(unittest.TestCase):
    def test_historical_pick_and_sector_titles_with_and_without_quality_warning(self):
        for warning in (False, True):
            with self.subTest(warning=warning):
                feed=data()
                feed['market']['historical_readonly']=True
                if not warning:
                    feed.pop('strategy_health')
                before=copy.deepcopy(feed)
                report=generate('close',datetime(2026,11,17,18,10,tzinfo=ZoneInfo('Asia/Taipei')),
                                feed,{},us_fn=lambda _:[],global_fn=lambda _:[],news_fn=lambda _:[])
                self.assertEqual(report['status'],'ready')
                picks=[b for b in report['blocks'] if any('3017' in row for row in b['items'])]
                self.assertEqual(len(picks),1)
                self.assertEqual(picks[0]['title'],'歷史主攻候選（非今日選股）')
                sectors=[b for b in report['blocks'] if b['items']==['沒有可用族群資料']]
                self.assertEqual(sectors[0]['title'],'族群輪動')
                self.assertEqual(feed,before)
