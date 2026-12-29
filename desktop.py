"""GOLD AI 3 — native Qt trading terminal. All broker/HTTP/SQLite work is off the UI thread."""
import sys, os, time, math, json, threading, queue, datetime, tempfile
from pathlib import Path
try:
    from PySide6 import QtCore as C, QtGui as G, QtWidgets as W
except ImportError:  # Linux development smoke tests only; Windows packages Qt 6.
    from PySide2 import QtCore as C, QtGui as G, QtWidgets as W
from settings import Settings, ROOT, DEFAULTS, LOCAL
from journal import Journal
from ai_engine import AIEngine, request_json, safe_text
from strategies import CATALOG, requires_ai, SCALP_MODES, TICK_RULES
from filters import bounds, match, summarize
from mt5_connector import GoldMT5Connector, SYMBOL, BridgeError
from controller import Controller
from bot import Telegram
from risk_manager import risk_config_valid, atr
from lab import backtest
from tick_replay import replay as tick_replay
from ultra import ULTRA
from presets import PROFILES,effective
from coach import losses_by_school,CANDIDATES
from synthetic_market import run as synthetic_run
from market_guard import read_calendar
from diagnostics import system_report, report_text, key_summary, model_summary

VERSION="4.4.0"
BG="#0b1018"; PANEL="#121b28"; CARD="#172333"; EDGE="#26374a"
TEXT="#eaf0f6"; MUTED="#94a7ba"; GREEN="#36d6a0"; RED="#ff7385"; GOLD="#eac789"
FRAMES=("M1","M5","M15","M30","H1","H4")
PAGES={
 "Overview":("لوحة التداول","واجهة الحساب ومتابعة السوق"),
 "Strategies":("الاستراتيجيات","قواعد الدخول والذكاء الاصطناعي"),
 "Positions":("الصفقات","المراكز المفتوحة وسجل الإغلاقات"),
 "Analytics":("الأداء والمختبر","نتائج الحساب والمحاكاة"),
 "Risk":("المخاطر والحماية","قيود الدخول وإدارة الخروج"),
 "Account":("الحساب والربط","MetaTrader 5 والخدمات"),
 "System":("النظام والتشخيص","سلامة المحرك وسجل القرارات"),
}
RISK=[("أدنى نسبة عائد / مخاطرة","min_reward_risk"),("حد مخاطرة من السيولة % (0 = معطل)","risk_equity_pct"),("المخاطرة لكل صفقة · USD","risk_budget"),("حد الخسارة اليومية · USD","max_daily_loss"),
 ("هدف الربح اليومي · USD","daily_profit_limit"),("أقصى حجم · Lot","max_lot"),
 ("أقصى سبريد · وحدة سعر","max_spread"),("فترة الفحص · ثانية","interval"),
 ("أقصى عدد دخول يومي","max_daily_trades"),("التهدئة بعد الدخول · ثانية","cooldown_seconds"),
 ("حد خسائر متتالية","max_loss_streak"),("حد التراجع اليومي · USD","max_drawdown_usd"),
 ("أقصى انحراف · نقطة","max_deviation_points"),("حد طلبات AI في اليوم","max_daily_ai_calls"),
 ("هدف الربح الأسبوعي · USD","weekly_profit_limit"),("حد الخسارة الأسبوعية · USD","max_weekly_loss"),
 ("تفعيل حماية أرباح اليوم عند · USD","profit_lock_start"),("جزء الربح المحمي (0–1)","profit_lock_fraction"),("حد الخسارة العائمة للحساب · USD","max_floating_loss")]
EXIT=[("هدف صافي الربح التقديري · USD","scalp_profit_usd"),("أقصى مدة للصفقة · ثانية","max_hold_seconds"),
 ("احتياط تكلفة الإغلاق · USD","exit_fee_buffer_usd"),("التعادل عند ربح · USD","break_even_usd"),
 ("بدء الوقف المتحرك عند ربح · USD","trailing_start_usd"),("مسافة الوقف المتحرك · سعر","trailing_distance"),("Ultra · صافي ربح الصفقة USD","ultra_profit_usd"),("Ultra · أقصى مدة 5–120 ثانية","ultra_hold_seconds")]
SESSION=[("بدء الجلسة · UTC","session_start_utc"),("نهاية الجلسة · UTC","session_end_utc"),
 ("الحظر قبل الخبر · دقيقة","news_before_min"),("الحظر بعد الخبر · دقيقة","news_after_min")]
LAB=[("أيام الاختبار (1–14)","days"),("السبريد في المحاكاة · سعر","spread"),
 ("الانزلاق لكل طرف · سعر","slippage"),("تكلفة الصفقة · USD","paper_fee_usd"),("رصيد السوق الاصطناعي · USD","lab_virtual_balance")]
HELP={
"ultra_profit_usd":"هدف صافي تقديري لصفقة Ultra فقط. مثال 0.25 = 25 سنتاً. لا يتم الدخول إذا لم يناسب الهدف نسبة العائد للمخاطرة والتكاليف. يتطلب ملف الهدف واللوت، Demo فقط.",
"ultra_hold_seconds":"أقصى مدة احتفاظ تجريبية بين 5 و120 ثانية. قد ينتهي المركز بخسارة؛ SL/TP لدى الوسيط مستقلان.",
"goal_lot":"حجم العقد الذي تحدده أنت. لا يرفع ولا يخفض البرنامج هذا الحجم؛ يرفض الفرصة إن لم تناسب حدود المخاطر ومواصفات الوسيط.",
"weekly_profit_limit":"صافي هدف الأسبوع من الاثنين UTC؛ يوقف دخول صفقات جديدة عند بلوغه. صفر = معطل.",
"max_weekly_loss":"حد الخسارة المحققة للأسبوع UTC. يوقف الدخول الجديد ولا يضمن سعر الإغلاق.",
"profit_lock_start":"بعد وصول صافي أرباح اليوم إلى هذا المقدار، تراقب الحماية التراجع منه. صفر = معطل.",
"profit_lock_fraction":"جزء الذروة المحقق الذي تحاول حماية الدخول الجديد منه: 0.5 يعني نصف الذروة. لا يضمن الأرباح ولا يغلق المراكز القائمة.",
"max_floating_loss":"حماية الدخول الجديد عند انخفاض سيولة الحساب عن رصيده بهذه القيمة؛ تشمل المراكز الأخرى، ولا تغلقها.",
"risk_budget":"أقصى خسارة تقديرية لكل صفقة عند SL بالدولار. يقلل المحرك الحجم؛ لا يتجاوز الحد عمداً.",
"max_daily_loss":"حد صافي خسارة البوت اليومي UTC. يوقف الدخول الجديد مؤقتاً حتى اليوم التالي؛ إدارة المراكز مستمرة.",
"daily_profit_limit":"عند بلوغ الهدف اليومي، ينتظر المحرك اليوم التالي. صفر يعطله.",
"max_lot":"السقف لحجم العقد، وليس الحجم الإجباري. يختار المحرك حجماً أصغر حسب المخاطر.",
"max_spread":"أقصى فرق بين Ask وBid بوحدة سعر الذهب، وليس بالدولار المحقق للصفقة.",
"interval":"الفاصل بين عمليات فحص الدخول؛ السكالب والتلقائي يفحصان كل 5 ثوانٍ، والإشارة مرة لكل شمعة مغلقة، باستثناء Ultra الذي يفحص داخل الشمعة.",
"max_daily_trades":"أقصى عدد دخول مؤكد في اليوم UTC. صفر = بدون حد عددي.",
"cooldown_seconds":"مدة انتظار بعد آخر دخول؛ لا تعني إغلاق المركز. صفر = دون تهدئة.",
"max_loss_streak":"حد الخسائر المتتالية من سجل اليوم. صفر = معطل.",
"max_drawdown_usd":"الهبوط المحقق من أعلى صافي يومي مسجل؛ ليس التراجع العائم. صفر = معطل.",
"max_deviation_points":"انحراف السعر المسموح بالنقاط وفق مواصفات الوسيط؛ لا يضمن سعر التنفيذ.",
"max_daily_ai_calls":"عدد طلبات OpenRouter يومياً. صفر = لا حد محلي؛ التداول التلقائي المحلي لا يستخدمه.",
"strict_mode":"يرفض التذبذب غير الاعتيادي والسبريد المرتفع مقابل ATR، وتعارض الاتجاه في السوق الاتجاهي؛ يحسب العائد والمخاطرة والتكاليف قبل الإرسال.",
"min_reward_risk":"عائد تقديري ÷ خسارة تقديرية. يؤخذ الأصغر من هدف TP وهدف الإغلاق السريع. قد ينتظر إذا كان الحد الأدنى للعقد غير مناسب. يعمل في وضع الدقة.",
"risk_equity_pct":"سقف إضافي للخسارة كنسبة من قيمة الحساب الحالية. صفر = معطل.",
"scalp_profit_usd":"إغلاق سريع عند بلوغ صافي ربح تقديري بهذه القيمة؛ الصفر يعطل. يختلف التنفيذ الفعلي بسبب السعر والتكاليف.",
"max_hold_seconds":"إغلاق بعد هذه المدة ولو كانت الصفقة خاسرة. صفر = لا حد زمني.",
"exit_fee_buffer_usd":"احتياط تكلفة عند حساب الخروج وتقدير المخاطرة. لا يمثل ضماناً للتكاليف الفعلية.",
"break_even_usd":"بعد ربح تقديري بهذا المقدار يحاول نقل الوقف نحو التعادل بعد احتساب الاحتياط؛ صفر = معطل.",
"trailing_start_usd":"عتبة الربح التي يبدأ عندها الوقف المتحرك؛ صفر = معطل.",
"trailing_distance":"مسافة الوقف المتحرك عن السعر بوحدة تسعير الذهب، وليست نقاطاً أو ربحاً بالدولار.",
"session_start_utc":"ساعة بدء السماح بالدخول من 0 إلى 23 بتوقيت UTC.",
"session_end_utc":"ساعة نهاية الدخول 0–24 UTC. يمكن أن تعبر الجلسة منتصف الليل.",
"news_before_min":"مدة منع الدخول قبل خبر مدرج، بالدقائق.",
"news_after_min":"مدة منع الدخول بعد خبر مدرج، بالدقائق.",
"session_enabled":"عند التفعيل يسمح بالدخول في نافذة UTC فقط. لا يوقف إدارة الخروج.",
"news_enabled":"يمنع الدخول حول أخبار الملف؛ عند نقص التغطية ينتظر ولا يفتح صفقات.",
"news_file":"مسار ملف تقويم JSON محلي. استخدم فحص التغطية قبل التفعيل؛ لا يجلب الأخبار تلقائياً.",
"remote_demo_enabled":"يسمح للمالك بتشغيل حساب Demo عن بُعد من Telegram؛ لا يفعّل LIVE.",
}
PERIODS=[("اليوم","today"),("أمس","yesterday"),("7 أيام","7"),("30 يوماً","30"),("90 يوماً","90"),("كل السجل","all"),("فترة مخصصة","custom")]
SIDES=[("كل الاتجاهات","all"),("شراء","BUY"),("بيع","SELL")]
RESULTS=[("كل النتائج","all"),("رابحة","win"),("خاسرة","loss"),("تعادل","flat")]
INTS={k for k,v in DEFAULTS.items() if type(v) is int}
def workspace_config(config,mode):
    if config.get("last_profile","").startswith(mode+"|") or not config.get("last_profile") and mode=="DEMO":return config
    book=config.get("bookmarks",{}).get(mode,{})
    identity=f"{mode}|{book.get('server','')}|{book.get('login','')}"
    return {**config,**{k:DEFAULTS[k] for k in LOCAL},**config.get("profiles",{}).get(identity,{})}

def fmt_time(t):return datetime.datetime.fromtimestamp(t,datetime.timezone.utc).strftime("%m/%d %H:%M")
def num(x):return float(str(x).translate(str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫","01234567890123456789.")).replace(",","."))
def label(text="",kind="",wrap=False):
    x=W.QLabel(text)
    x.setTextFormat(C.Qt.PlainText);x.setWordWrap(wrap)
    if kind:x.setProperty("kind",kind)
    return x
def frame(kind="card"):
    w=W.QFrame();w.setObjectName(kind);return w
def vl(w,margin=14,spacing=9):
    l=W.QVBoxLayout(w);l.setContentsMargins(margin,margin,margin,margin);l.setSpacing(spacing);return l
def hl(w=None,margin=0,spacing=8):
    l=W.QHBoxLayout(w) if w else W.QHBoxLayout();l.setContentsMargins(margin,margin,margin,margin);l.setSpacing(spacing);return l
def button(text,fn,kind="secondary",height=36):
    b=W.QPushButton(text);b.setProperty("kind",kind);b.setMinimumHeight(height);b.setCursor(C.Qt.PointingHandCursor)
    b.clicked.connect(lambda checked=False:fn());return b
def heading(text,sub=None):
    f=W.QWidget();l=vl(f,0,3);l.addWidget(label(text,"section"))
    if sub:l.addWidget(label(sub,"muted",True))
    return f
def edit(v="",secret=False):
    w=W.QLineEdit(str(v));w.setMinimumHeight(32);w.setMaximumHeight(38);w.setLayoutDirection(C.Qt.LeftToRight)
    if secret:w.setEchoMode(W.QLineEdit.Password)
    return w
def table(headers):
    t=W.QTableWidget(0,len(headers));t.setHorizontalHeaderLabels(headers);t.verticalHeader().hide()
    t.horizontalHeader().setSectionResizeMode(W.QHeaderView.Stretch)
    t.setEditTriggers(W.QAbstractItemView.NoEditTriggers);t.setSelectionBehavior(W.QAbstractItemView.SelectRows)
    t.setSelectionMode(W.QAbstractItemView.SingleSelection);t.setAlternatingRowColors(True);t.setShowGrid(False)
    t.verticalHeader().setDefaultSectionSize(34);t.setMinimumHeight(130);return t
def rows(t,values):
    sig=tuple(tuple(str(x) for x in r) for r in values)
    if getattr(t,"sig",None)==sig:return
    selected=t.item(t.currentRow(),0)
    selected_id=selected.text() if selected is not None else None
    t.sig=sig;t.setUpdatesEnabled(False);t.setRowCount(len(values))
    for i,r in enumerate(values):
        for j,v in enumerate(r):
            item=W.QTableWidgetItem(str(v));item.setTextAlignment(C.Qt.AlignCenter)
            if str(v).startswith("+"):item.setForeground(G.QColor(GREEN))
            elif str(v).startswith("-"):item.setForeground(G.QColor(RED))
            t.setItem(i,j,item)
    if selected_id is not None:
        matching=next((i for i,r in enumerate(values) if str(r[0])==selected_id),None)
        if matching is not None:t.selectRow(matching)
        else:t.clearSelection();t.setCurrentCell(-1,-1)
    t.setUpdatesEnabled(True)

class Combo(W.QComboBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        painter=G.QPainter(self);painter.setRenderHint(G.QPainter.Antialiasing);painter.setPen(C.Qt.NoPen);painter.setBrush(G.QColor(MUTED))
        x=self.width()-14;y=self.height()/2
        painter.drawPolygon(G.QPolygonF([C.QPointF(x-4,y-2),C.QPointF(x+4,y-2),C.QPointF(x,y+3)]))
        painter.end()

class CandleChart(W.QWidget):
    viewChanged=C.Signal(int,int)
    def __init__(self):
        super().__init__();self.candles=[];self.positions=[];self.bid=None;self.ask=None
        self.count=60;self.offset=0;self.overlay=True;self.cursor=None;self.frame="M5";self.testing=False
        self.setMouseTracking(True);self.setMinimumHeight(190);self.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Expanding)
    def data(self,candles,positions,bid,ask):
        if (self.candles,self.positions,self.bid,self.ask)!=(candles,positions,bid,ask):
            self.candles,self.positions,self.bid,self.ask=candles,positions,bid,ask;self.update()
    def change(self,delta=0,pan=0):
        self.count=max(18,min(120,self.count+delta));self.offset=max(0,min(max(0,len(self.candles)-self.count),self.offset+pan))
        self.viewChanged.emit(self.count,self.offset);self.update()
    def wheelEvent(self,e):self.change(-8 if e.angleDelta().y()>0 else 8);e.accept()
    def mouseMoveEvent(self,e):
        self.cursor=e.position() if hasattr(e,"position") else e.localPos();self.update()
    def leaveEvent(self,e):self.cursor=None;self.update()
    def paintEvent(self,e):
        p=G.QPainter(self);p.setRenderHint(G.QPainter.Antialiasing);p.fillRect(self.rect(),G.QColor("#0d1521"))
        w,h=self.width(),self.height();plot=C.QRectF(12,13,max(1,w-102),max(1,h-49))
        data=self.candles[max(0,len(self.candles)-self.offset-self.count):len(self.candles)-self.offset]
        p.setFont(G.QFont("Segoe UI",9))
        if not data:
            p.setPen(G.QColor(MUTED));p.drawText(self.rect(),C.Qt.AlignCenter,"لا توجد شموع متصلة • MT5");return
        lo=min(r["low"] for r in data);hi=max(r["high"] for r in data)
        live_bid=self.bid if self.offset==0 and self.bid is not None and math.isfinite(self.bid) else None
        if live_bid is not None:
            lo=min(lo,live_bid);hi=max(hi,live_bid)
        pad=max((hi-lo)*.09,.05);lo-=pad;hi+=pad;span=hi-lo
        height=plot.height()*.82; price_y=lambda v:plot.top()+(hi-v)*height/span
        # Keep a visible price-axis gutter plus a future space after the latest candle.
        blank=min(58,max(28,plot.width()*.08))
        step=max(1,(plot.width()-blank)/len(data))
        quote_y=price_y(live_bid) if live_bid is not None else -100
        p.setPen(G.QPen(G.QColor("#293b4e"),1));p.drawLine(C.QPointF(plot.right(),plot.top()),C.QPointF(plot.right(),plot.bottom()))
        for i in range(5):
            price=hi-span*i/4;y=price_y(price);p.setPen(G.QPen(G.QColor("#253346"),1,C.Qt.DotLine))
            p.drawLine(C.QPointF(plot.left(),y),C.QPointF(plot.right(),y))
            if abs(y-quote_y)>21:
                p.setPen(G.QColor(MUTED));p.drawText(C.QRectF(plot.right()+8,y-9,78,18),C.Qt.AlignVCenter|C.Qt.AlignHCenter,f"{price:.2f}")
        maxvol=max(1,max(r["tick_volume"] for r in data));avg=data[0]["close"];path=G.QPainterPath()
        for i,r in enumerate(data):
            x=plot.left()+step*(i+.5);color=G.QColor(GREEN if r["close"]>=r["open"] else RED)
            p.setPen(G.QPen(color,1));p.drawLine(C.QPointF(x,price_y(r["high"])),C.QPointF(x,price_y(r["low"])))
            top=min(price_y(r["open"]),price_y(r["close"]));bottom=max(price_y(r["open"]),price_y(r["close"]))
            bw=max(1,min(11,step*.63));p.fillRect(C.QRectF(x-bw/2,top,bw,max(2,bottom-top)),color)
            color.setAlpha(100);vh=plot.height()*.13*r["tick_volume"]/maxvol
            p.fillRect(C.QRectF(x-bw/2,plot.bottom()-vh,bw,vh),color)
            avg+=2/22*(r["close"]-avg)
            if i:path.lineTo(x,price_y(avg))
            else:path.moveTo(x,price_y(avg))
        if self.overlay:
            p.setPen(G.QPen(G.QColor(GOLD),1.6));p.drawPath(path)
            levels=[(min(r["low"] for r in data[-20:]),"S",MUTED),(max(r["high"] for r in data[-20:]),"R",MUTED)]
            for pos in self.positions:
                levels += [(pos.get("sl",0),"SL",RED),(pos.get("tp",0),"TP",GREEN)]
            for val,name,col in levels:
                if lo<val<hi:
                    y=price_y(val);p.setPen(G.QPen(G.QColor(col),1,C.Qt.DashLine));p.drawLine(C.QPointF(plot.left(),y),C.QPointF(plot.right(),y))
                    p.drawText(C.QPointF(plot.left()+3,y-3),name)
        if live_bid is not None and lo<=live_bid<=hi:
            y=price_y(live_bid);p.setPen(G.QPen(G.QColor(GREEN),1,C.Qt.DotLine));p.drawLine(C.QPointF(plot.left(),y),C.QPointF(plot.right(),y))
            p.fillRect(C.QRectF(plot.right()+7,y-10,76,20),G.QColor("#17634f"));p.setPen(G.QColor(TEXT));p.drawText(C.QRectF(plot.right()+7,y-10,76,20),C.Qt.AlignCenter,f"{live_bid:.2f}")
        for i in (0,len(data)//2,len(data)-1):
            x=plot.left()+step*(i+.5);p.setPen(G.QColor(MUTED));p.drawText(C.QRectF(max(4,min(x-36,plot.right()-72)),plot.bottom()+6,72,17),C.Qt.AlignCenter,fmt_time(data[i]["time"])[6:])
        if self.cursor and plot.contains(self.cursor) and self.cursor.x()<plot.right()-blank:
            x,y=self.cursor.x(),self.cursor.y();i=max(0,min(len(data)-1,int((x-plot.left())/step)));r=data[i]
            p.setPen(G.QPen(G.QColor("#8da2b9"),1,C.Qt.DashLine));p.drawLine(C.QPointF(x,plot.top()),C.QPointF(x,plot.bottom()));p.drawLine(C.QPointF(plot.left(),y),C.QPointF(plot.right(),y))
            msg=f"{fmt_time(r['time'])} UTC  •  O {r['open']:.2f}  H {r['high']:.2f}  L {r['low']:.2f}  C {r['close']:.2f}"
            p.fillRect(C.QRectF(12,12,min(plot.width(),440),23),G.QColor("#24374a"));p.setPen(G.QColor(TEXT));p.drawText(C.QRectF(16,12,min(plot.width()-4,436),23),C.Qt.AlignVCenter,msg)

class Terminal(W.QMainWindow):
    def __init__(self,testing=False,settings=None):
        super().__init__();self.testing=testing;self.settings=settings or Settings();self.config=self.settings.snapshot()
        self.bridge=GoldMT5Connector();self.journal=Journal(":memory:" if testing else None)
        self.ai=AIEngine();self.controller=Controller(self.bridge,self.settings,self.journal,self.ai)
        self.telegram=Telegram(self.settings,self.controller,self.journal);self.controller.notify=self.telegram.notify
        self.mode=self.config.get("workspace_mode") or ("LIVE" if self.config["last_profile"].startswith("LIVE|") else "DEMO");self.stop_epoch=0
        self.config=workspace_config(self.config,self.mode)
        self.events=queue.Queue();self.lab_running=False;self.busy=False;self.polling=False;self.closing=False;self.allow_close=False;self.cancel_restore=False
        self.status={};self.portfolio=None;self.stats=[];self.logs=[];self.paper={};self.pending_send=False;self.coach_report={};self.coach_observed={};self.telemetry={};self.metadata_at=0
        self.history_rows=[];self.history_key=None;self.history_loading=False;self.history_at=0;self.candles=[];self.chart_at=0;self.portfolio_at=0;self.generation=0;self.page="Overview";self.page_widgets={};self.fields={};self.bound_fields=[]
        self.live_data=None;self.live_loading=False;self.live_frame=None;self.live_received=0.;self.frame_name=self.config.get("chart_frame","M5");self.last_poll=0;self.active=False;self.signal={};self.reason="بانتظار الربط"
        self.setWindowTitle("GOLD AI  |  Trading Terminal");self.setWindowFlags(C.Qt.Window|C.Qt.FramelessWindowHint)
        self.setMinimumSize(980,600);self.resize(1366,768);self.build_shell();self.theme();self.navigate("Overview")
        self.shortcut("F11",self.fullscreen);self.shortcut("Escape",lambda:self.showNormal() if self.isFullScreen() else None)
        self.shortcut("Ctrl+Q",self.request_exit)
        if not testing:
            threading.Thread(target=self.controller.run,daemon=True).start();threading.Thread(target=self.controller.run_monitor,daemon=True).start();self.controller.trainer.start_worker()
            self.timer=C.QTimer(self);self.timer.timeout.connect(self.pump);self.timer.start(80)
            self.live_timer=C.QTimer(self);self.live_timer.timeout.connect(self.poll_live);self.live_timer.start(350)
            self.poll_timer=C.QTimer(self);self.poll_timer.timeout.connect(self.poll);self.poll_timer.start(1000)
            C.QTimer.singleShot(400,self.restore)
        if self.settings.warning:self.toast(self.settings.warning,True)
    def shortcut(self,key,fn):
        cls=getattr(G,"QShortcut",None) or W.QShortcut
        obj=cls(G.QKeySequence(key),self);obj.activated.connect(fn)
    def theme(self):
        accent=GOLD if self.mode=="LIVE" else "#5bd9bc";surface="#211f25" if self.mode=="LIVE" else PANEL;base="#141318" if self.mode=="LIVE" else BG
        sidebg="#211c24" if self.mode=="LIVE" else "#101925";metricbg="#25232b" if self.mode=="LIVE" else "#172231"
        self.setStyleSheet(f"""
        QWidget {{color:{TEXT};font-family:"Segoe UI","Noto Sans Arabic",sans-serif;font-size:13px;}}
        QMainWindow,QWidget#root {{background:{base};}}
        QFrame#sidebar {{background:{sidebg};border:0;border-left:1px solid {EDGE};}}
        QFrame#top {{background:{sidebg};border:0;border-bottom:1px solid {EDGE};}}
        QFrame#card,QFrame#metric {{background:{surface};border:1px solid {EDGE};border-radius:11px;}}
        QFrame#metric {{background:{metricbg};}}
        QFrame#hero {{background:#182939;border:1px solid #34495c;border-radius:11px;}}
        QLabel {{background:transparent;border:none;}}
        QLabel[kind="title"] {{font-size:23px;font-weight:700;}}
        QLabel[kind="section"] {{font-size:16px;font-weight:650;}}
        QLabel[kind="metric"] {{font-size:25px;font-weight:700;color:{TEXT};}}
        QLabel[kind="brand"] {{font-size:22px;font-weight:800;color:{GOLD};}}
        QLabel[kind="muted"] {{color:{MUTED};font-size:12px;}}
        QLabel[kind="accent"] {{color:{accent};font-weight:650;}}
        QLabel[kind="success"] {{color:{GREEN};font-weight:650;}}
        QLabel[kind="danger"] {{color:{RED};font-weight:650;}}
        QPushButton {{background:#25364a;border:1px solid #344961;border-radius:7px;padding:5px 12px;font-weight:600;}}
        QPushButton:hover {{background:#344a60;border-color:{accent};}}
        QPushButton:pressed {{background:#192635;}}
        QPushButton:disabled {{background:#17212d;color:#637487;border-color:#26313e;}}
        QPushButton[kind="primary"] {{background:{accent};color:#10221f;border-color:{accent};}}
        QPushButton[kind="primary"]:hover {{background:#dbf6ed;}}
        QPushButton[kind="buy"] {{background:#167153;border-color:#20956f;color:white;}}
        QPushButton[kind="sell"] {{background:#783b49;border-color:#9c4b5c;color:white;}}
        QPushButton[kind="danger"] {{background:#382530;color:{RED};border-color:#74434d;}}
        QPushButton[kind="nav"] {{text-align:right;background:transparent;border:none;color:{MUTED};padding:10px 13px;border-radius:7px;}}
        QPushButton[kind="nav"]:checked {{background:#243a49;color:{accent};border-right:3px solid {accent};}}
        QPushButton[kind="nav"]:hover {{background:#1b2b3a;color:{TEXT};}}
        QPushButton[kind="mode"] {{background:#182635;color:{MUTED};}}
        QPushButton[kind="mode"]:checked {{color:#111a20;background:{accent};border-color:{accent};}}
        QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox,QPlainTextEdit {{background:#0e1824;border:1px solid #304259;border-radius:7px;padding:7px 10px;selection-background-color:#37695e;}}
        QLineEdit:focus,QComboBox:focus {{border:1px solid {accent};}}
        QComboBox {{padding:7px 30px 7px 12px;min-height:20px;}}
        QComboBox::down-arrow {{image:none;}}
        QComboBox::drop-down {{subcontrol-origin:padding;subcontrol-position:top right;width:26px;border-left:1px solid #344961;}}
        QFrame#aiCard {{background:#211c27;border:1px solid #754451;border-radius:11px;}}
        QComboBox QAbstractItemView {{background:#172537;selection-background-color:#304b5a;color:{TEXT};}}
        QTableWidget {{background:#111c29;alternate-background-color:#162433;border:1px solid {EDGE};border-radius:8px;selection-background-color:#314a5e;}}
        QHeaderView::section {{background:#213447;color:#b8cbdc;border:none;padding:9px;font-weight:600;}}
        QTabWidget::pane {{border:0;}} QTabBar::tab {{background:#182536;color:{MUTED};padding:10px 17px;border-radius:6px;margin:2px;}}
        QTabBar::tab:selected {{background:#284454;color:{accent};}}
        QScrollArea,QScrollArea > QWidget > QWidget,QWidget#formContent {{border:0;background:{base};}} QScrollBar:vertical {{width:8px;background:#101b28;border:0;}}
        QScrollBar::handle:vertical {{background:#3a5064;border-radius:4px;min-height:26px;}}
        QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {{height:0;}}
        QCheckBox {{spacing:9px;padding:5px;}} QToolTip {{background:#22354a;color:{TEXT};border:1px solid {EDGE};}}
        QMessageBox,QInputDialog,QFileDialog {{background:#152130;}}
        QPushButton:disabled {{background:#17212d;color:#637487;border-color:#26313e;}}
        """)
    def build_shell(self):
        root=W.QWidget();root.setObjectName("root");self.setCentralWidget(root);outer=vl(root,0,0)
        top=frame("top");top.setFixedHeight(64);bar=hl(top,12,8)
        self.exit_btn=button("×  خروج",self.request_exit,"danger",34);bar.addWidget(self.exit_btn)
        bar.addWidget(button("—",self.showMinimized,height=34));bar.addWidget(button("⛶",self.fullscreen,height=34))
        self.conn=label("● غير متصل","muted");bar.addSpacing(8);bar.addWidget(self.conn);bar.addStretch(1)
        self.demo_btn=button("DEMO  تجريبي",lambda:self.switch_mode("DEMO"),"mode");self.live_btn=button("LIVE  حقيقي",lambda:self.switch_mode("LIVE"),"mode")
        for b in (self.demo_btn,self.live_btn):b.setCheckable(True);b.setMinimumWidth(128);bar.addWidget(b)
        bar.addStretch(1);brand=label("◆  GOLD AI","brand");bar.addWidget(brand);bar.addWidget(label("EXNESS\nXAUUSDm","muted"))
        outer.addWidget(top);body=W.QWidget();body_l=hl(body,0,0);outer.addWidget(body,1)
        main=W.QWidget();main_l=vl(main,16,7);body_l.addWidget(main,1)
        head=W.QWidget();head.setFixedHeight(35);h=hl(head);self.subtitle=label("","muted");h.addWidget(self.subtitle);h.addStretch(1);self.title=label("","title");h.addWidget(self.title);main_l.addWidget(head)
        self.workspace_note=label("","accent",True);self.workspace_note.setFixedHeight(24);main_l.addWidget(self.workspace_note)
        self.stack=W.QStackedWidget();main_l.addWidget(self.stack,1)
        footer=hl();self.banner=label("جاهز","muted");self.banner.setWordWrap(False);self.banner.setSizePolicy(W.QSizePolicy.Ignored,W.QSizePolicy.Preferred);footer.addWidget(self.banner,1)
        self.engine_footer=label("المحرك متوقف","muted");footer.addWidget(self.engine_footer);main_l.addLayout(footer)
        side=frame("sidebar");side.setFixedWidth(198);sl=vl(side,13,7);body_l.addWidget(side)
        self.side_status=label("مساحة التداول","section");sl.addWidget(self.side_status);sl.addWidget(label("الذهب • حساب Standard","muted"))
        self.nav={}
        for key,(title,_) in PAGES.items():
            b=button(title,lambda k=key:self.navigate(k),"nav",43);b.setCheckable(True);sl.addWidget(b);self.nav[key]=b
        sl.addStretch(1);self.side_account=label("—","accent",True);sl.addWidget(self.side_account)
        self.side_state=label("","muted",True);sl.addWidget(self.side_state);sl.addWidget(label("GOLD AI  /  "+VERSION,"muted"))
    def toast(self,message,error=False):
        self.banner.setText(safe_text(str(message),[self.config.get("telegram_token",""),self.config.get("openrouter_key","")],220))
        self.banner.setStyleSheet("color:"+ (RED if error else GREEN));self.banner.setToolTip(self.banner.text())
    def fullscreen(self):
        if self.isFullScreen():self.showNormal()
        else:self.showFullScreen()
    def mode_buttons(self):
        self.demo_btn.setChecked(self.mode=="DEMO");self.live_btn.setChecked(self.mode=="LIVE")
        live=self.mode=="LIVE";self.side_status.setText("التداول الحقيقي" if live else "التداول التجريبي")
        self.workspace_note.setText("LIVE  |  أموال حقيقية • التنفيذ مقفل حتى التأكيد المحلي" if live and not self.bridge.permit else "LIVE  |  أموال حقيقية • تفعيل الجلسة" if live else "DEMO  |  بيئة اختبار • لا أموال حقيقية")
    def navigate(self,key):
        if key not in PAGES:return
        self.page=key;self.last_status_signature=None
        if key not in self.page_widgets:
            widget=getattr(self,"page_"+key.lower())();self.page_widgets[key]=widget;self.stack.addWidget(widget)
        self.stack.setCurrentWidget(self.page_widgets[key]);self.title.setText(PAGES[key][0]);self.subtitle.setText(PAGES[key][1])
        for k,b in self.nav.items():b.setChecked(k==key)
        self.mode_buttons();self.render()
        if key=="Positions" and not self.testing:self.queue_history()
    def clear_pages(self):
        for w in self.page_widgets.values():self.stack.removeWidget(w);w.deleteLater()
        self.page_widgets={};self.fields={};self.bound_fields=[];self.navigate("Overview")
    def scroll(self,w):
        a=W.QScrollArea();a.setWidgetResizable(True);w.setObjectName("formContent");a.viewport().setAutoFillBackground(False);a.setWidget(w);return a
    def tabbed(self,tabs):
        t=W.QTabWidget();t.setLayoutDirection(C.Qt.RightToLeft)
        for name,w in tabs:t.addTab(w,name)
        return t
    def card(self,title=None,sub=None):
        f=frame();l=vl(f)
        if title:l.addWidget(heading(title,sub))
        return f,l
    def controls(self,l,items):
        r=hl()
        for title,fn,kind in items:r.addWidget(button(title,fn,kind))
        r.addStretch(1);l.addLayout(r);return r
    def page_overview(self):
        w=W.QWidget();l=vl(w,0,10)
        metrics=hl(spacing=10);self.metrics=[]
        for title in ("الرصيد","قيمة الحساب الحالية","صافي اليوم · البوت","مراكز الذهب"):
            m=frame("metric");m.setFixedHeight(86);ml=vl(m,12,3);ml.addWidget(label(title,"muted"));v=label("—","metric");ml.addWidget(v);self.metrics.append(v);metrics.addWidget(m,1)
        l.addLayout(metrics)
        middle=hl(spacing=10);chartcard,cl=self.card();chartcard.setSizePolicy(W.QSizePolicy.Expanding,W.QSizePolicy.Expanding)
        cr=hl();cr.addWidget(label("XAUUSDm","section"));self.quote=label("—","accent");cr.addWidget(self.quote);cr.addStretch(1)
        self.frame_combo=Combo();self.frame_combo.setLayoutDirection(C.Qt.LeftToRight);self.frame_combo.setFixedWidth(124);self.frame_combo.addItems(FRAMES);self.frame_combo.setCurrentText(self.frame_name);self.frame_combo.currentTextChanged.connect(self.set_frame);cr.addWidget(self.frame_combo)
        cl.addLayout(cr);self.chart=CandleChart();self.chart.frame=self.frame_name
        cfg=self.config;self.chart.count=cfg.get("chart_count",48);self.chart.offset=cfg.get("chart_offset",0);self.chart.overlay=cfg.get("overlay",True);self.chart.viewChanged.connect(self.chart_view)
        cl.addWidget(self.chart,1);tools=hl(spacing=4)
        for title,fn in [("−",lambda:self.chart.change(8)),("+",lambda:self.chart.change(-8)),("‹",lambda:self.chart.change(pan=10)),("›",lambda:self.chart.change(pan=-10))]:
            b=button(title,fn,height=28);b.setFixedWidth(35);tools.addWidget(b)
        self.overlay=W.QCheckBox("EMA / S-R / SL-TP");self.overlay.setChecked(self.chart.overlay);self.overlay.toggled.connect(self.overlay_change);tools.addWidget(self.overlay)
        tools.addStretch(1);self.chart_info=label("شمعة حية • UTC","muted");tools.addWidget(self.chart_info);cl.addLayout(tools);middle.addWidget(chartcard,7)
        engine,el=self.card("محرك التنفيذ")
        engine.setMinimumWidth(260);engine.setMaximumWidth(322)
        self.engine=label("■ متوقف","section");el.addWidget(self.engine);self.strategy=label("—","accent",True);el.addWidget(self.strategy)
        self.ai_status=label("—","muted",True);el.addWidget(self.ai_status);el.addSpacing(4)
        self.risk_hint=label("ملف المخاطر —","muted",True);el.addWidget(self.risk_hint)
        self.signal_label=label("بانتظار السوق","section",True);el.addWidget(self.signal_label)
        self.signal_reason=label("بانتظار الربط","muted",True);self.signal_reason.setMinimumHeight(42);self.signal_reason.setMaximumHeight(70);el.addWidget(self.signal_reason)
        self.scan_label=label("آخر فحص —","muted",True);el.addWidget(self.scan_label);el.addStretch(1);self.monitor=label("مراقب الخروج —","muted",True);el.addWidget(self.monitor)
        el.addWidget(button("اختيار الاستراتيجية",lambda:self.navigate("Strategies")))
        middle.addWidget(engine,3);l.addLayout(middle,1)
        action,al=self.card();al.setContentsMargins(12,9,12,9);ar=hl();self.start_btn=button("▶ تشغيل الدخول",self.start,"primary",40);ar.addWidget(self.start_btn)
        ar.addWidget(button("■ إيقاف الدخول",self.stop,"danger",40));ar.addWidget(button("التداول التلقائي",lambda:self.select_school("LocalAuto",True),"secondary",40))
        ar.addStretch(1);ar.addWidget(button("إغلاق طارئ",self.emergency,"danger",40));al.addLayout(ar)
        manual=hl();manual.addWidget(label("تنفيذ يدوي","section"));self.lot=edit(cfg.get("manual_lot",0));self.lot.setFixedWidth(77);manual.addWidget(label("Lot (0 = حسب المخاطر)","muted"));manual.addWidget(self.lot)
        self.buy=button("BUY  شراء",lambda:self.manual("BUY"),"buy");self.sell=button("SELL  بيع",lambda:self.manual("SELL"),"sell")
        manual.addWidget(self.buy);manual.addWidget(self.sell);manual.addStretch(1);self.manual_note=label("تأكيد قبل التنفيذ","muted");manual.addWidget(self.manual_note);al.addLayout(manual);l.addWidget(action)
        return w
    def combo(self,items,default="all"):
        box=Combo()
        for title,key in items:box.addItem(title,key)
        i=box.findData(default)
        if i>=0:box.setCurrentIndex(i)
        box.setMinimumWidth(128);box.setLayoutDirection(C.Qt.LeftToRight)
        return box
    def help_button(self,title,desc):
        b=button("!",lambda:W.QMessageBox.information(self,title,desc),"secondary",28)
        b.setFixedSize(26,26);b.setStyleSheet("padding:0px;");b.setToolTip(desc);return b
    def search(self,placeholder):
        e=edit();e.setPlaceholderText(placeholder);e.setClearButtonEnabled(True);return e
    def period_controls(self,l,default,on_change):
        period=self.combo(PERIODS,default);l.addWidget(period)
        start=W.QDateEdit(C.QDate.currentDate().addDays(-6));end=W.QDateEdit(C.QDate.currentDate())
        for e in (start,end):
            e.setCalendarPopup(True);e.setDisplayFormat("yyyy-MM-dd");e.setVisible(False);l.addWidget(e)
            e.dateChanged.connect(lambda _:on_change())
        def changed(_):
            for e in (start,end):e.setVisible(period.currentData()=="custom")
            on_change()
        period.currentIndexChanged.connect(changed)
        return period,start,end
    def period_bounds(self,controls):
        p,a,b=controls
        return bounds(p.currentData(),custom=(a.date().toString("yyyy-MM-dd"),b.date().toString("yyyy-MM-dd")))
    def page_strategies(self):
        w=W.QWidget();l=vl(w,0,10);intro,il=self.card("اختيار محرك الدخول","اختيار الطريقة يحفظ للحساب الحالي؛ التنفيذ لا يبدأ إلا بأمر تشغيل.");self.school_label=label("—","accent");il.addWidget(self.school_label);l.addWidget(intro)
        filters=hl();self.school_filter=self.combo([("كل الاستراتيجيات","all"),("محلي","local"),("سكالب","scalp"),("زمني","time"),("AI","ai")]);self.school_search=self.search("بحث عن استراتيجية");filters.addWidget(self.school_filter);filters.addWidget(self.school_search,1);l.addLayout(filters)
        area=W.QWidget();self.school_grid=W.QGridLayout(area);g=self.school_grid;g.setContentsMargins(0,0,0,0);g.setSpacing(9);self.school_buttons={};self.school_cards={}
        for i,(key,(name,desc,mode)) in enumerate(CATALOG.items()):
            f,fl=self.card();f.setObjectName("aiCard" if requires_ai(key) else "card")
            top=hl();top.addWidget(label(name,"section",True),1);top.addWidget(self.help_button(name,desc+"\n"+("يستخدم OpenRouter وقد يستهلك الرصيد." if requires_ai(key) else "حسابات محلية؛ لا يرسل طلب OpenRouter.")+"\nلا تضمن القاعدة نتيجة الصفقة."));fl.addLayout(top)
            fl.addWidget(label(mode,"danger" if requires_ai(key) else "success"));fl.addWidget(label(desc,"muted",True),1)
            btn=button("اختيار",lambda k=key:self.select_school(k));self.school_buttons[key]=btn;fl.addWidget(btn)
            self.school_cards[key]=f;g.addWidget(f,i//3,i%3)
        self.school_filter.currentIndexChanged.connect(self.filter_schools);self.school_search.textChanged.connect(self.filter_schools)
        l.addWidget(self.scroll(area),1);return w
    def filter_schools(self,*_):
        kind=self.school_filter.currentData();query=self.school_search.text().casefold();i=0
        for key,f in self.school_cards.items():
            visible=(kind=="all" or kind=="ai" and requires_ai(key) or kind=="local" and not requires_ai(key) or kind=="scalp" and key in SCALP_MODES or kind=="time" and key=="SessionBreakout") and query in (" ".join(CATALOG[key])+" "+key).casefold()
            f.setVisible(visible)
            if visible:self.school_grid.removeWidget(f);self.school_grid.addWidget(f,i//3,i%3);i+=1
    def page_positions(self):
        w=W.QWidget();l=vl(w,9,10);f,fl=self.card("المراكز المفتوحة للبرنامج","لا يدير البرنامج الصفقات الخارجية.")
        pf=hl();self.pos_side=self.combo(SIDES);self.pos_result=self.combo(RESULTS);self.pos_search=self.search("رقم المركز")
        for a in (self.pos_side,self.pos_result,self.pos_search):pf.addWidget(a)
        fl.addLayout(pf);self.pos_table=table(["رقم المركز","الاتجاه","Lot","الدخول","SL","TP","الربح"]);fl.addWidget(self.pos_table,1)
        self.controls(fl,[("إغلاق المركز المحدد",self.close_one,"danger"),("تحديث",self.force_poll,"secondary"),("إغلاق طارئ",self.emergency,"danger")]);l.addWidget(f,1)
        hist=W.QWidget();hist_layout=vl(hist,9,10);h,hs=self.card("سجل الإغلاقات","عمليات الوسيط؛ صافي الإغلاق لا يشمل بالضرورة تكلفة الدخول.")
        hf=hl();self.history_period=self.period_controls(hf,"7",self.history_changed);self.history_side=self.combo(SIDES);self.history_result=self.combo(RESULTS);hf.addWidget(self.history_side);hf.addWidget(self.history_result);hs.addLayout(hf)
        hf2=hl();self.history_school=self.combo([("كل الاستراتيجيات","all"),("غير معروفة","unknown"),("يدوي","Manual")]+[(v[0],k) for k,v in CATALOG.items()]);self.history_search=self.search("رقم العملية / المركز");hf2.addWidget(self.history_school);hf2.addWidget(self.history_search,1);hf2.addWidget(button("تحديث السجل",self.history_changed));hs.addLayout(hf2)
        self.history_note=label("اختر الفترة؛ سجل UTC","muted");hs.addWidget(self.history_note)
        self.exit_table=table(["رقم العملية","UTC","الاتجاه","الاستراتيجية","Lot","السعر","صافي الإغلاق"]);hs.addWidget(self.exit_table,1);hist_layout.addWidget(h,1)
        for combo in (self.pos_side,self.pos_result,self.history_side,self.history_result,self.history_school):combo.currentIndexChanged.connect(lambda _:self.render())
        for e in (self.pos_search,self.history_search):e.textChanged.connect(lambda _:self.render())
        self.position_tabs=self.tabbed([("المراكز المفتوحة",w),("سجل الإغلاقات",hist)])
        self.position_tabs.currentChanged.connect(lambda _:self.queue_history() if not self.testing else None)
        return self.position_tabs
    def history_changed(self,*_):
        self.history_at=0;self.history_key=None;self.history_rows=[];self.render()
        if not self.testing:self.queue_history()
    def queue_history(self):
        if self.history_loading or self.closing or self.busy or self.page!="Positions" or self.position_tabs.currentIndex()!=1 or not self.verified():return
        try:
            a,b=self.period_bounds(self.history_period)
            if a>b:raise ValueError("الفترة لا تشمل تاريخاً متاحاً")
        except Exception as e:self.history_note.setText(str(e));return
        # Use date range identity independent of current second.
        key=(self.status["identity"],self.history_period[0].currentData(),a.date(),b.date())
        if key==self.history_key and time.monotonic()-self.history_at<20:return
        gen=self.generation;identity=self.status["identity"];self.history_loading=True
        self.history_note.setText("جارٍ تحميل السجل من الوسيط…")
        def work():
            try:
                with self.bridge.lock:
                    if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
                    data=self.bridge.history(a,b);account=self.bridge.account_key()
                    if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
                labels=self.journal.entry_labels(account,[d["position"] for d in data])
                for d in data:
                    school,side=labels.get(d["position"],("unknown","—"))
                    d["school"]=school
                    if side in ("BUY","SELL"):d["side"]=side
                self.events.put(("history",gen,(key,data),None,None))
            except Exception as exc:self.events.put(("history_error",gen,(key,str(exc)),None,None))
        threading.Thread(target=work,daemon=True).start()
    def field_value(self,e):
        return e.isChecked() if isinstance(e,W.QCheckBox) else e.text()
    def register_fields(self,inputs):
        for k,e in inputs.items():self.bound_fields.append([k,e,self.field_value(e)])
    def sync_fields(self):
        for item in self.bound_fields:
            k,e,previous=item
            value=self.config.get(k,DEFAULTS.get(k,""))
            new=bool(value) if isinstance(e,W.QCheckBox) else str(value)
            if self.field_value(e)==previous and new!=previous:
                if isinstance(e,W.QCheckBox):e.setChecked(new)
                else:e.setText(new)
            item[2]=new
            derived={"risk_budget","max_daily_loss","max_drawdown_usd","max_loss_streak","max_daily_trades","cooldown_seconds","max_lot","min_reward_risk","risk_equity_pct","strict_mode","scalp_profit_usd","max_hold_seconds","break_even_usd","trailing_start_usd","trailing_distance","weekly_profit_limit","max_weekly_loss","profit_lock_start","profit_lock_fraction","max_floating_loss"}
            if k in derived:
                preset=self.config.get("risk_preset","custom")
                optional={"weekly_profit_limit","max_weekly_loss","profit_lock_start","profit_lock_fraction","max_floating_loss"}
                e.setEnabled(preset=="custom" or k in optional and preset not in ("goal","goal_test"))
    def mark_saved(self,inputs):
        for item in self.bound_fields:
            if item[0] in inputs and item[1] is inputs[item[0]]:
                item[2]=self.field_value(item[1])
    def form(self,title,desc,fields,checks=(),strings=(),save=None,extra=None):
        w=W.QWidget();l=vl(w,9,10);f,fl=self.card(title,desc);grid=W.QGridLayout();grid.setSpacing(9);inputs={}
        for i,(title,key) in enumerate(fields):
            holder=W.QWidget();h=vl(holder,0,4);row=hl();row.addWidget(label(title,"muted",True),1);
            if key in HELP:row.addWidget(self.help_button(title,HELP[key]))
            h.addLayout(row);e=edit(self.config.get(key,""));inputs[key]=e;h.addWidget(e);cols=3 if len(fields)>8 else 2;grid.addWidget(holder,i//cols,i%cols)
        fl.addLayout(grid)
        for title,key in checks:
            c=W.QCheckBox(title);c.setChecked(bool(self.config.get(key)));row=hl();row.addWidget(c,1);
            if key in HELP:row.addWidget(self.help_button(title,HELP[key]))
            fl.addLayout(row);inputs[key]=c
        for title,key in strings:
            row=hl();row.addWidget(label(title,"muted"),1);
            if key in HELP:row.addWidget(self.help_button(title,HELP[key]))
            fl.addLayout(row);e=edit(self.config.get(key,""));inputs[key]=e;fl.addWidget(e)
        self.register_fields(inputs)
        if extra:extra(fl,inputs)
        if save in ("risk","exit"):
            fl.addWidget(label("القيم اليدوية محفوظة. في الملف التلقائي الحقول المعطلة محسوبة تلقائياً، وتظهر في تبويب الإعدادات التلقائية.","muted",True))
        fl.addWidget(button("حفظ الإعدادات",lambda:self.save_form(inputs,[k for _,k in fields],save),"primary"))
        l.addWidget(f);l.addStretch(1);return self.scroll(w)
    def page_risk(self):
        presets=W.QWidget();pl=vl(presets,9)
        f,fl=self.card("الإعدادات التلقائية","اختر ملفاً واحداً. تتغير الحدود مع قيمة الحساب؛ لا يتم رفع اللوت لتعويض الخسائر.")
        self.preset_buttons={}
        grid=W.QGridLayout();grid.setSpacing(10)
        descs={"conservative":"انتقائي · سقف منخفض للمخاطرة","balanced":"اختبار متوازن · سقف أعلى نسبياً","scalp":"فحص سريع · مدة قصيرة للصفقة","adaptive":"Demo · يختار التداول التلقائي + مرشح مختبر","goal":"الهدف واللوت منك · باقي الحدود محسوبة","goal_test":"Demo فقط · اختبار تنفيذ بحد تجريبي مختلف","custom":"تحكم يدوي · الاحتفاظ بقيمك السابقة"}
        for i,k in enumerate((*PROFILES,"custom")):
            item,il=self.card(PROFILES[k][0] if k in PROFILES else "مخصص",descs[k])
            row=hl();b=button("اختيار",lambda k=k:self.select_preset(k),"secondary");self.preset_buttons[k]=b;row.addWidget(b,1)
            row.addWidget(self.help_button("ملف المخاطر",descs[k]+"؛ لا يضمن أرباحاً. أصغر عقد قد يتجاوز الحد، فينتظر المحرك."));il.addLayout(row);grid.addWidget(item,i//3,i%3)
        fl.addLayout(grid);pl.addWidget(f)
        goal,gl=self.card("🎯 هدف الربح + اللوت الثابت","أدخل القيم التي تريدها. الهدف لا يرفع المخاطرة ولا يغير اللوت.")
        gr=hl();self.goal_fields={}
        for title,key in (("هدف الربح اليومي · USD","daily_profit_limit"),("اللوت الثابت · Lot","goal_lot")):
            h=W.QWidget();vlh=vl(h,0,4);r=hl();r.addWidget(label(title,"muted"),1);r.addWidget(self.help_button(title,HELP[key]));vlh.addLayout(r)
            e=edit(self.config.get(key,0));self.goal_fields[key]=e;vlh.addWidget(e);gr.addWidget(h,1)
        self.register_fields(self.goal_fields);gl.addLayout(gr)
        self.goal_test=W.QCheckBox("مختبر التنفيذ (Demo فقط) · سقف 2% لكل صفقة / 4% يومياً")
        self.goal_test.setChecked(self.config.get("risk_preset")=="goal_test" and self.mode=="DEMO");self.goal_test.setEnabled(self.mode=="DEMO");gl.addWidget(self.goal_test)
        self.adaptive_deviation=W.QCheckBox("تكييف الانحراف المسموح (Demo فقط) دون زيادة المخاطرة")
        self.adaptive_deviation.setChecked(self.config.get("adaptive_deviation",True));self.adaptive_deviation.setEnabled(self.mode=="DEMO");gl.addWidget(self.adaptive_deviation)
        gl.addWidget(label("المختبر اختياري للتجربة فقط، ولا يعمل بالحساب الحقيقي. لا يضمن دخولاً أو ربحاً.","muted",True))
        gl.addWidget(button("حفظ وتفعيل ملف الهدف واللوت",self.save_goal,"primary"))
        self.goal_progress=W.QProgressBar();self.goal_progress.setRange(0,100);self.goal_progress.setFormat("%p%");gl.addWidget(self.goal_progress)
        self.goal_note=label("—","muted",True);gl.addWidget(self.goal_note);goal_page=W.QWidget();gpl=vl(goal_page,9);gpl.addWidget(goal);gpl.addStretch(1)
        detail,dl=self.card("الحدود الفعلية لهذا الحساب","القيم تقديرية؛ التنفيذ يعتمد على حساب الوسيط وبيانات السعر الحديثة.")
        self.preset_preview=label("اربط MT5 لعرض القيم تلقائياً.","section",True);dl.addWidget(self.preset_preview)
        for title,desc in (
            ("المخاطرة والعائد","حد خسارة الصفقة محسوب من الأصغر بين الرصيد والسيولة. الهدف مرتبط بمسافة الوقف. لا يقتطع ربحاً ضئيلاً مقابل وقف كبير."),
            ("حماية اليوم والهامش","حد خسارة وتراجع محقق، عدد دخول وسلسلة خسائر وتهدئة. الهامش لا يزيد على ربع المتاح عند الطلب؛ لا يضمن الانزلاق."),
            ("إدارة الخروج","SL/TP لدى الوسيط؛ في الملف التلقائي التعادل بعد 1R والوقف المتحرك بعد 1.5R، مع مسافة ATR. الخروج الزمني قد يخسر."),
            ("التعلم المحلي","التكيفي يعمل مع التداول التلقائي على Demo فقط. لا يغير سقف المخاطرة. عند غياب أدلة كافية ينتظر."),
            ("حساب حقيقي","الملف ليس توصية مالية. يتطلب تفعيل LIVE محلياً، ولا يسمح للتعلم بتغيير قرارات LIVE تلقائياً.")):
            row=hl();row.addWidget(label(title,"muted"),1);row.addWidget(self.help_button(title,desc));dl.addLayout(row)
        pl.addWidget(detail);watch,wl=self.card("مراقب الفرص والحماية","التشخيص يوضح هل غابت الإشارة أم رفضتها الحماية أم تم التنفيذ.")
        self.entry_counters=label("—","section",True);wl.addWidget(self.entry_counters)
        self.entry_reason=label("بانتظار تشغيل الدخول","muted",True);wl.addWidget(self.entry_reason)
        self.shadow_note=label("المحاكاة الصامتة · Demo فقط","muted",True);wl.addWidget(self.shadow_note);watch_page=W.QWidget();wpl=vl(watch_page,9);wpl.addWidget(watch);wpl.addStretch(1);pl.addStretch(1)
        r=self.form("حدود الدخول","القيم 0 تعطل الحدود الاختيارية فقط. حد المخاطرة والخسارة إلزاميان.",RISK,(("وضع الدقة الصارمة","strict_mode"),("السماح بتشغيل Demo من تيليغرام","remote_demo_enabled"),),save="risk")
        e=self.form("سياسة الإغلاق الذكي","تطبق على المراكز الجديدة؛ أوامر SL/TP لدى الوسيط. الربح المستهدف تقديري.",EXIT,save="exit")
        def calendar(fl,inputs):
            fl.addWidget(button("اختيار ملف JSON",lambda:self.pick(inputs["news_file"],"JSON (*.json)")))
            fl.addWidget(button("فحص تغطية التقويم",lambda:self.verify_calendar(inputs["news_file"].text())))
        s=self.form("الجلسات والأخبار","التقويم ملف مستورد؛ عند انتهاء تغطيته يُمنع الدخول إذا كان الحظر مفعلاً.",SESSION,(("تفعيل توقيت الجلسة","session_enabled"),("حظر الأخبار","news_enabled")),(("ملف التقويم","news_file"),),"session",calendar)
        self.risk_tabs=self.tabbed([("الإعدادات التلقائية",self.scroll(presets)),("الهدف واللوت",self.scroll(goal_page)),("مراقب الفرص",self.scroll(watch_page)),("حدود المخاطر",r),("إدارة الخروج",e),("الأخبار والجلسات",s)])
        return self.risk_tabs
    def save_goal(self):
        if not self.verified() or self.busy:self.toast("اربط الحساب أولاً",True);return
        try:
            data={k:num(e.text()) for k,e in self.goal_fields.items()}
            if not all(math.isfinite(v) and v>0 for v in data.values()):raise ValueError("حدد هدفاً ولوتاً موجبين.")
            data["adaptive_deviation"]=self.adaptive_deviation.isChecked() if self.mode=="DEMO" else self.config.get("adaptive_deviation",True)
            data["risk_preset"]="goal_test" if self.goal_test.isChecked() and self.mode=="DEMO" else "goal"
            if not risk_config_valid(effective({**self.config,**data},self.status)):raise ValueError("قيم الملف غير صالحة.")
        except (ValueError,TypeError,OverflowError) as exc:self.toast(str(exc),True);return
        if self.mode=="LIVE" and not self.confirm("LIVE","حفظ الهدف واللوت لهذا الحساب الحقيقي؟ سيظل الدخول بحاجة إلى تشغيل يدوي."):return
        identity=self.status["identity"];mode=self.mode
        def job():
            if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
            contract=self.bridge.contract();lot=data["goal_lot"]
            if lot<contract["min"] or lot>contract["max"] or abs(round(lot/contract["step"])*contract["step"]-lot)>1e-9:raise BridgeError("اللوت غير متوافق مع حد الوسيط الأدنى وخطوة الحجم.")
            if mode=="LIVE":self.controller.set_enabled(False)
            self.controller.apply_settings(data)
        self.submit("حفظ الهدف واللوت",job,lambda _:(self.mark_saved(self.goal_fields),self.toast("تم حفظ الملف · لا يتغير اللوت تلقائياً")))
    def select_preset(self,key):
        if key in ("goal","goal_test"):
            if key=="goal_test" and self.mode!="DEMO":self.toast("مختبر التنفيذ خاص بالديمو",True);return
            self.goal_test.setChecked(key=="goal_test");self.risk_tabs.setCurrentIndex(1)
            self.goal_fields["daily_profit_limit"].setFocus();self.toast("أدخل الهدف واللوت ثم اضغط حفظ وتفعيل");return
        if not self.verified() or self.busy:self.toast("اربط الحساب أولاً",True);return
        if self.mode=="LIVE" and key=="adaptive":self.toast("التعلم التكيفي خاص بالتجريبي",True);return
        if self.mode=="LIVE" and not self.confirm("LIVE","حفظ ملف مخاطر لهذا الحساب الحقيقي؟ سيتوقف الدخول حتى تشغيله يدوياً."):return
        identity=self.status["identity"];mode=self.mode
        def job():
            if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
            if mode=="LIVE":self.controller.set_enabled(False)
            # If custom fields have never been configured, do not arm an invalid profile.
            if key=="custom" and not risk_config_valid(self.settings.snapshot()):self.controller.set_enabled(False)
            self.controller.apply_settings({"risk_preset":key,**({"school":"LocalAuto"} if key=="adaptive" else {})})
        self.submit("حفظ ملف المخاطر",job,lambda _:self.toast("تم حفظ ملف المخاطر"))


    def page_analytics(self):
        st=W.QWidget();sl=vl(st,9);f,fl=self.card("ذاكرة النتائج","نتائج المراكز المؤكدة محلياً؛ السجل القديم يؤرخ وقت اكتشاف الإغلاق. ترتيب التعلم بعد 20 صفقة.")
        sf=hl();self.stats_period=self.period_controls(sf,"all",self.render);self.stats_kind=self.combo([("كل الأنواع","all"),("محلي","local"),("AI","ai"),("سابق / غير معروف","unknown")]);self.stats_sort=self.combo([("حسب الصافي","net"),("حسب العدد","count"),("حسب نسبة الفوز","rate")],"net");sf.addWidget(self.stats_kind);sf.addWidget(self.stats_sort);fl.addLayout(sf)
        self.stats_school=self.combo([("كل الاستراتيجيات","all"),("يدوي","Manual")]+[(v[0],k) for k,v in CATALOG.items()]);fl.addWidget(self.stats_school)
        self.stats_table=table(["الاستراتيجية","العدد","ربح","خسارة","فوز %","الصافي","معامل الربح","التراجع"]);fl.addWidget(self.stats_table,1)
        for box in (self.stats_kind,self.stats_sort,self.stats_school):box.currentIndexChanged.connect(lambda _:self.render())
        fl.addWidget(button("تحديث",self.force_poll));sl.addWidget(f,1)
        def labextra(fl,inputs):
            self.backtest_text=label("اختبار تاريخي محلي • 70% / 30% • Ultra وMicro: آخر ساعتين Tick Replay؛ لا أوامر","muted",True);fl.addWidget(self.backtest_text)
            fl.addWidget(button("اختبار تاريخي",lambda:self.backtest(inputs),"secondary"))
            fl.addWidget(button("اختبار سوق اصطناعي (بدون MT5)",lambda:self.backtest(inputs,synthetic=True),"secondary"))
            self.paper_text=label("Paper متوقف","muted",True);fl.addWidget(self.paper_text)
            self.controls(fl,[("بدء Paper",lambda:self.trade_job("بدء Paper",self.controller.start_paper),"primary"),
              ("إيقاف Paper",lambda:self.submit("إيقاف Paper",self.controller.stop_paper),"secondary"),("إغلاق المحاكاة",lambda:self.submit("إغلاق Paper",lambda:self.controller.stop_paper(True)),"danger")])
        lab=self.form("مختبر التداول","Paper محاكاة فقط، لا ترسل أوامر إلى الوسيط.",LAB,save="lab",extra=labextra)
        cw=W.QWidget();cl=vl(cw,9);card,co=self.card("التدريب والتعلم المحلي",f"DEMO فقط · {len(CANDIDATES)} قاعدة غير Tick · 50% تدريب / 25% تحقق / 25% اختبار نهائي")
        rr=hl();self.coach_state=label("لم يبدأ التدريب","accent",True);rr.addWidget(self.coach_state,1);rr.addWidget(self.help_button("كيف يتعلم؟","اختيار المرشح من التدريب والتحقق ثم اختبار مستقل. نتائج الصفقات المؤكدة قد تحظر المرشح السلبي؛ لا توجد زيادة للمخاطر. نموذج شموع تقريبي، وليس تدريب ذكاء اصطناعي عميق."));co.addLayout(rr)
        self.coach_button=button("تدريب من تاريخ MT5 · حتى 14 يوماً",self.train_coach,"primary");co.addWidget(self.coach_button)
        self.coach_auto=W.QCheckBox("إعادة التدريب التلقائي يومياً عند اختيار الملف التكيفي");self.coach_auto.setChecked(self.config.get("coach_auto",True));self.coach_auto.clicked.connect(self.save_coach_auto);co.addWidget(self.coach_auto)
        self.coach_note=label("لا توجد نتائج تدريب للحساب","muted",True);co.addWidget(self.coach_note)
        self.coach_table=table(["الاستراتيجية","تدريب (صافي)","تحقق (صافي)","اختبار مستقل","نتائج فعلية","تجاوزات تقديرية","حالة"]);co.addWidget(self.coach_table,1)
        cl.addWidget(card,1)
        # Separate, read-only shadow training with persistent account-scoped results.
        tw=W.QWidget();tl=vl(tw,9);tf,tr=self.card("التدريب المباشر · Shadow","تدريب افتراضي فقط، لا أوامر MT5 ولا OpenRouter. كل قاعدة لها حساب افتراضي مستقل واختبار عادي وضغط؛ الأرقام لا تُجمع كرصيد واحد.")
        rr=hl();self.training_state=label("بانتظار الحساب التجريبي","accent",True);rr.addWidget(self.training_state,1)
        rr.addWidget(self.help_button("التعلم التكيفي","اختبار قواعد الدخول المحلية مع خروج 60 / 300 ثانية. وزن النتائج المغلقة الحديثة أعلى؛ تقييم حالة السوق والعينة والربح بعد التكاليف العادية والمشددة. الانقطاعات تلغي الصفقات غير المكتملة دون افتراض سعر خروج. لا يعتمد أي نموذج للتنفيذ الحقيقي."))
        tr.addLayout(rr)
        vals=hl();vals.addWidget(label("لوت المحاكاة"));self.training_lot=W.QLineEdit(str(self.config.get("training_lot",.01)));self.training_lot.setMaximumWidth(110);vals.addWidget(self.training_lot)
        vals.addWidget(label("رصيد افتراضي USD"));self.training_balance=W.QLineEdit(str(self.config.get("training_balance",100.)));self.training_balance.setMaximumWidth(135);vals.addWidget(self.training_balance);vals.addStretch(1);tr.addLayout(vals)
        bb=hl();self.training_start=button("▶ تشغيل التدريب",lambda:self.toggle_training(True),"primary");self.training_stop=button("■ إيقاف التدريب",lambda:self.toggle_training(False),"secondary")
        bb.addWidget(self.training_start);bb.addWidget(self.training_stop);tr.addLayout(bb)
        self.training_info=label("النتائج تحفظ تلقائياً؛ لا تغيير لإعدادات اللوت الحقيقي.","muted",True);tr.addWidget(self.training_info)
        self.training_table=table(["القاعدة والخروج","عدد / ربح / خسارة","فوز %","صافي عادي $","ضغط: عدد / صافي $","تقييم تكيفي","الحالة"])
        self.training_table.setMinimumHeight(190);tr.addWidget(self.training_table,1);tl.addWidget(tf,1)
        return self.tabbed([("نتائج التداول",st),("مختبر ومحاكاة",lab),("التدريب والتعلم",cw),("تدريب مباشر",tw)])
    def toggle_training(self,enabled):
        if not self.verified() or self.mode!="DEMO":self.toast("التدريب المباشر لحساب Demo متصل فقط",True);return
        identity=self.bridge.identity
        try:
            lot=float(self.training_lot.text());balance=float(self.training_balance.text())
            if enabled and (not math.isfinite(lot) or not math.isfinite(balance) or lot<=0 or balance<=0):raise ValueError()
        except ValueError:
            if enabled:self.toast("أدخل لوت ورصيد افتراضي صالحين",True);return
            lot=balance=None
        self.submit("حفظ وضع التدريب",lambda:self.controller.configure_training(enabled,lot,balance,identity),lambda _:self.toast("التدريب في الخلفية" if enabled else "تم إيقاف التدريب"))

    def train_coach(self):
        if not self.verified() or self.mode!="DEMO":self.toast("التدريب على حساب تجريبي متصل فقط",True);return
        if self.lab_running:self.toast("اختبار محلي قيد التنفيذ");return
        self.submit("بدء التدريب",lambda:self.controller.train(),lambda _:self.toast("التدريب يعمل في الخلفية"))
    def save_coach_auto(self,checked):
        if not self.verified() or self.mode!="DEMO":self.toast("إعداد خاص بالحساب التجريبي",True);return
        self.submit("حفظ التدريب التلقائي",lambda:self.controller.apply_settings({"coach_auto":bool(checked)}))

    def page_account(self):
        a=W.QWidget();al=vl(a,9);f,fl=self.card("ربط حساب "+self.mode,"تتحقق المنصة من النوع الحقيقي عبر MT5، وليس اسم السيرفر.")
        self.account_detail=label("غير متصل","accent",True);fl.addWidget(self.account_detail)
        info=self.config["bookmarks"].get(self.mode,{})
        data=[("مسار terminal64.exe (اختياري)","path",self.config["terminal_path"],False),("رقم الحساب","login",info.get("login",""),False),
              ("السيرفر الصحيح","server",info.get("server",""),False),("كلمة مرور التداول (لا تُحفظ)","password","",True)]
        self.account_fields={}
        for title,k,v,secret in data:
            fl.addWidget(label(title,"muted"));e=edit(v,secret);self.account_fields[k]=e;fl.addWidget(e)
        self.controls(fl,[("اختيار MT5",lambda:self.pick(self.account_fields["path"],"MetaTrader (*.exe)"),"secondary"),
                          ("اكتشاف حساب MT5",lambda:self.connect(True),"primary"),("ربط الحساب",lambda:self.connect(False),"primary"),("فصل",self.disconnect,"danger")])
        if self.mode=="LIVE":self.controls(fl,[("تفعيل الحقيقي لهذه الجلسة",self.unlock,"danger"),("قفل الحقيقي",self.lock_live,"secondary")])
        self.controls(fl,[("مراجعة أمر غير مؤكد",self.review_send,"secondary")])
        al.addWidget(f);al.addStretch(1)
        svc=W.QWidget();sv=vl(svc,9);sf,sfl=self.card("ربط تيليغرام وOpenRouter","المفاتيح مشفرة باستخدام DPAPI لحساب Windows الحالي. لا تعمل نسخة Railway بالتوازي.")
        inputs={}
        for title,k,secret in [("توكن Telegram","telegram_token",True),("معرّف المالك الرقمي","owner_id",False),("مفتاح OpenRouter","openrouter_key",True),("معرّف النموذج","model",False),("النموذج الاحتياطي","fallback_model",False)]:
            sfl.addWidget(label(title,"muted"));e=edit(self.config[k],secret);inputs[k]=e;sfl.addWidget(e)
        for title,k in [("تقليل رموز التفكير","ai_low_reasoning"),("طلب JSON Schema صارم","ai_strict_json")]:
            c=W.QCheckBox(title);c.setChecked(self.config[k]);inputs[k]=c;sfl.addWidget(c)
        self.controls(sfl,[("حفظ مشفّر",lambda:self.save_services(inputs),"primary"),("تشغيل البوت",lambda:self.submit("تشغيل Telegram",self.telegram.start),"secondary"),("إيقاف البوت",self.stop_telegram,"danger")])
        self.controls(sfl,[("نموذج تلقائي",lambda:inputs["model"].setText("openrouter/auto"),"secondary"),("نموذج مجاني",lambda:inputs["model"].setText("openrouter/free"),"secondary"),("فحص المفتاح والنموذج",lambda:self.navigate("System"),"secondary")])
        self.register_fields(inputs);sv.addWidget(sf);sv.addStretch(1)
        pref=self.form("التشغيل والاستعادة","استعادة الديمو فقط بنفس الحساب؛ الحساب الحقيقي يتطلب تأكيداً جديداً بعد إعادة فتح البرنامج.",[],(("استعادة اتصال MT5 تلقائياً","auto_connect"),("تشغيل تيليغرام مع البرنامج","auto_telegram"),("استئناف الديمو إذا كان مفعلاً عند الإغلاق","restore_demo")),save="prefs")
        return self.tabbed([("حساب MT5",self.scroll(a)),("الخدمات والذكاء",self.scroll(svc)),("تفضيلات التشغيل",pref)])
    def page_system(self):
        d=W.QWidget();dl=vl(d,9);f,fl=self.card("فحص النظام","لا يرسل الفحص أي أمر تداول. اختبار النموذج قد يستهلك الرصيد.")
        self.diag= W.QPlainTextEdit();self.diag.setReadOnly(True);self.diag.setPlainText("اضغط بدء الفحص.");fl.addWidget(self.diag,1)
        self.controls(fl,[("فحص شامل",lambda:self.diagnostics(False),"primary"),("اختبار النموذج",lambda:self.diagnostics(True),"secondary"),("فحص المفتاح",self.key_test,"secondary"),("إعادة الربط",lambda:self.navigate("Account"),"secondary")]);dl.addWidget(f,1)
        a=W.QWidget();al=vl(a,9);af,afl=self.card("سجل القرارات والأحداث","سجل محلي تشخيصي مشترك؛ نتائج التداول والمراكز خاصة بالحساب.")
        lf=hl();self.log_filter=self.combo([("كل الأحداث","all")]+[(k,k) for k in ("SIGNAL","ORDER","CLOSE","LEARN","INFO","WARN","ERROR","AI")]);self.log_period=self.period_controls(lf,"all",self.render);self.log_search=self.search("بحث في آخر 1000 حدث");lf.addWidget(self.log_filter);lf.addWidget(self.log_search,1);afl.addLayout(lf)
        self.log_filter.currentIndexChanged.connect(lambda _:self.render());self.log_search.textChanged.connect(lambda _:self.render())
        self.log_table=table(["UTC","النوع","التفاصيل"]);self.log_table.horizontalHeader().setSectionResizeMode(0,W.QHeaderView.ResizeToContents);self.log_table.horizontalHeader().setSectionResizeMode(1,W.QHeaderView.ResizeToContents)
        self.log_table.cellDoubleClicked.connect(lambda r,c:W.QMessageBox.information(self,"تفاصيل الحدث",self.log_table.item(r,2).text()))
        afl.addWidget(self.log_table,1);afl.addWidget(button("تحديث",self.force_poll));al.addWidget(af,1);return self.tabbed([("تشخيص",d),("سجل الأحداث",a)])
    def confirm(self,title,message):return W.QMessageBox.question(self,title,message,W.QMessageBox.Yes|W.QMessageBox.No,W.QMessageBox.No)==W.QMessageBox.Yes
    def pick(self,e,filter):
        path,_=W.QFileDialog.getOpenFileName(self,"اختر الملف","",filter)
        if path:e.setText(path)
    def submit(self,title,job,done=None):
        if self.busy or self.closing:self.toast("عملية قيد التنفيذ، يرجى الانتظار");return False
        self.busy=True;self.toast(title+"…");gen=self.generation
        def run():
            try:
                result=job();self.events.put(("done",gen,result,done,self.settings.snapshot()))
            except Exception as exc:self.events.put(("error",gen,str(exc),None,self.settings.snapshot()))
        threading.Thread(target=run,daemon=True).start();return True
    def pump(self):
        for _ in range(40):
            try:kind,gen,data,cb,cfg=self.events.get_nowait()
            except queue.Empty:break
            if kind=="live_chart":
                self.live_loading=False
                if gen==self.generation and data[0]==self.frame_name and self.page=="Overview":
                    if self.live_data and data[1] and self.live_data["candle"]["time"]!=data[1]["candle"]["time"]:self.chart_at=0
                    if data[1] is not None:
                        self.live_frame=data[0];self.live_data=data[1];self.live_received=time.monotonic()
                    self.render_live_chart()
                continue
            if kind in ("history","history_error"):
                self.history_loading=False
                if gen!=self.generation or "Positions" not in self.page_widgets:continue
                try:
                    a,b=self.period_bounds(self.history_period)
                    expected=(self.status.get("identity"),self.history_period[0].currentData(),a.date(),b.date())
                    if data[0]!=expected:continue
                    self.history_at=time.monotonic();self.history_key=data[0]
                    if kind=="history":self.history_rows=data[1];self.history_note.setText(str(len(self.history_rows))+" عملية من الوسيط · UTC • العرض حتى 2000 نتيجة مطابقة")
                    else:self.history_rows=[];self.history_note.setText(data[1])
                    self.render()
                except Exception:pass
                continue
            if kind=="lab_result":
                self.lab_running=False
                if gen!=self.generation:continue
                if cb:cb(data)
                else:self.toast(str(data),True)
                continue
            if kind=="closed":self.allow_close=True;self.close();return
            if kind=="poll":
                self.polling=False
                if gen!=self.generation:continue
                self.config=workspace_config(cfg,self.mode)
                self.status,self.portfolio,self.stats,self.logs,self.paper,self.pending_send,self.active,self.signal,self.reason,chart,frame,ca,pa,self.coach_report,self.coach_observed,latency,self.metadata_at=data
                self.telemetry={"mt5_ms":latency}
                self.portfolio_at=pa
                if frame==self.frame_name:self.candles=chart;self.chart_at=ca
                self.render();continue
            if kind=="poll_error":
                self.polling=False
                if gen==self.generation:self.status={};self.portfolio=None;self.candles=[];self.stats=[];self.chart_at=0;self.portfolio_at=0;self.render()
                continue
            if kind=="urgent":
                self.config=workspace_config(cfg,self.mode);self.toast(data);self.force_poll();continue
            self.busy=False
            if gen!=self.generation:continue
            self.raw_config=cfg;self.config=workspace_config(cfg,self.mode)
            if kind=="error":self.toast(data,True)
            else:
                self.toast("تمت العملية")
                if cb:cb(data)
            self.render()
        if self.closing:return
        # The model's status fields are immutable snapshots/atomic flags. No DB or broker call here.
        self.active,self.signal=self.controller.status();self.reason=self.controller.state_reason
        self.update_status()
    def poll_live(self):
        if self.live_loading or self.closing or self.page!="Overview" or not self.verified():return
        self.live_loading=True;gen=self.generation;frame=self.frame_name;identity=self.bridge.identity
        def work():
            try:
                value=self.bridge.chart_live(frame,timeout=.12)
                if value and value["identity"]!=identity:value=None
            except Exception:value=None
            self.events.put(("live_chart",gen,(frame,value),None,{}))
        threading.Thread(target=work,daemon=True).start()
    def render_live_chart(self):
        if self.page!="Overview" or "Overview" not in self.page_widgets:return
        s=self.status if self.verified() else {};p=self.portfolio if s else None
        live=self.live_data if s and self.live_frame==self.frame_name and time.monotonic()-self.live_received<=3 else None
        if live and live.get("identity")==s.get("identity") and time.time()-live["time"]<=10:
            c=live["candle"];rows=[r for r in self.candles if r["time"]<c["time"]]+[c]
            self.chart.data(rows,p["positions"] if p else [],live["bid"],live["ask"])
            self.quote.setText(f"{live['bid']:.2f} / {live['ask']:.2f}")
            duration={"M1":60,"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400}[self.frame_name]
            remain=max(0,c["time"]+duration-int(time.time()))
            self.chart_info.setText(f"LIVE · {remain//60:02}:{remain%60:02} · ATR {atr(self.candles) or 0:.2f}")
        else:
            self.chart.data(self.candles if s else [],p["positions"] if p else [],s.get("bid"),s.get("ask"))
            self.chart_info.setText((f"ATR {atr(self.candles) or 0:.2f} · شموع مغلقة / انتظار سعر حديث") if self.candles and s else "بانتظار شمعة حية")
    def poll(self):
        if self.polling or self.closing or self.busy:return
        self.queue_history()
        self.polling=True;gen=self.generation;mode=self.mode;frame=self.frame_name
        chart=self.candles;port=self.portfolio;ca=self.chart_at;pa=self.portfolio_at;old=self.status.get("identity")
        chart_due=self.page=="Overview" and time.monotonic()-ca>=4
        portfolio_due=time.monotonic()-pa>=5
        metadata_due=time.monotonic()-self.metadata_at>=5
        page=self.page;old_stats=self.stats;old_logs=self.logs;old_report=self.coach_report;old_observed=self.coach_observed
        def work():
            try:
                cfg=self.settings.snapshot();s={};stats=[];pending=False;p=port;ch=chart;cat=ca;pat=pa
                report={};observed={};logs=old_logs;started=time.monotonic()
                try:s=self.bridge.snapshot()
                except Exception:
                    if self.controller.status()[0] and not self.bridge.connected:self.controller.wake.set()
                latency=round((time.monotonic()-started)*1000)
                if not s or s["identity"].split("|")[0]!=mode:
                    s={};p=None;ch=[];cat=pat=0
                else:
                    key=s["identity"]
                    pending=self.journal.pending_send(key)
                    changed=s["identity"]!=old
                    if changed or portfolio_due:
                        try:
                            with self.bridge.lock:
                                if self.bridge.identity!=s["identity"]:raise BridgeError("تغير الحساب")
                                p=self.bridge.portfolio();pat=time.monotonic()
                            for d in self.journal.new_exits(key,p["exits"]):
                                msg=f"إغلاق {mode} #{d['ticket']} | صافي عملية الإغلاق {d['profit']:+.2f} USD"
                                self.journal.add("CLOSE",msg);self.controller._alert(msg)
                        except Exception:p=None
                    if changed or chart_due:
                        try:
                            with self.bridge.lock:
                                if self.bridge.identity!=s["identity"]:raise BridgeError("تغير الحساب")
                                ch=self.bridge.chart(frame,240);cat=time.monotonic()
                        except Exception:ch=[]
                    if changed or metadata_due:
                        stats=self.journal.results(key);report=self.journal.coach_report(s["identity"]);observed=losses_by_school(self.journal.coach_outcomes(key,s["identity"]))
                    else:stats=old_stats;report=old_report;observed=old_observed
                    # Verify identity again after multi-call snapshot.
                    if s["identity"]!=self.bridge.identity or not self.bridge.connected:s={};p=None;ch=[];stats=[];cat=pat=0
                if metadata_due:logs=self.journal.recent(1000)
                data=(s,p,stats,logs,self.controller.paper_status(),pending,*self.controller.status(),self.controller.state_reason,ch,frame,cat,pat,report,observed,latency,time.monotonic() if metadata_due else self.metadata_at)
                self.events.put(("poll",gen,data,None,cfg))
            except Exception:self.events.put(("poll_error",gen,None,None,{}))
        threading.Thread(target=work,daemon=True).start()
    def force_poll(self):
        self.chart_at=self.portfolio_at=self.metadata_at=0
        if not self.testing:self.poll()
    def verified(self):return bool(self.status and self.bridge.connected and self.status.get("identity")==self.bridge.identity and self.mode==self.status["identity"].split("|")[0])
    def ready(self):
        if not self.verified():self.toast("اربط الحساب المحدد أولاً",True);return False
        if self.mode=="LIVE" and not self.bridge.permit:self.toast("فعّل الحساب الحقيقي لهذه الجلسة من الحساب والربط",True);return False
        if self.pending_send:self.toast("أمر غير مؤكد؛ راجع حساب MT5",True);return False
        return True
    def update_status(self):
        verified=self.verified()
        signature=(verified,self.mode,self.status.get("identity"),self.active,self.reason,self.signal.get("action"),self.signal.get("reason"),
                   self.bridge.permit,self.bridge.recovery,self.busy,self.pending_send,self.controller.monitor_status,self.controller.scan_count,self.controller.decision_count)
        if getattr(self,"last_status_signature",None)==signature:return
        self.last_status_signature=signature
        self.conn.setText("● "+("متصل · "+self.status["login"] if verified else "استعادة الاتصال" if self.bridge.recovery else "غير متصل"))
        self.conn.setStyleSheet("color:"+(GREEN if verified else MUTED));self.side_account.setText(self.status["login"]+"  •  "+self.mode if verified else self.mode+"  •  غير مربوط")
        self.side_state.setText(self.status["server"] if verified else "اربط حساب MT5")
        self.engine_footer.setText("● مراقبة نشطة" if self.active else "■ الدخول متوقف")
        self.engine_footer.setStyleSheet("color:"+(GREEN if self.active else MUTED))
        self.mode_buttons()
        if "Overview" in self.page_widgets:
            eligible=verified and not self.busy and not self.pending_send and (self.mode=="DEMO" or bool(self.bridge.permit))
            self.start_btn.setEnabled(eligible and not self.active);self.buy.setEnabled(eligible);self.sell.setEnabled(eligible)
            self.engine.setText(("● نشط" if self.reason=="يراقب السوق" else "◷ في الانتظار") if self.active else ("■ محجوب للحماية" if self.pending_send or "غير مؤكد" in self.reason or "Uncertain" in self.reason or "not confirmed" in self.reason else "■ متوقف"))
            self.engine.setStyleSheet("color:"+(GREEN if self.active else MUTED))
            sig=self.signal.get("action","WAIT");self.signal_label.setText({"BUY":"إشارة شراء","SELL":"إشارة بيع","WAIT":"انتظار فرصة"}.get(sig,"انتظار") if self.active else "الدخول متوقف")
            self.signal_reason.setText(safe_text(self.signal.get("reason",self.reason) if self.active and self.reason=="يراقب السوق" else self.reason,limit=170))
            probe=self.controller.entry_report().get("probe","")
            self.risk_hint.setToolTip(probe or "مراقب المخاطر والحماية")
            self.monitor.setText("إدارة الخروج: "+self.controller.monitor_status)
            checked=self.controller.last_scan
            self.scan_label.setText(("آخر فحص "+fmt_time(checked)+" UTC" if checked else "آخر فحص —")+" · "+str(self.controller.scan_count)+" فحص / "+str(self.controller.decision_count)+" قرار"+(" · مؤشر توافق "+str(self.signal["quality"]) if "quality" in self.signal else ""))
    def render(self):
        self.update_status();self.sync_fields();s=self.status if self.verified() else {};p=self.portfolio if s else None;c=self.config
        if self.page=="Overview" and "Overview" in self.page_widgets:
            currency=s.get("currency","USD");net=p["daily"]["net"] if p else None
            vals=[f"{s['balance']:,.2f} {currency}" if s else "—",f"{s['equity']:,.2f} {currency}" if s else "—",f"{net:+.2f} {currency}" if net is not None else "—",str(s["positions"]) if s else "—"]
            for x,v in zip(self.metrics,vals):x.setText(v)
            self.metrics[2].setStyleSheet("color:"+(GREEN if net is not None and net>=0 else RED if net is not None else TEXT))
            if s and s.get("bid") is not None and s.get("ask") is not None:self.quote.setText(f"{s['bid']:.2f} / {s['ask']:.2f}"+(" · قديم" if time.time()-(s.get("quote_time") or 0)>30 else ""))
            else:self.quote.setText("—")
            self.render_live_chart()
            name,_,typ=CATALOG.get(c["school"],CATALOG["ICT"]);self.strategy.setText(name)
            self.ai_status.setText(typ+" • "+(c["model"] if requires_ai(c["school"]) else "لا استهلاك AI"));self.ai_status.setStyleSheet("color:"+ (RED if requires_ai(c["school"]) else GREEN))
            preset=c.get("risk_preset","custom")
            self.risk_hint.setText("المخاطر: "+(PROFILES[preset][0] if preset in PROFILES else "مخصص")+" · قراءة MT5 "+str(self.telemetry.get("mt5_ms","—"))+" ms")
            self.manual_note.setText("تأكيد محلي • "+self.mode)
        if self.page=="Strategies" and "Strategies" in self.page_widgets:
            self.school_label.setText(CATALOG.get(c["school"],CATALOG["ICT"])[0] if s else "اربط الحساب لتعديل الاستراتيجية")
            for k,b in self.school_buttons.items():b.setText("✓ محددة" if k==c["school"] and s else "اختيار");b.setEnabled(bool(s) and not self.busy and not (k==ULTRA and self.mode=="LIVE"))
        if self.page=="Positions" and "Positions" in self.page_widgets:
            rows(self.pos_table,[(d["ticket"],d["side"],d["volume"],f"{d['price']:.2f}",f"{d['sl']:.2f}",f"{d['tp']:.2f}",f"{d['profit']:+.2f}") for d in (p["positions"] if p else []) if match(d,self.pos_side.currentData(),self.pos_result.currentData(),self.pos_search.text().strip())])
            rows(self.exit_table,[(d["ticket"],fmt_time(d["time"]),d.get("side","—"),d.get("school","unknown"),d["volume"],f"{d['price']:.2f}",f"{d['profit']:+.2f}") for d in (self.history_rows if s else []) if match(d,self.history_side.currentData(),self.history_result.currentData(),self.history_search.text().strip(),self.history_school.currentData())][:2000])
            self.exit_table.setToolTip("يعرض حتى 2000 نتيجة مطابقة؛ ضيّق الفترة أو البحث للمزيد.")
        if self.page=="Risk" and "Risk" in self.page_widgets:
            preset=c.get("risk_preset","custom")
            target=c.get("daily_profit_limit",0);net=p["daily"]["net"] if p else None
            self.goal_progress.setValue(int(max(0,min(100,100*net/target))) if net is not None and target>0 else 0)
            self.goal_note.setText((f"{net:+.2f} / {target:.2f} USD · متبقٍ {max(0,target-net):.2f} USD" if net is not None and target>0 else "حدد الهدف لعرض التقدم")+(" · الهدف ليس مضموناً"))
            r=self.controller.entry_report();counts=r["counts"]
            self.entry_counters.setText(f"رفض الإشارة {counts.get('signal',0)}  |  بوابة الحماية {counts.get('gate',0)}  |  رفض التنفيذ {counts.get('risk',0)}  |  تنفيذ {counts.get('order',0)}")
            self.entry_reason.setText(str(r.get("reason","—"))+"\n"+str(r.get("probe","")))
            shadow=getattr(self.controller,"shadow_summary",{}) if s and self.mode=="DEMO" else {}
            self.shadow_note.setText(f"اختبار مرفوضة (محاكاة منفصلة): {shadow.get('count',0)} إغلاقات · {shadow.get('net',0):+.2f} USD تقديري. لا يدخل بناءً عليه تلقائياً.")
            for key,btn in self.preset_buttons.items():
                btn.setText("✓ محدد" if key==preset else "اختيار");btn.setEnabled(bool(s) and not self.busy and key!=preset and not (self.mode=="LIVE" and key in ("adaptive","goal_test")))
            try:
                ec=effective(c,s)
                self.preset_preview.setText(f"المخاطرة لكل صفقة: {ec['risk_budget']:.2f} USD | خسارة اليوم: {ec['max_daily_loss']:.2f} USD | {'لوت ثابت' if ec.get('fixed_lot') else 'حد اللوت'}: {ec['max_lot']:g}\nحد التراجع: {ec.get('max_drawdown_usd',0):.2f} USD | أدنى عائد / مخاطرة: {ec['min_reward_risk']:g} | التهدئة: {ec['cooldown_seconds']} ثانية\nمدة الصفقة القصوى: {ec['max_hold_seconds']} ثانية | حد الدخول: {ec['max_daily_trades']} / اليوم" if s else "اربط MT5 لعرض القيم")
            except (ValueError,TypeError):self.preset_preview.setText("قيمة الحساب غير متاحة؛ لا تدخل آلياً.")
        if self.page=="Analytics" and "Analytics" in self.page_widgets:
            self.coach_state.setText(self.controller.coach_status if self.mode=="DEMO" else "التدريب التكيفي غير متاح على LIVE")
            self.coach_button.setEnabled(bool(s) and self.mode=="DEMO" and not self.controller.coach_lock.locked() and not self.lab_running and not self.busy)
            self.coach_auto.setEnabled(bool(s) and self.mode=="DEMO" and not self.busy)
            self.coach_auto.setChecked(bool(c.get("coach_auto",True)))
            shadow=self.controller.trainer.status(s["identity"] if s and self.mode=="DEMO" else "")
            running=bool(c.get("training_enabled",False) and s and self.mode=="DEMO")
            self.training_start.setEnabled(bool(s) and self.mode=="DEMO" and not self.busy and not running)
            self.training_stop.setEnabled(bool(s) and self.mode=="DEMO" and not self.busy and running)
            self.training_lot.setEnabled(not running and self.mode=="DEMO")
            self.training_balance.setEnabled(not running and self.mode=="DEMO")
            self.training_state.setText(shadow["state"] if self.mode=="DEMO" else "متاح في Demo فقط")
            d=shadow.get("skips",{})
            aborted=sum(r["base"]["aborted"]+r["stress"]["aborted"] for r in shadow.get("rows",[]))
            self.training_info.setText(f"السوق: {shadow.get('context','—')}  |  فحص {shadow.get('scans',0)}  |  محاكاة مفتوحة {shadow.get('open',0)}  |  رفض مخاطرة {d.get('risk',0)}  |  غير مكتملة {aborted}\nمرشح للمراجعة: {shadow.get('best') or 'لا يوجد'}  •  اللوت مستقل عن الحقيقي؛ لا تنفيذ صفقات.")
            rows(self.training_table,[(r["name"],f"{r['base']['count']} / {r['base']['wins']} / {r['base']['losses']}",f"{100*r['base']['wins']/r['base']['count']:.1f}%" if r["base"]["count"] else "—",f"{r['base']['net']:+.2f}",f"{r['stress']['count']} / {r['stress']['net']:+.2f}",f"{r['score']:+.3f}" if r["score"] is not None else "—",r["state"]) for r in shadow.get("rows",[])])
            report=self.coach_report
            self.coach_note.setText(f"{report.get('bars',0)} شمعة M1 · المرشح المقبول: {report.get('accepted') or 'لا يوجد'}\n{report.get('method','لا توجد نتائج تدريب لهذا الحساب')}")
            def brief(x):return f"{x['trades']} | {x['net']:+.2f}"
            rows(self.coach_table,[(r["school"],brief(r["train"]),brief(r["validation"]),brief(r["forward"]),f"{self.coach_observed.get(r['school'],{}).get('count',0)} | {self.coach_observed.get(r['school'],{}).get('net',0):+.2f}", str(self.coach_observed.get(r["school"],{}).get("risk_overruns",0)), "محجوب بنتائج فعلية" if self.coach_observed.get(r["school"],{}).get("blocked") else "اجتاز" if r["school"]==report.get("accepted") else "غير معتمد") for r in report.get("reports",[])])
            try:
                a,b=self.period_bounds(self.stats_period);kind=self.stats_kind.currentData();school=self.stats_school.currentData()
                stats=summarize([d for d in (self.stats if s else []) if a.timestamp()<=d["time"]<=b.timestamp() and (school=="all" or school==d["school"]) and (kind=="all" or kind=="ai" and d.get("source")=="ai" or kind=="local" and d.get("source")=="local" or kind=="unknown" and d.get("source")=="unknown")])
                sort=self.stats_sort.currentData();stats.sort(key=lambda d:d["wins"]/d["count"] if sort=="rate" else d[sort],reverse=True)
            except ValueError:stats=[]
            rows(self.stats_table,[(d["school"],d["count"],d["wins"],d["losses"],f"{100*d['wins']/d['count']:.1f}%",f"{d['net']:+.2f}",f"{d['factor']:.2f}" if d["factor"] is not None else "—",f"{d['drawdown']:.2f}") for d in stats])
            self.paper_text.setText(("Paper نشط" if self.paper.get("active") else "Paper متوقف")+" | "+str(self.paper.get("reason",""))+" | "+str(self.paper.get("count",0))+f" إغلاق | {self.paper.get('net',0):+.2f} USD")
        if self.page=="System" and "System" in self.page_widgets:
            try:
                a,b=self.period_bounds(self.log_period);kind=self.log_filter.currentData();search=self.log_search.text().casefold()
                rows(self.log_table,[(fmt_time(t),k,m) for t,k,m in self.logs if a.timestamp()<=t<=b.timestamp() and (kind=="all" or k==kind) and search in m.casefold()])
            except ValueError:rows(self.log_table,[])
        if "Account" in self.page_widgets:
            self.account_detail.setText(s["identity"]+" • "+("إذن التداول متاح" if s["trade_allowed"] else "التداول غير مسموح في MT5") if s else "الحساب غير متصل")
    def save_chart(self,updates):
        # Debounced persistence, no blocking on rapid scroll/zoom; bind to confirmed identity.
        if not self.verified() or self.testing:return
        if not hasattr(self,"chart_save_timer"):
            self.chart_save_timer=C.QTimer(self);self.chart_save_timer.setSingleShot(True);self.chart_save_timer.timeout.connect(self.flush_chart)
        if getattr(self,"chart_binding",None)!=self.status["identity"]:self.chart_updates={}
        self.chart_binding=self.status["identity"];self.chart_updates={**getattr(self,"chart_updates",{}),**updates}
        self.chart_save_timer.start(550)
    def flush_chart(self):
        if self.busy:
            self.chart_save_timer.start(500);return
        updates=getattr(self,"chart_updates",{});identity=getattr(self,"chart_binding","")
        self.chart_updates={}
        if not updates or not self.verified() or self.status["identity"]!=identity:return
        def job():
            with self.controller.config_lock:
                if self.bridge.identity==identity and self.bridge.connected:self.settings.save(updates)
        self.submit("حفظ الرسم",job)
    def set_frame(self,v):
        self.live_data=None;self.frame_name=v;self.chart.frame=v;self.candles=[];self.chart.data([],[],None,None);self.chart_at=0;self.save_chart({"chart_frame":v});self.force_poll()
    def chart_view(self,count,offset):self.save_chart({"chart_count":count,"chart_offset":offset})
    def overlay_change(self,v):self.chart.overlay=v;self.chart.update();self.save_chart({"overlay":v})
    def switch_mode(self,mode):
        if mode==self.mode:self.mode_buttons();return
        if self.busy or self.closing:self.mode_buttons();self.toast("انتظر انتهاء العملية");return
        if self.verified() and not self.confirm("تبديل الحساب","سيتوقف الدخول وإدارة الخروج المحلية للحساب الحالي. تبقى SL/TP لدى الوسيط. هل تريد التبديل؟"):
            self.mode_buttons();return
        if self.paper.get("position"):self.mode_buttons();self.toast("أغلق المحاكاة قبل تبديل الحساب",True);return
        self.cancel_restore=True;self.controller.stop_requested.set()
        def job():
            with self.controller.config_lock:
                self.controller.set_enabled(False)
                if self.controller.paper_status().get("position"):raise BridgeError("أغلق محاكاة Paper قبل فصل الحساب.")
                self.controller.stop_paper()
                with self.controller.execution_lock:self.bridge.disconnect()
                self.settings.save({"workspace_mode":mode})
            return mode
        def done(m):
            self.generation+=1;self.mode=m;self.last_status_signature=None;self.config=workspace_config(self.raw_config,m);self.frame_name=self.config.get("chart_frame","M5");self.clear_data();self.theme();self.clear_pages();self.navigate("Account")
            self.toast("اربط حساب "+m+" للتحقق من نوعه")
        self.submit("تبديل مساحة التداول",job,done);self.mode_buttons()
    def clear_data(self):
        self.live_data=None;self.live_frame=None
        self.status={};self.candles=[];self.portfolio=None;self.stats=[];self.paper={};self.pending_send=False;self.coach_report={};self.coach_observed={};self.metadata_at=0;self.telemetry={}
        self.history_rows=[];self.history_key=None;self.history_at=0;self.chart_at=self.portfolio_at=0;self.active=False;self.signal={};self.reason="بانتظار الربط"
    def attach(self,login,password,server,path,mode,restore=False):
        with self.controller.config_lock:
            if not restore:self.controller.set_enabled(False)
            if self.controller.paper_status().get("position"):raise BridgeError("أغلق محاكاة Paper قبل تبديل الحساب.")
            self.controller.stop_paper()
            with self.controller.execution_lock,self.bridge.lock:
                r=self.bridge.connect(login,password,server,path)
                try:
                    c=self.settings.snapshot();identity=r["identity"]
                    if identity.split("|")[0]!=mode:raise BridgeError("نوع الحساب في MT5 لا يطابق المساحة المختارة. اختر النوع الصحيح.")
                    if restore and identity!=c["last_profile"]:raise BridgeError("تغيّر الحساب. اربطه يدوياً.")
                    self.journal.migrate_identity(identity)
                    self.settings.select(identity,not r["demo"])
                    self.controller.coach_next=0
                    self.controller.coach_status="لم يبدأ التدريب لهذا الحساب"
                    self.settings.save({"workspace_mode":mode,"terminal_path":path,"bookmarks":{**c["bookmarks"],mode:{"login":r["login"],"server":r["server"]}}})
                except Exception:self.bridge.disconnect();raise
            if restore and not self.cancel_restore and r["demo"] and c["restore_demo"] and c["resume_id"]==identity:
                try:self.controller.set_enabled(True)
                except Exception as exc:self.controller.pause(str(exc))
            return r
    def attached(self,r):
        self.generation+=1;self.clear_data();self.status=r;self.frame_name=self.config.get("chart_frame","M5")
        self.clear_pages();self.toast("تم التحقق من الحساب "+self.mode);self.force_poll()
    def connect(self,auto):
        if self.busy:return
        f=self.account_fields;path=f["path"].text().strip();login=f["login"].text().strip();server=f["server"].text().strip();pw=f["password"].text()
        if not auto and (not login.isdigit() or not server or not pw):self.toast("أدخل رقم الحساب والسيرفر وكلمة مرور التداول",True);return
        if self.verified() and not self.confirm("إعادة الربط","سيتم إيقاف الدخول الحالي وإعادة التحقق من الحساب. متابعة؟"):return
        f["password"].clear();self.cancel_restore=True;mode=self.mode;self.controller.stop_requested.set()
        self.submit("ربط الحساب",lambda:self.attach(None if auto else int(login),"" if auto else pw,"" if auto else server,path,mode),self.attached)
    def restore(self):
        if self.closing or self.cancel_restore:return
        cfg=self.config;mode=self.mode
        def work():
            if cfg["auto_telegram"] and not self.telegram.running:
                try:self.telegram.start()
                except Exception as exc:self.journal.add("WARN",str(exc))
            if cfg["auto_connect"] and cfg["last_profile"].startswith(mode+"|") and not self.bridge.connected:
                return self.attach(None,"","",cfg["terminal_path"],mode,True)
        def done(r):
            if isinstance(r,dict):self.attached(r)
            elif r:
                self.toast(r,True)
                if "تغيّر الحساب" not in r and "لا يطابق" not in r and not self.cancel_restore:C.QTimer.singleShot(15000,self.restore)
        def attempt():
            try:return work()
            except Exception as exc:return str(exc)
        if cfg["auto_connect"] or cfg["auto_telegram"]:self.submit("استعادة التشغيل",attempt,done)
    def disconnect(self):
        if self.busy:return
        if not self.confirm("فصل الحساب","إيقاف الدخول وفصل MT5؟ تبقى المراكز لدى الوسيط."):return
        self.cancel_restore=True;self.controller.stop_requested.set()
        def job():
            with self.controller.config_lock:
                self.controller.set_enabled(False)
                if self.controller.paper_status().get("position"):raise BridgeError("أغلق محاكاة Paper قبل فصل الحساب.")
                self.controller.stop_paper()
                with self.controller.execution_lock:self.bridge.disconnect()
                self.settings.save({"auto_connect":False})
        def done(_):
            self.generation+=1;self.clear_data();self.clear_pages();self.navigate("Account")
        self.submit("فصل الحساب",job,done)
    def unlock(self):
        if not self.verified() or self.mode!="LIVE":self.toast("اربط حساب LIVE أولاً",True);return
        identity=self.status["identity"];answer,ok=W.QInputDialog.getText(self,"LIVE • أموال حقيقية","اكتب رقم الحساب لتأكيد التفعيل لهذه الجلسة فقط:\n"+identity)
        if ok and answer==self.status["login"]:self.submit("تأكيد حقيقي",lambda:self.bridge.authorize_live(identity))
    def lock_live(self):
        if not self.verified() or self.mode!="LIVE":return
        if self.busy:self.toast("انتظر انتهاء العملية");return
        self.controller.stop_requested.set()
        def job():
            self.controller.set_enabled(False)
            with self.controller.execution_lock,self.bridge.lock:self.bridge.permit=None
        self.submit("قفل الحقيقي",job)
    def review_send(self):
        if not self.verified() or not self.pending_send:return
        if not self.confirm("مراجعة أمر","هل تحققت من MT5 ومن عدم وجود أمر غير مؤكد؟ إذا كان القفل من نسخة قديمة راجع أيضاً أي خادم له نفس رقم Demo. لن يعاد إرسال الطلب."):return
        key=self.bridge.account_key()
        def job():
            with self.controller.config_lock,self.controller.execution_lock,self.bridge.lock:
                self.bridge.snapshot()
                if self.bridge.account_key()!=key:raise BridgeError("تغير الحساب")
                self.controller.set_enabled(False);self.journal.review_pending(key);self.journal.add("INFO","تم تأكيد مراجعة الأمر محلياً")
        self.submit("رفع القفل",job)
    def trade_job(self,title,job,done=None):
        if not self.ready() or self.busy:return False
        identity=self.status["identity"]
        def checked():
            if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
            return job()
        return self.submit(title,checked,done)
    def start(self):
        if not self.ready() or self.busy:return
        if self.mode=="LIVE" and not self.confirm("LIVE","تشغيل الدخول الآلي بأموال حقيقية على الحساب "+self.status["login"]+"؟"):return
        with self.controller.lock:expected=self.controller.generation
        self.trade_job("تشغيل المحرك",lambda:self.controller.set_enabled(True,expected_generation=expected))
    def stop(self):
        self.cancel_restore=True;self.stop_epoch+=1;self.controller.stop_requested.set()
        # Invalidate even a start that is waiting on MT5, without waiting on DB in the GUI.
        with self.controller.lock:self.controller.generation+=1
        self.toast("تم طلب إيقاف الدخول. قد يكتمل الأمر الجاري.")
        def run():
            try:self.controller.set_enabled(False);msg="تم إيقاف الدخول؛ مراقبة الخروج مستمرة"
            except Exception as exc:msg=str(exc)
            self.events.put(("urgent",self.generation,msg,None,self.settings.snapshot()))
        threading.Thread(target=run,daemon=True).start()
    def select_school(self,key,start=False):
        if not self.verified() or self.busy:self.toast("اربط الحساب أولاً",True);return
        if key==ULTRA and self.mode=="LIVE":self.toast("Ultra على Demo فقط",True);return
        if start and not self.ready():return
        if start and self.mode=="LIVE" and not self.confirm("LIVE","تشغيل التداول التلقائي المحلي بأموال حقيقية؟"):return
        identity=self.status["identity"];epoch=self.stop_epoch
        def work():
            if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
            self.controller.apply_settings({"school":key})
            if start and not self.controller.status()[0]:
                with self.controller.lock:expected=self.controller.generation
                if epoch==self.stop_epoch:self.controller.set_enabled(True,expected_generation=expected)
        self.submit("حفظ الاستراتيجية",work)
    def manual(self,action):
        if not self.ready() or self.busy:return
        try:
            lot=num(self.lot.text())
            if not math.isfinite(lot) or lot<0:raise ValueError()
        except ValueError:self.toast("قيمة Lot غير صالحة",True);return
        if not self.confirm(self.mode+" • "+action,"إرسال أمر "+action+" على الحساب "+self.status["login"]+"؟\nيُنفذ أمر واحد؛ حدود المخاطر تبقى فعالة، وحالة تشغيل المحرك لا تتغير."):return
        def job():
            self.settings.save({"manual_lot":lot});return self.controller.manual_trade(action,lot)
        self.trade_job("إرسال أمر",job,lambda r:self.toast("تم التنفيذ #"+str(r["order"])))
    def close_one(self):
        if not self.ready():return
        r=self.pos_table.currentRow()
        if r<0 or not self.pos_table.selectedItems():return
        ticket=int(self.pos_table.item(r,0).text())
        if self.confirm(self.mode,"إغلاق المركز "+str(ticket)+"؟ إذا كان الدخول نشطاً سيستمر البحث بعد التهدئة."):self.trade_job("إغلاق المركز",lambda:self.controller.close_one(ticket))
    def emergency(self):
        if not self.ready():return
        if not self.confirm(self.mode,"إيقاف الدخول وإغلاق مراكز البرنامج فقط؟"):return
        self.controller.stop_requested.set();identity=self.status["identity"]
        def run():
            try:
                if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
                msg="نتائج الإغلاق: "+str(self.controller.emergency(expected_identity=identity))+" — تحقق من MT5"
            except Exception as exc:msg=str(exc)
            self.events.put(("urgent",self.generation,msg,None,self.settings.snapshot()))
        threading.Thread(target=run,daemon=True).start()
    def save_form(self,inputs,numeric,kind):
        if kind!="prefs" and not self.verified():self.toast("اربط الحساب المحدد قبل حفظ إعداداته",True);return
        try:
            data={}
            for k,e in inputs.items():
                if not e.isEnabled():continue
                if k in numeric:
                    v=num(e.text())
                    if not math.isfinite(v) or v<0 or (k in INTS and v!=int(v)):raise ValueError("قيمة غير صالحة: "+k)
                    data[k]=int(v) if k in INTS else v
                else:data[k]=e.isChecked() if isinstance(e,W.QCheckBox) else e.text().strip()
            cfg={**self.config,**data}
            if kind in ("risk","exit","session"):
                if kind!="risk" and not (cfg["risk_budget"] and cfg["max_daily_loss"]):cfg.update(risk_budget=1,max_daily_loss=1)
                cfg=effective(cfg,self.status)
                if not risk_config_valid(cfg):raise ValueError("تحقق من حدود المخاطر والأرقام ومسافة الوقف.")
            if "ultra_hold_seconds" in data and not 5<=data["ultra_hold_seconds"]<=120:raise ValueError("مدة Ultra من 5 إلى 120 ثانية.")
            if kind=="lab" and (not 1<=data["days"]<=14 or data["lab_virtual_balance"]<=0):raise ValueError("اختر 1–14 يوماً ورصيداً افتراضياً موجباً")
        except (ValueError,TypeError,OverflowError) as exc:self.toast(str(exc),True);return
        changed={k:v for k,v in data.items() if v!=self.config.get(k)}
        identity=self.status.get("identity")
        def job():
            if kind=="prefs":
                if not identity and not self.config["last_profile"].startswith(self.mode+"|"):
                    data.pop("restore_demo",None);self.settings.save(data);return
                if data["restore_demo"]:
                    if not identity and not self.config["last_profile"].startswith("DEMO|"):raise BridgeError("اربط Demo لتفعيل الاستئناف")
                    if self.mode=="LIVE":raise BridgeError("استئناف الدخول التلقائي خاص بالديمو")
                    data["auto_connect"]=True
                data["resume_id"]=self.controller.bound if data["restore_demo"] and self.controller.status()[0] and not self.bridge.live else ""
                self.settings.save(data);return
            if self.bridge.snapshot()["identity"]!=identity:raise BridgeError("تغير الحساب")
            if data.get("news_enabled"):read_calendar(data["news_file"])
            self.controller.apply_settings(changed)
        def done(_):
            self.mark_saved(inputs);self.toast("تم الحفظ · حالة المحرك لم تتغير")
        self.submit("حفظ الإعدادات",job,done)
    def save_services(self,inputs):
        data={k:e.isChecked() if isinstance(e,W.QCheckBox) else e.text().strip() for k,e in inputs.items()}
        if data["owner_id"] and (not data["owner_id"].isdigit() or int(data["owner_id"])<=0):self.toast("معرّف المالك غير صالح",True);return
        if not data["model"] or any(v and ("/" not in v or v.startswith("sk-") or len(v)>150 or any(ch.isspace() for ch in v)) for v in (data["model"],data["fallback_model"])):self.toast("معرّف النموذج غير صالح",True);return
        if not self.verified():
            if any(k in LOCAL and v!=self.config.get(k) for k,v in data.items()):self.toast("اربط الحساب لحفظ إعدادات النموذج الخاصة به",True);return
            data={k:v for k,v in data.items() if k not in LOCAL}
        def job():
            old=self.settings.snapshot()
            if any(old[k]!=data.get(k,old[k]) for k in ("telegram_token","owner_id")):self.telegram.stop()
            self.controller.apply_settings(data)
        self.submit("حفظ مشفّر",job,lambda _:self.mark_saved(inputs))
    def stop_telegram(self):
        def work():self.telegram.stop();self.settings.save({"auto_telegram":False})
        self.submit("إيقاف Telegram",work)
    def backtest(self,inputs,synthetic=False):
        if not synthetic and not self.verified():self.toast("اربط الحساب أولاً",True);return
        if synthetic and self.mode!="DEMO":self.toast("السوق الاصطناعي في قسم Demo فقط",True);return
        try:
            d={k:num(e.text()) for k,e in inputs.items()};days=int(d["days"])
            if not 1<=days<=14 or days!=d["days"] or d["lab_virtual_balance"]<=0 or any(not math.isfinite(v) or v<0 for v in d.values()):raise ValueError()
        except (ValueError,OverflowError):self.toast("قيم الاختبار غير صالحة",True);return
        raw={**self.config,"paper_fee_usd":d["paper_fee_usd"]}
        try:cfg=raw if synthetic else {**effective(raw,self.status),"profile_balance":min(self.status["balance"],self.status["equity"]),"profile_demo":self.status["demo"]}
        except (ValueError,TypeError) as exc:self.toast(str(exc),True);return
        identity=self.status.get("identity");mode=self.mode;generation=self.generation
        def cancelled():return self.closing or self.generation!=generation or (not synthetic and (self.bridge.identity!=identity or not self.bridge.connected))
        def job():
            if cancelled():raise BridgeError("تغير الحساب")
            if synthetic:return synthetic_run(cfg,d["lab_virtual_balance"],d["spread"],d["slippage"],cancelled)
            contract=self.bridge.contract();frames=self.bridge.historical(max(3,days) if cfg.get("school") in TICK_RULES else days)
            if cfg.get("school") in TICK_RULES:
                if mode!="DEMO":raise BridgeError("Tick replay على Demo فقط.")
                ticks=self.bridge.historical_ticks(cancelled)
                return tick_replay(frames,ticks,cfg,contract,d["slippage"],cancelled,school=cfg["school"])
            if cancelled():raise BridgeError("تغير الحساب")
            return backtest(frames,cfg,contract,cfg["school"],d["spread"],d["slippage"],cancel=cancelled)
        def done(r):
            names={"risk":"حماية المخاطر","signal":"غياب إشارة","spread":"السبريد","daily_loss":"خسارة اليوم","cooldown":"تهدئة","quote_changed":"تغير السعر","signal_changed":"تغير الإشارة","daily_target":"هدف اليوم","count":"حد عدد الصفقات","drawdown":"التراجع","profit_lock":"قفل الربح","loss_streak":"خسائر متتالية","session/news":"الجلسات/الأخبار"}
            chunks=[]
            for n,k in (("70% الأولى","train"),("30% الأخيرة","forward")):
                v=r[k];reasons=" · ".join(f"{names.get(x,x)}: {y}" for x,y in sorted(v.get("reasons",{}).items(),key=lambda x:-x[1])[:5])
                chunks.append(f"{n}: {v['trades']} صفقة | {v['wins']} رابحة | {v['net']:+.2f} USD | تراجع {v['drawdown']:.2f}"+("\n"+reasons if reasons else ""))
            self.backtest_text.setText(r["school"]+" | "+str(r["bars"])+(" ticks\n" if r["school"] in TICK_RULES else " M1\n")+"\n".join(chunks)+"\n"+r["method"])
        if self.lab_running or self.controller.coach_lock.locked():self.toast("اختبار محلي قيد التنفيذ");return
        self.lab_running=True;gen=self.generation
        self.backtest_text.setText("جارٍ المحاكاة في الخلفية…")
        def worker():
            try:self.events.put(("lab_result",gen,job(),done,{}))
            except Exception as exc:self.events.put(("lab_result",gen,str(exc),None,{}))
        threading.Thread(target=worker,daemon=True).start()
    def verify_calendar(self,path):
        self.submit("فحص التقويم",lambda:read_calendar(path),lambda r:self.toast(f"{r['source']} | {len(r['events'])} حدث | {fmt_time(r['end'])} UTC"))
    def key_test(self):
        self.submit("فحص OpenRouter",lambda:self.ai.key_status(self.settings.snapshot()),lambda r:self.diag.setPlainText(key_summary(r)))
    def diagnostics(self,model):
        if model and not self.confirm("OpenRouter","اختبار قصير قد يستهلك الرصيد؛ لا يفتح صفقات. متابعة؟"):return
        def work():
            cfg=self.settings.snapshot()
            def tg():
                if not cfg["telegram_token"]:raise ValueError("توكن غير مضبوط")
                try:r=request_json("https://api.telegram.org/bot"+cfg["telegram_token"]+"/getMe",timeout=10)
                except Exception as exc:raise ValueError("Telegram: "+str(getattr(exc,"code",type(exc).__name__))) from None
                if not r.get("ok"):raise ValueError("Token rejected")
                return "Token accepted • "+self.telegram.state
            return system_report(self.controller,check_model=model,telegram_check=tg)
        self.submit("فحص النظام",work,lambda result:self.diag.setPlainText(report_text(result)))
    def request_exit(self):
        if self.closing:return
        if self.busy:self.toast("انتظر نهاية العملية الجارية ثم أغلق البرنامج");return
        if not self.confirm("خروج","إغلاق البرنامج يوقف إدارة الخروج المحلية. المراكز وSL/TP تبقى لدى الوسيط. متابعة؟"):return
        self.closing=True;self.controller.stop_requested.set();self.toast("إغلاق آمن…")
        def shutdown():
            try:
                updates=getattr(self,"chart_updates",{});binding=getattr(self,"chart_binding","")
                if updates and self.bridge.connected and self.bridge.identity==binding:
                    try:self.settings.save(updates)
                    except Exception:pass
                self.telegram.stop();self.controller.close()
                with self.controller.execution_lock:self.bridge.disconnect()
            finally:self.events.put(("closed",0,None,None,{}))
        threading.Thread(target=shutdown,daemon=True).start()
    def closeEvent(self,e):
        if self.allow_close or self.testing:e.accept()
        else:e.ignore();self.request_exit()

def self_test(path):
    report={"app_version":VERSION,"ok":False}
    try:
        import numpy as np
        b=GoldMT5Connector()
        if b.api is None:raise RuntimeError(b.import_error)
        required=("initialize","account_info","symbol_info_tick","copy_rates_from_pos","order_check","order_send")
        assert all(callable(getattr(b.api,x,None)) for x in required)
        assert float(np.mean(np.array([1.,3.])))==2.
        report.update(ok=True,mt5_version=b.api.__version__,numpy_version=np.__version__,qt_version=C.qVersion())
    except Exception as e:report["error"]=str(e)
    Path(path).write_text(json.dumps(report,indent=2),encoding="utf-8");return 0 if report["ok"] else 1

def ui_test(path,app):
    report={"app_version":VERSION,"ok":False,"pages":[]};window=None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            window=Terminal(True,Settings(Path(tmp)/"settings.json"));window.show()
            preview=Path(path).parent/"ui-previews";preview.mkdir(exist_ok=True)
            window.bridge.connected=True
            for mode in ("DEMO","LIVE"):
                window.mode=mode;window.bridge.live=mode=="LIVE";window.bridge.identity=mode+"|Exness-Test|123456"
                window.status={"identity":window.bridge.identity,"login":"123456","server":"Exness-Test","demo":mode=="DEMO","balance":104.24,"equity":104.24,"currency":"USD","positions":0,"bid":3588.52,"ask":3588.72,"quote_time":int(time.time()),"trade_allowed":True}
                window.portfolio={"daily":{"net":5.09},"positions":[{"ticket":234,"side":"BUY","volume":.01,"price":3588.5,"sl":3587.5,"tp":3590.5,"profit":.5}],"exits":[]};window.config["school"]="Reversal";window.config["risk_preset"]="conservative" if mode=="DEMO" else "custom";window.reason="يراقب السوق" if mode=="DEMO" else "الحساب الحقيقي مقفل";window.active=mode=="DEMO";window.signal={"action":"WAIT","reason":"بانتظار إشارة مكتملة حسب قواعد الاستراتيجية"}
                now=int(time.time());data=[];last=3586.
                for i in range(120):
                    close=3586+math.sin(i*.22)*2.5+math.sin(i*.87)*.8+i*.018
                    data.append({"time":now-(120-i)*300,"open":last,"close":close,"low":min(last,close)-.23,"high":max(last,close)+.31,"tick_volume":30+i%17});last=close
                window.candles=data;window.theme();window.clear_pages()
                for size in ((1366,768),(1920,1080)):
                    window.resize(*size);app.processEvents()
                    for page in PAGES:
                        window.navigate(page);app.processEvents()
                        assert window.stack.currentWidget().width()>650,(mode,size,page)
                        assert window.stack.currentWidget().height()>360,(mode,size,page,window.stack.currentWidget().height())
                        report["pages"].append([mode,*size,page])
                        if page=="Overview":
                            assert window.chart.height()>=190
                            assert window.buy.isVisible() and window.exit_btn.isVisible()
                            current=window.candles[-1];stamp=current["time"]+300
                            forming={**current,"time":stamp,"open":current["close"],"close":current["close"]+.1,"high":max(current["high"],current["close"]+.1)}
                            window.live_frame=window.frame_name;window.live_received=time.monotonic();window.live_data={"candle":forming,"bid":forming["close"],"ask":forming["close"]+.2,"time":int(time.time()),"identity":window.bridge.identity}
                            window.render_live_chart();assert window.chart.candles[-1]["time"]==stamp
                            window.live_data=None
                            assert window.grab().save(str(preview/f"{mode.lower()}-{size[0]}.png"))
                        elif page=="Positions":
                            window.pos_side.setCurrentIndex(window.pos_side.findData("SELL"));assert window.pos_table.rowCount()==0
                            window.pos_side.setCurrentIndex(window.pos_side.findData("BUY"));assert window.pos_table.rowCount()==1
                            window.history_rows=[{"ticket":23,"position":234,"side":"BUY","school":"Reversal","time":now,"volume":.01,"price":3589,"profit":.75},{"ticket":24,"position":235,"side":"SELL","school":"Scalping","time":now,"volume":.01,"price":3589,"profit":-1.25}]
                            window.history_result.setCurrentIndex(window.history_result.findData("loss"));assert window.exit_table.rowCount()==1 and window.exit_table.item(0,0).text()=="24"
                            window.history_result.setCurrentIndex(0)
                            window.position_tabs.setCurrentIndex(0);app.processEvents();assert window.pos_table.height()>210
                            if size[0]==1366:window.grab().save(str(preview/f"{mode.lower()}-positions.png"))
                            window.position_tabs.setCurrentIndex(1);app.processEvents();assert window.exit_table.height()>210
                            if size[0]==1366:window.grab().save(str(preview/f"{mode.lower()}-history.png"))
                            window.position_tabs.setCurrentIndex(0)
                        elif size[0]==1366 and page in ("Strategies","Risk","Account","Analytics"):
                            if page=="Strategies":
                                window.school_filter.setCurrentIndex(window.school_filter.findData("ai"));assert not window.school_cards["LocalAuto"].isVisible() and window.school_cards["SmartAuto"].isVisible()
                                window.school_filter.setCurrentIndex(window.school_filter.findData("scalp"));assert window.school_cards[ULTRA].isVisible()
                                assert window.school_buttons[ULTRA].isEnabled()==(mode=="DEMO")
                                window.school_filter.setCurrentIndex(0)
                            window.grab().save(str(preview/f"{mode.lower()}-{page.lower()}.png"))
                            if page=="Risk":
                                tabs=window.page_widgets[page]
                                for idx in range(tabs.count()):
                                    tabs.setCurrentIndex(idx);app.processEvents()
                                    assert tabs.currentWidget().height()>250
                                tabs.setCurrentIndex(1);app.processEvents()
                                assert window.goal_fields["goal_lot"].isVisible()
                                assert window.goal_test.isEnabled()==(mode=="DEMO")
                                window.grab().save(str(preview/f"{mode.lower()}-goal.png"))
                                tabs.setCurrentIndex(2);app.processEvents();window.grab().save(str(preview/f"{mode.lower()}-opportunities.png"))
                                tabs.setCurrentIndex(0)
                            elif page=="Analytics":
                                tabs=window.page_widgets[page];tabs.setCurrentIndex(2);app.processEvents()
                                assert window.coach_table.height()>150
                                window.grab().save(str(preview/f"{mode.lower()}-coach.png"));tabs.setCurrentIndex(3);app.processEvents()
                                assert window.training_table.height()>150
                                assert window.training_start.isEnabled()==(mode=="DEMO")
                                window.grab().save(str(preview/f"{mode.lower()}-training.png"));tabs.setCurrentIndex(0)
                assert not window.bridge.permit
            window.showFullScreen();app.processEvents();assert window.isFullScreen()
            window.showNormal();app.processEvents()
            if os.name=="nt":
                from settings import _dpapi
                probe=b"gold-ai-ci-test";assert _dpapi(_dpapi(probe),True)==probe
            report["ok"]=True
    except Exception as e:
        import traceback;report["error"]=traceback.format_exc()
    finally:
        if window:window.close()
    Path(path).write_text(json.dumps(report,indent=2),encoding="utf-8");return 0 if report["ok"] else 1

def main():
    if len(sys.argv)==3 and sys.argv[1]=="--self-test":return self_test(sys.argv[2])
    if len(sys.argv)==3 and sys.argv[1]=="--ui-test":
        app=W.QApplication([]);app.setStyle("Fusion");return ui_test(sys.argv[2],app)
    if os.name!="nt":print("Gold AI requires Windows / MT5.");return 1
    import ctypes
    ctypes.windll.kernel32.CreateMutexW.restype=ctypes.c_void_p
    mutex=ctypes.windll.kernel32.CreateMutexW(None,False,"Local\\GoldAIBridgeDesktop")
    if ctypes.windll.kernel32.GetLastError()==183:
        ctypes.windll.user32.MessageBoxW(None,"Gold AI Bridge is already running.","Gold AI Bridge",0x40);return 1
    app=W.QApplication([]);app.setStyle("Fusion");window=Terminal();window.showFullScreen()
    return app.exec() if hasattr(app,"exec") else app.exec_()
if __name__=="__main__":sys.exit(main())
