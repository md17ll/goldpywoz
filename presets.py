"""Bounded DEMO-oriented risk templates. Monetary amounts follow current equity.
No optimizer may change the risk ceiling; custom mode preserves existing settings.
"""
from risk_manager import positive

PROFILES = {
    # equity risk %, daily loss %, daily drawdown %, trades/day, cooldown, stop ATR, target R, hold sec
    "conservative": ("محافظ", .5, 1.5, 1., 5, 90, 1.5, 2.5, 1800),
    "balanced": ("متوازن", .75, 2., 1.5, 8, 60, 1.4, 2.5, 1200),
    "scalp": ("سكالبينغ محافظ", .35, 1., .75, 8, 60, 1.2, 2.5, 300),
    "adaptive": ("تكيفي · تعلم محلي", .5, 1.5, 1., 5, 90, 1.5, 2.5, 1200),
}
def effective(config, snapshot):
    key=config.get("risk_preset","custom")
    if key=="custom":return dict(config)
    if key not in PROFILES:raise ValueError("ملف مخاطر غير معروف.")
    if not all(positive(snapshot.get(k)) for k in ("balance","equity")):
        raise ValueError("قيمة الحساب غير متاحة لحساب الحدود.")
    _,pct,day,dd,count,cool,stop,rr,hold=PROFILES[key]
    base=min(float(snapshot["balance"]),float(snapshot["equity"]))
    return {**config,"strict_mode":True,"risk_equity_pct":pct,
            "risk_budget":base*pct/100,"max_daily_loss":base*day/100,
            "max_drawdown_usd":base*dd/100,"max_loss_streak":3,
            "max_daily_trades":count,"cooldown_seconds":cool,"max_lot":.01,
            "max_spread":min(.5,float(config.get("max_spread",.5))) if positive(config.get("max_spread")) else .5,
            "min_reward_risk":1.5,"atr_stop_mult":stop,"target_rr":rr,
            "max_hold_seconds":hold,"scalp_profit_usd":0.0,"break_even_usd":0.0,
            "trailing_start_usd":0.0,"trailing_distance":0.0,
            "exit_fee_buffer_usd":max(.05,float(config.get("exit_fee_buffer_usd",0))),
            "margin_fraction":.25}
def exit_policy(config,risk,volatility):
    keys=("scalp_profit_usd","max_hold_seconds","exit_fee_buffer_usd","break_even_usd","trailing_start_usd","trailing_distance","max_deviation_points")
    policy={k:config.get(k,0) for k in keys}
    if config.get("risk_preset","custom")!="custom":
        # No tiny fixed profit taking against a much larger stop.
        policy.update(break_even_usd=risk,trailing_start_usd=1.5*risk,trailing_distance=volatility,
                      scalp_profit_usd=0.0)
    return policy
