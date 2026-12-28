import threading, time
from mt5_connector import BridgeError
from ai_engine import safe_text
from strategies import StrategyEngine, requires_ai, CATALOG, SCALP_MODES, decision_frame
from lab import Paper

class Controller:
    def __init__(self, bridge, settings, journal, ai):
        self.bridge,self.settings,self.journal,self.ai=bridge,settings,journal,ai
        self.lock=threading.RLock()
        self.config_lock=threading.RLock()
        self.strategy=StrategyEngine(ai)
        self.ai.guard=self.journal.reserve_ai
        self.paper=Paper(journal)
        self.paper_lock=threading.RLock()
        self.soft_failures=0
        self.managed_cache={};self.close_blocked=set();self.stop_update={};self.monitor_status="متوقف"
        self.last_outcome_scan=0;self.monitor_active=False
        self.last_execution={};self.last_ai_metrics={}
        self.wake=threading.Event()
        self.analysis_lock=threading.Lock()
        self.execution_lock=threading.Lock()
        self.stop_requested=threading.Event()
        self.stop_requested.set()
        self.enabled=False
        self.generation=0
        self.last_auto_bar=None
        self.last={"action":"WAIT","reason":"المحرك متوقف حتى يتم تشغيل Demo","ok":False}
        self.stop_event=threading.Event()
        self.notify=lambda _:None
    def status(self):
        with self.lock:
            return self.enabled and not self.stop_requested.is_set(),self.last.copy()
    def configure(self,updates):
        with self.config_lock:
            self.set_enabled(False)
            with self.paper_lock:self.paper.stop()
            self.settings.save(updates)
    def set_enabled(self, enabled, remote=False):
        if enabled:
            with self.config_lock:
                if remote and not self.settings.snapshot().get("remote_demo_enabled"): raise BridgeError("التشغيل عن بُعد غير مفعّل.")
                with self.paper_lock:
                    if self.paper.active or self.paper.position:raise BridgeError("أوقف وأغلق المحاكاة أولاً.")
                return self._set_enabled(True)
        self.stop_requested.set()
        return self._set_enabled(False)
    def _set_enabled(self, enabled):
        if enabled:
            with self.lock: initial=self.generation
            from risk_manager import risk_config_valid
            # Never acquire MT5 locks while holding the controller lock.
            a=self.bridge.snapshot()
            if not a["demo"] or a["currency"]!="USD" or not a["trade_allowed"]: raise BridgeError("Only connected USD Demo accounts with Algo Trading enabled can start.")
            c=self.settings.snapshot()
            if not risk_config_valid(c): raise BridgeError("اضبط حدود المخاطر أولاً.")
            school=c.get("school","ICT")
            if school not in CATALOG: raise BridgeError("اختر استراتيجية معروفة.")
            if requires_ai(school) and not c.get("openrouter_key"): raise BridgeError("اضبط مفتاح OpenRouter لاستراتيجية AI.")
        with self.lock:
            if enabled and initial!=self.generation: raise BridgeError("Trading start cancelled; retry explicitly.")
            self.enabled=bool(enabled)
            if enabled: self.stop_requested.clear();self.soft_failures=0
            self.generation+=1
        self.journal.add("INFO","Demo trading enabled" if enabled else "Trading stopped")
        self.wake.set()
    def pause(self, reason):
        self.set_enabled(False)
        self.journal.add("WARN",reason)
        try: self.notify(reason)
        except Exception: pass
    def analyze(self, automatic=False, custom=""):
        if not self.analysis_lock.acquire(blocking=False): raise BridgeError("Analysis already running.")
        try:
            with self.lock:
                generation=self.generation
                if automatic and (not self.enabled or self.stop_requested.is_set()): return self.last.copy()
            c=self.settings.snapshot()
            if automatic:
                try: blocked=self.bridge.auto_gate(c)
                except BridgeError as exc:
                    result={"action":"WAIT","reason":str(exc),"ok":False}
                    with self.lock:
                        if generation!=self.generation:return self.last.copy()
                        self.last=result
                    self.pause(str(exc))
                    return result
                if blocked:
                    signal={"action":"WAIT","reason":blocked,"ok":False}
                    with self.lock: self.last=signal
                    return signal
            try:market=self.bridge.market()
            except BridgeError as exc:
                if not automatic:raise
                result={"action":"WAIT","reason":str(exc),"ok":False}
                with self.lock:
                    if generation==self.generation:self.last=result
                return result
            if automatic:
                school=c.get("school","ICT")
                frame=decision_frame(school)
                bar=market["candles"][frame][-1]["time"]
                market["execution_bar"]=bar
                market["scalp"]=school in SCALP_MODES
                key=(school,bar)
                with self.lock:
                    if generation!=self.generation or self.stop_requested.is_set(): return self.last.copy()
                    if self.last_auto_bar==key: return self.last.copy()
                    self.last_auto_bar=key
            signal=self.ai.analyze(market,c,custom) if custom else self.strategy.decide(market,c,self.journal.scores(self.bridge.expected_login))
            with self.lock:
                if automatic and generation!=self.generation:return self.last.copy()
                self.last=signal
                if signal.get("metrics"):self.last_ai_metrics=signal["metrics"]
            self.journal.add("SIGNAL",signal.get("school",c.get("school","ICT"))+" | "+signal["action"]+" | "+signal["reason"])
            message=None
            if automatic and not signal.get("ok"):
                with self.lock: still_current=generation==self.generation and not self.stop_requested.is_set()
                if still_current:
                    self.soft_failures+=1
                    if signal.get("kind")=="incomplete" and self.soft_failures<3:
                        self.journal.add("WARN","AI truncated; skipped this candle. No immediate retry.")
                    else:self.pause("تم إيقاف التداول الآلي بعد خطأ في محرك القرار؛ افحص النظام ثم أعد التشغيل. "+signal["reason"])
            elif signal.get("ok"):self.soft_failures=0
            if automatic and signal.get("ok") and signal["action"] in ("BUY","SELL"):
                with self.execution_lock:
                    def allowed():
                        with self.lock:
                            return self.enabled and not self.stop_requested.is_set() and generation==self.generation
                    if allowed():
                        try:
                            result=self.bridge.execute_demo(signal["action"],market,c,self.journal,allowed)
                            self.record_trade(result,signal,c)
                            message=f"تم تنفيذ Demo: {signal['action']} #{result['order']} | {result['volume']} lot | SL {result['sl']:.2f} | TP {result['tp']:.2f} | {c.get('school','ICT')}"
                            self.journal.add("ORDER",message)
                        except BridgeError as exc:
                            message="Order blocked: "+str(exc)
                            self.journal.add("WARN",message)
                            if "Uncertain" in message or "not confirmed" in message:
                                self.set_enabled(False)
                        except Exception:
                            self.set_enabled(False)
                            message="Execution halted: unknown broker response; inspect MT5."
                            self.journal.add("ERROR",message)
            if message:self._alert(message)
            return signal
        finally: self.analysis_lock.release()
    def run(self):
        while not self.stop_event.is_set():
            if self.status()[0]:
                try:
                    self.analyze(automatic=True)
                except Exception as exc:
                    self.journal.add("WARN",safe_text(str(exc),limit=300))
                    self.pause("تم إيقاف التداول بعد خطأ غير متوقع. افحص سجل التنفيذ.")
            with self.paper_lock: paper_active=self.paper.active
            if paper_active:
                try:
                    m=self.bridge.market()
                    with self.paper_lock:self.paper.evaluate(m)
                except Exception as exc:
                    with self.paper_lock:self.paper.reason=safe_text(str(exc),limit=200)
            try:
                c=self.settings.snapshot()
                delay=max(5,min(3600,int(c["interval"])))
                if c.get("school") in SCALP_MODES:delay=min(delay,5)
            except (TypeError, ValueError): delay=60
            self.wake.wait(delay)
            self.wake.clear()
    def record_trade(self,result,signal,config):
        self.last_execution=result.copy()
        school=signal.get("candidate") or signal.get("school") or config.get("school","Manual")
        policy={k:config.get(k,0) for k in ("scalp_profit_usd","max_hold_seconds","exit_fee_buffer_usd","break_even_usd","trailing_start_usd","trailing_distance","max_deviation_points")}
        details={"policy":policy,"direction":signal["action"],"reason":signal.get("reason","")[:500],"entry":result["price"],"sl":result["sl"],"tp":result["tp"],"volume":result["volume"],"regime":signal.get("regime"),"latency_ms":result.get("latency_ms"),"slippage":result.get("slippage")}
        if result.get("position"):self.journal.record_entry(result["account"],result["position"],school,details)
        else:self.journal.add("WARN","Broker confirmed order but position identity not yet available; broker SL/TP remain, no software-managed exit.")
        point=result.get("point")
        if point and result.get("slippage",0)>config.get("max_deviation_points",10)*point+1e-8:
            self.pause("تجاوز الانزلاق السعري الحد المحدد؛ تم إيقاف الدخول.")
    def manual_trade(self,action,lot=0):
        if action not in ("BUY","SELL"):raise BridgeError("Invalid manual direction.")
        # Explicit single order, no AI; stop automated entries first.
        with self.config_lock:
            self.set_enabled(False)
            with self.paper_lock:
                if self.paper.active or self.paper.position:raise BridgeError("أوقف وأغلق Paper أولاً.")
            generation=self.generation;c=self.settings.snapshot()
            if not self.bridge.snapshot()["demo"]:raise BridgeError("الحساب الحقيقي للقراءة فقط.")
            m=self.bridge.market();m["manual_lot"]=lot
            m["scalp"]=c.get("school") in SCALP_MODES
            with self.execution_lock:
                def allowed():
                    with self.lock:return generation==self.generation and not self.enabled and not self.stop_event.is_set()
                res=self.bridge.execute_demo(action,m,c,self.journal,allowed)
                self.record_trade(res,{"school":"Manual","action":action,"reason":"تأكيد يدوي من ويندوز"},c)
            self.journal.add("ORDER",f"Manual Demo {action} #{res['order']} | {res['volume']} lot")
            self._alert(f"صفقة يدوية Demo {action} #{res['order']} | {res['volume']} lot")
            return res
    def _alert(self,message):
        def send():
            try:self.notify(message)
            except Exception:pass
        threading.Thread(target=send,daemon=True).start()
    def close_one(self,ticket):
        self.set_enabled(False)
        with self.execution_lock:
            res=self.bridge.close_demo(ticket,self.journal,self.settings.snapshot(),"manual")
        self.journal.add("CLOSE",f"تم إرسال إغلاق Demo #{ticket} وتأكيده")
        return res
    def start_paper(self):
        with self.config_lock:
            self.set_enabled(False);c=self.settings.snapshot()
            from risk_manager import risk_config_valid
            if not risk_config_valid(c):raise BridgeError("اضبط حدود المخاطر أولاً.")
            if c["school"] in ("AI_Autonomous","Hybrid"):raise BridgeError("Paper يدعم القواعد المحلية وSmartAuto المحلي فقط.")
            contract=self.bridge.contract()
            with self.paper_lock:self.paper.start(c,contract)
        self.wake.set()
    def stop_paper(self,close=False):
        with self.paper_lock:
            self.paper.stop()
            if close and self.paper.position:self.paper.mark(self.bridge.quote(),force=True)
        self.wake.set()
    def paper_status(self):
        with self.paper_lock:return {"active":self.paper.active,"position":self.paper.position.copy() if self.paper.position else None,"reason":self.paper.reason,**self.journal.paper_stats()}
    def manage_once(self):
        if not self.bridge.connected:self.monitor_active=False;return
        # Broader history calls are deliberately moved out of the fast path.
        with self.paper_lock:
            if self.paper.position:
                try:self.paper.mark(self.bridge.quote())
                except BridgeError:pass
        positions=self.bridge.managed_positions()
        self.monitor_active=bool(positions) or bool(self.paper.position)
        now=time.monotonic();self.monitor_status="يراقب "+str(len(positions))+" صفقة"
        if now-self.last_outcome_scan>=15:
            self.last_outcome_scan=now
            account=str(self.bridge.expected_login)
            active={p["position"] for p in positions}
            for pid in self.journal.pending_memory(account):
                if pid not in active:
                    outcome=self.bridge.position_outcome(pid)
                    if outcome is not None:self.journal.record_outcome(account,pid,outcome)
        for p in positions:
            key=(p["account"],p["position"])
            if key in self.close_blocked:continue
            mem=self.journal.memory_entry(*key)
            if not mem:continue # Do not impose changed settings on older/unknown positions.
            policy=mem["details"].get("policy",{})
            if not any(policy.get(k,0)>0 for k in ("scalp_profit_usd","max_hold_seconds","break_even_usd","trailing_start_usd")):continue
            if key not in self.managed_cache:
                costs=self.bridge.deal_costs(p["position"])
                if costs is not None:self.managed_cache[key]=costs
            costs=self.managed_cache.get(key)
            import math
            net=p["profit"]+p["swap"]+costs-policy.get("exit_fee_buffer_usd",0) if costs is not None else None
            if net is not None and not math.isfinite(net):net=None
            target=policy.get("scalp_profit_usd",0);max_hold=policy.get("max_hold_seconds",0)
            reason="target" if net is not None and target>0 and net>=target else "time" if max_hold>0 and time.time()-p["time"]>=max_hold else ""
            if reason:
                try:
                    with self.execution_lock:self.bridge.close_demo(p["ticket"],self.journal,policy,reason)
                    self.journal.add("CLOSE",f"Smart exit #{p['ticket']} | {reason} | estimate {net}")
                    self._alert(f"إغلاق تلقائي Demo #{p['ticket']} | {reason}؛ الصافي الفعلي من سجل MT5.")
                except BridgeError as exc:
                    self.close_blocked.add(key);self.pause("إغلاق غير مؤكد/مرفوض: "+str(exc))
                continue
            if net is None or now-self.stop_update.get(key,0)<3:continue
            be=policy.get("break_even_usd",0);trail=policy.get("trailing_start_usd",0);distance=policy.get("trailing_distance",0)
            if not (be>0 and net>=be or trail>0 and distance>0 and net>=trail):continue
            self.stop_update[key]=now
            try:
                q=self.bridge.quote();contract=self.bridge.contract()
                direction=1 if p["side"]=="BUY" else -1
                cost_distance=max(0,-costs+policy.get("exit_fee_buffer_usd",0))/(p["volume"]*contract["size"])
                stop=p["price"]+direction*cost_distance
                if trail>0 and distance>0 and net>=trail:
                    trailing=q["bid"]-distance if direction==1 else q["ask"]+distance
                    stop=max(stop,trailing) if direction==1 else min(stop,trailing)
                with self.execution_lock:
                    if self.bridge.tighten_stop(p["ticket"],stop):self.journal.add("INFO",f"Protective stop tightened #{p['ticket']} | {stop:.2f}")
            except BridgeError as exc:
                self.close_blocked.add(key);self.pause(str(exc))
    def run_monitor(self):
        while not self.stop_event.is_set():
            if self.bridge.connected:
                try:self.manage_once()
                except Exception as exc:self.monitor_status=safe_text(str(exc),limit=120)
            else:self.monitor_status="MT5 غير متصل"
            self.stop_event.wait(.7 if self.bridge.connected and self.monitor_active else 2)
    def emergency(self):
        self.set_enabled(False)
        with self.execution_lock:
            outcomes=[]
            for p in self.bridge.managed_positions():
                try:self.bridge.close_demo(p["ticket"],self.journal,self.settings.snapshot(),"emergency");outcomes.append((p["ticket"],True))
                except BridgeError:outcomes.append((p["ticket"],False))
            self.journal.add("WARN","Emergency close outcomes: "+str(outcomes))
            return outcomes
    def close(self):
        self.set_enabled(False)
        with self.paper_lock:self.paper.stop()
        self.stop_event.set()
        self.wake.set()
