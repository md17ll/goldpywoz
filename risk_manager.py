"""Deterministic controls. Broker contract and price metadata are mandatory."""
import math
from decimal import Decimal, ROUND_FLOOR

def positive(value):
    try: return not isinstance(value,bool) and math.isfinite(float(value)) and float(value)>0
    except (TypeError, ValueError): return False

def risk_config_valid(c):
    required=("risk_budget","max_daily_loss","max_lot","max_spread")
    if not all(type(c.get(k)) in (int,float) and positive(c[k]) for k in required): return False
    target=c.get("daily_profit_limit",0)
    interval=c.get("interval",60)
    count=c.get("max_daily_trades",0); cooldown=c.get("cooldown_seconds",60)
    if type(count) is not int or not 0<=count<=1000 or type(cooldown) is not int or not 0<=cooldown<=3600: return False
    return (c["risk_budget"]<=c["max_daily_loss"] and type(target) in (int,float) and math.isfinite(target) and target>=0 and type(interval) in (int,float) and 30<=interval<=3600)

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

def trade_levels(action, price, distance, min_distance, digits):
    if action not in ("BUY","SELL") or not all(positive(x) for x in (price,distance)): return None
    distance=max(distance,min_distance)
    direction=1 if action=="BUY" else -1
    sl=round(price-direction*distance,digits)
    tp=round(price+direction*2*distance,digits)
    if min(sl,tp)<=0 or (price-sl)*direction<=0 or (tp-price)*direction<=0: return None
    return sl,tp
