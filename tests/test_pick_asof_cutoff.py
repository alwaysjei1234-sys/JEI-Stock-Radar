"""As-of repricing must never consume future or not-yet-closed sessions."""
import copy
import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from scripts import update_pick_validation as v
from test_pick_validation import archive, feed, DATES, TZ

class PickAsOfCutoffTests(unittest.TestCase):
    def fixture(self):
        prices=archive(4)
        prior={"schema":1,"mode":"immutable_asof_pick_archive","picks":v.freeze_picks(feed(),prices["days"][DATES[0]],DATES[0])}
        return prices,prior

    def test_future_prices_cannot_complete_horizons_or_change_latest_observation(self):
        prices,prior=self.fixture();original=copy.deepcopy((prices,prior))
        now=datetime(2026,10,14,16,tzinfo=TZ)
        state,report,captured=v.update({},prices,prior,now)
        available=copy.deepcopy(prices)
        available["days"]={d:q for d,q in available["days"].items() if d<=DATES[1]}
        expected=v.update({},available,prior,now)[1]
        self.assertEqual(report,expected,"Future archive rows must be invisible to an as-of report")
        self.assertEqual(report["latest_official_day"],DATES[1])
        self.assertEqual(report["picks"][0]["outcomes"][0]["status"],"pending")
        self.assertEqual(report["picks"][0]["latest_observation"]["day"],DATES[1])
        self.assertFalse(captured);self.assertEqual(state,prior)
        self.assertEqual((prices,prior),original)

    def test_current_session_is_not_available_before_official_close(self):
        prices,prior=self.fixture()
        before=v.update({},prices,prior,datetime(2026,10,16,13,29,tzinfo=TZ))[1]
        self.assertEqual(before["latest_official_day"],DATES[2])
        self.assertEqual(before["picks"][0]["outcomes"][0]["status"],"pending")
        closed=v.update({},prices,prior,datetime(2026,10,16,13,30,tzinfo=TZ))[1]
        self.assertEqual(closed["picks"][0]["outcomes"][0]["status"],"complete")
        self.assertEqual(closed["picks"][0]["outcomes"][0]["end_day"],DATES[3])

    def test_future_signal_ledger_is_rejected_without_mutation(self):
        prices,_=self.fixture()
        source=feed(DATES[3])
        for group in v.GROUPS: source[group]=[{"code":"2344","score":90,"price":110}]
        prior={"schema":1,"picks":v.freeze_picks(source,prices["days"][DATES[3]],DATES[3])}
        original=copy.deepcopy((prices,prior))
        with self.assertRaises(ValueError):
            v.update({},prices,prior,datetime(2026,10,14,16,tzinfo=TZ))
        self.assertEqual((prices,prior),original)

    def test_report_only_writer_preserves_ledger_and_excludes_future_prices(self):
        prices,prior=self.fixture()
        class FixedDateTime(datetime):
            @classmethod
            def now(cls,tz=None):return datetime(2026,10,14,16,tzinfo=TZ).astimezone(tz or TZ)
        with TemporaryDirectory() as tmp:
            root=Path(tmp);daily=root/"daily.json";picks=root/"picks.json";report=root/"report.json"
            daily.write_text(json.dumps(prices));picks.write_text(json.dumps(prior))
            before=(daily.read_bytes(),picks.read_bytes())
            with patch.multiple(v,DAILY=daily,PICKS=picks,REPORT=report,datetime=FixedDateTime),redirect_stdout(io.StringIO()):
                v.main(report_only=True)
            result=json.loads(report.read_text())
            self.assertEqual(result["latest_official_day"],DATES[1])
            self.assertEqual(result["groups"]["attack"]["3"]["completed"],0)
            self.assertEqual((daily.read_bytes(),picks.read_bytes()),before)

