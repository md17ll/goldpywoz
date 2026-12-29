"""Deterministic controls. Broker contract and price metadata are mandatory."""
import math
from decimal import Decimal, ROUND_FLOOR

def positive(value):
    try: return not isinstance(value,bool) and math.isfinite(float(value)) and float(value)>0
    except (TypeError, ValueError): return False

def risk_config_valid(c):
    required=("risk_budget","max_daily_loss","max_lot","max_spread")
    if not all(type(c.get(k)) in (int,float) and positive(c[k]) for k in required): return False
    for key,default,maximum in (("min_reward_risk",1.,10.),("risk_equity_pct",0.,100.)):
        v=c.get(key,default)
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=maximum:return False
    if c.get("strict_mode",False) and c.get("min_reward_risk",1.)<=0:return False
    for k in ("goal_lot","fixed_lot","ultra_profit_usd","weekly_profit_limit","max_weekly_loss","profit_lock_start","max_floating_loss","profit_lock_fraction"):
        v=c.get(k,0)
        if type(v) not in (int,float) or not math.isfinite(v) or v<0:return False
    if c.get("profit_lock_fraction",0)>1:return False
    if c.get("risk_preset") in ("goal","goal_test") and (not positive(c.get("fixed_lot")) or not positive(c.get("daily_profit_limit")) or abs(c["fixed_lot"]-c["max_lot"])>1e-10):return False
    target=c.get("daily_profit_limit",0)
    interval=c.get("interval",60)
    count=c.get("max_daily_trades",0); cooldown=c.get("cooldown_seconds",60)
    if type(count) is not int or not 0<=count<=1000 or type(cooldown) is not int or not 0<=cooldown<=3600: return False
    for key,default,maximum in (("max_loss_streak",0,100),("max_deviation_points",10,1000),("max_hold_seconds",0,86400),("ultra_hold_seconds",30,120),("session_start_utc",0,23),("session_end_utc",24,24),("news_before_min",15,240),("news_after_min",15,240),("max_daily_ai_calls",0,100000)):
        value=c.get(key,default)
        if type(value) is not int or not 0<=value<=maximum:return False
    for key in ("max_drawdown_usd","scalp_profit_usd","exit_fee_buffer_usd","break_even_usd","trailing_start_usd","trailing_distance","paper_fee_usd"):
        value=c.get(key,0)
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:return False
    if c.get("trailing_start_usd",0)>0 and c.get("trailing_distance",0)<=0:return False
    if c.get("session_enabled") and c.get("session_start_utc",0)==c.get("session_end_utc",24): return False
    return (c["risk_budget"]<=c["max_daily_loss"] and type(target) in (int,float) and math.isfinite(target) and target>=0 and type(interval) in (int,float) and 5<=interval<=3600)

def floor_volume(value, step):
    v, s = Decimal(str(value)), Decimal(str(step))
    return float((v/s).to_integral_value(rounding=ROUND_FLOOR)*s)

def calculate_volume(budget, loss_one_lot, minimum, maximum, step, cap):
    if not all(positive(x) for x in (budget, loss_one_lot, minimum, maximum, step, cap)):
        return None
    volume = floor_volume(min(budget/loss_one_lot, maximum, cap),step)
    return volume if volume >= minimum else None

def atr(candles, period=14):
    if len(candles) < period+1: return None
    values=[]
    for previous, current in zip(candles[:-1],candles[1:]):
        h,l,p=(float(current["high"]),float(current["low"]),float(previous["close"]))
        values.append(max(h-l,abs(h-p),abs(l-p)))
    value=sum(values[-period:])/period
    return value if positive(value) else None

def trade_levels(action, price, distance, min_distance, digits, rr=2):
    if action not in ("BUY","SELL") or not all(positive(x) for x in (price,distance)): return None
    distance=max(distance,min_distance)
    direction=1 if action=="BUY" else -1
    sl=round(price-direction*distance,digits)
    tp=round(price+direction*rr*distance,digits)
    if min(sl,tp)<=0 or (price-sl)*direction<=0 or (tp-price)*direction<=0: return None
    return sl,tp


def strict_volume(config,budget,loss_per_lot,reward_per_lot,minimum,maximum,step,cap,equity=None,fee=None,desired=0):
    """Estimate at broker stop/target, not a guarantee of fills. Never round up."""
    if not all(positive(x) for x in (loss_per_lot,reward_per_lot,budget)):return None
    reserve=config.get("exit_fee_buffer_usd",0) if fee is None else fee
    ratio=config.get("min_reward_risk",1.)
    percent=config.get("risk_equity_pct",0)
    if percent:
        if not positive(equity):return None
        budget=min(budget,equity*percent/100)
    fast=config.get("scalp_profit_usd",0)
    if fast>0:budget=min(budget,fast/ratio)
    lot=calculate_volume(budget-reserve,loss_per_lot,minimum,maximum,step,cap)
    if lot is None:return None
    if desired:
        if not positive(desired) or desired>lot+1e-10 or desired<minimum or abs(floor_volume(desired,step)-desired)>1e-9:return None
        lot=desired
    risk=loss_per_lot*lot+reserve;reward=reward_per_lot*lot-reserve
    if fast>0:reward=min(reward,fast)
    if not positive(reward) or reward+1e-8<ratio*risk:return None
    return lot,risk,reward


def strict_order_plan(c, budget, price, sl, tp, info, profit, desired=0, equity=None, fee=None, min_deviation=0):
    """Same monetary estimator for broker preflight and offline replay.

    profit(volume, price_from, price_to) must be a signed P/L calculation.
    Adaptive mode ONLY tightens the requested deviation on an opt-in demo
    profile; it does not change stops, lot, reward/risk or loss ceiling.
    """
    direction=1 if tp>price else -1
    max_points=int(c.get("max_deviation_points",10))
    reserve=c.get("exit_fee_buffer_usd",0) if fee is None else fee
    step=info["point"]
    if (not positive(step) or not 0<=min_deviation<=max_points or
        not math.isfinite(reserve) or reserve<0):
        return None,{"reason":"مواصفات التكلفة أو الانحراف غير صالحة."}
    cache={}
    def at(points):
        if points in cache:return cache[points]
        d=points*step;entry=price+direction*d;stop=sl-direction*d;target=tp-direction*d
        loss=profit(1.,entry,stop);reward=profit(1.,entry,target)
        if loss is None or reward is None or not math.isfinite(loss) or not math.isfinite(reward) or loss>=0 or reward<=0:
            cache[points]=(None,{"reason":"تعذر حساب تقدير المخاطرة والعائد.","deviation_points":points})
            return cache[points]
        proposed=desired or info["min"]
        risk=abs(loss)*proposed+reserve;potential=reward*proposed-reserve
        if c.get("scalp_profit_usd",0)>0:potential=min(potential,c["scalp_profit_usd"])
        detail={"risk":risk,"reward":potential,"budget":budget,"ratio":c.get("min_reward_risk",1.),"deviation_points":points}
        detail["reason"]=f"حماية الدقة: مخاطرة اللوت {proposed:g} بعد الاحتياط {risk:.2f} USD / سقف {budget:.2f}؛ العائد {potential:.2f} / المطلوب {risk*detail['ratio']:.2f} USD."
        plan=strict_volume(c,budget,abs(loss),reward,info["min"],info["max"],info["step"],c["max_lot"],equity,fee=reserve,desired=desired)
        cache[points]=({"volume":plan[0],"risk":plan[1],"reward":plan[2],"deviation_points":points,"worst_stop":stop} if plan else None,detail)
        return cache[points]
    result,detail=at(max_points)
    if result or not c.get("adaptive_deviation_active",False):return result,detail
    # Positive configured cap: leave at least one broker point unless user chose zero.
    low=max(min_deviation,1 if max_points>0 else 0)
    if low>=max_points:return result,detail
    result,minimum=at(low)
    if not result:return None,{**minimum,"reason":minimum["reason"]+" حتى بأضيق انحراف تجريبي مسموح."}
    best=result;lo=low;hi=max_points
    # For USD-denominated gold, increasing adverse price deviation cannot
    # improve the signed loss/reward ratios. Never assume a feasible result:
    # each retained point was evaluated explicitly.
    while hi-lo>1:
        mid=(lo+hi)//2
        trial,_=at(mid)
        if trial:lo=mid;best=trial
        else:hi=mid
    return best,cache[lo][1]
