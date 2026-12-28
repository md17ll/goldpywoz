"""Owner-only, single-panel Telegram UI for the local Gold AI Bridge."""
import threading, time, json, urllib.error, math, re, hashlib
from ai_engine import request_json, SCHOOLS, safe_text
from diagnostics import system_report, report_text, key_summary, model_summary
from risk_manager import risk_config_valid
from strategies import CATALOG, requires_ai

def keyboard(rows):
    return {"inline_keyboard":[[{"text":label,"callback_data":key} for label,key in row] for row in rows]}

BACK_ROW=[("↩️ رجوع","main_menu")]
MAIN=keyboard([[("▶️ التحكم بالتداول","menu_gold")],
               [("⚙️ الاستراتيجيات","menu_strategies")],
               [("🛡️ إدارة المخاطر والأمان","menu_risk")],
               [("📊 الإحصائيات","menu_stats"),("📋 الصفقات","menu_positions")],
               [("⚙️ حساب MT5","menu_mt5")],
               [("🔍 تشخيص النظام","health"),("🧠 OpenRouter","menu_ai")]])
RISK_FIELDS={
    "risk_budget":("المخاطرة لكل صفقة",0.0,100000.0),
    "max_daily_loss":("حد الخسارة اليومية",0.0,100000.0),
    "daily_profit_limit":("حد الربح اليومي (0 = إلغاء)",0.0,100000.0),
    "max_lot":("الحد الأقصى للوت",0.000001,100.0),
    "max_spread":("أقصى سبريد بوحدة السعر",0.000001,100.0),
    "interval":("فترة فحص الفرص (ثانية)",30.0,3600.0),
    "max_daily_trades":("حد مرات الدخول يومياً (0 = إلغاء)",0.0,1000.0),
    "cooldown_seconds":("تهدئة بعد الدخول (ثانية)",0.0,3600.0),
}

class TelegramAPIError(RuntimeError):
    def __init__(self,code,description):
        self.code=code;self.description=description
        super().__init__(description or f"Telegram HTTP {code}")

def allowed_actions(markup):
    return {b["callback_data"] for row in markup.get("inline_keyboard",[]) for b in row}

class Telegram:
    def __init__(self,settings,controller,journal):
        self.settings,self.controller,self.journal=settings,controller,journal
        self.stop_event=threading.Event()
        self.running=False; self.thread=None;self.state="غير مشغّل"
        self.token="";self.owner=0
        self.session_lock=threading.RLock()
        self.panel_lock=threading.RLock()
        self.panel_id=None;self.panel_identity=None;self.revision=0;self.allowed=set();self.input_state=None
        self.worker_lock=threading.Lock();self.worker_busy=False
    def _safe(self,value,limit=3900):
        cfg=self.settings.snapshot()
        return safe_text(value,(self.token,cfg.get("openrouter_key",""),cfg.get("telegram_token","")),limit=limit)
    def call(self,method,data=None,timeout=15):
        if not self.token: raise RuntimeError("Telegram token missing")
        try:
            res=request_json("https://api.telegram.org/bot"+self.token+"/"+method,data or {},timeout=timeout)
        except urllib.error.HTTPError as exc:
            code=exc.code
            try:
                raw=json.loads(exc.read(8192));description=self._safe(raw.get("description",""),250)
            except Exception: description=f"Telegram HTTP {code}"
            finally:
                try: exc.close()
                except Exception: pass
            raise TelegramAPIError(code,description) from None
        if not isinstance(res,dict) or not res.get("ok"):
            code=res.get("error_code") if isinstance(res,dict) else None
            desc=res.get("description") if isinstance(res,dict) else None
            raise TelegramAPIError(code,self._safe(desc or "Telegram request rejected",250))
        return res.get("result")
    def start(self):
        with self.session_lock:
            if self.thread and self.thread.is_alive(): raise RuntimeError("Telegram already running or stopping.")
            c=self.settings.snapshot()
            if not str(c.get("owner_id","")).isdigit() or int(c["owner_id"])<=0 or not c.get("telegram_token"):
                raise RuntimeError("Set Telegram token and numeric owner ID.")
            # Keep the active panel when restarting polling in the same process, but
            # never reuse it across a different owner or bot token.
            if self.token!=c["telegram_token"] or self.owner!=int(c["owner_id"]):
                with self.panel_lock:
                    self.panel_identity=hashlib.sha256(c["telegram_token"].encode()).hexdigest()+":"+str(c["owner_id"])
                    self.panel_id=self.journal.get_panel(self.panel_identity);self.revision+=1;self.allowed=set();self.input_state=None
            self.token,self.owner=c["telegram_token"],int(c["owner_id"])
            self.stop_event.clear()
            self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def stop(self):
        self.stop_event.set()
        with self.panel_lock:
            self.revision+=1;self.input_state=None
    def send(self,message,markup=None):
        data={"chat_id":self.owner,"text":str(message)[:3900]}
        if markup: data["reply_markup"]=markup
        return self.call("sendMessage",data)
    def notify(self,message):
        # Actual trade alerts are events, not menu presses, and stay separate.
        if self.running: self.send("🔔 "+self._safe(message,1500))
    def render(self,text,markup,expected=None,input_state=None):
        """Edit the active panel; send only when no panel exists or it was deleted."""
        with self.panel_lock:
            if expected is not None and (expected!=self.revision or self.stop_event.is_set()):
                return None
            data={"chat_id":self.owner,"text":str(text)[:3900],"reply_markup":markup}
            if self.panel_id is not None:
                try:
                    self.call("editMessageText",{**data,"message_id":self.panel_id})
                except TelegramAPIError as exc:
                    desc=exc.description.lower()
                    if exc.code==400 and "message is not modified" in desc:
                        pass
                    elif exc.code==400 and any(x in desc for x in ("message to edit not found","message can't be edited","message cannot be edited","message_id_invalid")):
                        self.panel_id=None
                    else: raise
            if self.panel_id is None:
                msg=self.call("sendMessage",data)
                if not isinstance(msg,dict) or not isinstance(msg.get("message_id"),int): raise RuntimeError("Invalid Telegram message ID")
                self.panel_id=msg["message_id"]
                if self.panel_identity: self.journal.save_panel(self.panel_identity,self.panel_id)
            self.revision+=1
            self.allowed=allowed_actions(markup)
            self.input_state=input_state
            return self.revision
    def run(self):
        self.state="جاري الاتصال"
        try:
            self.call("getMe")
            self.running=True;self.state="متصل"
            offset=None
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
                            self.journal.add("WARN","Telegram handler: "+self._safe(type(exc).__name__+": "+str(exc),220))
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
    def authorized(self,item,message):
        return item.get("from",{}).get("id")==self.owner and message.get("chat",{}).get("id")==self.owner and message.get("chat",{}).get("type")=="private"
    def answer(self,cb,notice=None):
        data={"callback_query_id":cb["id"]}
        if notice: data["text"]=notice
        try: self.call("answerCallbackQuery",data,timeout=5)
        except Exception: pass
    def handle(self,update):
        if "callback_query" in update:
            cb=update["callback_query"];msg=cb.get("message",{})
            if not self.authorized(cb,msg): return
            action=cb.get("data","")
            with self.panel_lock:
                valid=msg.get("message_id")==self.panel_id and action in self.allowed
            self.answer(cb,None if valid else "هذه لوحة قديمة. أرسل /start أو استخدم اللوحة الحالية.")
            if valid: self.dispatch(action)
        elif "message" in update:
            msg=update["message"]
            if not self.authorized(msg,msg): return
            text=msg.get("text","")
            if not isinstance(text,str) or not text.strip(): return
            text=text.strip()
            if text.strip().split()[0].split("@")[0]=="/start": self.main()
            elif text=="/cancel": self.main()
            else:
                with self.panel_lock: state=self.input_state
                if state: self.handle_input(state,text.strip())
    def main(self):
        enabled,_=self.controller.status()
        return self.render("👑 لوحة تحكم بوت الذهب الذكي\nExness Standard · XAUUSDm\n\nالتداول: "+("Demo نشط" if enabled else "متوقف"),MAIN)
    def gold_keys(self):
        return keyboard([[("▶ تشغيل Demo","start_confirm"),("⏹ إيقاف التداول","stop")],
                         [("⚙️ الاستراتيجيات","menu_strategies"),("🔄 تحديث","menu_gold")],
                         [("📋 الصفقات","menu_positions"),("🧠 OpenRouter","menu_ai")],BACK_ROW])
    def strategy_keys(self):
        selected=self.settings.snapshot()["school"]
        buttons=[(("✓ " if k==selected else "")+data[0], "school:"+k) for k,data in CATALOG.items()]
        return keyboard([buttons[i:i+2] for i in range(0,len(buttons),2)]+[[("↩️ رجوع للتداول","menu_gold")],BACK_ROW])
    def strategies(self,notice=""):
        selected=self.settings.snapshot()["school"]
        title,desc,mode=CATALOG.get(selected,CATALOG["ICT"])
        return self.render(f"⚙️ الاستراتيجيات\n\nالمحدد: {title}\n{desc}\nالمحرك: {mode}\n\nأي تغيير يوقف التداول حتى تأكيد التشغيل من جديد."+("\n\n"+notice if notice else ""),self.strategy_keys())
    def gold(self,notice=""):
        c=self.settings.snapshot();enabled,s=self.controller.status()
        title,desc,mode=CATALOG.get(c["school"],CATALOG["ICT"])
        text=f"👑 التداول الآلي | XAUUSDm\n\nالاستراتيجية: {title}\nالمحرك: {mode}\nالتداول: {'Demo نشط' if enabled else 'متوقف'}\n\nآخر قرار: {s['action']}\n{self._safe(s['reason'],1200)}"
        if requires_ai(c["school"]): text+="\nالنموذج: "+c["model"]
        if notice: text+="\n\n"+notice
        return self.render(text,self.gold_keys())
    def ai_keys(self):
        return keyboard([[("🔐 فحص المفتاح (بدون تحليل)","ai_key")],
                         [("🧪 اختبار النموذج","ai_test_confirm")],
                         [("مجاني","model:free"),("تلقائي (قد يكون مدفوعاً)","model:auto")],
                         [("✏ نموذج مخصص","model_custom")],[("↩️ رادار الذهب","menu_gold")],BACK_ROW])
    def ai_page(self,notice=""):
        c=self.settings.snapshot()
        return self.render("🧠 OpenRouter\n\nالنموذج: "+c["model"]+"\nالمفتاح: "+("مضبوط محلياً" if c.get("openrouter_key") else "غير مضبوط")+"\n\nفحص المفتاح لا يرسل تحليلاً. اختبار النموذج يرسل طلباً قصيراً قد يستهلك الرصيد.\nالنموذج المجاني يخضع للحدود وتوفر المزود."+("\n\n"+notice if notice else ""),self.ai_keys())
    def health_keys(self):
        return keyboard([[("🔍 فحص كل الخدمات","health_all")],[("🧠 فحص OpenRouter","menu_ai")],[("⚙️ حالة MT5","menu_mt5")],BACK_ROW])
    def health(self,notice=""):
        return self.render("🔍 تشخيص النظام\n\nالفحص عند الطلب فقط، ولا يفتح صفقات ولا يرسل طلب تحليل للنموذج."+("\n\n"+notice if notice else ""),self.health_keys())
    def risk_keys(self):
        return keyboard([[("المخاطرة / صفقة","risk:risk_budget"),("حد الخسارة","risk:max_daily_loss")],
            [("حد الربح","risk:daily_profit_limit"),("أقصى لوت","risk:max_lot")],
            [("أقصى سبريد","risk:max_spread"),("فترة الفحص","risk:interval")],
            [("حد الدخول اليومي","risk:max_daily_trades"),("فترة التهدئة","risk:cooldown_seconds")],
            [("⏹ إيقاف التداول","stop"),("🚨 إغلاق طوارئ Demo","emergency_confirm")],BACK_ROW])
    def risk_page(self,notice=""):
        c=self.settings.snapshot()
        return self.render(f"🛡️ إدارة المخاطر (Demo فقط)\n\nالمخاطرة: {c['risk_budget']} USD\nحد الخسارة: {c['max_daily_loss']} USD\nحد الربح: {c['daily_profit_limit']} USD\nأقصى لوت: {c['max_lot']}\nأقصى سبريد: {c['max_spread']}\nالفاصل: {c['interval']} ثانية\nحد الدخول: {c.get('max_daily_trades',0)}\nالتهدئة: {c.get('cooldown_seconds',60)} ثانية\n\nالحالة: {'مضبوطة' if risk_config_valid(c) else 'تحتاج ضبط الحدود'}\nأي تعديل يوقف فتح صفقات جديدة."+("\n\n"+notice if notice else ""),self.risk_keys())
    def _long(self,title,markup,work,format_result,final_markup=None,parallel=False,important=False):
        if not parallel:
            with self.worker_lock:
                if self.worker_busy:
                    self.render("⏳ يوجد فحص أو تحليل قيد التنفيذ. انتظر قليلاً.",markup)
                    return
                self.worker_busy=True
        try:
            revision=self.render(title,markup)
        except Exception:
            if not parallel:
                with self.worker_lock: self.worker_busy=False
            raise
        def job():
            try:
                result=work()
                text=format_result(result)
            except Exception as exc: text="❌ "+self._safe(str(exc),800)
            finally:
                if not parallel:
                    with self.worker_lock: self.worker_busy=False
            try:
                applied=self.render(text,final_markup or markup,expected=revision)
                if applied is None and important: self.notify(text)
            except Exception as exc:
                self.journal.add("WARN","Telegram panel result: "+self._safe(str(exc),200))
                if important:
                    try:self.notify(text)
                    except Exception:pass
        threading.Thread(target=job,daemon=True).start()
    def dispatch(self,action):
        c=self.settings.snapshot()
        if action=="main_menu": self.main()
        elif action=="menu_gold": self.gold()
        elif action=="menu_strategies": self.strategies()
        elif action.startswith("school:") and action[7:] in CATALOG:
            self.controller.configure({"school":action[7:]});self.strategies("تم اختيار الاستراتيجية. التداول متوقف حتى تبدأه مجدداً.")
        elif action=="stop": self.controller.set_enabled(False);self.gold("تم إيقاف إرسال أوامر جديدة. الصفقات القائمة تبقى مفتوحة.")
        elif action=="start_confirm":
            if not c.get("remote_demo_enabled"):
                self.gold("التشغيل عن بُعد غير مفعّل. فعّله اختيارياً من إعدادات المخاطر على ويندوز أو شغّل Demo من البرنامج.")
            else:
                self.render("▶ تشغيل التداول الآلي التجريبي؟\nسيعمل فقط على حساب Demo مع حدود المخاطر. لا يمكن تنفيذ حساب حقيقي.",keyboard([[("تأكيد تشغيل Demo","start_demo")],[("↩️ رجوع","menu_gold")]]))
        elif action=="start_demo":
            try:
                if not self.settings.snapshot().get("remote_demo_enabled"): raise RuntimeError("التشغيل عن بُعد غير مفعّل.")
                self.controller.set_enabled(True,remote=True);self.gold("بدأ التداول التجريبي فقط.")
            except Exception as exc: self.gold("لم يبدأ التداول: "+self._safe(str(exc),500))
        elif action=="menu_ai": self.ai_page()
        elif action=="ai_key":
            self._long("⏳ فحص المفتاح بدون طلب تحليل...",keyboard([[("↩️ رجوع","menu_ai")]]),
                lambda:self.controller.ai.key_status(self.settings.snapshot()),lambda r:("✅ " if r.get("ok") else "❌ ")+key_summary(r),self.ai_keys())
        elif action=="ai_test_confirm":
            self.render("🧪 اختبار النموذج\nطلب قصير فقط، قد يستهلك الرصيد أو حصة النموذج المجاني. لا يحتوي بيانات حساب أو أوامر تداول.",keyboard([[("إجراء الاختبار","ai_test")],[("↩️ رجوع","menu_ai")]]))
        elif action=="ai_test":
            self._long("⏳ اختبار استجابة النموذج...",keyboard([[("↩️ رجوع","menu_ai")]]),
                lambda:self.controller.ai.test_model(self.settings.snapshot()),lambda r:("✅ " if r.get("ok") else "❌ ")+model_summary(r),self.ai_keys())
        elif action in ("model:free","model:auto"):
            self.controller.configure({"model":"openrouter/free" if action=="model:free" else "openrouter/auto"});self.ai_page("تم تغيير النموذج، وأوقفنا التداول.")
        elif action=="model_custom":
            self.render("✏ أرسل اسم النموذج كما يظهر في OpenRouter، مثال: openrouter/free.\nلا ترسل مفتاح API هنا.",keyboard([[("↩️ رجوع","menu_ai")]]),input_state=("model",None))
        elif action=="health": self.health()
        elif action=="health_all":
            def tg_check():
                data=self.call("getMe",timeout=10)
                if not isinstance(data,dict) or not data.get("is_bot"): raise RuntimeError("رد غير متوقع")
                return "المفتاح مقبول وواجهة البوت تستجيب"
            self._long("⏳ فحص خدمات البرنامج...",keyboard([[("↩️ رجوع","health")]]),
                 lambda:system_report(self.controller,telegram_check=tg_check),lambda rows:"🔍 نتيجة فحص النظام\n\n"+report_text(rows),self.health_keys())
        elif action=="menu_positions":
            def formatter(result):
                lines=["📋 صفقات البوت · XAUUSDm",f"صافي اليوم UTC: {result['daily']['net']:.2f} USD",f"دخول اليوم: {result['daily']['entries']}",""]
                if not result["positions"]: lines.append("لا توجد صفقات مفتوحة خاصة بالبوت.")
                for p in result["positions"][:10]:
                    lines.append(f"#{p['ticket']} | {p['side']} | {p['volume']} lot | P/L {p['profit']:.2f}\nSL {p['sl']:.2f} · TP {p['tp']:.2f}")
                lines.append("\nآخر عمليات الإغلاق (7 أيام):")
                for d in result["exits"][:8]: lines.append(f"#{d['ticket']} | {d['profit']:+.2f} USD")
                if not result["exits"]: lines.append("لا توجد عمليات إغلاق.")
                return "\n".join(lines)
            self._long("⏳ قراءة الصفقات من MT5...",keyboard([BACK_ROW]),self.controller.bridge.portfolio,formatter,
                       keyboard([[("🔄 تحديث","menu_positions")],[("🚨 إغلاق طوارئ Demo","emergency_confirm")],BACK_ROW]))
        elif action in ("menu_stats","menu_mt5"):
            def get_info():
                s=self.controller.bridge.snapshot();p=self.controller.bridge.daily_pnl();return s,p
            def formatter(result):
                s,p=result
                return f"{'📊 الإحصائيات' if action=='menu_stats' else '⚙️ حساب MT5'}\n\n✅ متصل | {'Demo' if s['demo'] else 'Live (قراءة فقط)'}\nالسيرفر: {s['server']}\nالرصيد: {s['balance']:.2f} {s['currency']}\nالسيولة: {s['equity']:.2f}\nصفقات الذهب المفتوحة: {s['positions']}\nصافي صفقات البوت اليوم UTC: {p['net']:.2f}\nصفقات الإغلاق المسجلة: {p['closed_deals']}\nصلاحية Algo: {'نعم' if s['trade_allowed'] else 'لا'}"
            markup=keyboard([[("🔄 تحديث",action)],BACK_ROW])
            self._long("⏳ قراءة بيانات الحساب...",keyboard([BACK_ROW]),get_info,formatter,markup)
        elif action=="menu_risk": self.risk_page()
        elif action.startswith("risk:") and action[5:] in RISK_FIELDS:
            key=action[5:];label,minimum,maximum=RISK_FIELDS[key]
            self.render(f"✏ {label}\nالقيمة الحالية: {c[key]}\nأرسل الرقم الجديد.",keyboard([[("↩️ رجوع","menu_risk")]]),input_state=("risk",key))
        elif action=="emergency_confirm":
            self.render("🚨 إيقاف التداول وإغلاق صفقات البوت التجريبية فقط؟\nلا تغلق هذه العملية الصفقات اليدوية أو الحقيقية.",keyboard([[("تأكيد الإغلاق","emergency")],[("↩️ رجوع","menu_risk")]]))
        elif action=="emergency":
            self.controller.set_enabled(False)
            def formatter(results):
                if not results: return "تم إيقاف التداول. لا توجد صفقات Demo خاصة بالبوت للإغلاق."
                return "نتائج طلبات الإغلاق:\n"+"\n".join(f"{ticket}: {'مؤكد' if ok else 'غير مؤكد'}" for ticket,ok in results)+"\nراجع MT5."
            self._long("⏳ جاري إغلاق صفقات البوت فقط...",keyboard([[("↩️ رجوع","menu_risk")]]),self.controller.emergency,formatter,self.risk_keys(),parallel=True,important=True)
    def handle_input(self,state,text):
        kind,key=state
        if kind=="model":
            if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._/-]{1,149}(?::[a-zA-Z0-9._-]+)?",text) or text.startswith("sk-or-") or "/" not in text:
                self.render("اسم النموذج غير صالح. أرسل معرفاً مثل openrouter/free، وليس المفتاح.",keyboard([[("↩️ رجوع","menu_ai")]]),input_state=state);return
            self.controller.configure({"model":text});self.ai_page("تم الحفظ. التداول متوقف.")
        elif kind=="risk" and key in RISK_FIELDS:
            label,minimum,maximum=RISK_FIELDS[key]
            digits=str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫","01234567890123456789.")
            try:
                value=float(text.translate(digits).replace(",","."))
                if not math.isfinite(value) or not minimum<=value<=maximum or (key in ("interval","max_daily_trades","cooldown_seconds") and int(value)!=value):raise ValueError()
                if key in ("interval","max_daily_trades","cooldown_seconds"):value=int(value)
                c=self.settings.snapshot();c[key]=value
                if c["risk_budget"]>0 and c["max_daily_loss"]>0 and c["risk_budget"]>c["max_daily_loss"]:raise ValueError()
            except ValueError:
                self.render("القيمة غير صالحة أو المخاطرة تتجاوز حد الخسارة. أرسل رقماً صحيحاً.",keyboard([[("↩️ رجوع","menu_risk")]]),input_state=state);return
            self.controller.configure({key:value});self.risk_page("تم حفظ "+label+". التداول متوقف.")

if __name__=="__main__":
    print("Gold AI Bridge runs locally on Windows. Run desktop.py. Do not start a second Telegram poller.")
