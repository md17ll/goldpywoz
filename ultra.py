"""Experimental DEMO-only intrabar strategy. No AI, no fabricated ticks.
The same directional logic is used by live evaluation and causal tick replay.
"""
import math
from risk_manager import atr,positive

ULTRA='UltraScalper'
WINDOW_MS=6000
MAX_AGE_MS=1500

def clean_ticks(rows,now_ms,window=WINDOW_MS):
    out=[];previous=-1
    for r in rows:
        try:
            t=int(r['time_msc']);b=float(r['bid']);a=float(r['ask'])
        except (ValueError,TypeError,KeyError,OverflowError):continue
        if not (positive(b) and positive(a) and a>=b and 0<=now_ms-t<=window and t>=previous):continue
        if out and (t,b,a)==(out[-1]['time_msc'],out[-1]['bid'],out[-1]['ask']):continue
        out.append({'time_msc':t,'bid':b,'ask':a});previous=t
    return out[-64:]

def valid_candle(c):
    try:
        o,h,l,z=[float(c[k]) for k in ('open','high','low','close')]
        return all(positive(x) for x in (o,h,l,z)) and h>=max(o,z,l) and l<=min(o,z,h) and int(c['time'])>=0
    except (ValueError,TypeError,KeyError,OverflowError):return False

def live_candle(closed, forming, quote, duration):
    """Use actual broker candle and quote, only in the same interval; never invent OHLC."""
    if not valid_candle(forming):return None
    t=int(quote['time']);bid=quote['bid'];start=t//duration*duration
    if forming['time']!=start or not positive(bid) or (closed and forming['time']<=closed[-1]['time']):return None
    return {**forming,'close':bid,'high':max(forming['high'],bid),'low':min(forming['low'],bid)}

def setup_valid(config):
    return (config.get('risk_preset') in ('goal','goal_test') and positive(config.get('goal_lot'))
            and positive(config.get('ultra_profit_usd')) and type(config.get('ultra_hold_seconds',30)) is int
            and 5<=config.get('ultra_hold_seconds',30)<=120)

def decide(market,config,trend,regime):
    def s(reason,action='WAIT',**extra):return {'school':ULTRA,'action':action,'reason':reason,'ok':True,'source':'local',**extra}
    if config.get('live_account'):return s('Ultra Scalper: التجريبي فقط.')
    if not setup_valid(config):return s('حدد ملف الهدف واللوت، وهدف صافي صفقة Ultra أولاً.')
    try:
        now=int(market['quote_msc']);bid=float(market['bid']);ask=float(market['ask']);spread=ask-bid
        frames=market['candles'];c=market.get('live_m1');vol=atr(frames['M1'])
        ticks=clean_ticks(market.get('ticks',[]),now)
        if not (valid_candle(c) and c['time']==(now//60000)*60 and frames['M1'][-1]['time']+60<=c['time'] and positive(vol)):return s('انتظار شمعة M1 حية مؤكدة.')
        if len(ticks)<8 or now-ticks[-1]['time_msc']>MAX_AGE_MS or ticks[-1]['time_msc']-ticks[0]['time_msc']<800:return s('نبضات حديثة غير كافية.')
        if ticks[-1]['bid']!=bid or ticks[-1]['ask']!=ask:return s('انتظار تزامن السعر مع النبضات.')
        if not 0<=spread<=min(config['max_spread'],vol*.25):return s('السبريد مرتفع بالنسبة لحركة M1.')
        if regime(market)=='volatile':return s('تذبذب غير اعتيادي؛ انتظار.')
        mids=[(r['bid']+r['ask'])/2 for r in ticks];deltas=[b-a for a,b in zip(mids,mids[1:])];travel=sum(abs(x) for x in deltas)
        if not positive(travel):return s('لا يوجد زخم سعري.')
        move=mids[-1]-mids[0];direction=1 if move>0 else -1;efficiency=abs(move)/travel
        # Confirm both bid and ask, not just a widening/narrowing spread.
        both=min(direction*(ticks[-1]['bid']-ticks[0]['bid']),direction*(ticks[-1]['ask']-ticks[0]['ask']))
        if efficiency<.7 or both<max(2*spread,.12*vol) or abs(move)>vol*1.1:return s('زخم غير مستمر أو حركة اندفاعية مفرطة.')
        body=direction*(c['close']-c['open']);span=c['high']-c['low'];edge=(c['close']-c['low']) if direction>0 else (c['high']-c['close'])
        if not positive(span) or body<max(spread,.1*vol) or edge<.7*span or trend(frames['M1'])!=direction or trend(frames['M5'])!=direction:return s('الشمعة الحية أو الاتجاه القصير لا يؤكد الحركة.')
        distance=max(.3*vol,travel*.75,spread*2)
        return s('زخم تيك متوافق + شمعة M1 حية + اتجاه M1/M5','BUY' if direction>0 else 'SELL',quality=round(100*efficiency),regime=regime(market),ultra_distance=distance,tick_count=len(ticks),tick_move=move,tick_efficiency=efficiency)
    except (ValueError,TypeError,KeyError,IndexError,OverflowError):return s('بيانات Ultra غير مكتملة.')
