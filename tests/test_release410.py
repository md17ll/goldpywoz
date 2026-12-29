import time,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as N
from controller import Controller
from ai_engine import AIEngine
from journal import Journal
from mt5_connector import GoldMT5Connector,BridgeError,MAGIC,SYMBOL
from presets import effective
from risk_manager import risk_config_valid
from settings import DEFAULTS,Settings
from strategies import local_auto,strict_filter
from shadow import ShadowWatch
from test_core import FakeMT5,CONFIG
from test_strategies import market

class Release410(unittest.TestCase):
    def setUp(self):
        self.api=FakeMT5();self.bridge=GoldMT5Connector(self.api);self.bridge.connect();self.j=Journal(':memory:')
        self.api.a.margin_free=900;self.api.order_calc_margin=lambda *args:20
        old_info=self.api.symbol_info
        def info(*a):
            i=old_info(*a);i.trade_contract_size=100;return i
        self.api.symbol_info=info
        self.c={**DEFAULTS,**CONFIG,'risk_preset':'goal','goal_lot':.02,'daily_profit_limit':20.,'school':'LocalAuto'}
        self.ctrl=Controller(self.bridge,N(snapshot=lambda:self.c.copy(),save=self.c.update),self.j,AIEngine())
    def tearDown(self):self.ctrl.close();self.j.db.close()
    def sent(self):
        old=self.api.order_send
        def send(req):
            r=old(req);self.api.pos=[N(ticket=44,identifier=44,magic=MAGIC,sl=req['sl'],tp=req['tp'])];return r
        self.api.order_send=send
    def test_target_does_not_inflate_risk_or_lot(self):
        a=effective(self.c,self.bridge.snapshot());b=effective({**self.c,'daily_profit_limit':200.},self.bridge.snapshot())
        self.assertEqual(a['risk_budget'],b['risk_budget']);self.assertEqual(a['fixed_lot'],b['fixed_lot']);self.assertEqual(b['weekly_profit_limit'],1000.)
    def test_goal_requires_both(self):
        for k in ('goal_lot','daily_profit_limit'):
            with self.assertRaises(ValueError):effective({**self.c,k:0},self.bridge.snapshot())
    def test_lot_exact(self):
        self.sent();m=self.bridge.market();m['scalp']=True
        r=self.bridge.execute_demo('BUY',m,self.c,self.j)
        self.assertEqual(r['volume'],.02);self.assertEqual(self.api.calls,1);self.assertNotIn('safety_warning',r)
    def test_never_lower_fixed_lot(self):
        m=self.bridge.market();m['scalp']=True
        with self.assertRaises(BridgeError):self.bridge.execute_demo('BUY',m,{**self.c,'goal_lot':.1},self.j)
        self.assertEqual(self.api.calls,0)
    def test_never_round_off_grid_lot(self):
        with self.assertRaisesRegex(BridgeError,'غير متوافق'):self.bridge.execute_demo('BUY',self.bridge.market(),{**self.c,'goal_lot':.015},self.j)
        self.assertEqual(self.api.calls,0)
    def test_demo_test_is_opt_in_and_live_rejected(self):
        c={**self.c,'risk_preset':'goal_test'};self.assertTrue(risk_config_valid(effective(c,self.bridge.snapshot())))
        with self.assertRaises(ValueError):effective(c,{'balance':1000,'equity':1000,'demo':False})
        self.api.a.trade_mode=2;self.bridge.connect();self.bridge.authorize_live(self.bridge.identity)
        with self.assertRaises(BridgeError):self.bridge.execute_demo('BUY',self.bridge.market(),c,self.j)
        self.assertEqual(self.api.calls,0)
    def test_weekly_profit_guard(self):
        with patch.object(self.bridge,'weekly_pnl',return_value=100):
            with self.assertRaisesRegex(BridgeError,'Weekly profit'):self.bridge.auto_gate(self.c)
    def test_floating_loss_guard(self):
        self.api.a.equity=970
        with self.assertRaisesRegex(BridgeError,'Floating loss'):self.bridge.auto_gate(self.c)
    def test_profit_lock(self):
        with patch.object(self.bridge,'daily_pnl',return_value={'net':4,'peak':10,'drawdown':6,'loss_streak':0,'entries':1,'last_entry':0}):
            with self.assertRaisesRegex(BridgeError,'profit protection'):self.bridge.auto_gate(self.c)
    def test_weekly_loss_guard(self):
        with patch.object(self.bridge,'weekly_pnl',return_value=-40):
            with self.assertRaisesRegex(BridgeError,'Weekly loss'):self.bridge.auto_gate(self.c)
    def test_risk_preview_read_only(self):
        v=self.bridge.risk_preview(self.bridge.market(),effective(self.c,self.bridge.snapshot()))
        self.assertIn('0.02',v);self.assertEqual(self.api.calls,0)
    def _assert_automatic_route(self,school):
        self.c['school']=school;self.sent();self.ctrl.set_enabled(True)
        with patch.object(self.ctrl.strategy,'decide',return_value={'action':'BUY','ok':True,'school':school,'candidate':'Reversal' if school=='LocalAuto' else 'Scalping','reason':'qualified fixture'}):
            self.ctrl.analyze(True)
        self.assertEqual(self.api.calls,1,self.ctrl.entry_report())
        self.assertTrue(self.ctrl.status()[0])
    def test_auto_route(self):self._assert_automatic_route('LocalAuto')
    def test_scalping_route(self):self._assert_automatic_route('Scalping')
    def test_guard_diagnostic_no_disarm(self):
        self.ctrl.set_enabled(True)
        with patch.object(self.bridge,'auto_gate',side_effect=BridgeError('Daily profit threshold reached.')):self.ctrl.analyze(True)
        self.assertEqual(self.ctrl.entry_report()['counts']['gate'],1);self.assertTrue(self.ctrl.status()[0]);self.assertEqual(self.api.calls,0)
    def test_adaptive_no_conflict(self):
        m=market();m['candles']['M1'][-1]['open']=m['candles']['M1'][-1]['close']-.01
        with patch('strategies.regime',return_value='trend'),patch('strategies.trend',return_value=1),patch('strategies.evaluate',side_effect=lambda k,*a:{'school':k,'action':'BUY' if k=='SMC' else 'WAIT','ok':True,'reason':'test'}):
            self.assertEqual(local_auto(m,adaptive=True)['action'],'BUY');self.assertEqual(local_auto(m)['action'],'WAIT')
        with patch('strategies.regime',return_value='trend'),patch('strategies.trend',return_value=1),patch('strategies.evaluate',side_effect=lambda k,*a:{'school':k,'action':'BUY' if k=='SMC' else 'SELL','ok':True,'reason':'test'}):
            self.assertEqual(local_auto(m,adaptive=True)['action'],'WAIT')
    def test_goal_does_not_wait_for_training_forever(self):
        r=self.ctrl.coaching(self.c,{'action':'BUY','candidate':'ICT','ok':True})
        self.assertEqual(r['action'],'BUY')
    def test_shadow_isolated_no_orders(self):
        sw=ShadowWatch(self.j);m=self.bridge.market();cfg=effective(self.c,self.bridge.snapshot());identity=self.bridge.identity
        self.assertTrue(sw.observe(identity,{'action':'BUY','school':'Reversal','reason':'risk'},m,cfg,self.bridge.contract()))
        sw.mark(identity,{'bid':sw.position['tp']+.1,'ask':sw.position['tp']+.2,'time':m['quote_time']+60})
        self.assertEqual(sw.stats(identity)['count'],1);self.assertEqual(self.j.paper_stats(self.bridge.account_key())['count'],0);self.assertEqual(self.api.calls,0)
    def test_settings_account_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            s=Settings(Path(d)/'s.json');s.select('DEMO|Exness|x',False);s.save({'goal_lot':.02,'risk_preset':'goal','daily_profit_limit':20.})
            s.select('LIVE|Exness|y',True);self.assertEqual(s.snapshot()['goal_lot'],0.)
            s.select('DEMO|Exness|x',False);self.assertEqual(s.snapshot()['goal_lot'],.02)
if __name__=='__main__':unittest.main()
