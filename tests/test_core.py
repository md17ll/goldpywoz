import os, tempfile, time, unittest, threading
from types import SimpleNamespace as N
from pathlib import Path
from unittest.mock import patch
from ai_engine import parse_signal, AIEngine
from risk_manager import calculate_volume, trade_levels, risk_config_valid, atr
from journal import Journal
from settings import Settings
from mt5_connector import GoldMT5Connector, BridgeError, SYMBOL
from controller import Controller
from bot import Telegram

class FakeMT5:
    ACCOUNT_TRADE_MODE_DEMO=0
    ORDER_TYPE_BUY=0; ORDER_TYPE_SELL=1; ORDER_FILLING_FOK=0; ORDER_FILLING_IOC=1; ORDER_FILLING_RETURN=2
    TRADE_ACTION_DEAL=1; ORDER_TIME_GTC=0; TRADE_RETCODE_DONE=10009; POSITION_TYPE_BUY=0
    DEAL_ENTRY_OUT=1; DEAL_ENTRY_INOUT=2; DEAL_ENTRY_OUT_BY=3
    TIMEFRAME_M1=1; TIMEFRAME_M5=5; TIMEFRAME_M15=15; TIMEFRAME_H1=60
    def __init__(self):
        self.a=N(login=123,server="Exness-MT5Trial",company="Exness",currency="USD",balance=1000,equity=1000,trade_mode=0,trade_allowed=True,trade_expert=True)
        self.t=N(connected=True,trade_allowed=True,tradeapi_disabled=False)
        self.calls=0; self.pos=[]; self.deals=[]
    def shutdown(self): pass
    def initialize(self,*a,**kw): return True
    def account_info(self): return self.a
    def terminal_info(self): return self.t
    def last_error(self): return (0,"ok")
    def symbol_select(self,*a): return True
    def symbol_info_tick(self,*a): return N(ask=2000.1,bid=2000,time=int(time.time()))
    def symbol_info(self,*a): return N(volume_min=.01,volume_max=10,volume_step=.01,trade_stops_level=10,point=.01,digits=2,filling_mode=1)
    def positions_get(self,**kw): return self.pos
    def orders_get(self,**kw): return []
    def history_deals_get(self,*a): return self.deals
    def order_calc_profit(self,typ,symbol,volume,price,sl):return (sl-price)*(1 if typ==self.ORDER_TYPE_BUY else -1)*100*volume
    def order_check(self,req):return N(retcode=0)
    def order_send(self,req):
        self.calls+=1
        return N(retcode=10009,order=42,deal=43,volume=req["volume"],price=req["price"])
    def copy_rates_from_pos(self,symbol,tf,start,count):
        now=int(time.time())//60*60
        return [dict(time=now-(count-i)*tf*60,open=2000,high=2001,low=1999,close=2000,tick_volume=10) for i in range(count)]

CONFIG={"school":"AI_Autonomous","risk_budget":10.0,"max_daily_loss":40.0,"daily_profit_limit":0.0,"max_lot":.01,"max_spread":.5,"openrouter_key":"test"}

class Core(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.j=Journal(Path(self.tmp.name)/"j.db")
        self.api=FakeMT5(); self.b=GoldMT5Connector(self.api)
        self.b.connect()
    def tearDown(self):
        self.j.db.close();self.tmp.cleanup()
    def test_strict_ai(self):
        self.assertEqual(parse_signal('{"action":"BUY","reason":"data"}')["action"],"BUY")
        for raw in ('[]','{"action":"GO","reason":"x"}','{"action":"BUY"}','not JSON','null'):
            self.assertFalse(parse_signal(raw)["ok"])
            self.assertEqual(parse_signal(raw)["action"],"WAIT")
    def test_no_key(self): self.assertFalse(AIEngine().analyze({}, {})["ok"])
    def test_min_lot_rejected(self): self.assertIsNone(calculate_volume(1,1000,.01,1,.01,1))
    def test_round_down(self): self.assertEqual(calculate_volume(15,1000,.01,1,.01,1),.01)
    def test_nonfinite(self): self.assertIsNone(calculate_volume(float('nan'),100,.01,1,.01,1))
    def test_direction(self):
        self.assertLess(trade_levels("BUY",2000,2,1,2)[0],2000)
        self.assertGreater(trade_levels("SELL",2000,2,1,2)[0],2000)
    def test_missing_risk(self): self.assertFalse(risk_config_valid({}))
    def test_real_locked(self):
        self.api.a.trade_mode=2
        with self.assertRaisesRegex(BridgeError,"Real-account"):
            self.b.execute_demo("BUY",self.b.market(),CONFIG,self.j)
        self.assertEqual(self.api.calls,0)
    def test_account_changed(self):
        self.api.a.login=321
        with self.assertRaisesRegex(BridgeError,"changed"): self.b.snapshot()
        self.assertFalse(self.b.connected)
    def test_loss_limit(self):
        from mt5_connector import MAGIC
        self.api.deals=[N(symbol=SYMBOL,magic=MAGIC,profit=-40,commission=0,swap=0,fee=0,entry=1)]
        with self.assertRaisesRegex(BridgeError,"loss threshold"):
            self.b.execute_demo("BUY",self.b.market(),CONFIG,self.j)
        self.assertEqual(self.api.calls,0)
    def test_duplicate_bar(self):
        market=self.b.market()
        result=self.b.execute_demo("BUY",market,CONFIG,self.j)
        self.assertEqual(result["order"],42)
        with self.assertRaisesRegex(BridgeError,"already"):
            self.b.execute_demo("BUY",market,CONFIG,self.j)
        self.assertEqual(self.api.calls,1)
    def test_stop_before_send(self):
        with self.assertRaisesRegex(BridgeError,"stopped"):
            self.b.execute_demo("BUY",self.b.market(),CONFIG,self.j,lambda:False)
        self.assertEqual(self.api.calls,0)
    def test_stale(self):
        market=self.b.market(); market["quote_time"]-=600
        with self.assertRaisesRegex(BridgeError,"expired"):
            self.b.execute_demo("BUY",market,CONFIG,self.j)
    def test_position_blocks(self):
        self.api.pos=[N()]
        with self.assertRaisesRegex(BridgeError,"Existing"):
            self.b.execute_demo("BUY",self.b.market(),CONFIG,self.j)
    def test_failed_connection(self):
        self.api.t.connected=False
        with self.assertRaises(BridgeError): self.b.connect()
        self.assertFalse(self.b.connected)
    def test_owner_only(self):
        tel=Telegram(N(),N(),self.j); tel.owner=99
        msg={"chat":{"type":"private","id":99}}
        self.assertTrue(tel.authorized({"from":{"id":99}},msg))
        self.assertFalse(tel.authorized({"from":{"id":98}},msg))
        self.assertFalse(tel.authorized({"from":{"id":99}},{"chat":{"id":99,"type":"group"}}))
    def test_journal_persistent(self):
        self.assertTrue(self.j.reserve("x",234))
        second=Journal(Path(self.tmp.name)/"j.db")
        try:self.assertFalse(second.reserve("x",234))
        finally:second.db.close()
    def test_settings_roundtrip(self):
        path=Path(self.tmp.name)/"settings.json"; s=Settings(path);s.save({"school":"SMC"})
        self.assertEqual(Settings(path).snapshot()["school"],"SMC")
    def test_stop_during_analysis(self):
        started=threading.Event(); release=threading.Event()
        class AI:
            def analyze(self,*a): started.set();release.wait(3);return {"action":"BUY","reason":"test","ok":True}
        ctl=Controller(self.b,N(snapshot=lambda:CONFIG.copy()),self.j,AI())
        ctl.set_enabled(True)
        work=threading.Thread(target=lambda:ctl.analyze(automatic=True));work.start()
        self.assertTrue(started.wait(2));ctl.set_enabled(False);release.set();work.join(3)
        self.assertEqual(self.api.calls,0)
    def test_stop_no_real_emergency(self):
        self.api.a.trade_mode=2
        with self.assertRaisesRegex(BridgeError,"Real account"): self.b.emergency_close()
        self.assertEqual(self.api.calls,0)
if __name__=="__main__":unittest.main()
