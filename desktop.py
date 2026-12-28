"""Gold AI Bridge | Desktop dashboard. Python 3.11+ / Windows x64."""
import os, sys, threading, queue, time, datetime, json, tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog
from settings import Settings, ROOT
from journal import Journal
from ai_engine import AIEngine, SCHOOLS, request_json
from mt5_connector import GoldMT5Connector, SYMBOL, BridgeError
from controller import Controller
from bot import Telegram
from risk_manager import positive
import webbrowser

VERSION="1.0.1"
TR={'Overview': 'الرئيسية', 'Account': 'حساب التداول', 'Services': 'الخدمات والربط', 'Risk & strategy': 'المخاطر والاستراتيجية', 'Diagnostics': 'فحص حالة النظام', 'Activity': 'سجل النشاط', 'Balance': 'الرصيد', 'Equity': 'السيولة', 'Gold bid / ask': 'أسعار بيع / شراء الذهب', 'Open positions': 'الصفقات المفتوحة', 'System status': 'حالة النظام', 'AI engine': 'الذكاء الاصطناعي', 'Execution': 'التداول', 'Latest AI analysis': 'آخر تحليل ذكي', 'Analyze now': 'تحليل الآن', 'Start demo': 'تشغيل تجريبي', 'Stop': 'إيقاف', 'Emergency close': 'إغلاق طارئ', 'Connect to MetaTrader 5': 'ربط حساب MetaTrader 5', 'Trading login (optional for auto-detect)': 'رقم حساب التداول (اختياري للاكتشاف التلقائي)', 'Trading server (exact name in Exness)': 'اسم سيرفر Exness', 'Trading password (not saved or sent to Telegram)': 'كلمة مرور التداول (لا تحفظ خارج MT5)', 'MT5 executable path (optional)': 'مسار منصة MT5 (اختياري)', 'Browse terminal…': 'اختيار ملف المنصة', 'Auto-detect': 'اكتشاف تلقائي', 'Connect account': 'ربط الحساب', 'Disconnect': 'فصل الحساب', 'Secure service configuration': 'إعدادات الربط الآمنة', 'Telegram bot token': 'توكن بوت تيليغرام', 'Telegram owner numeric ID': 'معرّف تيليغرام الخاص بك', 'OpenRouter API key': 'مفتاح OpenRouter', 'OpenRouter model ID': 'اسم نموذج الذكاء الاصطناعي', 'Save encrypted settings': 'حفظ مشفّر', 'Start Telegram': 'تشغيل البوت', 'Stop Telegram': 'إيقاف البوت', 'Demo risk controls': 'إدارة مخاطر الحساب التجريبي', 'Strategy': 'الاستراتيجية', 'Risk per trade (USD)': 'المخاطرة لكل صفقة (دولار)', 'Daily loss limit (USD)': 'حد الخسارة اليومية (دولار)', 'Daily profit limit (0 = off)': 'حد الربح اليومي (0 = إلغاء)', 'Maximum lot': 'الحد الأقصى للوت', 'Maximum spread (price units)': 'أقصى سبريد (بوحدة السعر)', 'Analysis interval (seconds)': 'فترة التحليل (ثانية)', 'Save risk settings': 'حفظ إعدادات المخاطر', 'Full system diagnostics': 'فحص شامل للنظام', 'Run diagnostics': 'بدء الفحص', 'Reconnect MT5': 'إعادة ربط MT5', 'Local event journal': 'سجل الأحداث المحلي', 'Refresh': 'تحديث', 'DEMO EXECUTION ONLY': 'تنفيذ تجريبي فقط', 'Live accounts: read-only': 'الحساب الحقيقي: قراءة فقط'}
BG="#11141a"; PANEL="#1b2029"; CARD="#222935"; GOLD="#e3b969"
TEXT="#f2f3f5"; MUTED="#a2adbd"; GREEN="#63dbab"; RED="#ff8d8d"; BLUE="#9fbfea"

class App:
    def __init__(self, root):
        self.root=root; self.settings=Settings(); self.journal=Journal()
        self.bridge=GoldMT5Connector(); self.ai=AIEngine()
        self.controller=Controller(self.bridge,self.settings,self.journal,self.ai)
        self.telegram=Telegram(self.settings,self.controller,self.journal)
        self.controller.notify=self.telegram.notify
        self.events=queue.Queue(); self.busy=False; self.closed=False; self.pending=False
        self.status_data={}; self.last_update=0; self.page="Overview"; self.vars={}
        self.root.title("Gold AI Bridge — Exness Standard"); self.root.geometry("1130x730"); self.root.minsize(890,650)
        self.root.configure(bg=BG); self.root.protocol("WM_DELETE_WINDOW",self.close)
        self.style=ttk.Style(); self.style.theme_use("clam")
        self.style.configure("TCombobox",fieldbackground=CARD,background=CARD,foreground=TEXT,arrowcolor=GOLD)
        self.style.map("TCombobox",fieldbackground=[("readonly",CARD)],foreground=[("readonly",TEXT)])
        self.shell(); self.show("Overview")
        threading.Thread(target=self.controller.run,daemon=True).start()
        self.root.after(150,self.pump); self.root.after(1000,self.refresh)
        if self.settings.warning: self.toast(self.settings.warning,RED)
    def label(self,parent,text="",size=11,color=TEXT,bold=False,**kw):
        return tk.Label(parent,text=TR.get(text,text),font=("Segoe UI",size,"bold" if bold else "normal"),fg=color,bg=parent.cget("bg"),**kw)
    def button(self,parent,text,command,kind="normal"):
        bg={"normal":CARD,"gold":GOLD,"danger":"#592e35","green":"#17503c"}.get(kind,CARD)
        fg=BG if kind=="gold" else TEXT
        b=tk.Button(parent,text=TR.get(text,text),command=command,relief="flat",bd=0,bg=bg,fg=fg,activebackground="#38404d",activeforeground=TEXT,font=("Segoe UI",10,"bold"),padx=14,pady=10,cursor="hand2")
        return b
    def shell(self):
        self.side=tk.Frame(self.root,bg=PANEL,width=235); self.side.pack(side="left",fill="y"); self.side.pack_propagate(False)
        self.label(self.side,"◆  GOLD AI",18,GOLD,True).pack(anchor="w",padx=20,pady=(28,0))
        self.label(self.side,"BRIDGE   /   EXNESS",9,MUTED,True).pack(anchor="w",padx=23,pady=(0,30))
        self.nav={}
        for name in ("Overview","Account","Services","Risk & strategy","Diagnostics","Activity"):
            b=self.button(self.side,name,lambda p=name:self.show(p)); b.configure(anchor="w")
            b.pack(fill="x",padx=12,pady=3); self.nav[name]=b
        tk.Frame(self.side,bg=PANEL).pack(fill="both",expand=True)
        self.label(self.side,"DEMO EXECUTION ONLY",9,GOLD,True).pack(anchor="w",padx=18)
        self.label(self.side,"Live accounts: read-only",9,MUTED).pack(anchor="w",padx=18,pady=(4,0))
        self.label(self.side,"v"+VERSION,9,MUTED).pack(anchor="w",padx=18,pady=(15,20))
        self.main=tk.Frame(self.root,bg=BG); self.main.pack(side="left",fill="both",expand=True)
        self.head=tk.Frame(self.main,bg=BG); self.head.pack(fill="x",padx=25,pady=(23,12))
        self.heading=self.label(self.head,"",21,TEXT,True); self.heading.pack(side="left")
        self.connection=self.label(self.head,"● Offline",10,RED,True); self.connection.pack(side="right")
        self.banner=self.label(self.main,"Ready",10,MUTED,anchor="w",wraplength=740,justify="left"); self.banner.pack(fill="x",padx=25,pady=(0,8))
        self.body=tk.Frame(self.main,bg=BG); self.body.pack(fill="both",expand=True,padx=25,pady=(0,20))
    def toast(self,message,color=MUTED): self.banner.config(text=str(message)[:350],fg=color)
    def box(self,parent,title=None):
        frame=tk.Frame(parent,bg=PANEL,padx=16,pady=15)
        if title: self.label(frame,title,12,GOLD,True).pack(anchor="w",pady=(0,10))
        return frame
    def field(self,parent,label,key,value="",secret=False):
        self.label(parent,label,10,MUTED).pack(anchor="w",pady=(8,4))
        v=tk.StringVar(value=str(value)); self.vars[key]=v
        e=tk.Entry(parent,textvariable=v,show="•" if secret else "",bg=CARD,fg=TEXT,insertbackground=TEXT,relief="flat",font=("Segoe UI",11))
        e.pack(fill="x",ipady=7); return e
    def show(self,page):
        self.page=page; self.vars={}
        for w in self.body.winfo_children(): w.destroy()
        for name,b in self.nav.items(): b.configure(bg="#343c48" if name==page else CARD,fg=GOLD if name==page else TEXT)
        self.heading.config(text=TR.get(page,page))
        getattr(self,"view_"+page.lower().replace(" & ","_").replace(" ","_"))()
    def view_overview(self):
        tiles=tk.Frame(self.body,bg=BG); tiles.pack(fill="x")
        for i,k in enumerate(("Balance","Equity","Gold bid / ask","Open positions")):
            tiles.grid_columnconfigure(i,weight=1,uniform="tile")
            tile=self.box(tiles); tile.grid(row=0,column=i,sticky="nsew",padx=(0,7) if i<3 else 0)
            self.label(tile,k,9,MUTED).pack(anchor="w")
            val=self.label(tile,"—",15,GOLD,True); val.pack(anchor="w",pady=(6,0))
            setattr(self,"metric_"+str(i),val)
        inner=self.box(self.body,"System status"); inner.pack(fill="x",pady=(13,0))
        self.status_labels={}
        for title in ("MT5 / Exness","Telegram","AI engine","Execution"):
            row=tk.Frame(inner,bg=PANEL); row.pack(fill="x",pady=4)
            self.label(row,title,11).pack(side="left")
            value=self.label(row,"—",10,MUTED,True); value.pack(side="right"); self.status_labels[title]=value
        ai=self.box(self.body,"Latest AI analysis"); ai.pack(fill="both",expand=True,pady=(13,0))
        self.signal=self.label(ai,"WAIT",17,GOLD,True); self.signal.pack(anchor="w")
        self.reason=self.label(ai,"No analysis yet",10,MUTED,wraplength=650,justify="left"); self.reason.pack(anchor="w",pady=(5,0))
        controls=tk.Frame(ai,bg=PANEL); controls.pack(side="bottom",fill="x",pady=(10,0))
        self.button(controls,"Analyze now",self.analyze,"gold").pack(side="left")
        self.button(controls,"Start demo",self.start_trading,"green").pack(side="left",padx=6)
        self.button(controls,"Stop",self.stop_trading,"danger").pack(side="left")
        self.button(controls,"Emergency close",self.emergency,"danger").pack(side="right")
        self.update_view()
    def view_account(self):
        x=self.box(self.body,"Connect to MetaTrader 5"); x.pack(fill="both",expand=True)
        self.label(x,"Use the existing logged-in terminal, or enter your Exness trading account.",10,MUTED,wraplength=650,justify="left").pack(anchor="w")
        c=self.settings.snapshot()
        self.field(x,"MT5 executable path (optional)","path",c["terminal_path"])
        self.button(x,"Browse terminal…",lambda:self.browse()).pack(anchor="e",pady=(5,0))
        self.field(x,"Trading login (optional for auto-detect)","login")
        self.field(x,"Trading server (exact name in Exness)","server")
        self.field(x,"Trading password (not saved or sent to Telegram)","password",secret=True)
        ctl=tk.Frame(x,bg=PANEL); ctl.pack(fill="x",pady=14)
        self.button(ctl,"Auto-detect",lambda:self.connect(True),"gold").pack(side="left")
        self.button(ctl,"Connect account",lambda:self.connect(False),"green").pack(side="left",padx=8)
        self.button(ctl,"Disconnect",self.disconnect,"danger").pack(side="left")
        self.label(x,"The terminal must be installed. Standard gold: XAUUSDm.\nLive accounts are read-only in this release.",10,MUTED,justify="left").pack(anchor="w",pady=8)
    def browse(self):
        p=filedialog.askopenfilename(filetypes=[("Windows executable","*.exe")]); 
        if p: self.vars["path"].set(p)
    def connect(self,auto):
        path=self.vars["path"].get().strip()
        login=self.vars["login"].get().strip(); password=self.vars["password"].get(); server=self.vars["server"].get().strip()
        if not auto and (not login.isdigit() or not server or not password):
            self.toast("Enter login, server and trading password.",RED); return
        self.vars["password"].set("")
        def job():
            self.controller.set_enabled(False)
            self.settings.save({"terminal_path":path})
            return self.bridge.connect(None if auto else int(login),"" if auto else password,"" if auto else server,path)
        self.task("Connecting to MT5…",job,lambda r:self.toast("Connected: "+r["server"]+" | "+("Demo" if r["demo"] else "Live read-only"),GREEN))
    def disconnect(self):
        self.task("Disconnecting…",lambda:(self.controller.set_enabled(False),self.bridge.disconnect()),lambda _:self.toast("MT5 disconnected",GOLD))
    def view_services(self):
        x=self.box(self.body,"Secure service configuration"); x.pack(fill="both",expand=True); c=self.settings.snapshot()
        self.field(x,"Telegram bot token","telegram_token",c["telegram_token"],True)
        self.field(x,"Telegram owner numeric ID","owner_id",c["owner_id"])
        self.field(x,"OpenRouter API key","openrouter_key",c["openrouter_key"],True)
        self.field(x,"OpenRouter model ID","model",c["model"])
        ctl=tk.Frame(x,bg=PANEL); ctl.pack(fill="x",pady=16)
        self.button(ctl,"Save encrypted settings",self.save_services,"gold").pack(side="left")
        self.button(ctl,"Start Telegram",self.start_telegram,"green").pack(side="left",padx=6)
        self.button(ctl,"Stop Telegram",self.telegram.stop,"danger").pack(side="left")
        self.label(x,"Only the specified owner can access the bot. Stop the old Railway instance before starting polling here.\nAPI requests may consume OpenRouter credits. Keys are encrypted with Windows DPAPI.",10,MUTED,justify="left",wraplength=640).pack(anchor="w",pady=8)
    def save_services(self):
        updates={k:self.vars[k].get().strip() for k in ("telegram_token","owner_id","openrouter_key","model")}
        if updates["owner_id"] and (not updates["owner_id"].isdigit() or int(updates["owner_id"])<=0):
            self.toast("Owner ID must be numeric.",RED); return
        if not updates["model"]: self.toast("Enter a model ID.",RED); return
        self.task("Saving…",lambda:self.settings.save(updates),lambda _:self.toast("Settings encrypted and saved",GREEN))
    def start_telegram(self):
        try: self.telegram.start(); self.toast("Telegram connecting…",GOLD)
        except Exception as exc: self.toast(str(exc),RED)
    def view_risk_strategy(self):
        x=self.box(self.body,"Demo risk controls"); x.pack(fill="both",expand=True); c=self.settings.snapshot()
        self.label(x,"Strategy",10,MUTED).pack(anchor="w")
        v=tk.StringVar(value=c["school"]); self.vars["school"]=v
        ttk.Combobox(x,textvariable=v,values=list(SCHOOLS),state="readonly").pack(fill="x",pady=(4,5))
        fields=tk.Frame(x,bg=PANEL); fields.pack(fill="x")
        for i,(l,k) in enumerate([("Risk per trade (USD)","risk_budget"),("Daily loss limit (USD)","max_daily_loss"),("Daily profit limit (0 = off)","daily_profit_limit"),("Maximum lot","max_lot"),("Maximum spread (price units)","max_spread"),("Analysis interval (seconds)","interval")]):
            fields.grid_columnconfigure(i%2,weight=1,uniform="field")
            f=tk.Frame(fields,bg=PANEL,padx=5); f.grid(row=i//2,column=i%2,sticky="ew")
            self.field(f,l,k,c[k])
        self.button(x,"Save risk settings",self.save_risk,"gold").pack(anchor="w",pady=16)
        self.label(x,"No real orders. Daily P&L uses UTC and only this bot's magic number.\nLoss limit is a pre-trade guard, not a guarantee against price gaps or slippage.",10,MUTED,justify="left",wraplength=650).pack(anchor="w")
    def save_risk(self):
        try:
            data={k:float(self.vars[k].get()) for k in ("risk_budget","max_daily_loss","daily_profit_limit","max_lot","max_spread","interval")}
            if not all(positive(data[k]) for k in ("risk_budget","max_daily_loss","max_lot","max_spread","interval")) or not 30<=data["interval"]<=3600 or data["risk_budget"]>data["max_daily_loss"] or not 0<=data["daily_profit_limit"]<1e9: raise ValueError()
            data["interval"]=int(data["interval"]); data["school"]=self.vars["school"].get()
        except ValueError: self.toast("Set valid positive limits and interval 30–3600 seconds.",RED); return
        def job():
            self.controller.set_enabled(False); self.settings.save(data)
        self.task("Saving risk controls…",job,lambda _:self.toast("Risk saved. Trading stopped until you start it again.",GREEN))
    def view_diagnostics(self):
        x=self.box(self.body,"Full system diagnostics"); x.pack(fill="both",expand=True)
        self.label(x,"Tests local storage, live terminal access, prices and configured services. No orders are placed.",10,MUTED,wraplength=630,justify="left").pack(anchor="w")
        self.diag=tk.Text(x,bg=CARD,fg=TEXT,font=("Consolas",11),bd=0,wrap="word",height=14,padx=12,pady=12); self.diag.pack(fill="both",expand=True,pady=10); self.diag.insert("end","Run the checks to see verified results."); self.diag.configure(state="disabled")
        ctl=tk.Frame(x,bg=PANEL); ctl.pack(fill="x")
        self.button(ctl,"Run diagnostics",self.diagnostics,"gold").pack(side="left")
        self.button(ctl,"Reconnect MT5",lambda:self.task("Reconnecting…",self.reconnect,lambda s:self.toast("Connected: "+s["server"],GREEN)),"green").pack(side="left",padx=6)
    def reconnect(self):
        self.controller.set_enabled(False)
        return self.bridge.connect(path=self.settings.snapshot()["terminal_path"])
    def diagnostics(self):
        def work():
            out=[]
            def check(name,fn):
                try: out.append((name,"PASS",str(fn())[:180]))
                except Exception as exc: out.append((name,"FAIL",str(exc)[:180]))
            check("Local database",lambda: "Readable; "+str(len(self.journal.recent(5)))+" recent events")
            def native_check():
                if self.bridge.api is None: raise BridgeError(self.bridge.import_error or "MT5 library unavailable")
                return str(self.bridge.api.__version__)
            check("MT5 native library",native_check)
            check("MT5 account",lambda: self.bridge.snapshot()["server"])
            check("Market data",lambda: str(self.bridge.market()["symbol"])+" active quotes")
            check("Deal history",lambda: str(self.bridge.daily_pnl()))
            c=self.settings.snapshot()
            def ai_check():
                if not c["openrouter_key"]: raise ValueError("Key not set")
                result=request_json("https://openrouter.ai/api/v1/key",headers={"Authorization":"Bearer "+c["openrouter_key"]},timeout=12)
                if "data" not in result: raise ValueError("Unexpected response")
                return "API key accepted (model inference not tested)"
            check("OpenRouter",ai_check)
            def tg_check():
                if not c["telegram_token"]: raise ValueError("Token not set")
                try: result=request_json("https://api.telegram.org/bot"+c["telegram_token"]+"/getMe",timeout=10)
                except Exception as exc: raise ValueError("Telegram request failed: "+str(getattr(exc,"code",type(exc).__name__))) from None
                if not result.get("ok"): raise ValueError("Token rejected")
                return "Token accepted; polling: "+self.telegram.state
            check("Telegram",tg_check)
            from risk_manager import risk_config_valid
            check("Risk configuration",lambda: "Configured" if risk_config_valid(c) else (_ for _ in ()).throw(ValueError("Risk limits not set")))
            return out
        def complete(rows):
            if self.page!="Diagnostics": return
            self.diag.configure(state="normal"); self.diag.delete("1.0","end")
            for name,state,detail in rows:
                self.diag.insert("end",f"[{state}] {name}\n       {detail}\n\n")
            self.diag.configure(state="disabled"); self.toast("Diagnostics complete. No trades placed.",GREEN)
        self.task("Checking system…",work,complete)
    def view_activity(self):
        x=self.box(self.body,"Local event journal"); x.pack(fill="both",expand=True)
        self.log=tk.Text(x,bg=CARD,fg=TEXT,font=("Consolas",10),bd=0,wrap="word",padx=12,pady=10); self.log.pack(fill="both",expand=True)
        self.log.configure(state="disabled")
        self.button(x,"Refresh",self.update_activity).pack(anchor="e",pady=(10,0)); self.update_activity()
    def update_activity(self):
        if self.page!="Activity":return
        self.log.configure(state="normal"); self.log.delete("1.0","end")
        for ts,level,msg in self.journal.recent(80): self.log.insert("end",f"{datetime.datetime.fromtimestamp(ts):%m-%d %H:%M:%S}  {level:6}  {msg}\n")
        self.log.configure(state="disabled")
    def task(self,title,job,done=None):
        if self.busy: self.toast("Another operation is running.",GOLD); return
        self.busy=True; self.toast(title,GOLD)
        def run():
            try: self.events.put(("done",job(),done))
            except Exception as exc: self.events.put(("error",str(exc),None))
        threading.Thread(target=run,daemon=True).start()
    def pump(self):
        if self.closed:return
        try:
            while True:
                kind,data,cb=self.events.get_nowait()
                if kind=="snapshot": self.pending=False; self.status_data=data; self.update_view()
                elif kind=="snapshot_error": self.pending=False; self.status_data={}; self.update_view()
                elif kind=="urgent": self.toast("Close results: "+str(data)+"; verify MT5.",GOLD)
                elif kind=="urgent_error": self.toast("Emergency: "+str(data),RED)
                else:
                    self.busy=False
                    if kind=="error": self.toast(data,RED)
                    elif cb: cb(data)
        except queue.Empty: pass
        self.root.after(150,self.pump)
    def refresh(self):
        if self.closed:return
        if not self.pending and not self.busy:
            self.pending=True
            def snapshot():
                try: self.events.put(("snapshot",self.bridge.snapshot(),None))
                except Exception:
                    if not self.bridge.connected:
                        if self.controller.status()[0]: self.controller.set_enabled(False)
                        try:
                            if self.bridge.recover(): self.journal.add("INFO","MT5 reconnected; trading remains stopped.")
                        except Exception: pass
                    self.events.put(("snapshot_error",None,None))
            threading.Thread(target=snapshot,daemon=True).start()
        self.update_view(); self.root.after(3000,self.refresh)
    def update_view(self):
        s=self.status_data; enabled,signal=self.controller.status()
        self.connection.config(text="● Connected" if s else "● Offline",fg=GREEN if s else RED)
        if self.page!="Overview":return
        vals=[f"{s['balance']:,.2f} {s['currency']}" if s else "—",f"{s['equity']:,.2f} {s['currency']}" if s else "—",
              f"{s['bid']:.2f} / {s['ask']:.2f}" if s and s["bid"] is not None else "—",str(s["positions"]) if s else "—"]
        for i,v in enumerate(vals):getattr(self,"metric_"+str(i)).config(text=v)
        for k,v,ok in (("MT5 / Exness","Demo" if s and s["demo"] else "Live • read only" if s else "Offline",bool(s)),
                        ("Telegram",self.telegram.state,self.telegram.running),("AI engine","Verified response" if signal["ok"] else "Not verified",signal["ok"]),("Execution","Demo running" if enabled else "Stopped",enabled)):
            self.status_labels[k].config(text=v,fg=GREEN if ok else MUTED)
        self.signal.config(text=signal["action"]); self.reason.config(text=signal["reason"])
    def analyze(self): self.task("Analyzing actual candles…",lambda:self.controller.analyze(),lambda s:self.toast(s["action"]+" | "+s["reason"],GREEN if s["ok"] else RED))
    def start_trading(self):
        if not messagebox.askyesno("Demo execution","Allow automated orders on the connected DEMO account? No real account orders will be sent."):return
        self.task("Checking safeguards…",lambda:self.controller.set_enabled(True),lambda _:self.toast("Demo trading enabled",GREEN))
    def stop_trading(self):
        self.controller.stop_requested.set()
        self.controller.set_enabled(False)
        self.toast("تم طلب إيقاف فتح الصفقات. الأمر الجاري قد يكتمل؛ راجع MT5.",GOLD)
        self.update_view()
    def emergency(self):
        if not messagebox.askyesno("Emergency close","Stop new orders and close only this bot's demo positions?"):return
        self.controller.stop_requested.set()
        self.toast("Emergency stop requested…",RED)
        def close_positions():
            try: self.events.put(("urgent",self.controller.emergency(),None))
            except Exception as exc: self.events.put(("urgent_error",str(exc),None))
        threading.Thread(target=close_positions,daemon=True).start()
    def close(self):
        if not messagebox.askyesno("Exit","Stop the local bot and new orders? Existing positions stay open."):return
        self.closed=True; self.telegram.stop(); self.controller.stop_requested.set()
        # Disable before disconnect, wait for any active execution to finish.
        def shutdown():
            self.controller.close(); self.bridge.disconnect(); self.events.put(("exit",None,None))
        threading.Thread(target=shutdown,daemon=True).start()
        self.toast("Shutting down safely…",GOLD)
        def wait_exit():
            try:
                while True:
                    kind,_,_=self.events.get_nowait()
                    if kind=="exit": self.root.destroy(); return
            except queue.Empty: self.root.after(100,wait_exit)
        wait_exit()

def self_test(report_path):
    """Run from the actual standalone Windows executable; never connect or send orders."""
    report={"app_version":VERSION,"ok":False}
    try:
        import numpy as np
        bridge=GoldMT5Connector()
        if bridge.api is None: raise RuntimeError(bridge.import_error or "MT5 library unavailable")
        required=("initialize","account_info","symbol_info_tick","copy_rates_from_pos","order_check","order_send")
        if not all(callable(getattr(bridge.api,x,None)) for x in required): raise RuntimeError("Missing native API functions")
        if float(np.mean(np.array([1.0,3.0])))!=2.0: raise RuntimeError("NumPy computation failed")
        report.update(ok=True,mt5_version=bridge.api.__version__,numpy_version=np.__version__,functions=list(required))
    except Exception as exc:
        report["error"]=f"{type(exc).__name__}: {exc}"
    Path(report_path).write_text(json.dumps(report,indent=2),encoding="utf-8")
    return 0 if report["ok"] else 1

def main():
    if len(sys.argv)==3 and sys.argv[1]=="--self-test":
        sys.exit(self_test(sys.argv[2]))
    if os.name!="nt":
        print("Gold AI Bridge needs Windows and the installed MT5 terminal.")
        return
    import ctypes
    ctypes.windll.kernel32.CreateMutexW.restype=ctypes.c_void_p
    mutex=ctypes.windll.kernel32.CreateMutexW(None,False,"Local\\GoldAIBridgeDesktop")
    if ctypes.windll.kernel32.GetLastError()==183:
        ctypes.windll.user32.MessageBoxW(None,"Gold AI Bridge is already running.","Gold AI Bridge",0x40); return
    root=tk.Tk(); App(root); root.mainloop()

if __name__=="__main__":main()
