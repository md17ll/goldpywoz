import unittest,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
from settings import Settings,DEFAULTS
from journal import Journal
from adaptive_trainer import TrainingStore,ShadowLearner,weighted_score,settings_for,AdaptiveTrainer,DAY
from controller import Controller
from ai_engine import AIEngine
from mt5_connector import GoldMT5Connector,BridgeError
from test_core import FakeMT5
from types import SimpleNamespace as N
C={"size":100.,"min":.01,"max":10.,"step":.01,"point":.01,"digits":2,"stops":2}
ID="DEMO|Exness-Trial|123"
T=1704110400000
def q(t,b=2000.,a=2000.2):return {"time_msc":t,"bid":b,"ask":a}
def m(t):return {"quote_msc":t,"bid":2000.,"ask":2000.2}
class Release440(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.j=Journal(Path(self.tmp.name)/"j.db")
        self.store=TrainingStore(self.j)
    def tearDown(self):
        self.j.db.close();self.tmp.cleanup()
    def model(self,identity=ID,lot=.01):
        return ShadowLearner(self.store,identity,lot,100.,C,0.)
    def test_base_stress_causal_exit_and_persistence(self):
        e=self.model();e.quote(q(T));e.offer("ICT","BUY",m(T),"trend")
        e.quote(q(T+99));self.assertEqual(len(e.open),0)
        e.quote(q(T+100));self.assertEqual(len(e.open),2)
        e.quote(q(T+300));self.assertEqual(len(e.open),4)
        e.quote(q(T+500,2001.6,2001.8));self.assertEqual(len(e.open),0)
        key=("ICT / 60","base");net=e.groups[key][0]["net"]
        self.assertAlmostEqual(net,1.34,places=7)
        self.assertEqual(e.report(T+600)["live_orders_allowed"],False)
        e2=self.model();self.assertAlmostEqual(e2.groups[key][0]["net"],net)
        self.assertEqual(e2.ledger(key).entries,1)
        self.assertEqual(self.j.paper_stats()["count"],0)
        self.assertEqual(self.j.learning_stats(),[])
    def test_interrupt_does_not_make_fake_profit(self):
        e=self.model();e.quote(q(T));e.offer("ICT","BUY",m(T),"trend");e.quote(q(T+100))
        e.quote(q(T+6000,2010,2010.2));self.assertFalse(e.open)
        e2=self.model();hist=e2.groups[("ICT / 60","base")]
        self.assertEqual(hist[0]["state"],"aborted");self.assertIsNone(hist[0]["net"])
        self.assertEqual(e2.report(T+7000)["rows"][0]["base"]["count"],0)
    def test_crash_reloads_open_as_aborted_and_accounts_separate(self):
        e=self.model();e.offer("ICT","SELL",m(T),"range");e.quote(q(T+300))
        self.assertTrue(e.open)
        e2=self.model();self.assertFalse(e2.open)
        self.assertEqual(e2.groups[("ICT / 60","base")][0]["state"],"aborted")
        self.assertFalse(self.model("DEMO|Other|123").groups)
        self.assertFalse(self.model(lot=.02).groups)
        with self.assertRaises(ValueError):self.model("LIVE|Exness|123")
    def test_risk_stays_fixed_and_rejects_bad_lot(self):
        with self.assertRaises(ValueError):settings_for(.012,100.,C,0)
        e=self.model(lot=.02);e.offer("ICT","BUY",m(T),"trend");e.quote(q(T+300))
        self.assertFalse(e.open);self.assertGreater(e.skips["risk"],0)
        e=self.model();e.offer("ICT","BUY",m(T),"trend");e.quote(q(T+300,2000.1,2000.3))
        self.assertFalse(e.open);self.assertGreater(e.skips["quote_changed"],0)
    def test_only_matured_virtual_results_affect_scores(self):
        rows=[{"state":"closed","net":.5,"regime":"trend","exit_msc":T-i*DAY} for i in range(1,16)]
        val=weighted_score(rows,T,"trend");self.assertGreater(val,0)
        rows.extend([{"state":"closed","net":10000,"regime":"trend","exit_msc":T+1},
                     {"state":"aborted","net":10000,"regime":"trend","exit_msc":T-1}])
        self.assertEqual(val,weighted_score(rows,T,"trend"))
        self.assertIsNone(weighted_score(rows,T,"range"))
    def test_toggle_only_trainer_settings(self):
        class B(FakeMT5):
            def symbol_info(self,*a):
                x=super().symbol_info(*a);x.trade_contract_size=100;return x
        api=B();bridge=GoldMT5Connector(api);bridge.connect()
        settings=Settings(Path(self.tmp.name)/"settings.json");settings.select(bridge.identity,False)
        ctl=Controller(bridge,settings,self.j,AIEngine())
        generation=ctl.generation;before=settings.snapshot()
        self.assertTrue(ctl.configure_training(True,.01,100.,bridge.identity))
        self.assertEqual(ctl.generation,generation);self.assertEqual(ctl.status()[0],False)
        self.assertEqual(settings.snapshot()["school"],before["school"])
        self.assertEqual(api.calls,0)
        with self.assertRaises(BridgeError):ctl.configure_training(True,.01,100.,"DEMO|wrong|1")
        ctl.configure_training(False,identity=bridge.identity)
        self.assertFalse(Settings(settings.path).snapshot()["training_enabled"])
    def test_read_only_quote_feed(self):
        class B(FakeMT5):
            COPY_TICKS_INFO=1
            def symbol_info_tick(self,*a):return N(time=T//1000,time_msc=T,bid=2000.,ask=2000.2)
            def copy_ticks_range(self,*a):return [q(T-100),q(T)]
        api=B();bridge=GoldMT5Connector(api);bridge.connect()
        with patch("mt5_connector.time.time",return_value=T/1000):
            p=bridge.training_packet(bridge.identity,T-200,False)
            self.assertFalse(p["gap"]);self.assertEqual(len(p["ticks"]),2)
            api.copy_ticks_range=lambda *a:[q(T-100)]
            self.assertTrue(bridge.training_packet(bridge.identity,T-200,False)["gap"])
            with self.assertRaises(BridgeError):bridge.training_packet("DEMO|different|1",0)
        self.assertEqual(api.calls,0)
if __name__=="__main__":unittest.main()
