import unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as N
from test_core import FakeMT5,CONFIG
from controller import Controller
from settings import Settings,DEFAULTS
from journal import Journal
from mt5_connector import GoldMT5Connector,BridgeError,MAGIC,SYMBOL
from ai_engine import AIEngine
from bot import Telegram
class Pro(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/"test.json"
        self.cfg=Settings(self.path);self.cfg.save({**CONFIG,"openrouter_key":"","school":"Reversal"})
        self.api=FakeMT5();self.b=GoldMT5Connector(self.api);self.b.connect()
        self.j=Journal(":memory:");self.c=Controller(self.b,self.cfg,self.j,AIEngine())
    def tearDown(self):
        self.c.close();self.j.db.close();self.temp.cleanup()
    def test_persist(self):
        self.cfg.select(self.b.identity,False)
        self.cfg.save({"chart_frame":"H4","chart_count":84,"overlay":False,"max_hold_seconds":145,"school":"Momentum","auto_connect":True})
        cfg=Settings(self.path).snapshot()
        self.assertEqual((cfg["chart_frame"],cfg["chart_count"],cfg["overlay"],cfg["max_hold_seconds"],cfg["school"],cfg["auto_connect"]),("H4",84,False,145,"Momentum",True))
    def test_isolation(self):
        self.cfg.select(self.b.identity,False);self.cfg.select("LIVE|server|123",True)
        self.assertEqual(self.cfg.snapshot()["risk_budget"],0);self.cfg.save({"risk_budget":2.0})
        self.cfg.select(self.b.identity,False);self.assertEqual(self.cfg.snapshot()["risk_budget"],10.0)
        self.assertNotIn("openrouter_key",self.cfg.snapshot()["profiles"][self.b.identity])
    def test_stop_persists(self):
        self.cfg.select(self.b.identity,False);self.cfg.save({"restore_demo":True})
        self.c.set_enabled(True);self.assertEqual(Settings(self.path).snapshot()["resume_id"],self.b.identity)
        self.c.set_enabled(False);self.assertFalse(Settings(self.path).snapshot()["resume_id"])
    def test_recover_same(self):
        self.c.set_enabled(True);self.api.t.connected=False
        self.c.analyze(True);self.assertTrue(self.c.status()[0]);self.api.t.connected=True
        self.assertTrue(self.b.recover());self.assertTrue(self.c.status()[0]);self.assertEqual(self.api.calls,0)
    def test_server_change(self):
        self.api.a.server="Exness-Other"
        with self.assertRaises(BridgeError):self.b.snapshot()
        self.assertFalse(self.b.recovery)
    def test_live_locked_reconnect(self):
        self.api.a.trade_mode=2;self.b.connect()
        with self.assertRaises(BridgeError):self.c.manual_trade("BUY")
        with self.assertRaises(BridgeError):self.b.authorize_live("wrong")
        self.b.authorize_live(self.b.identity)
        self.c.manual_trade("BUY");self.assertEqual(self.api.calls,1)
        self.b.connect();self.assertIsNone(self.b.permit)
        with self.assertRaises(BridgeError):self.c.set_enabled(True)
    def test_telegram_live(self):
        self.api.a.trade_mode=2;self.b.connect();self.b.authorize_live(self.b.identity)
        self.cfg.save({"remote_demo_enabled":True})
        with self.assertRaises(BridgeError):self.c.set_enabled(True,remote=True)
        t=Telegram(self.cfg,self.c,self.j)
        with patch.object(t,"render"):t.dispatch("school:ICT")
        self.assertEqual(self.cfg.snapshot()["school"],"Reversal")
    def test_daily_wait(self):
        self.cfg.save({"daily_profit_limit":5})
        self.api.deals=[N(symbol=SYMBOL,magic=MAGIC,profit=5.09,commission=0,swap=0,fee=0,entry=1)]
        self.c.set_enabled(True);self.c.analyze(True)
        self.assertTrue(self.c.status()[0]);self.assertIn("profit",self.c.state_reason);self.assertEqual(self.api.calls,0)
    def test_uncertain(self):
        with patch.object(self.api,"order_send",return_value=None):
            with self.assertRaises(BridgeError):self.c.manual_trade("SELL")
        with self.assertRaises(BridgeError):self.c.set_enabled(True)
        self.assertTrue(self.j.pending_send(self.b.account_key()))
    def test_mode_change_on_restore(self):
        self.api.t.connected=False
        with self.assertRaises(BridgeError):self.b.snapshot()
        self.api.t.connected=True;self.api.a.trade_mode=2
        with self.assertRaises(BridgeError):self.b.recover()
        self.assertFalse(self.b.connected);self.assertIsNone(self.b.permit)
