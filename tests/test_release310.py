import datetime,time,unittest
from unittest.mock import patch
from types import SimpleNamespace as N
from risk_manager import strict_volume
from strategies import StrategyEngine,local_auto,strict_filter,CATALOG,requires_ai
from test_strategies import market
from filters import bounds,match,summarize
from controller import Controller
from mt5_connector import GoldMT5Connector,BridgeError
from test_core import FakeMT5,CONFIG
from journal import Journal
from ai_engine import AIEngine
from settings import DEFAULTS
class Release310(unittest.TestCase):
    def test_auto_is_local(self):
        class NoAI:
            def analyze(self,*a):raise AssertionError("AI was called")
        r=StrategyEngine(NoAI()).decide(market(),{"school":"LocalAuto"})
        self.assertIn(r["action"],("WAIT","BUY","SELL"));self.assertFalse(requires_ai("LocalAuto"))
    def test_auto_disagrees(self):
        m=market();m["candles"]["M15"]=market()["candles"]["M15"]
        def conflicting(k,*args):
            return {"school":k,"action":"BUY" if k=="SMC" else "SELL","ok":True,"reason":"test"}
        with patch("strategies.regime",return_value="trend"),patch("strategies.evaluate",side_effect=conflicting):
            self.assertEqual(local_auto(m)["action"],"WAIT")
    def test_auto_single_family(self):
        with patch("strategies.regime",return_value="trend"),patch("strategies.evaluate",side_effect=lambda k,*a:{"school":k,"action":"BUY" if k in ("SMC","Scalping") else "WAIT","ok":True,"reason":"test"}):
            self.assertEqual(local_auto(market())["action"],"WAIT")
    def test_auto_two_families(self):
        with patch("strategies.regime",return_value="trend"),patch("strategies.evaluate",side_effect=lambda k,*a:{"school":k,"action":"BUY" if k in ("SMC","VSA") else "WAIT","ok":True,"reason":"test"}):
            self.assertEqual(local_auto(market())["action"],"BUY")
    def test_strict_spread(self):
        m=market();m["ask"]=2003
        r=strict_filter({"action":"BUY","ok":True},m,{"strict_mode":True})
        self.assertEqual(r["action"],"WAIT")
    def test_fast_exit_mismatch(self):
        c={"min_reward_risk":1,"scalp_profit_usd":.5,"exit_fee_buffer_usd":.1}
        self.assertIsNone(strict_volume(c,10,140,280,.01,1,.01,1))
    def test_volume_shrinks(self):
        c={"min_reward_risk":1,"scalp_profit_usd":2,"exit_fee_buffer_usd":.1}
        lot,risk,reward=strict_volume(c,10,100,200,.01,1,.01,1)
        self.assertEqual(lot,.01);self.assertLessEqual(risk,reward)
        self.assertIsNone(strict_volume(c,10,100,200,.01,1,.01,1,desired=.05))
    def test_equity_cap(self):
        c={"min_reward_risk":1,"risk_equity_pct":1}
        self.assertIsNone(strict_volume(c,10,200,400,.01,1,.01,1,equity=100))
    def test_filters(self):
        now=datetime.datetime(2025,1,10,12,tzinfo=datetime.timezone.utc)
        self.assertEqual(bounds("7",now)[0].day,4)
        self.assertTrue(match({"ticket":12,"side":"BUY","profit":1},"BUY","win","12"))
        self.assertFalse(match({"ticket":12,"side":"BUY","profit":1},"SELL"))
        rows=summarize([{"school":"SMC","net":2},{"school":"SMC","net":-3},{"school":"SMC","net":1}])
        self.assertEqual(rows[0]["drawdown"],3);self.assertEqual(rows[0]["factor"],1)
    def test_continuous_guard_and_stop(self):
        api=FakeMT5();b=GoldMT5Connector(api);b.connect();j=Journal(":memory:")
        cfg={**DEFAULTS,**CONFIG,"school":"LocalAuto"}
        c=Controller(b,N(snapshot=lambda:cfg.copy(),save=cfg.update),j,AIEngine());c.set_enabled(True)
        with patch.object(b,"auto_gate",side_effect=BridgeError("Daily loss threshold reached.")):c.analyze(True)
        self.assertTrue(c.status()[0]);self.assertEqual(api.calls,0)
        c.set_enabled(False);self.assertFalse(c.status()[0]);j.db.close()
    def test_uncertain_disarms(self):
        b=GoldMT5Connector(FakeMT5());b.connect();j=Journal(":memory:");cfg={**DEFAULTS,**CONFIG,"school":"LocalAuto"}
        c=Controller(b,N(snapshot=lambda:cfg.copy(),save=cfg.update),j,AIEngine());c.set_enabled(True);j.mark_send(b.account_key());c.analyze(True)
        self.assertFalse(c.status()[0]);j.db.close()
