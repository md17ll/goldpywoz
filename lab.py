"""Non-broker simulation. Historical bar replay uses only candles closed at decision time."""
import bisect,math,time,datetime
from risk_manager import atr,calculate_volume,trade_levels,risk_config_valid,strict_volume
from presets import entry_policy
from strategies import RULES,evaluate,local_candidate,SCALP_MODES,decision_frame,local_auto,strict_filter

DURATIONS={"M1":60,"M5":300,"M15":900,"H1":3600}
def model_order(action,market,c,contract,school):
    c=entry_policy(c,{**market,"scalp":school in SCALP_MODES})
    price=market["ask"] if action=="BUY" else market["bid"]
    volatility=atr(market["candles"]["M1" if school in SCALP_MODES else "M5"])
    if volatility is None:return None
    levels=trade_levels(action,price,volatility*c.get("atr_stop_mult",1 if school in SCALP_MODES else 1.5),(contract["stops"]+2)*contract["point"]+market["ask"]-market["bid"],contract["digits"],c.get("target_rr",2))
    if not levels:return None
    sl,tp=levels
    # XAUUSDm USD-account contract-size approximation; simulation only.
    lot=calculate_volume(c["risk_budget"],abs(price-sl)*contract["size"],contract["min"],contract["max"],contract["step"],c["max_lot"])
    if lot is None:return None
    if c.get("strict_mode",False):
        plan=strict_volume({**c,"risk_equity_pct":0},c["risk_budget"],abs(price-sl)*contract["size"],abs(tp-price)*contract["size"],contract["min"],contract["max"],contract["step"],c["max_lot"],fee=c.get("paper_fee_usd",0)+c.get("exit_fee_buffer_usd",0),desired=c.get("fixed_lot",0))
        if plan is None:return None
        lot=plan[0]
    return {"side":action,"price":price,"sl":sl,"tp":tp,"volume":lot,"school":school,"time":market["quote_time"],"contract":contract["size"],"fee":c.get("paper_fee_usd",0)+(c.get("exit_fee_buffer_usd",0) if c.get("risk_preset","custom")!="custom" else 0)}
def net_at(p,price):
    return (price-p["price"])*(1 if p["side"]=="BUY" else -1)*p["volume"]*p["contract"]-p["fee"]
def local_signal(market,school):
    if school=="LocalAuto":return local_auto(market)
    if school in RULES:return evaluate(school,market)
    if school in ("SmartAuto","SmartScalp"):
        s,_=local_candidate(market,school);return s or {"action":"WAIT","ok":True}
    return {"action":"WAIT","ok":False}
def backtest(frames,config,contract,school,spread,slippage=0,three_way=False,cancel=lambda:False):
    """Conservative bar replay: enter at following M1 open; stop wins ambiguous bars."""
    if school not in RULES+("SmartAuto","SmartScalp","LocalAuto") or school=="Micro":raise ValueError("اختر قاعدة محلية غير Tick؛ اختبار AI والتكتات غير متاح في محاكي الشموع.")
    if not risk_config_valid(config):raise ValueError("اضبط حدود المخاطر أولاً.")
    if not math.isfinite(spread) or spread<0 or not math.isfinite(slippage) or slippage<0:raise ValueError("تكلفة المحاكاة غير صالحة.")
    base=frames["M1"];cut=int(len(base)*.7);times={k:[r["time"] for r in v] for k,v in frames.items()}
    def exit_price(p,row,sp,t):
        stop=(row["low"]<=p["sl"] if p["side"]=="BUY" else row["high"]+sp>=p["sl"])
        target=(row["high"]>=p["tp"] if p["side"]=="BUY" else row["low"]+sp<=p["tp"])
        price=None
        if stop:price=min(p["sl"],row["open"])-slippage if p["side"]=="BUY" else max(p["sl"],row["open"]+sp)+slippage
        elif target:price=p["tp"]-slippage if p["side"]=="BUY" else p["tp"]+slippage
        elif config.get("max_hold_seconds",0) and t-p["time"]>=config["max_hold_seconds"]:price=row["open"]-slippage if p["side"]=="BUY" else row["open"]+sp+slippage
        return price
    def segment(start,end):
        closes=[];p=None;last_signal_bar=None;daily_net=0;daily_entries=0;current_day=None;last_entry=0;peak=balance=drawdown=0;daily_peak=0;streak=0
        for i in range(start,end):
            if i%128==0:
                if cancel():raise RuntimeError("Training cancelled.")
                time.sleep(.001)
            row=base[i];t=row["time"];day=t//86400
            if day!=current_day:daily_net=0;daily_entries=0;current_day=day;daily_peak=0;streak=0
            sp=max(spread,row.get("spread",0)*contract["point"])
            if p:
                price=exit_price(p,row,sp,t)
                if price is not None:
                    net=net_at(p,price);closes.append(net);daily_net+=net;daily_peak=max(daily_peak,daily_net);streak=streak+1 if net<0 else 0;balance+=net;peak=max(peak,balance);drawdown=max(drawdown,peak-balance);p=None
                continue
            if config.get("max_loss_streak",0) and streak>=config["max_loss_streak"]:continue
            if config.get("max_drawdown_usd",0) and daily_peak-daily_net>=config["max_drawdown_usd"]:continue
            if daily_net<=-config["max_daily_loss"] or (config.get("daily_profit_limit",0)>0 and daily_net>=config["daily_profit_limit"]) or (config.get("max_daily_trades",0)>0 and daily_entries>=config["max_daily_trades"]) or t-last_entry<config.get("cooldown_seconds",60) or sp>config["max_spread"]:continue
            closed={}
            for name,rows in frames.items():
                j=bisect.bisect_right(times[name],t-DURATIONS[name]);closed[name]=rows[max(0,j-60):j]
            if any(len(v)<24 for v in closed.values()):continue
            bar=closed[decision_frame(school)][-1]["time"]
            if last_signal_bar==bar:continue
            last_signal_bar=bar
            # At row open, the previous candle is the latest available.
            m={"candles":closed,"bid":row["open"]-slippage,"ask":row["open"]+sp+slippage,"quote_time":t}
            s=strict_filter(local_signal(m,school),m,config)
            if s.get("ok") and s["action"] in ("BUY","SELL"):
                budget=min(config["risk_budget"],config["max_daily_loss"]+daily_net)
                if config.get("max_drawdown_usd",0):budget=min(budget,config["max_drawdown_usd"]-(daily_peak-daily_net))
                p=model_order(s["action"],m,{**config,"risk_budget":budget},contract,school)
                if p:
                    daily_entries+=1;last_entry=t
                    price=exit_price(p,row,sp,t)
                    if price is not None:
                        net=net_at(p,price);closes.append(net);daily_net+=net;daily_peak=max(daily_peak,daily_net);streak=streak+1 if net<0 else 0;balance+=net;peak=max(peak,balance);drawdown=max(drawdown,peak-balance);p=None
        if p and end>start:
            last=base[end-1];price=last["close"] if p["side"]=="BUY" else last["close"]+spread
            net=net_at(p,price);closes.append(net);balance+=net;peak=max(peak,balance);drawdown=max(drawdown,peak-balance)
        return {"trades":len(closes),"wins":sum(x>0 for x in closes),"net":balance,"drawdown":drawdown}
    method="M1 OHLC: stop-first, SL/TP, time, daily net/count, cooldown, spread; no AI/tick replay/news/trailing; estimated costs"
    if three_way:
        a,b=int(len(base)*.5),int(len(base)*.75)
        return {"school":school,"train":segment(0,a),"validation":segment(a,b),"forward":segment(b,len(base)),"bars":len(base),"method":method}
    return {"school":school,"train":segment(0,cut),"forward":segment(cut,len(base)),"bars":len(base),"method":method}
class Paper:
    def __init__(self,journal):
        self.journal=journal;self.active=False;self.position=None;self.last_bar=None;self.reason="متوقف";self.config={};self.contract={};self.day=None;self.daily_net=0;self.entries=0;self.last_entry=0;self.account="legacy"
    def start(self,config,contract,account="legacy"):
        if self.position:raise ValueError("أغلق المحاكاة السابقة أولاً.")
        if self.account!=account:self.day=None;self.daily_net=0;self.entries=0;self.last_entry=0
        self.account=account;self.config=config.copy();self.contract=contract;self.active=True;self.last_bar=None;self.reason="بانتظار فرصة محلية"
    def stop(self):self.active=False;self.reason="متوقف؛ المحاكاة لا ترسل أوامر"
    def evaluate(self,market):
        if not self.active or self.position:return
        day=market["quote_time"]//86400
        if self.day!=day:self.day=day;self.daily_net=0;self.entries=0
        c=self.config
        if self.daily_net<=-c["max_daily_loss"] or (c.get("daily_profit_limit",0)>0 and self.daily_net>=c["daily_profit_limit"]) or (c.get("max_daily_trades",0)>0 and self.entries>=c["max_daily_trades"]) or market["quote_time"]-self.last_entry<c.get("cooldown_seconds",60):return
        school=self.config["school"];bar=market["candles"][decision_frame(school)][-1]["time"]
        if bar==self.last_bar:return
        self.last_bar=bar
        if market["ask"]-market["bid"]>self.config["max_spread"]:return
        if school in ("AI_Autonomous","Hybrid"):self.reason="اختر قاعدة محلية أو SmartAuto (محلي فقط في المحاكاة).";return
        from market_guard import entry_guard
        if entry_guard(self.config):return
        s=strict_filter(local_signal(market,school),market,self.config);self.reason=s.get("reason","WAIT")
        if s.get("ok") and s["action"] in ("BUY","SELL"):
            self.position=model_order(s["action"],market,self.config,self.contract,school)
            if self.position:self.entries+=1;self.last_entry=market["quote_time"]
    def mark(self,quote,force=False):
        if not self.position:return None
        p=self.position;price=quote["bid"] if p["side"]=="BUY" else quote["ask"];net=net_at(p,price);c=self.config
        hit=(price<=p["sl"] or price>=p["tp"]) if p["side"]=="BUY" else (price>=p["sl"] or price<=p["tp"])
        fast=c.get("scalp_profit_usd",0)>0 and net>=c["scalp_profit_usd"]
        timeout=c.get("max_hold_seconds",0)>0 and quote["time"]-p["time"]>=c["max_hold_seconds"]
        if force or hit or fast or timeout:
            self.journal.add_paper({**p,"exit_price":price,"reason":"manual" if force else "exit"},net,self.account);self.position=None
            day=quote["time"]//86400
            if self.day!=day:self.day=day;self.daily_net=0;self.entries=0
            self.daily_net+=net
            self.reason=f"محاكاة مغلقة: {net:+.2f} USD";return net
        self.reason=f"محاكاة مفتوحة: {net:+.2f} USD";return None
