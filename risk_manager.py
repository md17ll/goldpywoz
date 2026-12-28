"""Deterministic controls. Broker contract and price metadata are mandatory."""
import math
from decimal import Decimal, ROUND_FLOOR

def positive(value):
    try: return math.isfinite(float(value)) and float(value)>0
    except (TypeError, ValueError): return False

def risk_config_valid(c):
    return all(positive(c.get(k)) for k in ("risk_budget","max_daily_loss","max_lot","max_spread")) and c["risk_budget"] <= c["max_daily_loss"]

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
