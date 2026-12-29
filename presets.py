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
    "goal": ("🎯 هدف + لوت ثابت", .75, 2., 1.5, 8, 60, 1.4, 2.5, 1200),
    "goal_test": ("مختبر التنفيذ · Demo", 2., 4., 3., 8, 60, 1.4, 2.5, 1200),
}
def effective(config, snapshot):
    key=config.get("risk_preset","custom")
    if key=="custom":return dict(config)
    if key not in PROFILES:raise ValueError("ملف مخاطر غير معروف.")
    if not all(positive(snapshot.get(k)) for k in ("balance","equity")):
        raise ValueError("قيمة الحساب غير متاحة لحساب الحدود.")
    _,pct,day,dd,count,cool,stop,rr,hold=PROFILES[key]
    base=min(float(snapshot["balance"]),float(snapshot["equity"]))
    resolved={**config,"profile_balance":base,"profile_demo":snapshot.get("demo") is True,"adaptive_deviation_active":False,"strict_mode":True,"risk_equity_pct":pct,
            "risk_budget":base*pct/100,"max_daily_loss":base*day/100,
            "max_drawdown_usd":base*dd/100,"max_loss_streak":3,
            "max_daily_trades":count,"cooldown_seconds":cool,"max_lot":.01,
            "max_spread":min(.5,float(config.get("max_spread",.5))) if positive(config.get("max_spread")) else .5,
            "min_reward_risk":1.5,"atr_stop_mult":stop,"target_rr":rr,
            "max_hold_seconds":hold,"scalp_profit_usd":0.0,"break_even_usd":0.0,
            "trailing_start_usd":0.0,"trailing_distance":0.0,
            "exit_fee_buffer_usd":max(.05,float(config.get("exit_fee_buffer_usd",0))),
            "margin_fraction":.25}
    if key in ("goal","goal_test"):
        if key=="goal_test" and snapshot.get("demo") is not True:raise ValueError("ملف مختبر التنفيذ خاص بالحساب التجريبي فقط.")
        target=config.get("daily_profit_limit",0);lot=config.get("goal_lot",0)
        if not positive(target) or not positive(lot):raise ValueError("حدد هدف الربح اليومي واللوت الثابت أولاً.")
        # The target never increases risk or lot; fixed lot must pass broker checks.
        resolved.update(fixed_lot=float(lot),max_lot=float(lot),weekly_profit_limit=5*target,
                        max_weekly_loss=base*(.06 if key=="goal_test" else .03),max_floating_loss=base*(.03 if key=="goal_test" else .015),
                        profit_lock_start=min(target*.5,base*.01),profit_lock_fraction=.5,
                        adaptive_confirmation=True,adaptive_deviation_active=snapshot.get("demo") is True and config.get("adaptive_deviation",True) is True)
    return resolved

def entry_policy(config, market):
    """Volatility-aware hold and stop distances, never risk escalation to meet a target."""
    if market.get("ultra"):
        from ultra import setup_valid
        if not setup_valid(config) or not positive(market.get("ultra_distance")):raise ValueError("Ultra: invalid target or tick stop")
        from risk_manager import atr
        vol=atr(market["candles"]["M1"])
        if not positive(vol):raise ValueError("Ultra: invalid ATR")
        return {**config,"ultra_active":True,"scalp_profit_usd":config["ultra_profit_usd"],"max_hold_seconds":config["ultra_hold_seconds"],"atr_stop_mult":market["ultra_distance"]/vol,"target_rr":2.5}
    if config.get("risk_preset") not in ("goal","goal_test"):return config
    from risk_manager import atr
    frames=market["candles"];scalp=market.get("scalp",False)
    v=atr(frames["M1" if scalp else "M5"])
    if not v:return config
    # Select by timeframe, not by whether a wider stop would fit a large chosen lot.
    return {**config,"atr_stop_mult":1.2 if scalp else 1.5,
            "max_hold_seconds":300 if scalp else 1800,"target_rr":2.5}

def exit_policy(config,risk,volatility):
    keys=("scalp_profit_usd","max_hold_seconds","exit_fee_buffer_usd","break_even_usd","trailing_start_usd","trailing_distance","max_deviation_points")
    policy={k:config.get(k,0) for k in keys}
    if config.get("ultra_active"):
        return {**policy,"ultra":True,"ultra_slippage_reserve":config.get("ultra_slippage_reserve",0),"break_even_usd":0.0,"trailing_start_usd":0.0,"trailing_distance":0.0}
    if config.get("risk_preset","custom")!="custom":
        # No tiny fixed profit taking against a much larger stop.
        policy.update(break_even_usd=risk,trailing_start_usd=1.5*risk,trailing_distance=volatility,
                      scalp_profit_usd=0.0)
    return policy
