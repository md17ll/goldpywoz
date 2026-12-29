import datetime,json,time,unittest,tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as N
from test_core import FakeMT5, CONFIG
from controller import Controller
from mt5_connector import GoldMT5Connector,BridgeError,MAGIC
from journal import Journal
from settings import Settings,DEFAULTS
from ai_engine import AIEngine
from lab import Paper,backtest
from market_guard import entry_guard
from risk_manager import risk_config_valid

class Upgrade(unittest.TestCase):
    def setUp(self):
        self.j=Journal(":memory:");self.api=FakeMT5();self.bridge=GoldMT5Connector(self.api);self.bridge.connect()
        self.c={**DEFAULTS,**CONFIG,"openrouter_key":"","school":"Scalping"}
        self.settings=N(snapshot=lambda:self.c.copy(),save=lambda d:self.c.update(d))
        self.ctl=Controller(self.bridge,self.settings,self.j,AIEngine())
    def tearDown(self):
        self.ctl.close();self.j.db.close()
    def test_manual_without_ai(self):
        with patch.object(self.ctl.ai,"analyze",side_effect=AssertionError("AI called")):
            r=self.ctl.manual_trade("BUY")
        self.assertEqual(self.api.calls,1);self.assertEqual(r["order"],42);self.assertFalse(self.ctl.status()[0])
        with self.assertRaises(BridgeError):self.ctl.manual_trade("SELL")
        self.assertEqual(self.api.calls,1)
    def test_manual_sell(self):
        r=self.ctl.manual_trade("SELL",.01);self.assertGreater(r["sl"],r["price"]);self.assertLess(r["tp"],r["price"])
    def test_manual_real_and_large_lot(self):
        with self.assertRaises(BridgeError):self.ctl.manual_trade("BUY",.1)
        self.api.a.trade_mode=2
        with self.assertRaises(BridgeError):self.ctl.manual_trade("BUY")
        self.assertEqual(self.api.calls,0)
    def own(self):
        return N(ticket=9,identifier=90,magic=MAGIC,type=0,volume=.01,price_open=2000,profit=2,swap=0,sl=1999,tp=2004,time=int(time.time())-10)
    def test_own_demo_close_once(self):
        self.api.pos=[self.own()]
        self.bridge.close_demo(9,self.j,self.c,"manual")
        with self.assertRaises(BridgeError):self.bridge.close_demo(9,self.j,self.c,"manual")
        self.assertEqual(self.api.calls,1)
    def test_close_reject_other_or_real(self):
        self.api.pos=[self.own()];self.api.pos[0].magic=123
        with self.assertRaises(BridgeError):self.bridge.close_demo(9,self.j,self.c,"manual")
        self.api.pos=[self.own()];self.api.a.trade_mode=2
        with self.assertRaises(BridgeError):self.bridge.close_demo(9,self.j,self.c,"manual")
        self.assertEqual(self.api.calls,0)
    def test_independent_target(self):
        self.api.pos=[self.own()]
        self.j.record_entry("123",90,"Scalping",{"identity":self.bridge.identity,"policy":{"scalp_profit_usd":1}})
        self.j.migrate_identity(self.bridge.identity)
        with patch.object(self.bridge,"deal_costs",return_value=0):
            self.ctl.manage_once()
        self.assertEqual(self.api.calls,1)
    def test_news_missing_blocks(self):
        self.assertIn("غير متاحة",entry_guard({**self.c,"news_enabled":True,"news_file":"/missing"}))
        self.assertEqual(entry_guard(self.c),"")
    def test_news_coverage(self):
        now=time.time();fmt=lambda t:datetime.datetime.fromtimestamp(t,datetime.timezone.utc).isoformat()
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"events.json";p.write_text(json.dumps({"valid_from_utc":fmt(now-3600),"valid_to_utc":fmt(now+3600),"events":[{"utc":fmt(now+30),"currency":"USD","importance":"high","title":"test"}]}))
            self.assertIn("USD",entry_guard({**self.c,"news_enabled":True,"news_file":str(p)},now))
            self.assertIn("تغطية",entry_guard({**self.c,"news_enabled":True,"news_file":str(p)},now+7200))
    def test_learning_minimum_and_account_isolation(self):
        for i in range(20):
            self.j.record_entry("123",i+1,"Momentum",{});self.j.record_outcome("123",i+1,2.0)
            if i<19:self.assertEqual(self.j.scores("123"),{})
        self.assertEqual(self.j.scores("123"),{"Momentum":2.0});self.assertEqual(self.j.scores("321"),{})
    def test_daily_ai_cap(self):
        self.assertTrue(self.j.reserve_ai(1));self.assertFalse(self.j.reserve_ai(1))
    def test_paper_no_order(self):
        m=self.bridge.market()
        p=Paper(self.j)
        p.start(self.c,{"size":100,"min":.01,"max":10,"step":.01,"point":.01,"digits":2,"stops":10})
        with patch("lab.local_signal",return_value={"ok":True,"action":"BUY"}):p.evaluate(m)
        self.assertIsNotNone(p.position)
        p.mark({"bid":2001,"ask":2001.1,"time":int(time.time())},True)
        self.assertEqual(self.j.paper_stats()["count"],1);self.assertEqual(self.api.calls,0)
    def test_backtest_same_bar_stop_and_no_future(self):
        base=1000000
        frames={}
        for name,dur in (("M1",60),("M5",300),("M15",900),("H1",3600)):
            frames[name]=[{"time":base-60*dur+i*dur,"open":2000,"high":2010,"low":1990,"close":2000,"tick_volume":10} for i in range(3000 if name=="M1" else 400)]
        def signal(m,school,config=None):
            self.assertTrue(all(r[-1]["time"]<m["quote_time"] for r in m["candles"].values()))
            return {"ok":True,"action":"BUY"}
        contract={"size":100,"min":.01,"max":10,"step":.01,"point":.01,"digits":2,"stops":10}
        c={**self.c,"risk_budget":40.0,"max_daily_loss":40.0}
        with patch("lab.local_signal",side_effect=signal),patch("lab.model_order",side_effect=lambda a,m,c,ct,s:{"side":"BUY","price":2000,"sl":1999,"tp":2002,"volume":.01,"contract":100,"fee":0,"time":m["quote_time"]}):
            r=backtest(frames,c,contract,"Scalping",.1)
        self.assertGreater(r["train"]["trades"],0);self.assertEqual(r["train"]["wins"],0);self.assertLess(r["train"]["net"],0)
    def test_invalid_trailing(self):
        self.assertFalse(risk_config_valid({**self.c,"trailing_start_usd":1,"trailing_distance":0}))
