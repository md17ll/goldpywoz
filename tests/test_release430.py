import unittest,threading,time
from unittest.mock import patch
from settings import DEFAULTS
from risk_manager import strict_order_plan
from presets import effective
from lab import Ledger,model_order,exit_on_quote
from journal import Journal
from strategies import route_signal,StrategyEngine,validate,RULES
from coach import CANDIDATES
from ultra import ULTRA
from test_release420 import fixture,NOW
from test_core import FakeMT5
from mt5_connector import GoldMT5Connector,BridgeError
from synthetic_market import generate
from tick_replay import replay
C={"size":100.,"min":.01,"max":10.,"step":.01,"point":.01,"digits":2,"stops":2}
def cfg(demo=True,**kw):
    return effective({**DEFAULTS,"risk_preset":"goal","goal_lot":.01,"daily_profit_limit":20.,"ultra_profit_usd":1.0,**kw},{"balance":100,"equity":100,"demo":demo})
class Release430(unittest.TestCase):
    def test_adaptive_narrows_only(self):
        for side in (1,-1):
            c=cfg();price=2000.;sl=price-side*.60;tp=price+side*1.50
            profit=lambda v,p,q:(q-p)*100*v*side
            result,detail=strict_order_plan(c,.75,price,sl,tp,C,profit,.01,100)
            self.assertIsNotNone(result,detail);self.assertEqual(result["volume"],.01)
            self.assertLess(result["deviation_points"],10);self.assertGreaterEqual(result["deviation_points"],1)
            self.assertLessEqual(result["risk"],.75+1e-8)
            self.assertGreaterEqual(result["reward"]+1e-8,result["risk"]*1.5)
            self.assertIsNone(strict_order_plan(cfg(False),.75,price,sl,tp,C,profit,.01,100)[0])
            self.assertIsNone(strict_order_plan(cfg(adaptive_deviation=False),.75,price,sl,tp,C,profit,.01,100)[0])
            self.assertIsNone(strict_order_plan(c,.75,price,sl,tp,C,profit,.01,100,min_deviation=8)[0])
    def test_tiny_profit_still_blocked(self):
        c=cfg(scalp_profit_usd=.01);c["scalp_profit_usd"]=.01
        self.assertIsNone(strict_order_plan(c,.75,2000,1999.7,2000.75,C,lambda v,p,q:(q-p)*100*v,.01,100)[0])
    def test_candidate_frame(self):
        m=fixture();r=route_signal(m,{"candidate":"ICT"},"SmartAuto")
        self.assertFalse(r["scalp"]);self.assertEqual(r["execution_bar"],m["candles"]["M5"][-1]["time"])
        r=route_signal(m,{"candidate":"Micro"},"LocalAuto")
        self.assertTrue(r["scalp"]);self.assertEqual(r["execution_bar"],NOW//60*60)
    def test_stale_upper_frame_blocks_even_ultra(self):
        m=fixture();m["candles"]["H1"]=[{**k,"time":k["time"]-3*3600} for k in m["candles"]["H1"]]
        with self.assertRaises(ValueError):validate(m)
        self.assertEqual(StrategyEngine(None).decide(m,{**cfg(),"school":ULTRA})["action"],"WAIT")
    def test_micro_bid_ask_agree(self):
        m=fixture()
        self.assertEqual(StrategyEngine(None).decide(m,{**cfg(),"school":"Micro"})["action"],"BUY")
        m["ticks"]=[{**q,"bid":m["bid"]} for q in m["ticks"]]
        self.assertEqual(StrategyEngine(None).decide(m,{**cfg(),"school":"Micro"})["action"],"WAIT")
    def test_journal_submission_atomic(self):
        j=Journal(":memory:")
        self.assertEqual(j.reserve_submission("a",60),"ok")
        self.assertEqual(j.reserve_submission("a",120),"pending")
        j.clear_send("a")
        self.assertEqual(j.reserve_submission("a",60),"candle")
        self.assertEqual(j.reserve_submission("a",120),"ok");j.db.close()
    def test_ledger_daily_risk(self):
        l=Ledger(cfg());t=1704067200
        a,_=l.allowed(t,.02);self.assertAlmostEqual(a["risk_budget"],.75)
        l.entered(t,t);self.assertEqual(l.allowed(t+5,.02)[1],"cooldown")
        l.finish(-.7,t+1)
        a,_=l.allowed(t+60,.02);self.assertLess(a["risk_budget"],.75)
        l.finish(-1.5,t+61);self.assertIn(l.allowed(t+120,.02)[1],("daily_loss","drawdown"))
        self.assertIsNotNone(l.allowed(t+86400,.02)[0])
    def test_custom_equity_ceiling(self):
        c={**DEFAULTS,"risk_budget":10.,"max_daily_loss":20.,"risk_equity_pct":1.,"profile_balance":100.}
        l=Ledger(c);self.assertEqual(l.allowed(1704067200,.02)[0]["risk_budget"],1.)
    def test_ultra_model_and_exit(self):
        m=fixture();c=cfg(school=ULTRA);sig=StrategyEngine(None).decide(m,c)
        m=route_signal(m,sig,ULTRA);m.update(ultra=True,ultra_distance=sig["ultra_distance"])
        p=model_order("BUY",m,c,C,ULTRA);self.assertIsNotNone(p)
        self.assertTrue(p["policy"]["ultra"]);self.assertEqual(p["policy"]["scalp_profit_usd"],1.0)
        self.assertEqual(exit_on_quote(p,p["price"]-.05,p["price"]-.03,NOW+31)[1],"time")
    def test_synthetic_is_causal(self):
        frames,ticks,start=generate(minutes=5,spread=.02)
        self.assertEqual(len(ticks),1500);self.assertTrue(all(b["time_msc"]>a["time_msc"] for a,b in zip(ticks,ticks[1:])))
        self.assertEqual(frames["M1"][-5]["time"],start)
        r=replay(frames,ticks,cfg(),C,school="Micro")
        self.assertEqual(r["school"],"Micro");self.assertEqual(r["bars"],1500)
    def test_coach_covers_all_non_tick(self):
        self.assertEqual(set(CANDIDATES),set(RULES)-{"Micro"})
    def test_legacy_identity_separation(self):
        j=Journal(":memory:");a="DEMO|serverA|123";b="DEMO|serverB|123"
        j.record_entry("123",1,"ICT",{"identity":a});j.record_entry("123",2,"SMC",{})
        j.migrate_identity(a);j.migrate_identity(b)
        self.assertIsNotNone(j.memory_entry(a,1));self.assertIsNone(j.memory_entry(b,1))
        self.assertIsNotNone(j.memory_entry("123",2));self.assertIsNone(j.memory_entry(a,2))
        j.mark_send("123");self.assertTrue(j.pending_send(a));self.assertTrue(j.pending_send(b))
        self.assertEqual(j.reserve_submission(a,60),"pending");j.review_pending(a)
        self.assertEqual(j.reserve_submission(a,60),"ok");self.assertEqual(j.reserve_submission(b,60),"ok");j.db.close()
    def test_chart_lock_has_timeout(self):
        b=GoldMT5Connector(FakeMT5());event=threading.Event();release=threading.Event()
        def hold():
            with b.lock:event.set();release.wait(2)
        th=threading.Thread(target=hold);th.start();event.wait(1)
        try:
            t=time.monotonic();self.assertIsNone(b.chart_live("M1",timeout=.03));self.assertLess(time.monotonic()-t,.5)
        finally:release.set();th.join()
if __name__=="__main__":unittest.main()
