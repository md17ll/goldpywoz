import tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
from settings import Settings
from controller import Controller
from ai_engine import AIEngine
from journal import Journal
from mt5_connector import GoldMT5Connector, BridgeError
from test_core import FakeMT5, CONFIG

class Terminal3(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"settings.json"
        self.cfg=Settings(self.path)
        self.cfg.save({**CONFIG,"school":"Reversal","openrouter_key":""})
        self.b=GoldMT5Connector(FakeMT5());self.b.connect()
        self.cfg.select(self.b.identity,False)
        self.j=Journal(":memory:");self.c=Controller(self.b,self.cfg,self.j,AIEngine())
    def tearDown(self):
        self.c.close();self.j.db.close();self.temp.cleanup()
    def test_change_keeps_armed_but_invalidates_decision(self):
        self.c.set_enabled(True);g=self.c.generation
        self.c.apply_settings({"school":"Momentum","max_spread":.4})
        self.assertTrue(self.c.status()[0]);self.assertGreater(self.c.generation,g)
        self.assertEqual(Settings(self.path).snapshot()["school"],"Momentum")
        self.assertEqual(self.b.api.calls,0)
    def test_change_does_not_arm_stopped(self):
        self.c.apply_settings({"school":"Classic"})
        self.assertFalse(self.c.status()[0])
    def test_bad_settings_do_not_rearm_or_overwrite(self):
        self.c.set_enabled(True)
        with self.assertRaises(BridgeError):self.c.apply_settings({"max_daily_loss":0})
        self.assertTrue(self.c.status()[0]);self.assertEqual(self.cfg.snapshot()["max_daily_loss"],40)
    def test_stale_start_canceled(self):
        g=self.c.generation;self.c.set_enabled(False)
        with self.assertRaises(BridgeError):self.c.set_enabled(True,expected_generation=g)
        self.assertFalse(self.c.status()[0])
    def test_emergency_account_binding(self):
        with self.assertRaises(BridgeError):self.c.emergency(expected_identity="DEMO|different|999")
        self.assertEqual(self.b.api.calls,0)
    def test_recoverable_incomplete_response(self):
        self.c.set_enabled(True)
        with patch.object(self.c.strategy,"decide",return_value={"action":"WAIT","ok":False,"reason":"length","kind":"incomplete"}):
            self.c.analyze(True)
        self.assertTrue(self.c.status()[0]);self.assertGreater(self.c.retry_after,time.monotonic())
        self.assertEqual(self.b.api.calls,0)
    def test_separate_paper_results_and_legacy(self):
        self.j.add_paper({},1,"123");self.j.add_paper({},-2,"LIVE|server|123");self.j.add_paper({},3)
        self.assertEqual(self.j.paper_stats("123"),{"count":1,"net":1})
        self.assertEqual(self.j.paper_stats("LIVE|server|123"),{"count":1,"net":-2})
        self.assertEqual(self.j.paper_stats()["count"],3)
    def test_workspace_selection_saved(self):
        self.cfg.save({"workspace_mode":"LIVE"})
        self.assertEqual(Settings(self.path).snapshot()["workspace_mode"],"LIVE")
        self.assertEqual(self.cfg.snapshot()["last_profile"],self.b.identity)
