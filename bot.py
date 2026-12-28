"""Owner-only Telegram remote monitor, run locally with the Windows dashboard."""
import threading, time
from ai_engine import request_json, SCHOOLS

def keyboard(rows):
    return {"inline_keyboard":[[{"text":label,"callback_data":key} for label,key in row] for row in rows]}

MAIN=keyboard([[("👑 رادار سكالبينغ الذهب","menu_gold")],
               [("🧪 مختبر الاستراتيجيات المخصصة","menu_backtest")],
               [("🛡️ إدارة المخاطر والأمان","menu_risk")],
               [("📊 الإحصائيات والتحليل","menu_stats")],
               [("⚙️ ربط حساب MT5","menu_mt5")],
               [("🔍 تشخيص النظام","health")]])
BACK=keyboard([[("🔙 القائمة الرئيسية","main_menu")]])
GOLD=keyboard([[("ICT","school:ICT"),("SMC","school:SMC")],
               [("Wyckoff","school:Wyckoff"),("VSA","school:VSA")],
               [("Classic","school:Classic"),("AI Trade","school:AI_Autonomous")],
               [("تحليل الآن","analyze"),("إيقاف التداول","stop")],[("🔙 رجوع","main_menu")]])

class Telegram:
    def __init__(self, settings, controller, journal):
        self.settings,self.controller,self.journal=settings,controller,journal
        self.stop_event=threading.Event()
        self.running=False
        self.thread=None
        self.state="غير مشغّل"
        self.wait_custom=False
        self.token=""
        self.owner=0
        self.session_lock=threading.RLock()
    def call(self, method, data=None, timeout=15):
        if not self.token: raise RuntimeError("Telegram token missing")
        res=request_json("https://api.telegram.org/bot"+self.token+"/"+method,data or {},timeout=timeout)
        if not res.get("ok"): raise RuntimeError("Telegram request rejected")
        return res.get("result")
    def start(self):
        with self.session_lock:
            if self.thread and self.thread.is_alive(): raise RuntimeError("Telegram already running or stopping.")
            c=self.settings.snapshot()
            if not str(c.get("owner_id","")).isdigit() or int(c["owner_id"])<=0 or not c.get("telegram_token"):
                raise RuntimeError("Set Telegram token and numeric owner ID.")
            self.token,self.owner=c["telegram_token"],int(c["owner_id"])
            self.stop_event.clear()
            self.thread=threading.Thread(target=self.run,daemon=True)
            self.thread.start()
    def stop(self): self.stop_event.set()
    def send(self, message, markup=None):
        data={"chat_id":self.owner,"text":str(message)[:3900]}
        if markup: data["reply_markup"]=markup
        return self.call("sendMessage",data)
    def notify(self,message):
        if self.running: self.send(message)
    def run(self):
        self.state="جاري الاتصال"
        try:
            self.call("getMe")
            self.running=True
            self.state="متصل"
            offset=None
            # Discard stale updates; never execute old commands at startup.
            previous=self.call("getUpdates",{"offset":-1,"timeout":0})
            if previous: offset=previous[-1]["update_id"]+1
            while not self.stop_event.is_set():
                request={"timeout":15,"allowed_updates":["message","callback_query"]}
                if offset is not None: request["offset"]=offset
                try:
                    updates=self.call("getUpdates",request,timeout=22)
                    self.state="متصل"
                    for u in updates:
                        offset=u["update_id"]+1
                        if self.stop_event.is_set(): break
                        try: self.handle(u)
                        except Exception as exc:
                            self.journal.add("WARN","Telegram handler: "+type(exc).__name__)
                except Exception as exc:
                    code=getattr(exc,"code",None)
                    self.state="خطأ اتصال"+(f" ({code})" if code else "")
                    self.journal.add("WARN","Telegram polling failed: "+str(code or type(exc).__name__))
                    if code in (401,409): break
                    self.stop_event.wait(5)
        except Exception as exc:
            self.state="فشل الاتصال"
            self.journal.add("WARN","Telegram start: "+str(getattr(exc,"code",type(exc).__name__)))
        finally:
            self.running=False
            if self.stop_event.is_set(): self.state="متوقف"
    def authorized(self, item, message):
        return item.get("from",{}).get("id")==self.owner and message.get("chat",{}).get("id")==self.owner and message.get("chat",{}).get("type")=="private"
    def handle(self, update):
        if "callback_query" in update:
            cb=update["callback_query"]; msg=cb.get("message",{})
            if not self.authorized(cb,msg): return
            self.call("answerCallbackQuery",{"callback_query_id":cb["id"]})
            self.dispatch(cb.get("data",""))
        elif "message" in update:
            msg=update["message"]
            if not self.authorized(msg,msg): return
            text=msg.get("text","")
            if text=="/start":
                self.wait_custom=False
                self.send("👑 لوحة تحكم بوت الذهب الذكي\nExness Standard · XAUUSDm",MAIN)
            elif self.wait_custom and text:
                self.wait_custom=False
                self.send("جاري تقييم الاستراتيجية على بيانات فعلية... لا يعد هذا اختباراً تاريخياً.")
                try:
                    result=self.controller.analyze(custom=text)
                    self.send("نتيجة التحليل: "+result["action"]+"\n"+result["reason"],BACK)
                except Exception as exc: self.send("تعذر التحليل: "+str(exc),BACK)
    def dispatch(self, action):
        c=self.settings.snapshot(); enabled,signal=self.controller.status()
        if action=="main_menu":
            self.wait_custom=False; self.send("👑 لوحة تحكم بوت الذهب الذكي",MAIN)
        elif action=="menu_gold":
            self.send(f"الاستراتيجية: {c['school']}\nالتداول التجريبي: {'نشط' if enabled else 'متوقف'}\nآخر تحليل: {signal['action']}\n{signal['reason']}",GOLD)
        elif action.startswith("school:") and action[7:] in SCHOOLS:
            c["school"]=action[7:]; self.settings.save({"school":c["school"]}); self.send("تم اختيار "+c["school"],GOLD)
        elif action=="analyze":
            try:
                result=self.controller.analyze()
                self.send(result["action"]+" | "+result["reason"],GOLD)
            except Exception as exc: self.send("تعذر التحليل: "+str(exc),GOLD)
        elif action=="stop": self.controller.set_enabled(False); self.send("تم إيقاف فتح الصفقات الجديدة.",BACK)
        elif action=="menu_risk":
            self.send(f"حد المخاطرة: {c['risk_budget']} USD\nحد الخسارة: {c['max_daily_loss']} USD\nالحد الأقصى للوت: {c['max_lot']}\nتعديل القيم والتشغيل حصراً من برنامج ويندوز.",keyboard([[("🚨 إغلاق صفقات البوت التجريبية","emergency_confirm")],[("🔙 رجوع","main_menu")]]))
        elif action=="emergency_confirm":
            self.send("إغلاق صفقات البوت التجريبية فقط؟",keyboard([[("تأكيد","emergency"),("إلغاء","main_menu")]]))
        elif action=="emergency":
            try:
                results=self.controller.emergency(); self.send("نتيجة طلب الإغلاق: "+str(results)+"\nراجع MT5 للتحقق.",BACK)
            except Exception as exc: self.send("تم إيقاف التداول. الإغلاق غير مؤكد: "+str(exc),BACK)
        elif action in ("menu_stats","menu_mt5","health"):
            try:
                s=self.controller.bridge.snapshot(); p=self.controller.bridge.daily_pnl()
                self.send(f"MT5 متصل | {'Demo' if s['demo'] else 'Live (قراءة فقط)'}\nServer: {s['server']}\nBalance: {s['balance']:.2f} {s['currency']}\nEquity: {s['equity']:.2f}\nGold positions: {s['positions']}\nBot net today (UTC): {p['net']:.2f}\nDeals closed: {p['closed_deals']}\nAI: {signal['action']}\nلا ترسل بيانات الدخول هنا.",BACK)
            except Exception as exc: self.send("MT5 غير جاهز: "+str(exc),BACK)
        elif action=="menu_backtest":
            self.wait_custom=True; self.send("أرسل وصف الاستراتيجية لتقييمها على أحدث بيانات حقيقية. هذه الوظيفة لا تنفذ الصفقات وليست اختباراً تاريخياً.",BACK)

if __name__=="__main__":
    print("Gold AI Bridge now runs locally on Windows. Run desktop.py. Do not start a second Telegram poller.")
