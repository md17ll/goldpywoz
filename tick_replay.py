"""Bounded, chronological genuine Bid/Ask replay; no order sends, no future bars."""
import bisect,math,time
from collections import deque
from ultra import ULTRA,setup_valid
from strategies import StrategyEngine,strict_filter
from presets import entry_policy
from risk_manager import trade_levels,strict_volume,atr,risk_config_valid
from lab import DURATIONS

def replay(frames,ticks,c,contract,slippage=0,cancel=lambda:False):
    if not setup_valid(c) or not risk_config_valid(c) or not c.get('fixed_lot'):raise ValueError('حدد الهدف واللوت وهدف Ultra، ثم احفظ الإعدادات.')
    if not math.isfinite(slippage) or slippage<0:raise ValueError('انزلاق غير صالح')
    if len(ticks)<100:raise ValueError('لا توجد نبضات تاريخية كافية.')
    # Conservative price deviation floor taken from execution configuration.
    dev=max(slippage,c.get('max_deviation_points',10)*contract['point']);fee=c.get('paper_fee_usd',0)+c.get('exit_fee_buffer_usd',0)
    ts={k:[r['time'] for r in v] for k,v in frames.items()};engine=StrategyEngine(None)
    def segment(seq):
        recent=deque(maxlen=64);forming=None;first_bar=None;pending=None;pos=None;closes=[];last_entry=-1e9;last_bar=None;day=None;daily=peak=draw=entries=streak=0;weekly=0;week=None;last=None;balance=high=dd=0;closed_cache=None;frame_key=None;last_eval=-10000
        def finish(net):
            nonlocal daily,peak,draw,streak,balance,high,dd,weekly
            closes.append(net);daily+=net;weekly+=net;peak=max(peak,daily);draw=max(draw,peak-daily);streak=streak+1 if net<0 else 0;balance+=net;high=max(high,balance);dd=max(dd,high-balance)
        for i,q in enumerate(seq):
            if i%256==0:
                if cancel():raise RuntimeError('Tick replay cancelled')
                time.sleep(.001)
            n=q['time_msc'];t=n/1000;b=q['bid'];a=q['ask'];bar=int(t)//60*60;last=q
            d=int(t)//86400;w=(d+3)//7
            if d!=day:daily=peak=draw=entries=streak=0;day=d
            if w!=week:weekly=0;week=w
            if forming is None or bar!=forming['time']:
                forming={'time':bar,'open':b,'high':b,'low':b,'close':b,'tick_volume':1};first_bar=bar if first_bar is None else first_bar
            else:forming={**forming,'high':max(forming['high'],b),'low':min(forming['low'],b),'close':b,'tick_volume':forming['tick_volume']+1}
            recent.append(q)
            if pos:
                side,price,sl,tp,lot,opened=pos;exit_price=(b-dev if side==1 else a+dev);net=(exit_price-price)*side*contract['size']*lot-fee
                stop=b<=sl if side==1 else a>=sl;target=b>=tp if side==1 else a<=tp
                if stop or target or net>=c['ultra_profit_usd'] or t-opened>=c['ultra_hold_seconds']:
                    finish(net);pos=None
                continue
            if pending:
                side,m,dist,signal_ms=pending;pending=None
                if n//60000!=signal_ms//60000 or n-signal_ms>1500 or a-b>c['max_spread'] or (side==1 and a>m['ask']+contract['point']) or (side==-1 and b<m['bid']-contract['point']):continue
                price=a if side==1 else b;levels=trade_levels('BUY' if side==1 else 'SELL',price,dist,(contract['stops']+2)*contract['point']+a-b,contract['digits'],2.5)
                if not levels:continue
                sl,tp=levels;budget=min(c['risk_budget'],c['max_daily_loss']+daily)
                if c.get('max_drawdown_usd',0)>0:budget=min(budget,c['max_drawdown_usd']-(peak-daily))
                if c.get('max_weekly_loss',0)>0:budget=min(budget,c['max_weekly_loss']+weekly)
                plan=strict_volume({**c,'risk_equity_pct':0,'scalp_profit_usd':c['ultra_profit_usd']},budget,(abs(price-sl)+2*dev)*contract['size'],max(0,abs(tp-price)-2*dev)*contract['size'],contract['min'],contract['max'],contract['step'],c['max_lot'],fee=fee,desired=c['fixed_lot'])
                if plan:
                    pos=(side,price+side*dev,sl,tp,plan[0],t);last_entry=t;entries+=1;last_bar=bar
                continue
            if n-last_eval<1000:continue
            last_eval=n
            if bar==first_bar or bar==last_bar or t-last_entry<c['cooldown_seconds'] or a-b>c['max_spread']:continue
            if daily<=-c['max_daily_loss'] or (c.get('daily_profit_limit',0)>0 and daily>=c['daily_profit_limit']) or (c.get('max_daily_trades',0)>0 and entries>=c['max_daily_trades']) or (c.get('max_loss_streak',0)>0 and streak>=c['max_loss_streak']) or (c.get('max_drawdown_usd',0)>0 and peak-daily>=c['max_drawdown_usd']):continue
            if (c.get('max_weekly_loss',0)>0 and weekly<=-c['max_weekly_loss']) or (c.get('weekly_profit_limit',0)>0 and weekly>=c['weekly_profit_limit']) or (c.get('profit_lock_start',0)>0 and peak>=c['profit_lock_start'] and daily<=peak*c.get('profit_lock_fraction',0)):continue
            if c.get('session_enabled') or c.get('news_enabled'):continue # cannot safely replay calendar/market permissions
            if frame_key!=bar:
                closed_cache={k:v[max(0,(j:=bisect.bisect_right(ts[k],bar-DURATIONS[k]))-60):j] for k,v in frames.items()};frame_key=bar
            if any(len(v)<24 for v in closed_cache.values()):continue
            m={'candles':closed_cache,'bid':b,'ask':a,'quote_msc':n,'quote_time':int(t),'live_m1':forming,'ticks':list(recent)}
            sig=engine.decide(m,{**c,'school':ULTRA,'live_account':False})
            if sig['action'] in ('BUY','SELL'):pending=(1 if sig['action']=='BUY' else -1,m,sig['ultra_distance'],n)
        if pos and last:
            side,price,sl,tp,lot,opened=pos;exit_price=last['bid']-dev if side==1 else last['ask']+dev;finish((exit_price-price)*side*contract['size']*lot-fee)
        return {'trades':len(closes),'wins':sum(x>0 for x in closes),'net':balance,'drawdown':dd}
    cut=int(len(ticks)*.7)
    return {'school':ULTRA,'bars':len(ticks),'train':segment(ticks[:cut]),'forward':segment(ticks[cut:]),'method':'Tick replay 70/30 · Bid/Ask حقيقي، دخول نبضة لاحقة، تكاليف/انزلاق مقدّر؛ لا أوامر. لا محاكاة هامش/خبر/إذن وسرعة الوسيط. الحظر الزمني/الأخبار المفعّل يمنع محاكاة الدخول.'}
