"""Chronological Bid/Ask simulation with the same risk planner as execution."""
import bisect,math,time
from collections import deque
from ultra import ULTRA,setup_valid
from strategies import route_signal,TICK_RULES
from risk_manager import risk_config_valid
from lab import DURATIONS,Ledger,model_order,signal_for,exit_on_quote,trail_on_quote,net_at

def replay(frames,ticks,c,contract,slippage=0,cancel=lambda:False,school=ULTRA):
    if school not in TICK_RULES:raise ValueError("اختر Ultra أو Micro.")
    if not risk_config_valid(c) or (school==ULTRA and (not setup_valid(c) or not c.get("fixed_lot"))):raise ValueError("اضبط إعدادات المخاطر والهدف واللوت.")
    if not math.isfinite(slippage) or slippage<0:raise ValueError("انزلاق غير صالح")
    if len(ticks)<100:raise ValueError("لا توجد نبضات تاريخية كافية.")
    c={**c,"_simulation_slippage":slippage}
    ts={k:[r['time'] for r in v] for k,v in frames.items()}
    def segment(seq):
        recent=deque(maxlen=64);forming=None;first_bar=None;pending=None;pos=None;last=None
        closed_cache=None;frame_key=None;last_eval=-10000;ledger=Ledger(c)
        for i,q in enumerate(seq):
            if i%256==0:
                if cancel():raise RuntimeError("Tick replay cancelled")
                time.sleep(.001)
            n=q["time_msc"];t=n/1000;b=q["bid"];a=q["ask"];bar=int(t)//60*60
            if last and n<last["time_msc"]:raise ValueError("Tick order invalid")
            last=q;ledger.roll(t)
            if forming is None or bar!=forming["time"]:
                forming={"time":bar,"open":b,"high":b,"low":b,"close":b,"tick_volume":1}
                first_bar=bar if first_bar is None else first_bar
            else:forming={**forming,"high":max(forming["high"],b),"low":min(forming["low"],b),"close":b,"tick_volume":forming["tick_volume"]+1}
            recent.append(q)
            if pos:
                price,why=exit_on_quote(pos,b,a,t,slippage)
                if price is not None:ledger.finish(net_at(pos,price),t);pos=None
                else:trail_on_quote(pos,b,a,contract["point"],contract["stops"])
                continue
            if pending:
                sig,m,signal_ms=pending;pending=None;side=1 if sig["action"]=="BUY" else -1
                if n//60000!=signal_ms//60000 or n-signal_ms>1500 or (side==1 and a>m["ask"]+contract["point"]) or (side==-1 and b<m["bid"]-contract["point"]):
                    ledger.reasons["quote_changed"]+=1;continue
                cfg,reason=ledger.allowed(t,a-b)
                if not cfg:ledger.reasons[reason]+=1;continue
                fresh={**m,"bid":b,"ask":a,"quote_time":t,"quote_msc":n,"ticks":list(recent),"live_m1":forming}
                # Revalidate the live rule at fill time; no lookahead or stale orders.
                checked=signal_for(fresh,school,cfg)
                if not checked.get("ok") or checked["action"]!=sig["action"]:ledger.reasons["signal_changed"]+=1;continue
                fresh=route_signal(fresh,checked,school)
                if school==ULTRA:fresh.update(ultra=True,ultra_distance=checked["ultra_distance"])
                if ledger.last_bar==fresh["execution_bar"]:continue
                pos=model_order(sig["action"],fresh,cfg,contract,school)
                if pos:ledger.entered(t,fresh["execution_bar"])
                else:ledger.reasons["risk"]+=1
                continue
            if n-last_eval<1000:continue
            last_eval=n
            if bar==first_bar or bar==ledger.last_bar:continue
            cfg,reason=ledger.allowed(t,a-b)
            if not cfg:ledger.reasons[reason]+=1;continue
            if frame_key!=bar:
                closed_cache={k:v[max(0,(j:=bisect.bisect_right(ts[k],bar-DURATIONS[k]))-60):j] for k,v in frames.items()};frame_key=bar
            if any(len(v)<24 for v in closed_cache.values()):continue
            m={"candles":closed_cache,"bid":b,"ask":a,"quote_msc":n,"quote_time":int(t),"live_m1":forming.copy(),"ticks":list(recent)}
            sig=signal_for(m,school,cfg)
            if sig.get("ok") and sig["action"] in ("BUY","SELL"):pending=(sig,m,n)
            else:ledger.reasons["signal"]+=1
        if pos and last:
            side=1 if pos["side"]=="BUY" else -1
            price=(last["bid"] if side==1 else last["ask"])-side*slippage
            ledger.finish(net_at(pos,price),last["time_msc"]/1000)
        return ledger.report()
    cut=int(len(ticks)*.7)
    return {"school":school,"bars":len(ticks),"train":segment(ticks[:cut]),"forward":segment(ticks[cut:]),"method":"Tick replay 70/30 · Bid/Ask، دخول نبضة لاحقة بعد إعادة التحقق، نفس تخطيط المخاطر والخروج؛ لا أوامر. الهامش وسرعة الوسيط غير محاكيين."}
