"""Offline and paper simulation. Shared entry planning, causal bars, no broker sends."""
import bisect,math,time
from collections import Counter
from risk_manager import atr,calculate_volume,trade_levels,risk_config_valid,strict_order_plan
from presets import entry_policy,exit_policy,effective
from strategies import RULES,evaluate,local_candidate,SCALP_MODES,decision_frame,local_auto,strict_filter,route_signal,StrategyEngine,TICK_SCANNERS
from ultra import ULTRA
from market_guard import entry_guard,read_calendar

DURATIONS={"M1":60,"M5":300,"M15":900,"H1":3600}
def model_order(action,market,c,contract,school):
    chosen=market.get("execution_rule",school);scalp=chosen in SCALP_MODES
    c=entry_policy(c,{**market,"scalp":scalp})
    price=market["ask"] if action=="BUY" else market["bid"];direction=1 if action=="BUY" else -1
    volatility=atr(market["candles"]["M1" if scalp else "M5"])
    if volatility is None:return None
    levels=trade_levels(action,price,volatility*c.get("atr_stop_mult",1 if scalp else 1.5),(contract["stops"]+2)*contract["point"]+market["ask"]-market["bid"],contract["digits"],c.get("target_rr",2))
    if not levels:return None
    sl,tp=levels
    lot=calculate_volume(c["risk_budget"],abs(price-sl)*contract["size"],contract["min"],contract["max"],contract["step"],c["max_lot"])
    if lot is None:return None
    fixed=c.get("fixed_lot",0)
    if fixed:
        if fixed>lot+1e-10 or fixed<contract["min"] or abs(round(fixed/contract["step"])*contract["step"]-fixed)>1e-9:return None
        lot=fixed
    fee=c.get("paper_fee_usd",0);buffer=c.get("exit_fee_buffer_usd",0)
    slip=c.get("_simulation_slippage",0)
    risk=abs(price-sl)*contract["size"]*lot+fee+buffer
    deviation=c.get("max_deviation_points",10)
    if c.get("strict_mode",False):
        calc=lambda volume,p1,p2:(p2-p1)*direction*contract["size"]*volume
        plan,_=strict_order_plan({**c,"risk_equity_pct":0},c["risk_budget"],price,sl,tp,contract,calc,c.get("fixed_lot",0),fee=fee+buffer,min_deviation=math.ceil(slip/contract["point"]-1e-10))
        if not plan:return None
        lot,risk,deviation=plan["volume"],plan["risk"],plan["deviation_points"]
    if c.get("ultra_active"):c["ultra_slippage_reserve"]=deviation*contract["point"]*contract["size"]*lot
    c["max_deviation_points"]=deviation;policy=exit_policy(c,risk,volatility)
    return {"side":action,"price":price+direction*slip,"sl":sl,"tp":tp,"volume":lot,"school":chosen,"time":market["quote_time"],"contract":contract["size"],"fee":fee,"policy":policy,"risk":risk,"deviation_points":deviation}
def net_at(p,price):
    return (price-p["price"])*(1 if p["side"]=="BUY" else -1)*p["volume"]*p["contract"]-p["fee"]
def local_signal(market,school,config=None):
    c=config or {}
    if school=="LocalAuto":return local_auto(market,adaptive=c.get("adaptive_confirmation",False) and not c.get("live_account",False))
    if school in RULES:return evaluate(school,market)
    if school in ("SmartAuto","SmartScalp"):
        s,_=local_candidate(market,school);return {**s,"candidate":s["school"]} if s else {"action":"WAIT","ok":True}
    if school==ULTRA:return StrategyEngine(None).decide(market,{**c,"school":ULTRA,"live_account":False})
    return {"action":"WAIT","ok":False}
def signal_for(market,school,config):
    try:return strict_filter(local_signal(market,school,config),market,config)
    except (ValueError,TypeError,KeyError,OverflowError) as e:return {"action":"WAIT","ok":False,"reason":str(e)}
def calendar_guard(config):
    if not config.get("news_enabled"):return lambda t:entry_guard(config,t)
    try:calendar=read_calendar(config.get("news_file",""))
    except (ValueError,TypeError,KeyError,OSError):calendar=None
    return lambda t:entry_guard(config,t,calendar=calendar,loaded=True)
class Ledger:
    """Shared chronological entry ceilings for both offline modes and Paper."""
    def __init__(self,config):
        self.original=config.copy();self.start=config.get("profile_balance",0)
        self.total=self.high=self.dd=self.daily=self.daily_peak=self.weekly=0.
        self.day=self.week=None;self.entries=self.streak=0;self.last_entry=-1e15
        self.closes=[];self.last_bar=None;self.guard=calendar_guard(config);self.reasons=Counter()
    def roll(self,t):
        day=int(t)//86400;week=(day+3)//7
        if day!=self.day:self.day=day;self.daily=self.daily_peak=0.;self.entries=self.streak=0
        if week!=self.week:self.week=week;self.weekly=0.
    def current(self):
        c=self.original
        if c.get("risk_preset","custom")!="custom" and self.start>0:
            bal=self.start+self.total
            if bal<=0:return None
            try:return effective(c,{"balance":bal,"equity":bal,"demo":c.get("profile_demo",True)})
            except ValueError:return None
        if c.get("risk_equity_pct",0)>0:
            bal=self.start+self.total
            if bal<=0:return None
            return {**c,"risk_budget":min(c["risk_budget"],bal*c["risk_equity_pct"]/100)}
        return c.copy()
    def allowed(self,t,spread):
        self.roll(t);c=self.current()
        if c is None:return None,"balance"
        if self.guard(t):return None,"session/news"
        checks=((spread<0 or spread>c["max_spread"],"spread"),
        (self.daily<=-c["max_daily_loss"],"daily_loss"),
        (c.get("daily_profit_limit",0)>0 and self.daily>=c["daily_profit_limit"],"daily_target"),
        (c.get("max_daily_trades",0)>0 and self.entries>=c["max_daily_trades"],"count"),
        (c.get("max_loss_streak",0)>0 and self.streak>=c["max_loss_streak"],"loss_streak"),
        (c.get("max_drawdown_usd",0)>0 and self.daily_peak-self.daily>=c["max_drawdown_usd"],"drawdown"),
        (c.get("max_weekly_loss",0)>0 and self.weekly<=-c["max_weekly_loss"],"weekly_loss"),
        (c.get("weekly_profit_limit",0)>0 and self.weekly>=c["weekly_profit_limit"],"weekly_target"),
        (c.get("profit_lock_start",0)>0 and c.get("profit_lock_fraction",0)>0 and self.daily_peak>=c["profit_lock_start"] and self.daily<=self.daily_peak*c.get("profit_lock_fraction",0),"profit_lock"),
        (t-self.last_entry<c.get("cooldown_seconds",60),"cooldown"))
        for blocked,reason in checks:
            if blocked:return None,reason
        budget=min(c["risk_budget"],c["max_daily_loss"]+self.daily)
        if c.get("max_drawdown_usd",0)>0:budget=min(budget,c["max_drawdown_usd"]-(self.daily_peak-self.daily))
        if c.get("max_weekly_loss",0)>0:budget=min(budget,c["max_weekly_loss"]+self.weekly)
        if budget<=0:return None,"risk"
        return {**c,"risk_budget":budget},""
    def entered(self,t,bar):self.entries+=1;self.last_entry=t;self.last_bar=bar
    def finish(self,net,t):
        self.roll(t);self.closes.append(net);self.daily+=net;self.weekly+=net;self.daily_peak=max(self.daily_peak,self.daily)
        self.streak=self.streak+1 if net<0 else 0;self.total+=net;self.high=max(self.high,self.total);self.dd=max(self.dd,self.high-self.total)
    def report(self):
        return {"trades":len(self.closes),"wins":sum(x>0 for x in self.closes),"net":self.total,"drawdown":self.dd,"reasons":dict(self.reasons)}
def exit_on_quote(p,bid,ask,t,slippage=0):
    side=1 if p["side"]=="BUY" else -1;price=(bid if side==1 else ask)-side*slippage
    policy=p.get("policy",{});net=net_at(p,price);estimate=net-policy.get("exit_fee_buffer_usd",0)-policy.get("ultra_slippage_reserve",0)
    if ((bid<=p["sl"] or bid>=p["tp"]) if side==1 else (ask>=p["sl"] or ask<=p["tp"])):return price,"SL/TP"
    if policy.get("scalp_profit_usd",0)>0 and estimate>=policy["scalp_profit_usd"]:return price,"target"
    if policy.get("max_hold_seconds",0)>0 and t-p["time"]>=policy["max_hold_seconds"]:return price,"time"
    return None,""
def trail_on_quote(p,bid,ask,point,stops):
    policy=p.get("policy",{});side=1 if p["side"]=="BUY" else -1;mark=bid if side==1 else ask
    estimate=net_at(p,mark)-policy.get("exit_fee_buffer_usd",0)
    be=policy.get("break_even_usd",0);trail=policy.get("trailing_start_usd",0);distance=policy.get("trailing_distance",0)
    if not ((be>0 and estimate>=be) or (trail>0 and estimate>=trail and distance>0)):return
    cost=(p["fee"]+policy.get("exit_fee_buffer_usd",0))/(p["contract"]*p["volume"])
    stop=p["price"]+side*cost
    if trail>0 and estimate>=trail and distance>0:stop=max(stop,mark-distance) if side==1 else min(stop,mark+distance)
    stop=round(stop/point)*point
    if side*(stop-p["sl"])>point and side*(mark-stop)>(stops+2)*point:p["sl"]=stop
def backtest(frames,config,contract,school,spread,slippage=0,three_way=False,cancel=lambda:False,start_at=None):
    if school not in RULES+("SmartAuto","SmartScalp","LocalAuto") or school=="Micro":raise ValueError("اختر قاعدة محلية غير Tick؛ Micro وUltra لهما مختبر النبضات. AI الكامل غير متاح تاريخياً.")
    if not risk_config_valid(config):raise ValueError("اضبط حدود المخاطر أولاً.")
    if not math.isfinite(spread) or spread<0 or not math.isfinite(slippage) or slippage<0:raise ValueError("تكلفة المحاكاة غير صالحة.")
    base=frames["M1"];start=bisect.bisect_left([r["time"] for r in base],start_at) if start_at is not None else 0;cut=start+int((len(base)-start)*.7);times={k:[r["time"] for r in v] for k,v in frames.items()}
    config={**config,"_simulation_slippage":slippage}
    def exit_price(p,row,sp,t):
        side=1 if p["side"]=="BUY" else -1;op=row["open"]+(sp if side==-1 else 0);policy=p.get("policy",config)
        # Gap at opening must be handled before a later bar event. A timed exit
        # already due at this open must not be evaluated at the end of the bar.
        if side*(op-p["sl"])<=0:return op-side*slippage
        if side*(op-p["tp"])>=0:return p["tp"]-side*slippage
        if policy.get("max_hold_seconds",0)>0 and t-p["time"]>=policy["max_hold_seconds"]:return op-side*slippage
        stop=row["low"]<=p["sl"] if side==1 else row["high"]+sp>=p["sl"]
        target=row["high"]>=p["tp"] if side==1 else row["low"]+sp<=p["tp"]
        if stop:return p["sl"]-side*slippage
        if target:return p["tp"]-side*slippage
        # A favourable close is causal; no assumed intrabar ordering for fast target or trailing.
        close=row["close"]+(sp if side==-1 else 0)-side*slippage
        estimate=net_at(p,close)-policy.get("exit_fee_buffer_usd",0)
        if policy.get("scalp_profit_usd",0)>0 and estimate>=policy["scalp_profit_usd"]:return close
        trail_on_quote(p,row["close"],row["close"]+sp,contract["point"],contract["stops"])
        return None
    def segment(start,end):
        ledger=Ledger(config);p=None;last_signal_bar=None
        for i in range(start,end):
            if i%128==0:
                if cancel():raise RuntimeError("Training cancelled.")
                time.sleep(.001)
            row=base[i];t=row["time"];ledger.roll(t);sp=max(spread,row.get("spread",0)*contract["point"])
            if p:
                price=exit_price(p,row,sp,t)
                if price is not None:ledger.finish(net_at(p,price),t);p=None
                continue
            c,reason=ledger.allowed(t,sp)
            if not c:ledger.reasons[reason]+=1;continue
            closed={}
            for name,rows in frames.items():
                j=bisect.bisect_right(times[name],t-DURATIONS[name]);closed[name]=rows[max(0,j-60):j]
            if any(len(v)<24 for v in closed.values()):continue
            bar=closed[decision_frame(school)][-1]["time"]
            if last_signal_bar==bar:continue
            last_signal_bar=bar
            m={"candles":closed,"bid":row["open"],"ask":row["open"]+sp,"quote_time":t}
            sig=signal_for(m,school,c)
            if sig.get("ok") and sig["action"] in ("BUY","SELL"):
                m=route_signal(m,sig,school)
                if ledger.last_bar==m["execution_bar"]:continue
                p=model_order(sig["action"],m,c,contract,school)
                if p:
                    ledger.entered(t,m["execution_bar"])
                    price=exit_price(p,row,sp,t)
                    if price is not None:ledger.finish(net_at(p,price),t);p=None
                else:ledger.reasons["risk"]+=1
            else:ledger.reasons["signal"]+=1
        if p and end>start:
            last=base[end-1];side=1 if p["side"]=="BUY" else -1
            price=last["close"]+(max(spread,last.get("spread",0)*contract["point"]) if side==-1 else 0)-side*slippage
            ledger.finish(net_at(p,price),last["time"]+60)
        return ledger.report()
    method="M1 OHLC • قواعد الدخول والتكاليف والحدود مشتركة؛ SL أولاً عند الالتباس؛ التعادل/الوقف المتحرك عبر الإغلاق. الهامش وسرعة الوسيط تقدير غير متاح؛ لا AI حقيقي."
    if school in ("SmartAuto","SmartScalp"):method+=" اختبار القاعدة المحلية فقط دون تأكيد AI."
    if three_way:
        a,b=start+int((len(base)-start)*.5),start+int((len(base)-start)*.75)
        return {"school":school,"train":segment(start,a),"validation":segment(a,b),"forward":segment(b,len(base)),"bars":len(base)-start,"method":method}
    return {"school":school,"train":segment(start,cut),"forward":segment(cut,len(base)),"bars":len(base)-start,"method":method}
class Paper:
    def __init__(self,journal):
        self.journal=journal;self.active=False;self.position=None;self.last_bar=None;self.reason="متوقف";self.config={};self.contract={};self.account="legacy";self.ledger=None
    def start(self,config,contract,account="legacy"):
        if self.position:raise ValueError("أغلق المحاكاة السابقة أولاً.")
        # Preserve daily limits within a running paper session; no real-account state is used.
        if self.account!=account or self.ledger is None:self.ledger=Ledger(config)
        else:self.ledger.original=config.copy();self.ledger.guard=calendar_guard(config)
        self.account=account;self.config=config.copy();self.contract=contract;self.active=True;self.last_bar=None;self.reason="بانتظار فرصة محلية"
    def stop(self):self.active=False;self.reason="متوقف؛ المحاكاة لا ترسل أوامر"
    def evaluate(self,market):
        if not self.active or self.position:return
        t=market["quote_time"];c,reason=self.ledger.allowed(t,market["ask"]-market["bid"])
        if not c:self.reason="انتظار · "+reason;return
        school=c["school"];bar=market["candles"][decision_frame(school)][-1]["time"]
        key=market.get("quote_msc",t) if school in TICK_SCANNERS else bar
        if key==self.last_bar:return
        self.last_bar=key
        if school in ("AI_Autonomous","Hybrid"):self.reason="اختر قاعدة محلية.";return
        s=signal_for(market,school,c);self.reason=s.get("reason","WAIT")
        if s.get("ok") and s["action"] in ("BUY","SELL"):
            market=route_signal(market,s,school)
            if school==ULTRA:market.update(ultra=True,ultra_distance=s.get("ultra_distance"))
            if self.ledger.last_bar==market["execution_bar"]:return
            self.position=model_order(s["action"],market,c,self.contract,school)
            if self.position:self.ledger.entered(t,market["execution_bar"])
            else:self.reason="رفض تخطيط المخاطر"
    def mark(self,quote,force=False):
        if not self.position:return None
        p=self.position;b,a,t=quote["bid"],quote["ask"],quote["time"]
        price,reason=exit_on_quote(p,b,a,t)
        if force:price=b if p["side"]=="BUY" else a;reason="manual"
        if price is not None:
            net=net_at(p,price);self.journal.add_paper({**p,"exit_price":price,"reason":reason},net,self.account);self.position=None
            self.ledger.finish(net,t);self.reason=f"محاكاة مغلقة: {net:+.2f} USD";return net
        trail_on_quote(p,b,a,self.contract["point"],self.contract["stops"])
        self.reason=f"محاكاة مفتوحة: {net_at(p,b if p['side']=='BUY' else a):+.2f} USD";return None
