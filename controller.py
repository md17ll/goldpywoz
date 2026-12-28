import threading, time
from mt5_connector import BridgeError
from ai_engine import safe_text

class Controller:
    def __init__(self, bridge, settings, journal, ai):
        self.bridge,self.settings,self.journal,self.ai=bridge,settings,journal,ai
        self.lock=threading.RLock()
        self.analysis_lock=threading.Lock()
        self.execution_lock=threading.Lock()
        self.stop_requested=threading.Event()
        self.stop_requested.set()
        self.enabled=False
        self.generation=0
        self.last_auto_bar=None
        self.last={"action":"WAIT","reason":"Ready for connection","ok":False}
        self.stop_event=threading.Event()
        self.notify=lambda _:None
    def status(self):
        with self.lock:
            return self.enabled and not self.stop_requested.is_set(),self.last.copy()
    def set_enabled(self, enabled):
        if not enabled: self.stop_requested.set()
        if enabled:
            with self.lock: initial=self.generation
            from risk_manager import risk_config_valid
            # Never acquire MT5 locks while holding the controller lock.
            a=self.bridge.snapshot()
            if not a["demo"] or a["currency"]!="USD" or not a["trade_allowed"]: raise BridgeError("Only connected USD Demo accounts with Algo Trading enabled can start.")
            c=self.settings.snapshot()
            if not risk_config_valid(c) or not c.get("openrouter_key"): raise BridgeError("Set AI key and risk limits first.")
        with self.lock:
            if enabled and initial!=self.generation: raise BridgeError("Trading start cancelled; retry explicitly.")
            self.enabled=bool(enabled)
            if enabled: self.stop_requested.clear()
            self.generation+=1
        self.journal.add("INFO","Demo trading enabled" if enabled else "Trading stopped")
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
                    self.pause(str(exc))
                    return {"action":"WAIT","reason":str(exc),"ok":False}
                if blocked:
                    signal={"action":"WAIT","reason":blocked,"ok":False}
                    with self.lock: self.last=signal
                    return signal
            market=self.bridge.market()
            if automatic:
                bar=market["candles"]["M1"][-1]["time"]
                with self.lock:
                    if generation!=self.generation or self.stop_requested.is_set(): return self.last.copy()
                    if self.last_auto_bar==bar: return self.last.copy()
                    self.last_auto_bar=bar
            signal=self.ai.analyze(market,c,custom)
            with self.lock:
                self.last=signal
            self.journal.add("AI",signal["action"]+" | "+signal["reason"])
            message=None
            if automatic and not signal.get("ok"):
                with self.lock: still_current=generation==self.generation and not self.stop_requested.is_set()
                if still_current: self.pause("تم إيقاف التداول الآلي بعد فشل AI؛ افحص OpenRouter ثم أعد التشغيل. "+signal["reason"])
            if automatic and signal.get("ok") and signal["action"] in ("BUY","SELL"):
                with self.execution_lock:
                    def allowed():
                        with self.lock:
                            return self.enabled and not self.stop_requested.is_set() and generation==self.generation
                    if allowed():
                        try:
                            result=self.bridge.execute_demo(signal["action"],market,c,self.journal,allowed)
                            message=f"Demo order confirmed: {signal['action']} #{result['order']} | {result['volume']} lots"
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
            if message:
                try: self.notify(message)
                except Exception: pass
            return signal
        finally: self.analysis_lock.release()
    def run(self):
        while not self.stop_event.is_set():
            if self.status()[0]:
                try:
                    self.analyze(automatic=True)
                except Exception as exc:
                    self.journal.add("WARN",safe_text(str(exc),limit=300))
                    if not self.bridge.connected:
                        self.set_enabled(False)
            try: delay=max(30,min(3600,int(self.settings.snapshot()["interval"])))
            except (TypeError, ValueError): delay=60
            self.stop_event.wait(delay)
    def emergency(self):
        self.set_enabled(False)
        with self.execution_lock:
            outcomes=self.bridge.emergency_close()
            self.journal.add("WARN","Emergency close outcomes: "+str(outcomes))
            return outcomes
    def close(self):
        self.set_enabled(False)
        self.stop_event.set()
