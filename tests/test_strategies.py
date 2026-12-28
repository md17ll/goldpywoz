import copy,time,tempfile,unittest,urllib.error,io,json
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as N
from ai_engine import AIEngine,diagnostic_error
from controller import Controller
from journal import Journal
from mt5_connector import GoldMT5Connector,BridgeError,MAGIC,SYMBOL
from settings import DEFAULTS
from strategies import StrategyEngine,CATALOG,RULES,evaluate,signal
from test_core import FakeMT5,CONFIG

def candles(tf, direction=1):
    now=int(time.time())//60*60
    result=[]
    for i in range(60):
        start=2000+direction*i*.1
        end=start+direction*.06
        result.append(dict(time=now-(60-i)*tf*60,open=start,high=max(start,end)+.2,low=min(start,end)-.2,close=end,tick_volume=10))
    return result

def market(direction=1):
    data={"symbol":SYMBOL,"ask":2000.1,"bid":2000,"quote_time":int(time.time()),"candles":{n:candles(tf,direction) for n,tf in [("M1",1),("M5",5),("M15",15),("H1",60)]}}
    for name in ("M1","M5"):
        a=data["candles"][name][-1];a.update(close=a["open"]+direction*2,high=a["open"]+2.2,low=a["open"]-2.2,tick_volume=50)
    return data

class Strategies(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.j=Journal(Path(self.temp.name)/"j.db")
        self.api=FakeMT5(); self.bridge=GoldMT5Connector(self.api); self.bridge.connect()
        self.config=DEFAULTS.copy()|CONFIG|{"school":"SMC","openrouter_key":""}
        self.settings=N(snapshot=lambda:self.config.copy(),save=self.config.update)
        self.ai=AIEngine();self.ctl=Controller(self.bridge,self.settings,self.j,self.ai)
    def tearDown(self):
        self.j.db.close();self.temp.cleanup()
    def test_all_modes_safe_on_data(self):
        for k in RULES:
            result=evaluate(k,market())
            self.assertTrue(result["ok"],k);self.assertIn(result["action"],("WAIT","BUY","SELL"))
    def test_smc_breakout_both_directions(self):
        self.assertEqual(evaluate("SMC",market(1))["action"],"BUY")
        self.assertEqual(evaluate("SMC",market(-1))["action"],"SELL")
    def test_no_data_wait(self):
        for k in RULES:self.assertFalse(evaluate(k,{"candles":{}})["ok"])
    def test_nonfinite_candle_rejected(self):
        m=market();m["candles"]["M5"][-1]["close"]=float("nan")
        self.assertFalse(evaluate("SMC",m)["ok"])
    def test_rule_without_ai_key_can_start_and_execute(self):
        self.ctl.set_enabled(True)
        with patch.object(self.bridge,"market",return_value=market()),patch.object(self.ai,"analyze") as ai:
            result=self.ctl.analyze(automatic=True)
            self.ctl.analyze(automatic=True)
        self.assertEqual(result["action"],"BUY");self.assertEqual(self.api.calls,1);ai.assert_not_called()
    def test_rule_stop_no_execute(self):
        with patch.object(self.bridge,"market",return_value=market()):
            self.ctl.analyze(automatic=True)
        self.assertEqual(self.api.calls,0)
    def test_flat_rules_do_not_force_trade(self):
        m=self.bridge.market()
        for k in RULES:self.assertEqual(evaluate(k,m)["action"],"WAIT",k)
    def test_ai_requires_key(self):
        self.config["school"]="AI_Autonomous"
        with self.assertRaises(BridgeError):self.ctl.set_enabled(True)
    def test_hybrid_requires_agreement_no_request(self):
        with patch("strategies.evaluate",side_effect=lambda k,m:signal("WAIT","test",k)),patch.object(self.ai,"analyze") as ai:
            r=StrategyEngine(self.ai).decide(market(),{"school":"Hybrid"})
        self.assertEqual(r["action"],"WAIT");ai.assert_not_called()
    def test_hybrid_rejects_opposite_ai(self):
        def local(k,m):return signal("BUY" if k in ("ICT","SMC") else "WAIT","test",k)
        with patch("strategies.evaluate",side_effect=local),patch.object(self.ai,"analyze",return_value={"action":"SELL","ok":True,"reason":"test"}) as ai:
            r=StrategyEngine(self.ai).decide(market(),{"school":"Hybrid"})
        self.assertEqual(r["action"],"WAIT");ai.assert_called_once()
    def test_hybrid_confirmed(self):
        with patch("strategies.evaluate",side_effect=lambda k,m:signal("SELL" if k in ("ICT","SMC") else "WAIT","test",k)),patch.object(self.ai,"analyze",return_value={"action":"SELL","ok":True,"reason":"test"}):
            self.assertEqual(StrategyEngine(self.ai).decide(market(),{"school":"Hybrid"})["action"],"SELL")
    def test_daily_entry_limit_gate(self):
        self.config["max_daily_trades"]=1
        self.api.deals=[N(symbol=SYMBOL,magic=MAGIC,profit=0,commission=0,swap=0,fee=0,entry=0,order=11,time=int(time.time()))]
        with self.assertRaisesRegex(BridgeError,"count"): self.bridge.auto_gate(self.config)
    def test_cooldown(self):
        self.api.deals=[N(symbol=SYMBOL,magic=MAGIC,profit=0,commission=0,swap=0,fee=0,entry=0,order=11,time=int(time.time()))]
        self.assertIn("التهدئة",self.bridge.auto_gate(self.config))
    def test_preflight_switch_real_blocks(self):
        def change(req):self.api.a.trade_mode=2;return N(retcode=0)
        self.api.order_check=change
        with self.assertRaisesRegex(BridgeError,"changed"):self.bridge.execute_demo("BUY",self.bridge.market(),self.config,self.j)
        self.assertEqual(self.api.calls,0)
    def test_broker_positions_filtered(self):
        self.api.pos=[N(magic=1),N(magic=MAGIC,ticket=123,type=0,volume=.01,price_open=2000,sl=1999,tp=2002,profit=.2,time=int(time.time()))]
        p=self.bridge.portfolio();self.assertEqual(len(p["positions"]),1);self.assertEqual(p["positions"][0]["ticket"],123)
    def test_chart_real_only(self):
        data=self.bridge.chart();self.assertEqual(len(data),48);self.assertEqual(data[0]["close"],2000)
        self.bridge.disconnect()
        with self.assertRaises(BridgeError):self.bridge.chart()
    def test_config_stops(self):
        self.ctl.set_enabled(True);self.ctl.configure({"school":"ICT"});self.assertFalse(self.ctl.status()[0]);self.assertEqual(self.config["school"],"ICT")
    def test_exit_monitor_baseline_and_dedup(self):
        self.assertEqual(self.j.new_exits("a",[{"ticket":1}]),[])
        self.assertEqual(self.j.new_exits("a",[{"ticket":2},{"ticket":1}]),[{"ticket":2}])
        self.assertEqual(self.j.new_exits("a",[{"ticket":2}]),[])
    def test_remote_requires_opt_in(self):
        with self.assertRaises(BridgeError):self.ctl.set_enabled(True,remote=True)
        self.config["remote_demo_enabled"]=True
        self.ctl.set_enabled(True,remote=True)
        self.assertTrue(self.ctl.status()[0])
    def test_string_error_reason(self):
        e=urllib.error.HTTPError("https://openrouter.ai",403,"Forbidden",{},io.BytesIO(b'{"success":false,"error":"Access denied by security policy."}'))
        self.assertIn("Access denied by security policy",diagnostic_error(e)["reason"])
    def test_ai_compact_request_and_cap(self):
        d=market();response={"choices":[{"message":{"content":'{"action":"WAIT","reason":"OK"}'},"finish_reason":"stop"}]}
        with patch("ai_engine.request_json",return_value=response) as req:
            self.assertTrue(self.ai.analyze(d,{"openrouter_key":"test","school":"AI_Autonomous"})["ok"])
        payload=req.call_args.args[1];m=json.loads(payload["messages"][1]["content"])
        self.assertEqual(payload["max_tokens"],1400);self.assertEqual(len(m["candles"]["M5"]),36);self.assertIsInstance(m["candles"]["M5"][0],list)
if __name__=="__main__":unittest.main()
