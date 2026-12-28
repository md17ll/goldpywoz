import time, tempfile, json, unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as N
from test_core import FakeMT5, CONFIG
from settings import Settings, DEFAULTS
from presets import effective, exit_policy
from mt5_connector import GoldMT5Connector, BridgeError, MAGIC
from controller import Controller
from journal import Journal
from coach import calibrate, losses_by_school, CANDIDATES
from ai_engine import AIEngine

class Release400(unittest.TestCase):
    def setUp(self):
        self.api=FakeMT5();self.bridge=GoldMT5Connector(self.api);self.bridge.connect()
        self.journal=Journal(":memory:")
        self.config={**DEFAULTS,**CONFIG,"risk_preset":"conservative","school":"Reversal"}
        self.settings=N(snapshot=lambda:self.config.copy(),save=lambda d:self.config.update(d))
        self.ctl=Controller(self.bridge,self.settings,self.journal,AIEngine())
    def tearDown(self):
        self.ctl.close();self.journal.db.close()
    def test_budget_falls_with_equity(self):
        a=effective(self.config,{"equity":77.81,"balance":100})
        self.assertAlmostEqual(a["risk_budget"],.38905)
        self.assertEqual(a["max_lot"],.01)
        self.assertTrue(a["strict_mode"])
        self.assertEqual(a["scalp_profit_usd"],0)
        self.assertEqual(self.config["risk_budget"],10)
    def test_custom_unchanged(self):
        c={**self.config,"risk_preset":"custom"}
        self.assertEqual(effective(c,{}),c)
    def test_minimum_lot_not_forced(self):
        self.api.a.equity=self.api.a.balance=77.81
        with self.assertRaisesRegex(BridgeError,"أصغر عقد"):
            self.bridge.execute_demo("BUY",self.bridge.market(),self.config,self.journal)
        self.assertEqual(self.api.calls,0)
    def test_margin_rejects_without_data(self):
        with self.assertRaisesRegex(BridgeError,"الهامش"):
            self.bridge.execute_demo("BUY",self.bridge.market(),self.config,self.journal)
        self.assertEqual(self.api.calls,0)
    def test_margin_and_policy(self):
        self.api.a.margin_free=900
        self.api.order_calc_margin=lambda *args:20
        old=self.api.order_send
        def send(req):
            r=old(req)
            self.api.pos=[N(ticket=44,identifier=44,magic=MAGIC,sl=req["sl"],tp=req["tp"])]
            return r
        self.api.order_send=send
        r=self.bridge.execute_demo("BUY",self.bridge.market(),self.config,self.journal)
        self.assertEqual(self.api.calls,1);self.assertEqual(r["volume"],.01)
        self.assertNotIn("safety_warning",r)
        self.assertGreater(r["policy"]["break_even_usd"],0)
        self.assertEqual(r["policy"]["scalp_profit_usd"],0)
        self.assertLessEqual(r["risk_estimate"],5)
    def test_missing_protection_reported(self):
        self.api.a.margin_free=900;self.api.order_calc_margin=lambda *args:20
        r=self.bridge.execute_demo("BUY",self.bridge.market(),self.config,self.journal)
        self.assertIn("safety_warning",r);self.assertEqual(self.api.calls,1)
    def test_controller_starts_auto_with_no_manual_limits(self):
        self.config.update(risk_budget=0,max_daily_loss=0)
        self.ctl.set_enabled(True)
        self.assertTrue(self.ctl.status()[0])
        self.ctl.set_enabled(False)
        self.assertFalse(self.ctl.status()[0])
    def test_cache_avoids_repeated_rates(self):
        with patch.object(self.api,"copy_rates_from_pos",wraps=self.api.copy_rates_from_pos) as fn:
            self.bridge.market();self.bridge.market()
            self.assertEqual(fn.call_count,4)
        self.bridge.disconnect();self.bridge.connect()
        self.assertEqual(self.bridge._bar_cache,{})
    def test_loss_cohort_blocks_high_win_rate_negative_net(self):
        r=losses_by_school([{"school":"Reversal","net":1}]*9+[{"school":"Reversal","net":-20,"risk_estimate":2}])
        self.assertTrue(r["Reversal"]["blocked"])
        self.assertEqual(r["Reversal"]["risk_overruns"],1)
    def test_small_sample_does_not_block(self):
        self.assertFalse(losses_by_school([{"school":"ICT","net":-9}])["ICT"]["blocked"])
    def test_report_isolated(self):
        self.journal.save_coach("DEMO|server|123",{"accepted":"ICT"})
        self.assertEqual(self.journal.coach_report("DEMO|server|123")["accepted"],"ICT")
        self.assertFalse(self.journal.coach_report("LIVE|server|123"))
        self.assertFalse(self.journal.coach_report("DEMO|other|123"))
    def test_actual_outcomes_filter(self):
        for i,identity in enumerate(("DEMO|server|123","DEMO|other|123")):
            self.journal.record_entry("123",i+1,"ICT",{"identity":identity,"source":"local","risk_estimate":2})
            self.journal.record_outcome("123",i+1,-1)
        self.assertEqual(len(self.journal.coach_outcomes("123","DEMO|server|123")),1)
    def test_no_holdout_cherry_picking(self):
        def replay(frames,c,ct,school,*args,**kwargs):
            stat=lambda net,n:{"net":net,"drawdown":1,"trades":n,"wins":n//2}
            return {"school":school,"train":stat(5,20),"validation":stat(30 if school==CANDIDATES[0] else 5,8),
                    "forward":stat(-4 if school==CANDIDATES[0] else 20,8)}
        with patch("coach.backtest",side_effect=replay):
            r=calibrate({"M1":[1]*100},self.config,{})
        self.assertEqual(r["candidate"],CANDIDATES[0]);self.assertIsNone(r["accepted"])
    def test_adaptive_no_evidence_waits(self):
        c={**self.config,"risk_preset":"adaptive","school":"LocalAuto"}
        sig={"action":"BUY","candidate":"ICT","ok":True}
        self.assertEqual(self.ctl.coaching(c,sig)["action"],"WAIT")
        self.journal.save_coach(self.bridge.identity,{"profile":"adaptive","accepted":"ICT","ts":time.time()})
        self.assertEqual(self.ctl.coaching(c,sig)["action"],"BUY")
        self.bridge.live=True
        self.assertEqual(self.ctl.coaching(c,sig)["action"],"BUY")
    def test_migration_preserves_manual_values(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"settings.json"
            p.write_text(json.dumps({"last_profile":"DEMO|Exness|123","risk_budget":10,"max_daily_loss":40}))
            s=Settings(p)
            self.assertEqual(s.snapshot()["risk_preset"],"conservative")
            self.assertEqual(s.snapshot()["risk_budget"],10)
            s.save({"risk_preset":"custom"})
            self.assertEqual(Settings(p).snapshot()["risk_budget"],10)
    def test_live_migration_remains_custom(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"settings.json"
            p.write_text(json.dumps({"last_profile":"LIVE|Exness|123","risk_budget":10}))
            self.assertEqual(Settings(p).snapshot()["risk_preset"],"custom")

    def test_chart_cache_is_read_only(self):
        with patch.object(self.api,"copy_rates_from_pos",wraps=self.api.copy_rates_from_pos) as fn:
            self.bridge.chart("M1",48);self.bridge.chart("M1",48)
            self.assertEqual(fn.call_count,1)
        self.bridge.disconnect();self.bridge.connect()
        self.assertEqual(self.bridge._chart_cache,{})
    def test_guard_does_not_disarm_monitor(self):
        self.ctl.set_enabled(True)
        with patch.object(self.bridge,"auto_gate",side_effect=BridgeError("Daily loss threshold reached.")):
            r=self.ctl.analyze(automatic=True)
        self.assertEqual(r["action"],"WAIT")
        self.assertTrue(self.ctl.status()[0])
    def test_auto_requires_live_authorization(self):
        self.api.a.trade_mode=2
        self.bridge.connect()
        with self.assertRaises(BridgeError):self.ctl.set_enabled(True)
        self.assertFalse(self.ctl.status()[0])
