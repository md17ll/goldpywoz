"""Gold AI Bridge | Desktop dashboard. Python 3.11+ / Windows x64."""
import os, sys, threading, queue, time, datetime, json, tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox, filedialog
from settings import Settings, ROOT
from journal import Journal
from ai_engine import AIEngine, SCHOOLS, request_json, safe_text
from strategies import CATALOG, requires_ai
from mt5_connector import GoldMT5Connector, SYMBOL, BridgeError
from controller import Controller
from bot import Telegram
from risk_manager import positive, risk_config_valid
from diagnostics import system_report, report_text
import webbrowser

VERSION="2.0.0"
TR={'Overview': 'الرئيسية', 'Account': 'حساب التداول', 'Services': 'الخدمات والربط', 'Risk & strategy': 'المخاطر والاستراتيجية', 'Diagnostics': 'فحص حالة النظام', 'Activity': 'سجل النشاط', 'Balance': 'الرصيد', 'Equity': 'السيولة', 'Gold bid / ask': 'أسعار بيع / شراء الذهب', 'Open positions': 'الصفقات المفتوحة', 'System status': 'حالة النظام', 'AI engine': 'الذكاء الاصطناعي', 'Execution': 'التداول', 'Latest AI analysis': 'آخر تحليل ذكي', 'Analyze now': 'تحليل الآن', 'Start demo': 'تشغيل تجريبي', 'Stop': 'إيقاف', 'Emergency close': 'إغلاق طارئ', 'Connect to MetaTrader 5': 'ربط حساب MetaTrader 5', 'Trading login (optional for auto-detect)': 'رقم حساب التداول (اختياري للاكتشاف التلقائي)', 'Trading server (exact name in Exness)': 'اسم سيرفر Exness', 'Trading password (not saved or sent to Telegram)': 'كلمة مرور التداول (لا تحفظ خارج MT5)', 'MT5 executable path (optional)': 'مسار منصة MT5 (اختياري)', 'Browse terminal…': 'اختيار ملف المنصة', 'Auto-detect': 'اكتشاف تلقائي', 'Connect account': 'ربط الحساب', 'Disconnect': 'فصل الحساب', 'Secure service configuration': 'إعدادات الربط الآمنة', 'Telegram bot token': 'توكن بوت تيليغرام', 'Telegram owner numeric ID': 'معرّف تيليغرام الخاص بك', 'OpenRouter API key': 'مفتاح OpenRouter', 'OpenRouter model ID': 'اسم نموذج الذكاء الاصطناعي', 'Save encrypted settings': 'حفظ مشفّر', 'Start Telegram': 'تشغيل البوت', 'Stop Telegram': 'إيقاف البوت', 'Demo risk controls': 'إدارة مخاطر الحساب التجريبي', 'Strategy': 'الاستراتيجية', 'Risk per trade (USD)': 'المخاطرة لكل صفقة (دولار)', 'Daily loss limit (USD)': 'حد الخسارة اليومية (دولار)', 'Daily profit limit (0 = off)': 'حد الربح اليومي (0 = إلغاء)', 'Maximum lot': 'الحد الأقصى للوت', 'Maximum spread (price units)': 'أقصى سبريد (بوحدة السعر)', 'Analysis interval (seconds)': 'فترة التحليل (ثانية)', 'Save risk settings': 'حفظ إعدادات المخاطر', 'Full system diagnostics': 'فحص شامل للنظام', 'Run diagnostics': 'بدء الفحص', 'Reconnect MT5': 'إعادة ربط MT5', 'Local event journal': 'سجل الأحداث المحلي', 'Refresh': 'تحديث', 'DEMO EXECUTION ONLY': 'تنفيذ تجريبي فقط', 'Live accounts: read-only': 'الحساب الحقيقي: قراءة فقط'}
BG="#0c1016"; PANEL="#151c25"; CARD="#1e2935"; GOLD="#e8c174"
TEXT="#f4f4f0"; MUTED="#a6b0bd"; GREEN="#5ee1af"; RED="#ff939b"; BLUE="#a7c8ec"; EDGE="#293644"
TR.update({"Strategies":"الاستراتيجيات","Positions":"إدارة الصفقات","Risk & strategy":"المخاطر والأمان","Overview":"مركز التداول","Start demo":"▶ تشغيل Demo","Stop":"■ إيقاف التداول","Emergency close":"إغلاق طارئ","Activity":"سجل التنفيذ","System status":"حالة الخدمات","Open positions":"مراكز الذهب المفتوحة"})

class App:
    def __init__(self, root, testing=False):
        self.root=root; self.settings=Settings(); self.journal=Journal(":memory:" if testing else None)
        self.bridge=GoldMT5Connector(); self.ai=AIEngine()
        self.controller=Controller(self.bridge,self.settings,self.journal,self.ai)
        self.telegram=Telegram(self.settings,self.controller,self.journal)
        self.controller.notify=self.telegram.notify
        self.events=queue.Queue(); self.busy=False; self.closed=False; self.pending=False
        self.status_data={}; self.chart_data=[]; self.portfolio_data=None; self.last_update=0; self.page="Overview"; self.vars={}; self.strategy_buttons={}; self.testing=testing
        self.root.title("GOLD AI | Trading Terminal — Exness"); self.root.geometry(f"{min(1330,self.root.winfo_screenwidth()-32)}x{min(810,self.root.winfo_screenheight()-90)}"); self.root.minsize(900,620)
        self.root.configure(bg=BG); self.root.protocol("WM_DELETE_WINDOW",self.close)
        self.style=ttk.Style(); self.style.theme_use("clam")
        self.style.configure("TCombobox",fieldbackground=CARD,background=CARD,foreground=TEXT,arrowcolor=GOLD)
        self.style.map("TCombobox",fieldbackground=[("readonly",CARD)],foreground=[("readonly",TEXT)])
        self.style.configure("Treeview",background=PANEL,fieldbackground=PANEL,foreground=TEXT,rowheight=29,borderwidth=0,font=("Segoe UI",10))
        self.style.configure("Treeview.Heading",background=CARD,foreground=GOLD,font=("Segoe UI",9,"bold"),relief="flat")
        self.style.map("Treeview",background=[("selected","#344b54")])
        self.style.configure("Vertical.TScrollbar",background=CARD,troughcolor=BG,arrowcolor=MUTED)
        self.shell(); self.show("Overview")
        if not testing:
            threading.Thread(target=self.controller.run,daemon=True).start()
            self.root.after(150,self.pump); self.root.after(1000,self.refresh)
        if self.settings.warning: self.toast(self.settings.warning,RED)
    def label(self,parent,text="",size=11,color=TEXT,bold=False,**kw):
        return tk.Label(parent,text=TR.get(text,text),font=("Segoe UI",size,"bold" if bold else "normal"),fg=color,bg=parent.cget("bg"),**kw)
    def button(self,parent,text,command,kind="normal"):
        bg={"normal":CARD,"gold":GOLD,"danger":"#592e35","green":"#17503c"}.get(kind,CARD)
        fg=BG if kind=="gold" else TEXT
        b=tk.Button(parent,text=TR.get(text,text),command=command,relief="flat",bd=0,bg=bg,fg=fg,activebackground="#38404d",activeforeground=TEXT,font=("Segoe UI",10,"bold"),padx=14,pady=9,cursor="hand2")
        return b
    def shell(self):
        self.side=tk.Frame(self.root,bg="#111923",width=210); self.side.pack(side="left",fill="y"); self.side.pack_propagate(False)
        brand=tk.Frame(self.side,bg="#111923",padx=20,pady=22);brand.pack(fill="x")
        mark=tk.Canvas(brand,width=38,height=38,bg="#111923",highlightthickness=0);mark.pack(side="left")
        mark.create_polygon(19,1,37,19,19,37,1,19,fill="#28303a",outline=GOLD,width=2)
        mark.create_polygon(19,8,30,19,19,30,8,19,fill=GOLD)
        title=tk.Frame(brand,bg="#111923");title.pack(side="left",padx=9)
        self.label(title,"GOLD AI",18,GOLD,True).pack(anchor="w")
        self.label(title,"XAUUSDm • EXNESS",8,MUTED).pack(anchor="w")
        tk.Frame(self.side,height=1,bg=EDGE).pack(fill="x",padx=15,pady=(0,12))
        self.nav={}
        for name,icon in (("Overview","▦"),("Strategies","◇"),("Positions","↕"),("Risk & strategy","◈"),("Account","▣"),("Services","⌁"),("Diagnostics","✓"),("Activity","≡")):
            b=self.button(self.side,icon+"   "+TR[name],lambda p=name:self.show(p));b.configure(anchor="w",bg="#111923",padx=15)
            b.pack(fill="x",padx=10,pady=3);self.nav[name]=b
        tk.Frame(self.side,bg="#111923").pack(fill="both",expand=True)
        mode=tk.Frame(self.side,bg="#1b2931",padx=13,pady=12);mode.pack(fill="x",padx=13,pady=10)
        self.label(mode,"●  DEMO ONLY",10,GREEN,True).pack(anchor="w")
        self.label(mode,"الحقيقي: قراءة فقط",9,MUTED).pack(anchor="w")
        self.label(self.side,"GOLD AI  "+VERSION,9,MUTED).pack(anchor="w",padx=21,pady=(0,15))
        self.main=tk.Frame(self.root,bg=BG);self.main.pack(side="left",fill="both",expand=True)
        self.head=tk.Frame(self.main,bg=BG);self.head.pack(fill="x",padx=22,pady=(17,6))
        self.heading=self.label(self.head,"",23,TEXT,True);self.heading.pack(side="left")
        self.connection=self.label(self.head,"● غير متصل",10,RED,True);self.connection.pack(side="right")
        self.banner=self.label(self.main,"جاهز للربط",10,MUTED,anchor="w",wraplength=730,justify="left");self.banner.pack(fill="x",padx=22,pady=(0,7))
        viewport=tk.Frame(self.main,bg=BG);viewport.pack(fill="both",expand=True,padx=(22,9),pady=(0,12))
        self.scroll=tk.Canvas(viewport,bg=BG,highlightthickness=0);self.scroll.pack(side="left",fill="both",expand=True)
        bar=ttk.Scrollbar(viewport,orient="vertical",command=self.scroll.yview);bar.pack(side="right",fill="y")
        self.scroll.configure(yscrollcommand=bar.set)
        self.body=tk.Frame(self.scroll,bg=BG);self.body_id=self.scroll.create_window((0,0),window=self.body,anchor="nw")
        self.body.bind("<Configure>",lambda e:self.scroll.configure(scrollregion=self.scroll.bbox("all")))
        self.scroll.bind("<Configure>",lambda e:self.scroll.itemconfigure(self.body_id,width=e.width))
        self.root.bind_all("<MouseWheel>",self._wheel)
    def _wheel(self,event):
        if isinstance(event.widget,(ttk.Combobox,tk.Text,ttk.Treeview)): return
        self.scroll.yview_scroll(-int(event.delta/120),"units")
    def toast(self,message,color=MUTED): self.banner.config(text=str(message)[:350],fg=color)
    def box(self,parent,title=None):
        frame=tk.Frame(parent,bg=PANEL,padx=15,pady=13,highlightbackground=EDGE,highlightthickness=1)
        if title: self.label(frame,title,12,GOLD,True).pack(anchor="w",pady=(0,10))
        return frame
    def field(self,parent,label,key,value="",secret=False):
        self.label(parent,label,10,MUTED).pack(anchor="w",pady=(8,4))
        v=tk.StringVar(value=str(value)); self.vars[key]=v
        e=tk.Entry(parent,textvariable=v,show="•" if secret else "",bg=CARD,fg=TEXT,insertbackground=TEXT,relief="flat",font=("Segoe UI",11))
        e.pack(fill="x",ipady=7); return e
    def show(self,page):
        self.page=page; self.vars={}; self.scroll.yview_moveto(0)
        for w in self.body.winfo_children(): w.destroy()
        for name,b in self.nav.items(): b.configure(bg="#27313b" if name==page else "#111923",fg=GOLD if name==page else MUTED)
        self.heading.config(text=TR.get(page,page))
        getattr(self,"view_"+page.lower().replace(" & ","_").replace(" ","_"))()
    def view_overview(self):
        tiles=tk.Frame(self.body,bg=BG);tiles.pack(fill="x")
        for i,k in enumerate(("Balance","Equity","صافي اليوم (البوت)","Open positions")):
            tiles.grid_columnconfigure(i,weight=1,uniform="tile")
            tile=self.box(tiles);tile.grid(row=0,column=i,sticky="nsew",padx=(0,8) if i<3 else 0)
            self.label(tile,k,10,MUTED).pack(anchor="w")
            v=self.label(tile,"—",18,GOLD if i==0 else TEXT,True);v.pack(anchor="w",pady=(6,0))
            setattr(self,"metric_"+str(i),v)
        content=tk.Frame(self.body,bg=BG);content.pack(fill="x",pady=(11,0))
        content.grid_columnconfigure(0,weight=3);content.grid_columnconfigure(1,weight=2)
        chart=self.box(content);chart.grid(row=0,column=0,sticky="nsew",padx=(0,8))
        chart_top=tk.Frame(chart,bg=PANEL);chart_top.pack(fill="x")
        self.label(chart_top,"XAUUSDm  /  M5",13,TEXT,True).pack(side="left")
        self.quote=self.label(chart_top,"—",11,GOLD,True);self.quote.pack(side="right")
        self.chart_canvas=tk.Canvas(chart,bg=PANEL,highlightthickness=0,height=218,width=300)
        self.chart_canvas.pack(fill="x",pady=(9,1));self.chart_canvas.bind("<Configure>",lambda e:self.draw_chart())
        self.chart_time=self.label(chart,"بانتظار بيانات MT5",9,MUTED);self.chart_time.pack(anchor="w")
        engine=self.box(content,"محرك التنفيذ");engine.grid(row=0,column=1,sticky="nsew")
        self.engine_status=self.label(engine,"متوقف",19,GOLD,True);self.engine_status.pack(anchor="w",pady=(0,5))
        self.selected_label=self.label(engine,"—",11,TEXT,True,wraplength=260,justify="left");self.selected_label.pack(anchor="w")
        self.mode_label=self.label(engine,"—",10,MUTED,wraplength=260);self.mode_label.pack(anchor="w",pady=(3,6))
        self.signal=self.label(engine,"انتظار",13,GOLD,True);self.signal.pack(anchor="w")
        self.reason=self.label(engine,"—",10,MUTED,wraplength=245,justify="left");self.reason.pack(anchor="w",pady=(4,7))
        self.button(engine,"اختيار الاستراتيجية",lambda:self.show("Strategies")).pack(fill="x",side="bottom",pady=(4,0))
        control=self.box(self.body);control.pack(fill="x",pady=(11,0))
        self.button(control,"Start demo",self.start_trading,"gold").pack(side="left")
        self.button(control,"Stop",self.stop_trading,"danger").pack(side="left",padx=7)
        self.button(control,"Emergency close",self.emergency,"danger").pack(side="right")
        services=self.box(self.body);services.pack(fill="x",pady=(11,0))
        self.status_labels={}
        for i,title in enumerate(("MT5 / Exness","Telegram","AI engine","Execution")):
            services.grid_columnconfigure(i,weight=1,uniform="health")
            cell=tk.Frame(services,bg=PANEL);cell.grid(row=0,column=i,sticky="ew",padx=5)
            self.label(cell,title,10,MUTED).pack(anchor="w")
            value=self.label(cell,"—",10,TEXT,True,wraplength=145,justify="left");value.pack(anchor="w",pady=(5,0));self.status_labels[title]=value
        self.update_view()
    def draw_chart(self):
        if self.page!="Overview" or not hasattr(self,"chart_canvas"):return
        cv=self.chart_canvas;cv.delete("all");w=max(1,cv.winfo_width());h=max(1,cv.winfo_height())
        if w<60 or h<50:return
        rows=self.chart_data
        if not rows:
            cv.create_text(w/2,h/2,text="بانتظار بيانات الأسعار من MT5",fill=MUTED,font=("Segoe UI",11));return
        ll=min(r["low"] for r in rows);hh=max(r["high"] for r in rows)
        span=max(hh-ll,.01);ll-=span*.06;hh+=span*.06
        x0=7;x1=max(10,w-57);y0=10;y1=h-23
        y=lambda val:y1-(val-ll)/(hh-ll)*(y1-y0)
        for i in range(5):
            price=ll+(hh-ll)*i/4;yy=y(price)
            cv.create_line(x0,yy,x1,yy,fill=EDGE,dash=(3,4))
            cv.create_text(w-5,yy,text=f"{price:.2f}",anchor="e",fill=MUTED,font=("Segoe UI",8))
        dx=(x1-x0)/len(rows);bw=max(1,dx*.55)
        for i,r in enumerate(rows):
            x=x0+(i+.5)*dx;color=GREEN if r["close"]>=r["open"] else RED
            cv.create_line(x,y(r["high"]),x,y(r["low"]),fill=color)
            top=min(y(r["open"]),y(r["close"]));bottom=max(top+1,max(y(r["open"]),y(r["close"])))
            cv.create_rectangle(x-bw/2,top,x+bw/2,bottom,fill=color,outline=color)
        for i in sorted({0,len(rows)//2,len(rows)-1}):
            x=x0+(i+.5)*dx
            cv.create_text(min(x1-10,max(20,x)),h-10,text=datetime.datetime.fromtimestamp(rows[i]["time"],datetime.timezone.utc).strftime("%H:%M"),fill=MUTED,font=("Segoe UI",8))
    def view_strategies(self):
        current=self.settings.snapshot()["school"]
        intro=self.box(self.body);intro.pack(fill="x",pady=(0,10))
        self.label(intro,"اختر محرك التداول",16,TEXT,True).pack(anchor="w")
        self.label(intro,"القواعد المحلية لا تحتاج OpenRouter. AI وHybrid يحتاجان مفتاحاً صالحاً. تغيير الاستراتيجية يوقف فتح صفقات جديدة.",10,MUTED,wraplength=720,justify="left").pack(anchor="w",pady=(5,0))
        grid=tk.Frame(self.body,bg=BG);grid.pack(fill="x")
        self.strategy_buttons={}
        for i,(key,(name,desc,mode)) in enumerate(CATALOG.items()):
            grid.grid_columnconfigure(i%2,weight=1,uniform="strategy")
            card=self.box(grid);card.grid(row=i//2,column=i%2,sticky="nsew",padx=(0,7) if i%2==0 else 0,pady=(0,8))
            row=tk.Frame(card,bg=PANEL);row.pack(fill="x")
            self.label(row,name,13,TEXT,True).pack(side="left")
            self.label(row,mode,9,GOLD,True).pack(side="right")
            self.label(card,desc,10,MUTED,wraplength=305,justify="left").pack(anchor="w",pady=(8,10))
            b=self.button(card,"✓ محددة" if key==current else "اختيار",lambda k=key:self.select_strategy(k),"gold" if key==current else "normal")
            b.pack(fill="x",side="bottom");self.strategy_buttons[key]=b
    def select_strategy(self,key):
        self.task("حفظ الاستراتيجية وإيقاف التنفيذ…",lambda:self.controller.configure({"school":key}),lambda _:self.strategy_saved())
    def strategy_saved(self):
        if self.page=="Strategies":self.show("Strategies")
        self.toast("تم حفظ الاستراتيجية. شغّل Demo عندما تكون جاهزاً.",GREEN)
    def table(self,parent,columns,height=6):
        outer=tk.Frame(parent,bg=PANEL);outer.pack(fill="x",pady=(5,8))
        tv=ttk.Treeview(outer,columns=[k for k,_,_ in columns],show="headings",height=height)
        sb=ttk.Scrollbar(outer,orient="vertical",command=tv.yview);tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left",fill="both",expand=True);sb.pack(side="right",fill="y")
        for k,title,width in columns:tv.heading(k,text=title);tv.column(k,width=width,minwidth=52,anchor="center")
        tv.tag_configure("profit",foreground=GREEN);tv.tag_configure("loss",foreground=RED)
        return tv
    def view_positions(self):
        panel=self.box(self.body,"صفقات البوت المفتوحة · XAUUSDm");panel.pack(fill="x")
        self.positions_note=self.label(panel,"بانتظار بيانات الحساب",10,MUTED);self.positions_note.pack(anchor="w")
        self.position_table=self.table(panel,[("ticket","Ticket",85),("side","اتجاه",55),("vol","Lot",55),("price","الدخول",80),("sl","SL",75),("tp","TP",75),("pnl","P/L",78)],5)
        self.button(panel,"إغلاق طوارئ Demo",self.emergency,"danger").pack(anchor="e")
        history=self.box(self.body,"سجل الإغلاقات من MT5 · آخر 7 أيام");history.pack(fill="x",pady=(10,0))
        self.history_table=self.table(history,[("ticket","Deal",95),("time","الوقت UTC",140),("vol","Lot",65),("price","السعر",100),("pnl","صافي الإغلاق",115)],7)
        self.label(history,"يشمل عمليات خروج البوت فقط؛ صافي اليوم يشمل رسوم صفقات الدخول والخروج أيضاً.",9,MUTED,wraplength=650).pack(anchor="w")
        self.render_positions()
    def render_positions(self):
        if self.page!="Positions":return
        p=self.portfolio_data
        for tv in (self.position_table,self.history_table):
            tv.delete(*tv.get_children())
        if p is None:self.positions_note.config(text="لا توجد بيانات مؤكدة من الحساب",fg=MUTED);return
        self.positions_note.config(text=f"المفتوحة: {len(p['positions'])} | دخول اليوم: {p['daily']['entries']} | صافي UTC: {p['daily']['net']:+.2f}",fg=TEXT)
        for d in p["positions"]:
            self.position_table.insert("","end",values=(d["ticket"],d["side"],d["volume"],f"{d['price']:.2f}",f"{d['sl']:.2f}",f"{d['tp']:.2f}",f"{d['profit']:+.2f}"),tags=("profit" if d["profit"]>=0 else "loss",))
        for d in p["exits"]:
            ts=datetime.datetime.fromtimestamp(d["time"],datetime.timezone.utc).strftime("%m-%d %H:%M") if d["time"] else "—"
            self.history_table.insert("","end",values=(d["ticket"],ts,d["volume"],f"{d['price']:.2f}",f"{d['profit']:+.2f}"),tags=("profit" if d["profit"]>=0 else "loss",))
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
        quick=tk.Frame(x,bg=PANEL);quick.pack(fill="x")
        self.button(quick,"مجاني",lambda:self.vars["model"].set("openrouter/free")).pack(side="left")
        self.button(quick,"تلقائي",lambda:self.vars["model"].set("openrouter/auto")).pack(side="left",padx=5)
        self.button(quick,"تشخيص الخدمات",lambda:self.show("Diagnostics")).pack(side="right")
        self.label(x,"مفاتيح الربط محفوظة بتشفير ويندوز. لا تشغّل نسخة Railway مع هذه النسخة. اختبارات AI قد تستهلك الرصيد.",10,MUTED,justify="left",wraplength=640).pack(anchor="w",pady=8)
    def save_services(self):
        updates={k:self.vars[k].get().strip() for k in ("telegram_token","owner_id","openrouter_key","model")}
        if updates["owner_id"] and (not updates["owner_id"].isdigit() or int(updates["owner_id"])<=0):
            self.toast("Owner ID must be numeric.",RED); return
        if not updates["model"]: self.toast("Enter a model ID.",RED); return
        def job():
            old=self.settings.snapshot()
            if any(old[k]!=updates[k] for k in ("openrouter_key","model","telegram_token","owner_id")):
                self.controller.set_enabled(False)
            if any(old[k]!=updates[k] for k in ("telegram_token","owner_id")):
                self.telegram.stop()
            self.controller.configure(updates)
        self.task("Saving…",job,lambda _:self.toast("Settings encrypted and saved",GREEN))
    def start_telegram(self):
        try: self.telegram.start(); self.toast("Telegram connecting…",GOLD)
        except Exception as exc: self.toast(str(exc),RED)
    def view_risk_strategy(self):
        x=self.box(self.body,"Demo risk controls"); x.pack(fill="both",expand=True); c=self.settings.snapshot()
        fields=tk.Frame(x,bg=PANEL);fields.pack(fill="x")
        labels=[("Risk per trade (USD)","risk_budget"),("Daily loss limit (USD)","max_daily_loss"),("Daily profit limit (0 = off)","daily_profit_limit"),("Maximum lot","max_lot"),("Maximum spread (price units)","max_spread"),("Analysis interval (seconds)","interval"),("حد مرات الدخول يومياً (0 = إلغاء)","max_daily_trades"),("فترة التهدئة (ثانية)","cooldown_seconds")]
        for i,(l,k) in enumerate(labels):
            fields.grid_columnconfigure(i%2,weight=1,uniform="field")
            f=tk.Frame(fields,bg=PANEL,padx=5);f.grid(row=i//2,column=i%2,sticky="ew")
            self.field(f,l,k,c[k])
        self.vars["remote_demo_enabled"]=tk.BooleanVar(value=bool(c.get("remote_demo_enabled")))
        tk.Checkbutton(x,text="السماح بتشغيل Demo من تيليغرام (اختياري)",variable=self.vars["remote_demo_enabled"],bg=PANEL,fg=TEXT,selectcolor=CARD,activebackground=PANEL,activeforeground=TEXT).pack(anchor="w",pady=(5,0))
        self.button(x,"Save risk settings",self.save_risk,"gold").pack(anchor="w",pady=8)
        self.label(x,"No real orders. Daily P&L uses UTC and only this bot's magic number.\nLoss limit is a pre-trade guard, not a guarantee against price gaps or slippage.",10,MUTED,justify="left",wraplength=650).pack(anchor="w")
    def save_risk(self):
        try:
            keys=("risk_budget","max_daily_loss","daily_profit_limit","max_lot","max_spread","interval","max_daily_trades","cooldown_seconds")
            data={k:float(self.vars[k].get().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫","01234567890123456789.")).replace(",",".")) for k in keys}
            for k in ("interval","max_daily_trades","cooldown_seconds"):
                if int(data[k])!=data[k]:raise ValueError()
                data[k]=int(data[k])
            data["remote_demo_enabled"]=self.vars["remote_demo_enabled"].get()
            if not risk_config_valid(data):raise ValueError()
        except (ValueError,OverflowError):self.toast("أدخل حدود مخاطر صحيحة وموجبة. حد الربح والدخول يمكن أن يكونا صفراً.",RED);return
        self.task("حفظ المخاطر…",lambda:self.controller.configure(data),lambda _:self.toast("تم الحفظ. التداول متوقف حتى تشغيله مجدداً.",GREEN))
    def view_diagnostics(self):
        x=self.box(self.body,"Full system diagnostics"); x.pack(fill="both",expand=True)
        self.label(x,"Tests local storage, live terminal access, prices and configured services. No orders are placed.",10,MUTED,wraplength=630,justify="left").pack(anchor="w")
        self.diag=tk.Text(x,bg=CARD,fg=TEXT,font=("Consolas",11),bd=0,wrap="word",height=14,padx=12,pady=12); self.diag.pack(fill="both",expand=True,pady=10); self.diag.insert("end","Run the checks to see verified results."); self.diag.configure(state="disabled")
        ctl=tk.Frame(x,bg=PANEL); ctl.pack(fill="x")
        self.button(ctl,"Run diagnostics",self.diagnostics,"gold").pack(side="left")
        self.button(ctl,"اختبار النموذج",self.test_model,"normal").pack(side="left",padx=6)
        self.button(ctl,"Reconnect MT5",lambda:self.task("Reconnecting…",self.reconnect,lambda s:self.toast("Connected: "+s["server"],GREEN)),"green").pack(side="left",padx=6)
    def reconnect(self):
        self.controller.set_enabled(False)
        return self.bridge.connect(path=self.settings.snapshot()["terminal_path"])
    def test_model(self):
        if messagebox.askyesno("OpenRouter","اختبار قصير للنموذج، قد يستهلك الرصيد. لا يفتح صفقات. متابعة؟"):
            self.diagnostics(check_model=True)
    def diagnostics(self,check_model=False):
        def work():
            c=self.settings.snapshot()
            def tg_check():
                if not c["telegram_token"]: raise ValueError("توكن تيليغرام غير مضبوط")
                try: result=request_json("https://api.telegram.org/bot"+c["telegram_token"]+"/getMe",timeout=10)
                except Exception as exc: raise ValueError("Telegram request failed: "+str(getattr(exc,"code",type(exc).__name__))) from None
                if not result.get("ok") or not result.get("result",{}).get("is_bot"): raise ValueError("Token rejected")
                return "Token accepted; polling: "+self.telegram.state
            return system_report(self.controller,check_model=check_model,telegram_check=tg_check)
        def complete(rows):
            if self.page!="Diagnostics": return
            self.diag.configure(state="normal"); self.diag.delete("1.0","end")
            self.diag.insert("end",report_text(rows))
            self.diag.configure(state="disabled")
            failures=sum(state=="FAIL" for _,state,_ in rows)
            self.toast(f"اكتمل الفحص؛ أخطاء: {failures}. لم يُرسل أمر تداول.",RED if failures else GREEN)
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
                if kind=="snapshot":
                    self.pending=False; self.status_data,self.chart_data,self.portfolio_data=data; self.update_view()
                elif kind=="snapshot_error": self.pending=False; self.status_data={}; self.chart_data=[]; self.portfolio_data=None; self.update_view()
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
                try:
                    snapshot=self.bridge.snapshot()
                    try: portfolio=self.bridge.portfolio()
                    except Exception:portfolio=None
                    if portfolio is not None and snapshot["demo"]:
                        new=self.journal.new_exits(snapshot["login"],portfolio["exits"])
                        for d in new:
                            message=f"إغلاق صفقة Demo #{d['ticket']} | صافي عملية الإغلاق {d['profit']:+.2f} USD"
                            self.journal.add("CLOSE",message)
                        if new and self.telegram.running:
                            alert=" | ".join(f"إغلاق Demo #{d['ticket']} {d['profit']:+.2f} USD" for d in new[:10])
                            def notify_exit():
                                try:self.telegram.notify(alert)
                                except Exception:pass
                            threading.Thread(target=notify_exit,daemon=True).start()
                    try: chart=self.bridge.chart()
                    except Exception:chart=[]
                    self.events.put(("snapshot",(snapshot,chart,portfolio),None))
                except Exception:
                    if not self.bridge.connected:
                        if self.controller.status()[0]: self.controller.set_enabled(False)
                        try:
                            if self.bridge.recover(): self.journal.add("INFO","MT5 reconnected; trading remains stopped.")
                        except Exception: pass
                    self.events.put(("snapshot_error",None,None))
            threading.Thread(target=snapshot,daemon=True).start()
        self.update_view(); self.root.after(5000,self.refresh)
    def update_view(self):
        s=self.status_data;enabled,signal=self.controller.status();c=self.settings.snapshot()
        self.connection.config(text=("● "+("DEMO متصل" if s.get("demo") else "حقيقي · قراءة فقط")) if s else "● غير متصل",fg=GREEN if s else RED)
        if self.page=="Positions":self.render_positions();return
        if self.page=="Strategies":
            for key,btn in self.strategy_buttons.items():
                selected=key==c["school"];btn.config(text="✓ محددة" if selected else "اختيار",bg=GOLD if selected else CARD,fg=BG if selected else TEXT)
            return
        if self.page!="Overview":return
        p=self.portfolio_data;net=p["daily"]["net"] if p else None
        vals=[f"{s['balance']:,.2f} {s['currency']}" if s else "—",f"{s['equity']:,.2f} {s['currency']}" if s else "—",
              f"{net:+.2f} {s['currency']}" if net is not None and s else "—",str(s["positions"]) if s else "—"]
        for i,v in enumerate(vals):getattr(self,"metric_"+str(i)).config(text=v)
        self.metric_2.config(fg=GREEN if net is not None and net>=0 else RED if net is not None else TEXT)
        self.quote.config(text=(f"{s['bid']:.2f} / {s['ask']:.2f}" + (" · قديم" if time.time()-(s.get("quote_time") or 0)>30 else "")) if s and s["bid"] is not None else "—")
        self.chart_time.config(text="آخر شمعة مقفلة (UTC): "+datetime.datetime.fromtimestamp(self.chart_data[-1]["time"],datetime.timezone.utc).strftime("%m-%d %H:%M") if self.chart_data else "بانتظار بيانات MT5")
        self.draw_chart()
        title,desc,mode=CATALOG.get(c["school"],CATALOG["ICT"])
        self.engine_status.config(text="● Demo نشط" if enabled else "■ متوقف",fg=GREEN if enabled else GOLD)
        self.selected_label.config(text=title);self.mode_label.config(text=mode+" • "+(c["model"] if requires_ai(c["school"]) else "لا استهلاك AI"))
        self.signal.config(text={"WAIT":"انتظار فرصة","BUY":"شراء","SELL":"بيع"}.get(signal["action"],"انتظار"),fg=GREEN if signal["action"]=="BUY" else RED if signal["action"]=="SELL" else GOLD)
        self.reason.config(text=safe_text(signal["reason"],limit=210))
        for k,v,ok in (("MT5 / Exness","متصل" if s else "غير متصل",bool(s)),
                        ("Telegram",self.telegram.state,self.telegram.running),
                        ("AI engine","محلي" if not requires_ai(c["school"]) else ("مفتاح مضبوط" if c.get("openrouter_key") else "غير مضبوط"),not requires_ai(c["school"]) or bool(c.get("openrouter_key"))),
                        ("Execution","Demo نشط" if enabled else "متوقف",enabled)):
            self.status_labels[k].config(text=v,fg=GREEN if ok else MUTED)
    def analyze(self): self.task("Analyzing actual candles…",lambda:self.controller.analyze(),lambda s:self.toast(s["action"]+" | "+s["reason"],GREEN if s["ok"] else RED))
    def start_trading(self):
        if not messagebox.askyesno("تشغيل Demo","تشغيل التداول الآلي بالاستراتيجية المحددة؟ قد تُرسل صفقات تلقائياً على الحساب التجريبي فقط."):return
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

def ui_test(report_path):
    """Smoke-test all real Tk pages on Windows with no internet, no orders."""
    report={"app_version":VERSION,"ok":False,"pages":[]}
    root=None
    try:
        root=tk.Tk();app=App(root,testing=True);root.update()
        for page in app.nav:
            app.show(page);root.update_idletasks();root.update()
            assert app.page==page and bool(app.body.winfo_children()),page
            assert app.body.winfo_width()>200 and app.scroll.winfo_width()>200,page
            report["pages"].append({"name":page,"content_width":app.body.winfo_width(),"content_height":app.body.winfo_reqheight()})
        # Verify the actual Windows current-user encryption mechanism.
        from settings import _dpapi
        probe=b"gold-ai-ci-test"
        assert _dpapi(_dpapi(probe),True)==probe
        report["ok"]=True
    except Exception as exc:report["error"]=f"{type(exc).__name__}: {exc}"
    finally:
        if root is not None:root.destroy()
    Path(report_path).write_text(json.dumps(report,indent=2),encoding="utf-8")
    return 0 if report["ok"] else 1

def main():
    if len(sys.argv)==3 and sys.argv[1]=="--ui-test":
        sys.exit(ui_test(sys.argv[2]))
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
