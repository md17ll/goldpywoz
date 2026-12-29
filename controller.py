import threading, time
from collections import Counter
from shadow import ShadowWatch
from adaptive_trainer import AdaptiveTrainer, settings_for
from mt5_connector import BridgeError
from ai_engine import safe_text
from strategies import StrategyEngine, requires_ai, CATALOG, SCALP_MODES, decision_frame, TICK_SCANNERS, TICK_READERS, route_signal
from lab import Paper
from ultra import ULTRA,setup_valid
from presets import effective
from coach import calibrate,losses_by_school

class Controller:
    def __init__(self, bridge, settings, journal, ai):
        self.bridge,self.settings,self.journal,self.ai=bridge,settings,journal,ai
        self.lock=threading.RLock()
        self.config_lock=threading.RLock()
        self.strategy=StrategyEngine(ai)
        self.ai.guard=self.journal.reserve_ai
        self.paper=Paper(journal)
        self.paper_lock=threading.RLock()
        self.shadow=ShadowWatch(journal);self.shadow_lock=threading.RLock();self.shadow_summary={};self.shadow_at=0.
        self.entry_stats=Counter();self.entry_identity="";self.entry_last="";self.entry_log_at=0.;self.entry_stage="";self.risk_probe="";self.probe_at=0.
        self.soft_failures=0
        self.retry_after=0.0
        self.managed_cache={};self.close_blocked=set();self.close_retry={};self.stop_update={};self.monitor_status="متوقف"
        self.last_outcome_scan=0;self.monitor_active=False
        self.last_execution={};self.last_ai_metrics={}
        self.wake=threading.Event()
        self.analysis_lock=threading.Lock()
        self.execution_lock=threading.Lock()
        self.stop_requested=threading.Event()
        self.stop_requested.set()
        self.enabled=False;self.state_reason="بانتظار التشغيل";self.bound=""
        self.generation=0
        self.last_auto_bar=None
        self.last_scan=0;self.scan_count=0;self.decision_count=0
        self.last={"action":"WAIT","reason":"المحرك متوقف حتى يتم تشغيل Demo","ok":False}
        self.stop_event=threading.Event()
        self.trainer=AdaptiveTrainer(self.bridge,self.settings,self.journal,self.stop_event)
        self.notify=lambda _:None
        self.coach_lock=threading.Lock()
        self.coach_status="لم يبدأ التدريب"
        self.coach_next=0.
        self.coach_thread=None
    def configure_training(self,enabled,lot=None,balance=None,identity=None):
        # Do not call apply_settings/configure: research must not invalidate or start orders.
        with self.config_lock:
            if enabled:
                if not self.bridge.connected or self.bridge.live or self.bridge.identity!=identity or not str(identity).startswith("DEMO|"):
                    raise BridgeError("اربط الحساب التجريبي نفسه أولاً")
                c=self.settings.snapshot()
                if c.get("last_profile")!=identity:raise BridgeError("تغير حساب التدريب")
                ct=self.bridge.contract()
                settings_for(float(lot),float(balance),ct,float(c.get("paper_fee_usd",0)))
                self.settings.save({"training_enabled":True,"training_lot":float(lot),"training_balance":float(balance)})
            else:
                c=self.settings.snapshot()
                if c.get("last_profile")!=identity:raise BridgeError("تغير حساب التدريب")
                self.settings.save({"training_enabled":False})
        return enabled
    def note_entry(self,stage,reason):
        reason=safe_text(str(reason),limit=240)
        with self.lock:
            identity=self.bridge.identity
            if identity!=self.entry_identity:
                self.entry_identity=identity;self.entry_stats.clear();self.entry_last="";self.entry_log_at=0.;self.risk_probe="";self.probe_at=0.;self.shadow_summary={};self.shadow_at=0.
            self.entry_stats[stage]+=1
            now=time.monotonic();changed=self.entry_last!=reason or self.entry_stage!=stage;log=(self.entry_last!=reason or self.entry_stage!=stage or now-self.entry_log_at>=60)
            self.entry_last=reason;self.entry_stage=stage
            if log:self.entry_log_at=now
        if log and stage not in ("order",):self.journal.add("GATE",stage+" | "+reason)
        if changed and stage=="gate" and ("threshold reached" in reason or "guard reached" in reason):self._alert("حماية الدخول: "+reason)
    def entry_report(self):
        with self.lock:
            if self.entry_identity!=self.bridge.identity:return {"counts":{},"reason":"—","stage":"—","probe":""}
            return {"counts":dict(self.entry_stats),"reason":self.entry_last,"stage":self.entry_stage,"probe":self.risk_probe}
    def shadow_offer(self,signal,market,c):
        if self.bridge.live or not signal.get("rejected_action",signal.get("action")) in ("BUY","SELL"):return
        try:
            contract=self.bridge.contract();identity=self.bridge.identity
            with self.shadow_lock:self.shadow.observe(identity,signal,market,c,contract)
        except Exception:pass # Isolated research only; cannot stop execution.
    def effective(self,c,snapshot=None):
        if c.get("risk_preset","custom")=="custom":return dict(c)
        try:return effective(c,snapshot or self.bridge.risk_snapshot())
        except (ValueError,TypeError) as exc:raise BridgeError(str(exc)) from exc
    def train(self,automatic=False):
        if not self.bridge.connected or self.bridge.live:raise BridgeError("التدريب التكيفي على Demo فقط.")
        if not self.coach_lock.acquire(blocking=False):return False
        identity=self.bridge.identity;account=identity
        self.coach_status="جارٍ تحميل التاريخ…"
        self.coach_next=time.monotonic()+3600
        def cancelled():return self.stop_event.is_set() or self.bridge.identity!=identity or not self.bridge.connected or self.bridge.live
        def work():
            try:
                c=self.settings.snapshot()
                snap=self.bridge.snapshot()
                # For comparison, use selected ceilings; no imaginary leverage or lot rounding.
                if c.get("risk_preset","custom")=="custom":
                    c={**c,"risk_preset":"conservative"}
                c=self.effective(c,snap)
                contract=self.bridge.contract();frames=self.bridge.historical(14)
                if cancelled():return
                report=calibrate(frames,c,contract,lambda v:setattr(self,"coach_status",v),cancelled)
                if cancelled():return
                report["profile"]=c["risk_preset"]
                report["ceiling"]=c["risk_budget"]
                self.journal.save_coach(account,report)
                self.coach_status="اكتمل التدريب؛ "+("مرشح اجتاز الاختبار: "+report["accepted"] if report["accepted"] else "لا مرشح مثبت؛ انتظار")
                self.coach_next=time.monotonic()+86400
                self.journal.add("INFO",self.coach_status)
            except Exception as exc:
                self.coach_status="التدريب غير متاح: "+safe_text(str(exc),limit=150)
                self.journal.add("WARN",self.coach_status)
            finally:self.coach_lock.release()
        self.coach_thread=threading.Thread(target=work,daemon=True);self.coach_thread.start();return True
    def coaching(self,c,signal):
        if self.bridge.live or c.get("risk_preset") not in ("adaptive","goal","goal_test") or c.get("school")!="LocalAuto" or signal.get("action")=="WAIT":return signal
        if c.get("risk_preset") in ("goal","goal_test"):
            selected=signal.get("candidate")
            observed=losses_by_school(self.journal.coach_outcomes(self.bridge.account_key(),self.bridge.identity)).get(selected,{})
            return {**signal,"action":"WAIT","rejected_action":signal["action"],"reason":"نتائج فعلية سلبية للمرشح؛ فرصة تجريبية فقط."} if observed.get("blocked") else signal
        account=self.bridge.account_key();report=self.journal.coach_report(self.bridge.identity)
        selected=signal.get("candidate")
        if not report.get("accepted") or report.get("profile")!="adaptive" or time.time()-report.get("ts",0)>7*86400:
            return {**signal,"action":"WAIT","rejected_action":signal["action"],"reason":"التعلم التكيفي: لا مرشح اجتاز الاختبار المستقل."}
        if selected!=report["accepted"]:
            return {**signal,"action":"WAIT","rejected_action":signal["action"],"reason":"التعلم التكيفي: الفرصة ليست من المرشح المختبر."}
        observed=losses_by_school(self.journal.coach_outcomes(account,self.bridge.identity)).get(selected,{})
        if observed.get("blocked"):
            return {**signal,"action":"WAIT","rejected_action":signal["action"],"reason":"التعلم التكيفي: نتائج صفقات مؤكدة سلبية؛ حظر المرشح."}
        return signal
    def status(self):
        with self.lock:
            return self.enabled and not self.stop_requested.is_set(),self.last.copy()
    def mode(self):
        return "LIVE" if getattr(self.bridge,"live",False) else "Demo"
    def remember(self,on):
        cfg=self.settings.snapshot()
        if hasattr(self.settings,"select"):
            value=self.bound if on and cfg.get("restore_demo") and self.mode()=="Demo" else ""
            if cfg.get("resume_id")!=value:self.settings.save({"resume_id":value})
    def configure(self,updates):
        with self.config_lock:
            self.set_enabled(False)
            with self.paper_lock:self.paper.stop()
            self.settings.save(updates)
    def apply_settings(self, updates):
        """Atomic settings changes; invalidate in-flight signals without auto-starting.
        Only an explicit start can arm execution; existing position policies stay frozen.
        """
        from risk_manager import risk_config_valid
        with self.config_lock, self.execution_lock:
            current=self.settings.snapshot()
            updates={k:v for k,v in updates.items() if current.get(k)!=v}
            if not updates:return
            candidate={**current,**updates}
            if candidate.get("school")==ULTRA and self.bridge.live:raise BridgeError("Ultra Scalper خاص بـ Demo في هذه النسخة.")
            if self.status()[0]:
                if candidate.get("school")==ULTRA and not setup_valid(candidate):raise BridgeError("حدد هدف ولوت وهدف صفقة Ultra أولاً.")
                if not risk_config_valid(self.effective(candidate)):raise BridgeError("أوقف الدخول أولاً قبل تعديل حدود غير صالحة.")
                if requires_ai(candidate["school"]) and not candidate.get("openrouter_key"):
                    raise BridgeError("الاستراتيجية تحتاج مفتاح الذكاء الاصطناعي.")
            self.settings.save(updates)
            with self.lock:
                self.generation+=1
                self.last_auto_bar=None
                self.retry_after=0
            self.wake.set()
            self.journal.add("INFO","تم حفظ الإعدادات؛ حالة الدخول لم تتغير")
    def set_enabled(self, enabled, remote=False, expected_generation=None):
        if enabled:
            with self.config_lock:
                if remote and (self.mode()=="LIVE" or not self.settings.snapshot().get("remote_demo_enabled")): raise BridgeError("التشغيل عن بُعد غير مفعّل.")
                with self.paper_lock:
                    if self.paper.active or self.paper.position:raise BridgeError("أوقف وأغلق المحاكاة أولاً.")
                return self._set_enabled(True, expected_generation)
        self.stop_requested.set()
        return self._set_enabled(False)
    def _set_enabled(self, enabled, expected_generation=None):
        if enabled:
            with self.lock:
                initial=self.generation
                if expected_generation is not None and initial!=expected_generation:raise BridgeError("تم إلغاء طلب التشغيل.")
            from risk_manager import risk_config_valid
            # Never acquire MT5 locks while holding the controller lock.
            a=self.bridge.snapshot()
            if self.journal.pending_send(self.bridge.account_key()):raise BridgeError("أمر غير مؤكد. راجع MT5 ثم قسم حساباتي.")
            if not a["demo"] and getattr(self.bridge,"permit",None)!=a.get("identity","locked"):raise BridgeError("يلزم تفعيل الحساب الحقيقي من ويندوز")
            if a["currency"]!="USD" or not a["trade_allowed"]:raise BridgeError("تحقق من عملة USD وإذن التداول الآلي")
            c=self.effective(self.settings.snapshot(),a)
            if not risk_config_valid(c): raise BridgeError("اضبط حدود المخاطر أولاً.")
            school=c.get("school","ICT")
            if school not in CATALOG: raise BridgeError("اختر استراتيجية معروفة.")
            if school==ULTRA and (not a["demo"] or not setup_valid(c)):raise BridgeError("Ultra: Demo فقط؛ اختر ملف الهدف واللوت، وحدد هدف ربح الصفقة في إدارة الخروج.")
            if requires_ai(school) and not c.get("openrouter_key"): raise BridgeError("اضبط مفتاح OpenRouter لاستراتيجية AI.")
        with self.lock:
            if enabled and initial!=self.generation: raise BridgeError("Trading start cancelled; retry explicitly.")
            self.enabled=bool(enabled)
            if enabled:
                self.bound=a.get("identity","");self.stop_requested.clear();self.soft_failures=0
                self.state_reason="يراقب السوق";self.last_auto_bar=None;self.retry_after=0
                self.last={"action":"WAIT","reason":"بانتظار الفحص","ok":True}
            else:self.state_reason="تم إيقاف الدخول"
            self.generation+=1
        self.remember(enabled)
        self.journal.add("INFO",self.mode()+" trading enabled" if enabled else "Trading stopped")
        self.wake.set()
    def wait_reason(self,reason,delay=0):
        with self.lock:
            self.state_reason=reason
            if delay:self.retry_after=max(self.retry_after,time.monotonic()+delay)
    def pause(self, reason):
        self.set_enabled(False)
        self.state_reason=reason
        self.journal.add("WARN",reason)
        self._alert(reason)
    def analyze(self, automatic=False, custom=""):
        if not self.analysis_lock.acquire(blocking=False): raise BridgeError("Analysis already running.")
        try:
            with self.lock:
                generation=self.generation
                if automatic and (not self.enabled or self.stop_requested.is_set()): return self.last.copy()
            c=self.settings.snapshot()
            if automatic:
                if time.monotonic()<self.retry_after:return self.last.copy()
                self.last_scan=time.time();self.scan_count+=1
            if automatic:
                if self.bound and self.bound!=self.bridge.identity:
                    self.pause("تغير الحساب");return self.last.copy()
                try:
                    if self.journal.pending_send(self.bridge.account_key()):
                        self.pause("أمر غير مؤكد؛ راجع الوسيط قبل إعادة التشغيل");return self.last.copy()
                    blocked=self.bridge.auto_gate(c)
                except BridgeError as exc:
                    result={"action":"WAIT","reason":str(exc),"ok":False}
                    self.note_entry("gate",str(exc))
                    with self.lock:
                        if generation!=self.generation:return self.last.copy()
                        self.last=result
                    if getattr(self.bridge,"recovery",None) and not self.bridge.connected:
                        self.state_reason="استعادة الاتصال بالحساب نفسه"
                    elif "threshold reached" in str(exc) or "guard reached" in str(exc):
                        self.state_reason="حماية الحساب · "+str(exc)
                    elif "Account changed" in str(exc) or "Broker mismatch" in str(exc) or not self.bridge.identity:
                        self.pause(str(exc))
                    else:self.wait_reason("حماية / انتظار · "+str(exc),5)
                    return result
                self.state_reason="يراقب السوق"
                if blocked:
                    self.note_entry("gate",blocked)
                    self.wait_reason(blocked)
                    signal={"action":"WAIT","reason":blocked,"ok":False}
                    with self.lock: self.last=signal
                    return signal
            try:
                c=self.effective(c)
                market=self.bridge.market(ultra=True) if c.get("school")==ULTRA else self.bridge.market(ticks=c.get("school") in TICK_READERS)
                c={**c,"live_account":self.bridge.live}
            except BridgeError as exc:
                if not automatic:raise
                result={"action":"WAIT","reason":str(exc),"ok":False}
                with self.lock:
                    if generation==self.generation:self.last=result
                self.note_entry("data",str(exc))
                self.wait_reason(str(exc),5)
                return result
            if automatic:
                if time.monotonic()-self.probe_at>=30:
                    self.probe_at=time.monotonic()
                    try:self.risk_probe="Ultra: تقدير الوقف والمخاطرة حسب النبضات عند اكتمال الإشارة" if c.get("school")==ULTRA else self.bridge.risk_preview(market,c)
                    except Exception:self.risk_probe="تعذر تقدير تكلفة اللوت حالياً"
                school=c.get("school","ICT")
                frame=decision_frame(school)
                bar=market["candles"][frame][-1]["time"]
                if school==ULTRA:
                    live=market.get("live_m1")
                    if not live:
                        self.note_entry("data","انتظار شمعة M1 حية")
                        with self.lock:self.last={"action":"WAIT","ok":True,"reason":"انتظار شمعة M1 حية"}
                        return self.last.copy()
                    bar=live["time"]
                market["execution_bar"]=bar
                market["scalp"]=school in SCALP_MODES
                key=(school,(market.get("quote_msc",bar),market.get("bid"),market.get("ask")) if school in TICK_SCANNERS else bar)
                with self.lock:
                    if generation!=self.generation or self.stop_requested.is_set(): return self.last.copy()
                    if self.last_auto_bar==key: return self.last.copy()
                    self.last_auto_bar=key;self.decision_count+=1
            scores=self.journal.scores(self.bridge.account_key(),self.bridge.identity)
            if not self.bridge.live and c.get("risk_preset") in ("adaptive","goal","goal_test") and c.get("school")=="LocalAuto":
                report=self.journal.coach_report(self.bridge.identity)
                if report.get("accepted") and report.get("profile")==c.get("risk_preset"):scores[report["accepted"]]=1e6
            signal=self.ai.analyze(market,c,custom) if custom else self.strategy.decide(market,c,scores)
            if not custom:signal=self.coaching(c,signal)
            if c.get("school")==ULTRA and signal["action"] in ("BUY","SELL"):
                market.update(ultra=True,ultra_distance=signal.get("ultra_distance"))
                observed=losses_by_school(self.journal.coach_outcomes(self.bridge.account_key(),self.bridge.identity)).get(ULTRA,{})
                if observed.get("blocked"):
                    signal={**signal,"action":"WAIT","rejected_action":signal["action"],"reason":"Ultra: النتائج المؤكدة سلبية؛ راجع المختبر قبل التداول."}
            with self.lock:
                if automatic and generation!=self.generation:return self.last.copy()
                self.last=signal
                if signal.get("metrics"):self.last_ai_metrics=signal["metrics"]
            if automatic and signal["action"]=="WAIT":
                self.note_entry("signal",signal["reason"])
                self.shadow_offer(signal,market,c)
            if c.get("school")!=ULTRA or signal["action"]!="WAIT" or not automatic:self.journal.add("SIGNAL",signal.get("school",c.get("school","ICT"))+" | "+signal["action"]+" | "+signal["reason"])
            message=None
            if automatic and not signal.get("ok"):
                with self.lock: still_current=generation==self.generation and not self.stop_requested.is_set()
                if still_current:
                    self.soft_failures+=1
                    if signal.get("code") in (408,429,500,502,503,504) or signal.get("kind") in ("network","local_budget"):
                        self.state_reason="بانتظار عودة خدمة الذكاء · "+signal["reason"][:110]
                        self.retry_after=time.monotonic()+min(300,10*2**min(self.soft_failures,5))
                    elif signal.get("kind")=="incomplete" or signal.get("code") in (401,402,403,404):
                        self.retry_after=time.monotonic()+min(900,30*2**min(self.soft_failures,5))
                        self.state_reason="انتظار خدمة القرار · "+signal["reason"][:110]
                        self.journal.add("WARN","AI response rejected; no order; backoff before retry.")
                    else:self.wait_reason("انتظار بيانات قرار صالحة · "+signal["reason"],30)
            elif signal.get("ok"):self.soft_failures=0
            if automatic and signal.get("ok") and signal["action"] in ("BUY","SELL"):
                with self.execution_lock:
                    def allowed():
                        with self.lock:
                            return self.enabled and not self.stop_requested.is_set() and generation==self.generation and time.monotonic()>=self.retry_after
                    if allowed():
                        try:
                            market=route_signal(market,signal,c.get("school","ICT"))
                            result=self.bridge.execute_demo(signal["action"],market,c,self.journal,allowed)
                            self.record_trade(result,signal,c)
                            self.note_entry("order",signal["action"]+" | "+str(result["volume"]))
                            if result.get("safety_warning"):self.pause(result["safety_warning"])
                            message=f"تم تنفيذ {self.mode()}: {signal['action']} #{result['order']} | {result['volume']} lot | SL {result['sl']:.2f} | TP {result['tp']:.2f} | {c.get('school','ICT')}"
                            self.journal.add("ORDER",message)
                        except BridgeError as exc:
                            message="Order blocked: "+str(exc)
                            self.journal.add("WARN",message)
                            self.note_entry("risk",str(exc))
                            if not self.journal.pending_send(self.bridge.account_key()):self.shadow_offer({**signal,"reason":str(exc)},market,c)
                            with self.lock:self.last={**signal,"action":"WAIT","reason":str(exc),"rejected_action":signal["action"]}
                            if "Uncertain" in message or "not confirmed" in message or "Account changed" in message:
                                self.pause(message)
                            else:
                                if not requires_ai(c.get("school")) and ("السعر تغير قبل الإرسال" in str(exc) or "quote changed before send" in str(exc)):
                                    with self.lock:self.last_auto_bar=None
                                self.wait_reason(str(exc),1 if c.get("school") in TICK_SCANNERS else 5)
                        except Exception:
                            self.set_enabled(False)
                            message="Execution halted: unknown broker response; inspect MT5."
                            self.journal.add("ERROR",message)
            if message:self._alert(message)
            return signal
        finally: self.analysis_lock.release()
    def run(self):
        while not self.stop_event.is_set():
            if not self.bridge.connected and getattr(self.bridge,"recovery",None):
                try:
                    if self.bridge.recover():
                        self.journal.add("INFO","استعيد الاتصال بالحساب نفسه")
                        self.state_reason="يراقب السوق" if self.status()[0] else "متوقف"
                except Exception as exc:
                    if not self.bridge.recovery and self.status()[0]:self.pause(str(exc))
                self.wake.wait(3);self.wake.clear();continue
            if self.status()[0]:
                try:
                    self.analyze(automatic=True)
                except Exception as exc:
                    self.journal.add("WARN",safe_text(str(exc),limit=300))
                    self.pause("تم إيقاف التداول بعد خطأ غير متوقع. افحص سجل التنفيذ.")
            with self.paper_lock: paper_active=self.paper.active
            if paper_active:
                try:
                    with self.paper_lock:paper_school=self.paper.config.get("school")
                    m=self.bridge.market(ultra=paper_school==ULTRA,ticks=paper_school in TICK_READERS)
                    with self.paper_lock:self.paper.evaluate(m)
                except Exception as exc:
                    with self.paper_lock:self.paper.reason=safe_text(str(exc),limit=200)
            try:
                c=self.settings.snapshot()
                if self.bridge.connected and not self.bridge.live and c.get("risk_preset") in ("adaptive","goal","goal_test") and c.get("school")=="LocalAuto" and c.get("coach_auto",True) and time.monotonic()>=self.coach_next:
                    report=self.journal.coach_report(self.bridge.identity)
                    if report.get("profile")!=c.get("risk_preset") or time.time()-report.get("ts",0)>=86400:
                        if not self.status()[0] or c.get("risk_preset")=="adaptive":
                            if not self.bridge.snapshot()["positions"]:self.train(True)
                    else:self.coach_next=time.monotonic()+3600
                delay=max(5,min(3600,int(c["interval"])))
                if c.get("school") in SCALP_MODES:delay=min(delay,5)
                if c.get("school") in (ULTRA,"Micro") and self.status()[0]:delay=1
            except (TypeError, ValueError): delay=60
            self.wake.wait(min(delay,3) if not self.bridge.connected else delay)
            self.wake.clear()
    def record_trade(self,result,signal,config):
        self.last_execution=result.copy()
        school=signal.get("candidate") or signal.get("school") or config.get("school","Manual")
        policy=result.get("policy") or {k:config.get(k,0) for k in ("scalp_profit_usd","max_hold_seconds","exit_fee_buffer_usd","break_even_usd","trailing_start_usd","trailing_distance","max_deviation_points")}
        details={"engine":config.get("school","Manual") if signal.get("school")!="Manual" else "Manual","source":"ai" if requires_ai(config.get("school")) and signal.get("school")!="Manual" else "local","policy":policy,"direction":signal["action"],"identity":self.bridge.identity,"risk_preset":config.get("risk_preset","custom"),"quality":signal.get("quality"),"reason":signal.get("reason","")[:500],"entry":result["price"],"sl":result["sl"],"tp":result["tp"],"volume":result["volume"],"regime":signal.get("regime"),"latency_ms":result.get("latency_ms"),"slippage":result.get("slippage"),"deviation_points":result.get("deviation_points"),"deviation_cap":result.get("deviation_cap"),"engine_version":"4.3","risk_estimate":result.get("risk_estimate"),"filled_risk_estimate":result.get("filled_risk_estimate"),"safety_warning":result.get("safety_warning"),"reward_estimate":result.get("reward_estimate")}
        if school==ULTRA:details.update({k:signal.get(k) for k in ("tick_count","tick_move","tick_efficiency","ultra_distance")})
        if result.get("position"):self.journal.record_entry(result["account"],result["position"],school,details)
        else:self.journal.add("WARN","Broker confirmed order but position identity not yet available; broker SL/TP remain, no software-managed exit.")
        point=result.get("point")
        if point and result.get("slippage",0)>result.get("deviation_points",config.get("max_deviation_points",10))*point+1e-8:
            self.wait_reason("انزلاق مرتفع؛ انتظار 120 ثانية ومراقبة الصفقة.",120)
            self.journal.add("WARN",self.state_reason)
    def manual_trade(self,action,lot=0):
        if action not in ("BUY","SELL"):raise BridgeError("Invalid manual direction.")
        with self.config_lock,self.execution_lock:
            with self.paper_lock:
                if self.paper.active or self.paper.position:raise BridgeError("أوقف وأغلق Paper أولاً.")
            with self.lock:
                self.generation+=1;generation=self.generation
            c=self.settings.snapshot();snap=self.bridge.snapshot();c=self.effective(c,snap)
            if self.journal.pending_send(self.bridge.account_key()):raise BridgeError("Uncertain order pending. Inspect MT5.")
            if not snap["demo"] and self.bridge.permit!=snap["identity"]:raise BridgeError("الحساب الحقيقي مقفل")
            m=self.bridge.market();m["manual_lot"]=lot;m["manual"]=True;m["scalp"]=c.get("school") in SCALP_MODES
            def allowed():
                with self.lock:return generation==self.generation and not self.stop_event.is_set()
            try:
                res=self.bridge.execute_demo(action,m,c,self.journal,allowed)
                self.record_trade(res,{"school":"Manual","action":action,"reason":"تأكيد يدوي من ويندوز"},c)
                if res.get("safety_warning"):self.pause(res["safety_warning"])
            except BridgeError:
                if self.journal.pending_send(self.bridge.account_key()):self.pause("أمر يدوي غير مؤكد؛ راجع الوسيط.")
                raise
            with self.lock:self.generation+=1
            if not res.get("safety_warning"):self.wait_reason("تنفيذ يدوي؛ انتظار التهدئة",max(5,c.get("cooldown_seconds",60)))
            self.journal.add("ORDER",f"Manual {self.mode()} {action} #{res['order']} | {res['volume']} lot")
            self._alert(f"صفقة يدوية {self.mode()} {action} #{res['order']} | {res['volume']} lot")
            return res
    def _alert(self,message):
        def send():
            try:self.notify(message)
            except Exception:pass
        threading.Thread(target=send,daemon=True).start()
    def close_one(self,ticket):
        with self.config_lock,self.execution_lock:
            with self.lock:self.generation+=1
            try:res=self.bridge.close_demo(ticket,self.journal,self.settings.snapshot(),"manual")
            except BridgeError:
                if self.journal.pending_send(self.bridge.account_key()):self.pause("إغلاق غير مؤكد؛ راجع الوسيط.")
                raise
            with self.lock:self.generation+=1
            self.wait_reason("إغلاق يدوي؛ انتظار التهدئة",max(5,self.settings.snapshot().get("cooldown_seconds",60)))
        self.journal.add("CLOSE",f"تم إرسال إغلاق {self.mode()} #{ticket} وتأكيده")
        return res
    def start_paper(self):
        with self.config_lock:
            self.set_enabled(False);snap=self.bridge.risk_snapshot();c={**self.effective(self.settings.snapshot(),snap),"profile_balance":min(snap["balance"],snap["equity"]),"profile_demo":snap["demo"]}
            from risk_manager import risk_config_valid
            if not risk_config_valid(c):raise BridgeError("اضبط حدود المخاطر أولاً.")
            if c["school"]==ULTRA:raise BridgeError("Ultra له مختبر Tick Replay منفصل؛ اختر الاختبار التاريخي.")
            if c["school"] in ("AI_Autonomous","Hybrid"):raise BridgeError("Paper يدعم القواعد المحلية وSmartAuto المحلي فقط.")
            contract=self.bridge.contract()
            with self.paper_lock:self.paper.start(c,contract,self.bridge.account_key())
        self.wake.set()
    def stop_paper(self,close=False):
        with self.paper_lock:
            self.paper.stop()
            if close and self.paper.position:
                if self.paper.account!=self.bridge.account_key():raise BridgeError("حساب المحاكاة مختلف؛ أعد ربط الحساب الأصلي.")
                self.paper.mark(self.bridge.quote(),force=True)
        self.wake.set()
    def paper_status(self):
        with self.paper_lock:return {"active":self.paper.active,"position":self.paper.position.copy() if self.paper.position else None,"reason":self.paper.reason,**self.journal.paper_stats(self.bridge.account_key() if self.bridge.connected else "unconnected")}
    def manage_once(self):
        if not self.bridge.connected:self.monitor_active=False;return
        # Broader history calls are deliberately moved out of the fast path.
        with self.paper_lock:
            if self.paper.position and self.paper.account==self.bridge.account_key():
                try:self.paper.mark(self.bridge.quote())
                except BridgeError:pass
        if not self.bridge.live:
            try:
                identity=self.bridge.identity
                with self.shadow_lock:active_shadow=self.shadow.position is not None
                if active_shadow:
                    quote=self.bridge.quote()
                    with self.shadow_lock:self.shadow.mark(identity,quote)
                if time.monotonic()-self.shadow_at>=10:
                    self.shadow_summary=self.shadow.stats(identity);self.shadow_at=time.monotonic()
            except Exception:pass
        positions=self.bridge.managed_positions()
        self.monitor_active=bool(positions) or bool(self.paper.position)
        now=time.monotonic();self.monitor_status="يراقب "+str(len(positions))+" صفقة"
        if now-self.last_outcome_scan>=15:
            self.last_outcome_scan=now
            account=self.bridge.account_key()
            active={p["position"] for p in positions}
            for pid in self.journal.pending_memory(account):
                if pid not in active:
                    with self.bridge.lock:
                        if self.bridge.account_key()!=account:break
                        outcome=self.bridge.position_outcome(pid,with_time=True)
                    if outcome is not None:
                        mem=self.journal.memory_entry(account,pid)
                        self.journal.record_outcome(account,pid,outcome[0],outcome[1])
                        details=(mem or {}).get("details",{})
                        risk=details.get("filled_risk_estimate") or details.get("risk_estimate")
                        note=f"ذاكرة النتائج #{pid} | {(mem or {}).get('school','?')} | صافي مؤكد {outcome[0]:+.2f} USD"
                        if isinstance(risk,(int,float)) and risk>0:
                            note+=f" | مخاطرة تقديرية {risk:.2f} | نتيجة {outcome[0]/risk:+.2f}R"
                        self.journal.add("LEARN",note)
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
            if net is not None and policy.get("ultra"):net-=policy.get("ultra_slippage_reserve",0)
            target=policy.get("scalp_profit_usd",0);max_hold=policy.get("max_hold_seconds",0)
            reason="target" if net is not None and target>0 and net>=target else "time" if max_hold>0 and time.time()-p["time"]>=max_hold else ""
            if reason:
                if now<self.close_retry.get(key,0):continue
                try:
                    with self.execution_lock:
                        if self.bridge.account_key()!=p["account"]:continue
                        self.bridge.close_demo(p["ticket"],self.journal,policy,reason)
                    self.journal.add("CLOSE",f"Smart exit #{p['ticket']} | {reason} | estimate {net}")
                    self._alert(f"إغلاق تلقائي {self.mode()} #{p['ticket']} | {reason}؛ الصافي الفعلي من سجل MT5.")
                except BridgeError as exc:
                    if self.journal.pending_send(p["account"]) or "not confirmed" in str(exc) or "already attempted" in str(exc) or "Uncertain" in str(exc):
                        self.close_blocked.add(key);self.pause("إغلاق غير مؤكد: "+str(exc))
                    else:
                        retry=1 if policy.get("ultra") else 10
                        self.close_retry[key]=now+retry
                        self.wait_reason("انتظار إمكانية الإغلاق: "+str(exc),retry)
                        self.journal.add("WARN","Close preflight/quote unavailable: "+str(exc))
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
                    if self.bridge.account_key()!=p["account"]:continue
                    if self.bridge.tighten_stop(p["ticket"],stop):self.journal.add("INFO",f"Protective stop tightened #{p['ticket']} | {stop:.2f}")
            except BridgeError as exc:
                if "not confirmed" in str(exc) or "Account changed" in str(exc):
                    self.close_blocked.add(key);self.pause(str(exc))
                else:self.wait_reason("انتظار تعديل الوقف: "+str(exc),10)
    def run_monitor(self):
        while not self.stop_event.is_set():
            if self.bridge.connected:
                try:self.manage_once()
                except Exception as exc:self.monitor_status=safe_text(str(exc),limit=120)
            else:self.monitor_status="MT5 غير متصل"
            fast=self.settings.snapshot().get("school")==ULTRA
            self.stop_event.wait(.25 if self.bridge.connected and self.monitor_active and fast else .7 if self.bridge.connected and self.monitor_active else 1 if fast else 2)
    def emergency(self,expected_identity=None):
        self.set_enabled(False)
        with self.execution_lock:
            if expected_identity is not None and self.bridge.snapshot()["identity"]!=expected_identity:raise BridgeError("تغير الحساب")
            outcomes=[]
            for p in self.bridge.managed_positions():
                try:self.bridge.close_demo(p["ticket"],self.journal,self.settings.snapshot(),"emergency");outcomes.append((p["ticket"],True))
                except BridgeError:outcomes.append((p["ticket"],False))
            self.journal.add("WARN","Emergency close outcomes: "+str(outcomes))
            return outcomes
    def close(self):
        self.stop_requested.set()
        with self.lock:self.enabled=False;self.generation+=1
        with self.paper_lock:self.paper.stop()
        self.stop_event.set()
        self.wake.set()
