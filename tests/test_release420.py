import time,math,unittest,copy
from unittest.mock import patch
from types import SimpleNamespace as N
from ultra import ULTRA,clean_ticks,live_candle
from strategies import StrategyEngine,CATALOG,RULES,AI_MODES,ema,ema_series,requires_ai,family
from risk_manager import atr
from presets import effective
from settings import DEFAULTS
from test_core import FakeMT5,CONFIG
from controller import Controller
from ai_engine import AIEngine
from journal import Journal
from mt5_connector import GoldMT5Connector,BridgeError,MAGIC
from tick_replay import replay

BASE=1700000040//60*60;NOW=BASE+20

def bars(bar,tf,side=1,count=60):
    start=bar//tf*tf
    return [{'time':start-(count-i)*tf,'open':2000+side*(i-count)*.06,'close':2000+side*(i-count)*.06+side*.04,'high':2000+side*(i-count)*.06+.23,'low':2000+side*(i-count)*.06-.23,'tick_volume':20} for i in range(count)]
def fixture(side=1):
    t=NOW*1000;start=2000-side*.3;ticks=[{'time_msc':t-(11-i)*200,'bid':round(start+side*.025*i,5),'ask':round(start+side*.025*i+.02,5)} for i in range(12)]
    b=ticks[-1]['bid'];a=ticks[-1]['ask'];c={'time':BASE,'open':start,'high':max(b,start)+.005,'low':min(b,start)-.005,'close':b,'tick_volume':12}
    return {'candles':{n:bars(BASE,tf,side) for n,tf in [('M1',60),('M5',300),('M15',900),('H1',3600)]},'ticks':ticks,'live_m1':c,'quote_msc':t,'quote_time':NOW,'bid':b,'ask':a,'scalp':True,'execution_bar':BASE}
class Ultra(unittest.TestCase):
    def setUp(self):
        self.api=FakeMT5();self.bridge=GoldMT5Connector(self.api);self.bridge.connect();self.j=Journal(':memory:');self.api.a.margin_free=900;self.api.order_calc_margin=lambda *args:20
        self.api.symbol_info=lambda *a:N(volume_min=.01,volume_max=10,volume_step=.01,trade_stops_level=2,point=.01,digits=2,filling_mode=1,trade_contract_size=100)
        self.c={**DEFAULTS,**CONFIG,'school':ULTRA,'risk_preset':'goal','goal_lot':.01,'daily_profit_limit':20.,'ultra_profit_usd':1.0,'ultra_hold_seconds':20,'max_deviation_points':1,'openrouter_key':''}
        self.ctrl=Controller(self.bridge,N(snapshot=lambda:self.c.copy(),save=self.c.update),self.j,AIEngine())
    def tearDown(self):self.ctrl.close();self.j.db.close()
    def decision(self,m=None,config=None):return self.ctrl.strategy.decide(m or fixture(),config or self.c)
    def test_signal_both_directions(self):
        for side in (1,-1):
            sig=self.decision(fixture(side));self.assertEqual(sig['action'],'BUY' if side==1 else 'SELL',sig);self.assertGreater(sig['ultra_distance'],0)
    def test_missing_ticks_wait(self):
        m=fixture();m['ticks']=[];self.assertEqual(self.decision(m)['action'],'WAIT')
    def test_no_current_candle_wait(self):
        m=fixture();m['live_m1']=None;self.assertEqual(self.decision(m)['action'],'WAIT')
    def test_old_tick_wait(self):
        m=fixture();m['quote_msc']+=5000;self.assertEqual(self.decision(m)['action'],'WAIT')
    def test_spread_only_move_wait(self):
        m=fixture();m['ticks']=[{**x,'bid':m['bid']} for x in m['ticks']];self.assertEqual(self.decision(m)['action'],'WAIT')
    def test_spread_wide_wait(self):
        m=fixture();m['ask']=m['bid']+1;m['ticks'][-1]['ask']=m['ask'];self.assertEqual(self.decision(m)['action'],'WAIT')
    def test_no_ai(self):
        with patch.object(self.ctrl.ai,'analyze') as ai:self.decision();ai.assert_not_called()
        self.assertFalse(requires_ai(ULTRA));self.assertNotIn(ULTRA,RULES)
    def test_chart_updates_real_wick(self):
        m=fixture();c=m['live_m1'];q={'time':NOW,'bid':c['high']+.2};v=live_candle(m['candles']['M1'],c,q,60);self.assertEqual(v['high'],q['bid']);self.assertEqual(v['close'],q['bid']);self.assertEqual(v['open'],c['open']);self.assertIsNone(live_candle([],c,{'time':NOW+60,'bid':q['bid']},60))
    def test_clean_tick_no_future_or_duplicates(self):
        m=fixture();r=m['ticks'];a=clean_ticks(r+[r[-1],{'time_msc':m['quote_msc']+1,'bid':1,'ask':2}],m['quote_msc']);self.assertEqual(a,r)
    def test_live_lock_at_start_and_execution(self):
        self.api.a.trade_mode=2;self.bridge.connect();self.bridge.authorize_live(self.bridge.identity)
        self.assertEqual(self.decision(config={**self.c,'live_account':True})['action'],'WAIT')
        with self.assertRaises(BridgeError):self.ctrl.set_enabled(True)
        with self.assertRaises(BridgeError):self.bridge.execute_demo('BUY',{**fixture(),'ultra':True,'ultra_distance':.3},self.c,self.j)
        self.assertEqual(self.api.calls,0)
    def test_requires_target_and_fixed_lot(self):
        self.c['ultra_profit_usd']=0
        with self.assertRaises(BridgeError):self.ctrl.set_enabled(True)
        self.assertEqual(self.api.calls,0)
    def test_ultra_qualified_order_before_candle_close(self):
        m=fixture();old=self.api.order_send
        def send(req):
            r=old(req);self.api.pos=[N(ticket=44,identifier=44,magic=MAGIC,sl=req['sl'],tp=req['tp'])];return r
        self.api.order_send=send;self.api.symbol_info_tick=lambda *a:N(bid=m['bid'],ask=m['ask'],time=NOW,time_msc=NOW*1000)
        with patch('time.time',return_value=NOW),patch.object(self.bridge,'market',return_value=m):
            self.ctrl.set_enabled(True);self.ctrl.analyze(True)
        self.assertEqual(self.api.calls,1,self.ctrl.entry_report());self.assertEqual(self.ctrl.last_execution['volume'],.01);self.assertEqual(self.ctrl.last_execution['policy']['scalp_profit_usd'],1.0);self.assertEqual(self.ctrl.last_execution['policy']['max_hold_seconds'],20);self.assertTrue(self.ctrl.status()[0]);self.assertEqual(self.j.memory_entry(self.bridge.account_key(),44)['details']['tick_count'],12)
    def test_tiny_target_rejected_without_widening_risk(self):
        m=fixture();self.c['ultra_profit_usd']=.01;self.api.symbol_info_tick=lambda *a:N(bid=m['bid'],ask=m['ask'],time=NOW,time_msc=NOW*1000)
        with patch('time.time',return_value=NOW),patch.object(self.bridge,'market',return_value=m):self.ctrl.set_enabled(True);self.ctrl.analyze(True)
        self.assertEqual(self.api.calls,0);self.assertTrue(self.ctrl.status()[0]);self.assertEqual(self.ctrl.entry_report()['counts'].get('risk'),1)
    def test_stale_signal_no_order(self):
        m=fixture();self.api.symbol_info_tick=lambda *a:N(bid=m['bid'],ask=m['ask'],time=NOW,time_msc=NOW*1000)
        with patch('time.time',return_value=NOW):
            with self.assertRaises(BridgeError):self.bridge.execute_demo('BUY',{**m,'quote_msc':m['quote_msc']-3000,'ultra':True,'ultra_distance':.3},self.c,self.j)
        self.assertEqual(self.api.calls,0)
    def _exit_fixture(self,profit):
        self.api.pos=[N(ticket=44,identifier=44,magic=MAGIC,type=0,volume=.01,price_open=2000.,profit=profit,swap=0.,sl=1999.,tp=2002.,time=int(time.time()))]
        self.api.history_deals_get=lambda *a,**kw:[N(commission=-.03,fee=0.)]
        return {'ultra':True,'scalp_profit_usd':.25,'exit_fee_buffer_usd':.05,'ultra_slippage_reserve':.02,'max_deviation_points':1}
    def test_close_rechecks_net_after_costs(self):
        policy=self._exit_fixture(.30)
        with self.assertRaisesRegex(BridgeError,'صافي الربح'):self.bridge.close_demo(44,self.j,policy,'target')
        self.assertEqual(self.api.calls,0);self.assertFalse(self.j.pending_send(self.bridge.account_key()))
    def test_close_when_net_qualified(self):
        policy=self._exit_fixture(.50);self.bridge.close_demo(44,self.j,policy,'target');self.assertEqual(self.api.calls,1)
    def test_no_reentry_same_live_candle(self):
        m=fixture();sig=self.decision(m);m.update(ultra=True,ultra_distance=sig['ultra_distance'])
        self.api.symbol_info_tick=lambda *a:N(bid=m['bid'],ask=m['ask'],time=NOW,time_msc=NOW*1000)
        old=self.api.order_send
        def send(req):
            r=old(req);self.api.pos=[N(ticket=44,identifier=44,magic=MAGIC,sl=req['sl'],tp=req['tp'])];return r
        self.api.order_send=send
        with patch('time.time',return_value=NOW):
            self.bridge.execute_demo('BUY',m,self.c,self.j);self.api.pos=[]
            with self.assertRaisesRegex(BridgeError,'already'):self.bridge.execute_demo('BUY',m,self.c,self.j)
        self.assertEqual(self.api.calls,1)
    def test_ema_stream_matches_original(self):
        values=[math.sin(i)*10+i for i in range(1,63)]
        for n in (8,12,21,26):self.assertEqual(ema_series(values,n),[ema(values[:i],n) for i in range(1,len(values)+1)])
    def test_all_catalog_covered(self):
        for name in CATALOG:
            if name in AI_MODES:continue
            self.assertIn(self.ctrl.strategy.decide(fixture(),{**self.c,'school':name})['action'],('WAIT','BUY','SELL'),name)
        self.assertTrue(all(family(k)!=k for k in RULES))
    def test_replay_is_read_only(self):
        # Four minutes of chronological quotes, with different current bars.
        rows=[]
        for minute in range(4):
            for i in range(40):
                b=2000+minute*.1+i*.008;rows.append({'time_msc':(BASE+minute*60)*1000+i*200,'bid':b,'ask':b+.02})
        cfg=effective(self.c,self.bridge.snapshot());frames={n:bars(BASE+240,tf,count=120) for n,tf in [('M1',60),('M5',300),('M15',900),('H1',3600)]}
        r=replay(frames,rows,cfg,self.bridge.contract());self.assertEqual(r['bars'],len(rows));self.assertIn('forward',r);self.assertEqual(self.api.calls,0)
if __name__=='__main__':unittest.main()
