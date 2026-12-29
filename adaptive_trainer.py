"""Read-only, account-scoped DEMO shadow training. No API for submitting or changing orders.

Only the strategy rules and bounded, causal research mechanisms are imported.
No historically losing fit/weights are installed. Never authorizes execution.
"""
import hashlib, json, math, threading, time
from collections import Counter, defaultdict
from settings import DEFAULTS
from presets import effective
from lab import Ledger
from strategies import RULES, CATALOG, validate, evaluate, decision_frame, regime, trend, local_auto
from risk_manager import positive, atr
from ultra import ULTRA, decide as ultra_decide

DAY=86400000
POLICIES={"60":(.55,1.10,60),"300":(.55,1.375,300)}
COSTS={"base":(100,.005,.05),"stress":(300,.010,.10)}
SCHOOLS=tuple(RULES)+(ULTRA,"LocalAuto")
VERSION="shadow-1"
def settings_for(lot,balance,contract,fee):
    if not all(positive(x) for x in (lot,balance,contract["size"],contract["step"],contract["min"],contract["max"],contract["point"])):
        raise ValueError("اللوت أو الرصيد الافتراضي أو مواصفات الذهب غير صالحة")
    if lot<contract["min"]-1e-9 or lot>contract["max"]+1e-9 or abs(lot/contract["step"]-round(lot/contract["step"]))>1e-7:
        raise ValueError("اللوت الافتراضي لا يطابق خطوة اللوت لدى الوسيط")
    if not math.isfinite(fee) or fee<0:raise ValueError("تكلفة افتراضية غير صالحة")
    # Research ceilings only; never modify the user's actual trading preferences.
    raw={**DEFAULTS,"risk_preset":"goal","goal_lot":lot,"daily_profit_limit":20.,
         "paper_fee_usd":fee,"profile_demo":True,"live_account":False}
    return effective(raw,{"balance":balance,"equity":balance,"demo":True})

def weighted_score(rows,now,context=None):
    """Recency-weighted and shrinkage-penalized estimate from completed shadow outcomes ONLY."""
    recent=[r for r in rows if r["state"]=="closed" and now-30*DAY<=r["exit_msc"]<now and (context is None or r["regime"]==context)]
    if len(recent)<12 or len({r["exit_msc"]//DAY for r in recent})<5:return None
    w=[2**(-(now-r["exit_msc"])/(14*DAY)) for r in recent];v=[r["net"] for r in recent]
    tot=sum(w);mu=sum(a*b for a,b in zip(w,v))/tot
    var=sum(a*(b-mu)**2 for a,b in zip(w,v))/tot
    neff=tot*tot/sum(a*a for a in w)
    return sum(a*b for a,b in zip(w,v))/(tot+8)-math.sqrt(var/max(1.,neff))

def summary(rows):
    a=[r["net"] for r in rows if r["state"]=="closed"]
    gp=sum(max(x,0) for x in a);gl=-sum(min(x,0) for x in a);cum=peak=dd=0.
    for x in a: cum+=x;peak=max(peak,cum);dd=max(dd,peak-cum)
    return {"count":len(a),"wins":sum(x>0 for x in a),"losses":sum(x<0 for x in a),
            "net":sum(a),"pf":gp/gl if gl else None,"dd":dd,
            "days":len({r["exit_msc"]//DAY for r in rows if r["state"]=="closed"}),
            "aborted":sum(r["state"]=="aborted" for r in rows)}

class TrainingStore:
    """Same transactional local SQLite file; separate tables from actual trades and Paper."""
    def __init__(self,journal):
        self.j=journal
        with self.j.lock,self.j.db:
            self.j.db.execute("""CREATE TABLE IF NOT EXISTS adaptive_shadow_v1(
                 id INTEGER PRIMARY KEY,scope TEXT NOT NULL,expert TEXT NOT NULL,scenario TEXT NOT NULL,
                 signal_msc INTEGER NOT NULL,entry_msc INTEGER NOT NULL,exit_msc INTEGER,
                 regime TEXT NOT NULL,side TEXT NOT NULL,net REAL,state TEXT NOT NULL,details TEXT NOT NULL,
                 UNIQUE(scope,expert,scenario,signal_msc))""")
            self.j.db.execute("CREATE INDEX IF NOT EXISTS adaptive_scope_v1 ON adaptive_shadow_v1(scope,expert,scenario,entry_msc)")
    def load(self,scope):
        with self.j.lock,self.j.db:
            self.j.db.execute("UPDATE adaptive_shadow_v1 SET state='aborted',exit_msc=entry_msc WHERE scope=? AND state='open'",(scope,))
            q=self.j.db.execute("SELECT id,expert,scenario,signal_msc,entry_msc,exit_msc,regime,side,net,state FROM adaptive_shadow_v1 WHERE scope=? ORDER BY entry_msc,id",(scope,))
            keys=("id","expert","scenario","signal_msc","entry_msc","exit_msc","regime","side","net","state")
            return [dict(zip(keys,r)) for r in q]
    def enter(self,scope,expert,scenario,order):
        with self.j.lock,self.j.db:
            cur=self.j.db.execute("INSERT OR IGNORE INTO adaptive_shadow_v1(scope,expert,scenario,signal_msc,entry_msc,regime,side,state,details) VALUES(?,?,?,?,?,?,?,'open',?)",
                     (scope,expert,scenario,order["signal_msc"],order["entry_msc"],order["regime"],order["side"],json.dumps(order,allow_nan=False)))
            return cur.lastrowid if cur.rowcount else None
    def finish(self,id,ts,net,state,reason):
        with self.j.lock,self.j.db:
            cur=self.j.db.execute("UPDATE adaptive_shadow_v1 SET exit_msc=?,net=?,state=?,details=json_set(details,'$.exit_reason',?) WHERE id=? AND state='open'",
                                  (ts,net,state,reason,id))
            return cur.rowcount==1

class ShadowLearner:
    """Model-free context/exit-policy selection via parallel independent paper ledgers."""
    def __init__(self,store,identity,lot,balance,contract,fee):
        if not identity.startswith("DEMO|"):raise ValueError("التدريب المباشر DEMO فقط")
        self.store,self.identity,self.lot,self.balance,self.contract,self.fee=store,identity,lot,balance,contract,fee
        self.cfg=settings_for(lot,balance,contract,fee)
        self.scope=hashlib.sha256(json.dumps([VERSION,identity,lot,balance,contract,fee],sort_keys=True).encode()).hexdigest()
        self.groups=defaultdict(list);self.ledgers={};self.pending={};self.open={};self.last_signal={};self.skips=Counter()
        self.last_quote=0;self.scans=0;self.context="—";self.last_scan=0
        for r in store.load(self.scope):
            k=(r["expert"],r["scenario"]);self.groups[k].append(r)
        for k,history in self.groups.items():
            l=self.ledger(k)
            for x in history:
                l.roll(x["entry_msc"]/1000);l.entered(x["entry_msc"]/1000,x["signal_msc"]//60000*60)
                if x["state"]=="closed":l.finish(x["net"],x["exit_msc"]/1000)
                self.last_signal[k]=x["signal_msc"]//60000
    def ledger(self,k):
        if k not in self.ledgers:self.ledgers[k]=Ledger(self.cfg)
        return self.ledgers[k]
    def abort(self,reason):
        self.pending.clear()
        for k,p in list(self.open.items()):
            ts=max(p["entry_msc"],self.last_quote)
            if self.store.finish(p["id"],ts,None,"aborted",reason):
                self.groups[k].append({**p,"exit_msc":ts,"net":None,"state":"aborted"})
            self.open.pop(k,None)
        self.last_quote=0
    def quote(self,q):
        ts=int(q["time_msc"]);bid=float(q["bid"]);ask=float(q["ask"])
        if not positive(bid) or not positive(ask) or ask<bid or ts<self.last_quote:return
        if self.last_quote and ts-self.last_quote>5000:self.abort("فجوة أسعار؛ لم يحتسب إغلاق غير معروف")
        self.last_quote=ts
        factor=self.contract["size"]*self.lot
        # First actual captured quote crossing SL/TP or max hold; never invent prices.
        for k,p in list(self.open.items()):
            if ts<=p["entry_msc"]:continue
            direction=1 if p["side"]=="BUY" else -1
            qpx=bid if direction==1 else ask
            why="stop" if direction*(qpx-p["sl"])<=0 else "target" if direction*(qpx-p["tp"])>=0 else "time" if ts-p["entry_msc"]>=p["hold"]*1000 else ""
            if not why:continue
            net=direction*(qpx-direction*p["slip"]-p["entry"])*factor-p["fee"]
            if self.store.finish(p["id"],ts,net,"closed",why):
                self.ledger(k).finish(net,ts/1000)
                self.groups[k].append({**p,"exit_msc":ts,"net":net,"state":"closed"})
            self.open.pop(k,None)
        for k,p in list(self.pending.items()):
            delay,slip,fee_floor=COSTS[k[1]]
            if ts<p["signal_msc"]+delay:continue
            self.pending.pop(k,None)
            if ts-p["signal_msc"]>1500 or ts//DAY!=p["signal_msc"]//DAY:
                self.skips["quote_stale"]+=1;continue
            d=1 if p["side"]=="BUY" else -1;px=ask if d==1 else bid
            if d*(px-p["ref"])>.01+1e-9:self.skips["quote_changed"]+=1;continue
            stop,target,hold=POLICIES[p["policy"]];spread=ask-bid
            min_dist=(self.contract["stops"]+2)*self.contract["point"]+spread
            if stop<min_dist or ts+hold*1000>=(ts//DAY+1)*DAY:self.skips["stop_or_boundary"]+=1;continue
            l=self.ledger(k);c,why=l.allowed(ts/1000,spread)
            fee=max(self.fee,fee_floor*self.lot/.01)
            risk=(stop+2*slip)*factor+fee+.05*self.lot/.01
            if not c:self.skips[why]+=1;continue
            if risk>c["risk_budget"]+1e-10:self.skips["risk"]+=1;continue
            bar=p["signal_msc"]//60000*60
            if l.last_bar==bar:continue
            order={**p,"entry_msc":ts,"entry":px+d*slip,"sl":px-d*stop,"tp":px+d*target,"hold":hold,"slip":slip,"fee":fee,"risk":risk}
            id=self.store.enter(self.scope,k[0],k[1],order)
            if id is not None:
                l.entered(ts/1000,bar)
                self.open[k]={**order,"id":id}
    def offer(self,school,side,market,context):
        if side not in ("BUY","SELL"):return
        ts=int(market["quote_msc"])
        if ts<self.last_quote or market["ask"]-market["bid"]>.5:return
        for policy in POLICIES:
            expert=school+" / "+policy
            for scenario in COSTS:
                k=(expert,scenario)
                if k in self.open or k in self.pending or self.last_signal.get(k)==ts//60000:continue
                self.last_signal[k]=ts//60000
                self.pending[k]={"signal_msc":ts,"side":side,"regime":context,"ref":market["ask"] if side=="BUY" else market["bid"],"policy":policy}
    def scan(self,market):
        ts=int(market["quote_msc"])
        if ts<self.last_quote or ts-self.last_scan<15000:return
        frames=validate(market);self.last_scan=ts;self.scans+=1
        context=regime(market)+(" / مرتفع" if (atr(frames["M1"]) or 0)>=1.5 else " / عادي")
        self.context=context
        for school in RULES:
            result=evaluate(school,market,frames)
            self.offer(school,result["action"],market,context)
        # Exact local auto entry rule, not recalibrated broker execution.
        self.offer("LocalAuto",local_auto(market)["action"],market,context)
        ultra_cfg={**self.cfg,"ultra_profit_usd":.5,"ultra_hold_seconds":60}
        self.offer(ULTRA,ultra_decide(market,ultra_cfg,trend,regime)["action"],market,context)
    def report(self,now):
        result=[];best=None
        for school in SCHOOLS:
            for policy in POLICIES:
                expert=school+" / "+policy
                hist=[self.groups[(expert,s)] for s in COSTS]
                a,b=[summary(x) for x in hist]
                scores=[weighted_score(x,now,self.context) for x in hist]
                mode="حالة السوق"
                if any(v is None for v in scores):
                    scores=[weighted_score(x,now) for x in hist];mode="عام"
                score=min(scores) if all(v is not None for v in scores) else None
                # Preliminary research screen only; full independent validation is external.
                # Require closed outcomes spread over a 60-day span and four positive 10d windows.
                checks=[]
                for h in hist:
                    closed=[r for r in h if r["state"]=="closed" and r["exit_msc"]<now]
                    if not closed:checks.append(False);continue
                    start=min(r["exit_msc"] for r in closed)//DAY*DAY
                    windows=[sum(r["net"] for r in closed if now-(i+1)*10*DAY<=r["exit_msc"]<now-i*10*DAY) for i in range(6)]
                    checks.append(now-start>=60*DAY and sum(v>0 for v in windows)>=4)
                qualified=score is not None and score>0 and all(checks) and a["count"]>=60 and b["count"]>=60 and a["days"]>=20 and b["days"]>=20 and a["net"]>0 and b["net"]>0 and (a["pf"] or 0)>=1.15 and (b["pf"] or 0)>=1.15 and max(a["dd"],b["dd"])<=self.balance*.10
                state="مرشح للمراجعة فقط" if qualified else "عينة غير كافية" if score is None else "مراقبة فقط" if score>0 else "ضعيف بالتكاليف"
                r={"expert":expert,"name":CATALOG[school][0]+" · "+policy+"s","base":a,"stress":b,"score":score,"context":mode,"state":state,"qualified":qualified}
                result.append(r)
                if qualified and (best is None or score>best["score"]):best=r
        return {"identity":self.identity,"scope":self.scope[:10],"rows":result,"scans":self.scans,"open":len(self.open),"pending":len(self.pending),"context":self.context,"best":best["name"] if best else None,"skips":dict(self.skips),"lot":self.lot,"balance":self.balance,"quote_msc":self.last_quote,"live_orders_allowed":False}

class AdaptiveTrainer:
    """Dedicated, throttled background read-only service. Status is a cached immutable snapshot."""
    def __init__(self,bridge,settings,journal,stop):
        self.bridge,self.settings,self.journal,self.stop=bridge,settings,journal,stop
        self.store=TrainingStore(journal);self.engine=None;self.cache={"state":"متوقف","rows":[]}
        self.guard=threading.Lock();self.thread=None;self.last_report=0.;self.last_scan=0.;self.last_error="";self.archive_key=None
    def status(self,identity):
        with self.guard:r=self.cache
        return r if r.get("identity")==identity and str(identity).startswith("DEMO|") else {"state":"متوقف / اربط Demo","rows":[]}
    def publish(self,state):
        e=self.engine
        q=e.report(int(time.time()*1000)) if e else {"rows":[]}
        with self.guard:self.cache={**q,"state":state}
    def close_engine(self,reason):
        if self.engine:
            self.engine.abort(reason);self.publish(reason)
            self.archive_key=(self.engine.identity,self.engine.lot,self.engine.balance,self.engine.fee);self.engine=None
        self.last_scan=0.
    def run(self):
        try:
            while not self.stop.is_set():
                c=self.settings.snapshot();identity=getattr(self.bridge,"identity","")
                enabled=c.get("training_enabled",False) and identity.startswith("DEMO|") and c.get("last_profile")==identity and not getattr(self.bridge,"live",True)
                if not enabled or not self.bridge.connected:
                    self.close_engine("متوقف / انقطاع الاتصال؛ ألغيت المحاكاة غير المكتملة")
                    # Results remain visible after restart even when training is disabled.
                    if self.bridge.connected and identity.startswith("DEMO|") and c.get("last_profile")==identity and not getattr(self.bridge,"live",True):
                        try:
                            spec=(identity,float(c["training_lot"]),float(c["training_balance"]),float(c.get("paper_fee_usd",0)))
                            if self.archive_key!=spec and self.bridge.lock.acquire(blocking=False):
                                try:
                                    if self.bridge.identity!=identity or self.bridge.live:continue
                                    ct=self.bridge.contract()
                                finally:self.bridge.lock.release()
                                self.engine=ShadowLearner(self.store,*spec[:3],ct,spec[3])
                                self.publish("متوقف · النتائج المحفوظة")
                                self.engine=None;self.archive_key=spec
                        except Exception:pass
                    self.stop.wait(1.0);continue
                try:
                    spec=(identity,float(c["training_lot"]),float(c["training_balance"]),float(c.get("paper_fee_usd",0)))
                    if self.engine and spec!=(self.engine.identity,self.engine.lot,self.engine.balance,self.engine.fee):
                        self.close_engine("تغير إعدادات المختبر؛ عزلت النتائج السابقة")
                    if self.engine is None:
                        if not self.bridge.lock.acquire(blocking=False):self.stop.wait(.5);continue
                        try:
                            if self.bridge.identity!=identity or self.bridge.live:continue
                            ct=self.bridge.contract()
                        finally:self.bridge.lock.release()
                        self.engine=ShadowLearner(self.store,*spec[:3],ct,spec[3])
                        self.publish("جاري انتظار أسعار السوق")
                    e=self.engine;now=time.monotonic();scan=now-self.last_scan>=15.
                    packet=self.bridge.training_packet(identity,e.last_quote,scan)
                    if packet is not None:
                        if self.bridge.identity!=identity or self.bridge.live or self.stop.is_set():
                            self.close_engine("تغير اتصال التدريب");continue
                        if packet["gap"]:e.abort("انقطاع أو فجوة تيك")
                        for tick in packet["ticks"]:e.quote(tick)
                        if packet.get("market"):
                            e.scan(packet["market"]);self.last_scan=now
                        if now-self.last_report>=5:
                            self.publish("يراقب ويتعلم · محاكاة فقط");self.last_report=now
                    self.last_error=""
                except Exception as exc:
                    self.close_engine("انتظار بيانات سليمة؛ لم تسجل أرباح وهمية")
                    msg=str(exc)[:160]
                    if msg!=self.last_error:self.journal.add("WARN","Shadow trainer: "+msg);self.last_error=msg
                    self.stop.wait(3.0);continue
                self.stop.wait(.8)
        finally:self.close_engine("تم إيقاف التدريب وحفظ النتائج")
    def start_worker(self):
        if self.thread is None:
            self.thread=threading.Thread(target=self.run,daemon=True,name="gold-shadow-trainer");self.thread.start()
