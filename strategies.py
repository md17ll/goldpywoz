"""Deterministic, closed-candle strategy prototypes; no performance promises."""
import math, datetime
from statistics import mean, pstdev
from risk_manager import atr
from ai_engine import SCHOOLS
from ultra import ULTRA,decide as ultra_decide,clean_ticks

CATALOG={
    ULTRA:("Ultra Scalper M1","Demo فقط · حركة نبضات السعر داخل شمعة M1 الحالية؛ خروج سريع عند هدف صافٍ محدد.","محلي · Demo"),
    "LocalAuto":("التداول التلقائي","يفحص القواعد المحلية المناسبة لحالة السوق؛ يرفض التعارض ويتطلب أدلة من عائلتين مختلفتين.","محلي"),
    "SessionBreakout":("زمني · Opening Range","اختراق نطاق أول 30 دقيقة من جلسة UTC مع اتجاه M15.","محلي"),
    "MultiTimeframe":("Multi-Timeframe","اتفاق الاتجاه M5/M15/H1 واختراق آخر شمعة.","محلي"),
    "TrendFollowing":("Trend Following","اتجاه EMA مع اختراق نطاق سابق وتأكيد قوة الشمعة.","محلي"),
    "EMAPullback":("EMA Pullback","ارتداد من المتوسط بعد تصحيح في اتجاه قائم.","محلي"),
    "BollingerBands":("Bollinger Reversal","عودة داخل نطاق الانحراف المعياري بعد تجاوزه في سوق عرضي.","محلي"),
    "RSIDivergence":("RSI Divergence","اختلاف الزخم بين قاعين أو قمتين مع شمعة تأكيد.","محلي"),
    "MACDMomentum":("MACD Momentum","تقاطع خط MACD وإشارته مع اتجاه M15.","محلي"),
    "LiquiditySweep":("Liquidity Sweep","استرداد قمة أو قاع 20 شمعة مع إغلاق مؤكد.","محلي"),
    "SupportResistance":("Support / Resistance","ارتداد من مستوى متكرر في نطاق عرضي.","محلي"),
    "ICT":("ICT · Liquidity","استرداد السيولة بعد تجاوز قاع أو قمة سابقة مع اتجاه الساعة.","محلي"),
    "SMC":("SMC · Structure","كسر نطاق 12 شمعة مع تأكيد اتجاه M15.","محلي"),
    "Wyckoff":("Wyckoff","اختراق كاذب لنطاق سابق مع استرداد وحجم مرتفع.","محلي"),
    "VSA":("VSA","اتساع الشمعة وحجم التيك وموقع الإغلاق ضمنها.","محلي"),
    "Classic":("Classic · EMA","تقاطع EMA 8 و21 مع اتجاه الإطار الأعلى.","محلي"),
    "Scalping":("Scalping","استمرار الاتجاه مع اختراق نطاق قصير على M1.","محلي"),
    "Micro":("Micro · Tick","اتجاه نبضات السبريد/السعر مع تأكيد اتجاه M1.","محلي"),
    "Momentum":("Momentum Scalping","جسم شمعة قوي وحجم تيك مرتفع مع اتجاه قصير.","محلي"),
    "Reversal":("Reversal Scalping","استرداد قمة أو قاع قريب بعد تجاوز السعر.","محلي"),
    "Breakout":("Breakout Scalping","إغلاق خارج نطاق M1 قصير مع اتجاه M5.","محلي"),
    "Range":("Range Scalping","ارتداد طرف نطاق ضيق مع تأكيد شمعة مقفلة.","محلي"),
    "SmartScalp":("Smart AI Scalping","انتقاء فرصة سكالب محلية ثم تأكيد AI.","محلي + AI"),
    "SmartAuto":("AUTO + AI","اختيار قاعدة حسب حالة السوق وتقييم النتائج ثم تأكيد AI.","محلي + AI"),
    "PriceAction":("Price Action","ابتلاع سعري مع اتجاه M15.","محلي"),
    "AI_Autonomous":("AI Trade","قرار النموذج من بيانات الشموع المقفلة، مع حواجز التنفيذ المستقلة.","AI"),
    "Hybrid":("Hybrid AI","اتفاق عائلتين محليتين مختلفتين على الأقل ثم موافقة AI على الاتجاه ذاته.","محلي + AI"),
}
AI_MODES=("AI_Autonomous","Hybrid","SmartScalp","SmartAuto")
RULES=tuple(k for k in CATALOG if k not in AI_MODES+("LocalAuto",ULTRA))
SCALP_RULES=("Scalping","Micro","Momentum","Reversal","Breakout","Range")
SCALP_MODES=(ULTRA,)+SCALP_RULES+("SmartScalp","SmartAuto","LocalAuto")
def decision_frame(school):return "M1" if school in SCALP_MODES+("AI_Autonomous","Hybrid") else "M5"

def requires_ai(school): return school in AI_MODES

TICK_RULES=(ULTRA,"Micro")
TICK_SCANNERS=TICK_RULES+("LocalAuto",)
TICK_READERS=TICK_SCANNERS+("SmartAuto","SmartScalp","Hybrid")
FRAME_SECONDS={"M1":60,"M5":300,"M15":900,"H1":3600}

def route_signal(market,result,school):
    """Use the chosen rule, not the UI mode, for frame and risk policy."""
    candidate=result.get("candidate")
    chosen=candidate if candidate in RULES else school
    frame=decision_frame(chosen)
    bar=market["candles"][frame][-1]["time"]
    if chosen in TICK_RULES:
        bar=int(market["quote_time"])//60*60
    return {**market,"execution_bar":bar,"scalp":chosen in SCALP_MODES,"execution_rule":chosen}

def signal(action,reason,school,ok=True,**extra):
    return {"action":action,"reason":reason,"ok":ok,"school":school,**extra}

def ema(values,n):
    value=float(values[0]); alpha=2/(n+1)
    for x in values[1:]: value+=alpha*(x-value)
    return value

def ema_series(values,n):
    alpha=2/(n+1);out=[float(values[0])]
    for x in values[1:]:out.append(out[-1]+alpha*(x-out[-1]))
    return out

def trend(rows):
    closes=[r["close"] for r in rows]
    fast,slow=ema(closes,8),ema(closes,21)
    return 1 if fast>slow else -1 if fast<slow else 0

def validate(data):
    frames=data.get("candles",{})
    for key in ("M1","M5","M15","H1"):
        rows=frames.get(key,[])
        if len(rows)<24: raise ValueError("شموع غير كافية: "+key)
        previous=-1
        for r in rows:
            o,h,l,c,v,t=(float(r[k]) for k in ("open","high","low","close","tick_volume","time"))
            if not all(math.isfinite(x) for x in (o,h,l,c,v,t)) or min(o,h,l,c)<=0 or v<0 or t<=previous or h<max(o,c,l) or l>min(o,c,h):
                raise ValueError("بيانات شموع غير صالحة: "+key)
            previous=t
        stamp=data.get("quote_time")
        if stamp is not None:
            duration=FRAME_SECONDS[key];age=float(stamp)-float(rows[-1]["time"])
            if not math.isfinite(age) or age<duration-1 or age>2*duration+30:
                raise ValueError("شمعة "+key+" قديمة أو غير مقفلة؛ انتظار بيانات حديثة.")
    if not atr(frames["M5"]): raise ValueError("لا يوجد قياس تذبذب صالح.")
    return frames

def rsi(values,n=14):
    changes=[b-a for a,b in zip(values,values[1:])][-n:]
    gain=sum(max(0,x) for x in changes);loss=sum(max(0,-x) for x in changes)
    return 100*gain/(gain+loss) if gain+loss else 50

def evaluate(school,data,validated=None):
    if school not in RULES: return signal("WAIT","استراتيجية غير معروفة.",school,False)
    try: frames=validated if validated is not None else validate(data)
    except (ValueError,TypeError,KeyError,OverflowError) as exc: return signal("WAIT",str(exc),school,False)
    rows=frames[decision_frame(school)]
    a,b=rows[-2:]; prev=rows[-13:-1]
    lo=min(x["low"] for x in prev); hi=max(x["high"] for x in prev)
    volume=sum(x["tick_volume"] for x in prev)/len(prev)
    wide=sum(x["high"]-x["low"] for x in prev)/len(prev)
    body=b["close"]-b["open"]; span=b["high"]-b["low"]
    bullish=body>0; bearish=body<0
    sweep_up=b["low"]<lo and b["close"]>lo and bullish
    sweep_down=b["high"]>hi and b["close"]<hi and bearish
    t15,t60=trend(frames["M15"]),trend(frames["H1"])
    up=down=False; detail=""
    closes=[r["close"] for r in rows]
    if school=="SessionBreakout":
        # Fixed UTC opening ranges, not claims about local exchange/DST hours.
        stamp=datetime.datetime.fromtimestamp(b["time"],datetime.timezone.utc)
        minute=stamp.hour*60+stamp.minute
        start=next((x for x in (420,780) if x+30<=minute<x+120),None)
        if start is not None:
            opening=[r for r in rows[:-1] if datetime.datetime.fromtimestamp(r["time"],datetime.timezone.utc).date()==stamp.date() and start<=((r["time"]%86400)//60)<start+30]
            if len(opening)==6:
                top=max(r["high"] for r in opening);bottom=min(r["low"] for r in opening)
                up=a["close"]<=top<b["close"] and bullish and t15==1
                down=a["close"]>=bottom>b["close"] and bearish and t15==-1
        detail="اختراق نطاق افتتاح 07:00 أو 13:00 UTC بعد اكتمال 30 دقيقة"
    elif school=="MultiTimeframe":
        up=trend(rows)==t15==t60==1 and bullish and b["close"]>a["high"]
        down=trend(rows)==t15==t60==-1 and bearish and b["close"]<a["low"]
        detail="اتجاه ثلاثة أطر مع تأكيد إغلاق"
    elif school=="TrendFollowing":
        up=t15==t60==1 and bullish and abs(body)>.55*span and b["close"]>hi
        down=t15==t60==-1 and bearish and abs(body)>.55*span and b["close"]<lo
        detail="استمرار اتجاه أعلى مع كسر نطاق"
    elif school=="EMAPullback":
        mid=ema(closes[:-1],21)
        up=t15==1 and trend(rows)==1 and b["low"]<=mid<b["close"] and bullish and b["close"]>a["close"]
        down=t15==-1 and trend(rows)==-1 and b["high"]>=mid>b["close"] and bearish and b["close"]<a["close"]
        detail="تصحيح إلى EMA21 ثم استرداده"
    elif school=="BollingerBands":
        mid=mean(closes[-21:-1]);dev=2*pstdev(closes[-21:-1])
        flat=regime(data)=="range" and dev>0
        up=flat and b["low"]<mid-dev<b["close"] and bullish
        down=flat and b["high"]>mid+dev>b["close"] and bearish
        detail="عودة داخل Bollinger 20/2"
    elif school=="RSIDivergence":
        if len(rows)>=32:
            first=min(range(len(rows)-18,len(rows)-5),key=lambda i:rows[i]["low"])
            highfirst=max(range(len(rows)-18,len(rows)-5),key=lambda i:rows[i]["high"])
            up=a["low"]<rows[first]["low"] and rsi(closes[:-1])>rsi(closes[:first+1])+3 and bullish and b["close"]>a["high"]
            down=a["high"]>rows[highfirst]["high"] and rsi(closes[:-1])<rsi(closes[:highfirst+1])-3 and bearish and b["close"]<a["low"]
        detail="اختلاف RSI مع تأكيد الشمعة التالية"
    elif school=="MACDMomentum":
        mac=[x-y for x,y in zip(ema_series(closes,12),ema_series(closes,26))][1:]
        prevmac=mac[-2]-ema(mac[:-1],9);nowmac=mac[-1]-ema(mac,9)
        up=prevmac<=0<nowmac and t15==1;down=prevmac>=0>nowmac and t15==-1
        detail="تقاطع MACD 12/26/9 مع اتجاه M15"
    elif school=="LiquiditySweep":
        band=rows[-21:-1];low=min(x["low"] for x in band);high=max(x["high"] for x in band)
        up=b["low"]<low<b["close"] and body>0 and b["close"]>b["low"]+.65*span
        down=b["high"]>high>b["close"] and body<0 and b["close"]<b["high"]-.65*span
        detail="استرداد سيولة نطاق 20 شمعة"
    elif school=="SupportResistance":
        tol=(atr(rows) or 0)*.25;flat=regime(data)=="range"
        up=flat and sum(x["low"]<=lo+tol for x in prev)>=2 and b["low"]<=lo+tol and bullish and b["close"]>lo+tol
        down=flat and sum(x["high"]>=hi-tol for x in prev)>=2 and b["high"]>=hi-tol and bearish and b["close"]<hi-tol
        detail="ارتداد من مستوى تكرر اختباره"
    elif school=="ICT":
        up=sweep_up and t60==1; down=sweep_down and t60==-1
        detail="استرداد مستوى سيولة مع اتجاه H1"
    elif school=="SMC":
        up=b["close"]>hi and bullish and t15==1; down=b["close"]<lo and bearish and t15==-1
        detail="كسر هيكل نطاق 12 شمعة مع اتجاه M15"
    elif school=="Wyckoff":
        strong=volume>0 and b["tick_volume"]>=1.5*volume
        up=sweep_up and strong; down=sweep_down and strong; detail="استرداد النطاق بحجم تيك مرتفع"
    elif school=="VSA":
        strong=volume>0 and b["tick_volume"]>=1.5*volume and wide>0 and span>=1.25*wide
        up=strong and bullish and b["close"]>=b["low"]+.75*span and t15==1
        down=strong and bearish and b["close"]<=b["low"]+.25*span and t15==-1
        detail="شمعة واسعة وحجم تيك مرتفع واتجاه متوافق"
    elif school=="Classic":
        p,n=trend(rows[:-1]),trend(rows)
        up=p<=0 and n==1 and t15==1; down=p>=0 and n==-1 and t15==-1
        detail="تقاطع EMA 8/21 مع اتجاه M15"
    elif school=="Scalping":
        recent=rows[-5:-1];local=trend(rows)
        up=local==1 and t15==1 and bullish and b["close"]>max(x["high"] for x in recent)
        down=local==-1 and t15==-1 and bearish and b["close"]<min(x["low"] for x in recent)
        detail="اختراق نطاق M1 القصير مع اتجاه M15"
    elif school=="Micro":
        ticks=clean_ticks(data.get("ticks",[]),data.get("quote_msc",int(data.get("quote_time",0))*1000),8000)
        # Require genuine recent bid/ask changes, not simulated candle ticks.
        if len(ticks)<6 or data.get("quote_msc",int(data.get("quote_time",0))*1000)-ticks[-1]["time_msc"]>1500 or ticks[-1]["time_msc"]-ticks[-6]["time_msc"]<400 or ticks[-1]["bid"]!=data.get("bid") or ticks[-1]["ask"]!=data.get("ask"):return signal("WAIT","نبضات سعر حديثة غير كافية.",school,source="local")
        mids=[(x["bid"]+x["ask"])/2 for x in ticks[-8:]]
        steps=[b-a for a,b in zip(mids,mids[1:])]
        move=mids[-1]-mids[0]; spread=data["ask"]-data["bid"]
        bid_move=ticks[-1]["bid"]-ticks[-min(8,len(ticks))]["bid"];ask_move=ticks[-1]["ask"]-ticks[-min(8,len(ticks))]["ask"]
        up=move>spread and min(bid_move,ask_move)>0 and sum(x>0 for x in steps)>=len(steps)-2 and trend(rows)==1
        down=move < -spread and max(bid_move,ask_move)<0 and sum(x<0 for x in steps)>=len(steps)-2 and trend(rows)==-1
        detail="اتجاه نبضات السعر مع اتجاه M1"
    elif school=="Momentum":
        strong=volume>0 and b["tick_volume"]>=1.3*volume and wide>0 and abs(body)>=.65*span and span>=1.2*wide
        up=strong and bullish and trend(rows)==1 and trend(frames["M5"])==1
        down=strong and bearish and trend(rows)==-1 and trend(frames["M5"])==-1
        detail="زخم شمعة M1 وحجم التيك مع اتجاه M5"
    elif school=="Reversal":
        up=sweep_up and b["close"]>=b["low"]+.65*span
        down=sweep_down and b["close"]<=b["low"]+.35*span
        detail="ارتداد بعد استرداد مستوى قصير"
    elif school=="Breakout":
        up=b["close"]>hi and bullish and trend(frames["M5"])==1
        down=b["close"]<lo and bearish and trend(frames["M5"])==-1
        detail="اختراق نطاق M1 مع اتجاه M5"
    elif school=="Range":
        width=hi-lo
        closes=[r["close"] for r in prev]
        flat=width>0 and abs(closes[-1]-closes[0])<.3*width
        up=flat and b["low"]<=lo+.15*width and b["close"]>lo+.2*width and bullish
        down=flat and b["high"]>=hi-.15*width and b["close"]<hi-.2*width and bearish
        detail="ارتداد من طرف نطاق عرضي"
    elif school=="PriceAction":
        up=a["close"]<a["open"] and bullish and b["open"]<=a["close"] and b["close"]>=a["open"] and t15==1
        down=a["close"]>a["open"] and bearish and b["open"]>=a["close"] and b["close"]<=a["open"] and t15==-1
        detail="ابتلاع سعري مع اتجاه M15"
    if up==down: return signal("WAIT","انتظار "+school+": "+detail+"؛ لم تكتمل الشروط.",school,ok=True,source="local")
    return signal("BUY" if up else "SELL",detail,school,source="local")

def regime(market):
    frames=market["candles"]; rows=frames["M15"]; closes=[r["close"] for r in rows[-20:]]
    vol=atr(rows) or 0
    if not vol:return "unknown"
    recent=atr(rows[-15:]) or vol; older=atr(rows[:-15]) or vol
    if older>0 and recent>2.2*older:return "volatile"
    direction=abs(closes[-1]-closes[0])/vol
    return "trend" if direction>=2.5 else "range"

def local_candidate(market,school,scores=None):
    state=regime(market)
    if state=="volatile":return None,state
    names=(("Momentum","Breakout","Scalping","Micro","SMC","Classic") if state=="trend" else ("Range","Reversal","Wyckoff","ICT","PriceAction"))
    if school=="SmartScalp":names=tuple(k for k in names if k in SCALP_RULES)
    else:names=tuple(k for k in RULES if family(k) not in ({"mean_reversion"} if state=="trend" else {"breakout","pullback"}) or k=="SessionBreakout")
    hits=[evaluate(k,market) for k in names]
    buy=[x for x in hits if x["ok"] and x["action"]=="BUY"];sell=[x for x in hits if x["ok"] and x["action"]=="SELL"]
    if bool(buy)==bool(sell):return None,state
    candidates=buy or sell
    ranking=scores or {}
    # Use measured historical performance only to rank otherwise valid candidates.
    # No parameter/risk adjustment, and ignore insufficient samples.
    candidates.sort(key=lambda x:ranking.get(x["school"],0),reverse=True)
    return candidates[0],state

FAMILIES={
    "breakout":{"SMC","Scalping","Breakout","TrendFollowing","SessionBreakout","MultiTimeframe"},
    "liquidity":{"ICT","Wyckoff","Reversal","LiquiditySweep"},
    "momentum":{"Momentum","VSA","Micro","MACDMomentum","RSIDivergence"},
    "mean_reversion":{"Range","BollingerBands","SupportResistance"},
    "pullback":{"Classic","EMAPullback","PriceAction"},
}
def family(school):
    return next((k for k,v in FAMILIES.items() if school in v),school)

def local_auto(market,scores=None,adaptive=False):
    frames=validate(market);state=regime(market)
    if state=="volatile":return signal("WAIT","تذبذب مرتفع؛ انتظار استقرار السوق.","LocalAuto",source="local",regime=state,quality=0)
    # All local rules considered; only regime-appropriate families may enter.
    eligible=[k for k in RULES if family(k) not in ({"mean_reversion"} if state=="trend" else {"breakout","pullback"}) or k=="SessionBreakout"]
    hits=[evaluate(k,market,frames) for k in eligible]
    hits=[r for r in hits if r["ok"] and r["action"] in ("BUY","SELL")]
    directions={r["action"] for r in hits};families={family(r["school"]) for r in hits}
    quality=min(100,30*len(families))
    # Optional DEMO goal profile: a complete rule plus M5/M15 trend and
    # a closed M1 candle in the same direction is a separate confirmation path.
    # Opposite signals are NEVER permitted to enter.
    confirmed=False
    if adaptive and state=="trend" and len(directions)==1 and len(families)==1:
        side=1 if next(iter(directions))=="BUY" else -1
        candle=frames["M1"][-1]
        confirmed=trend(frames["M5"])==trend(frames["M15"])==side and (candle["close"]-candle["open"])*side>0
    if len(directions)!=1 or (len(families)<2 and not confirmed):
        return signal("WAIT","السوق "+state+" • "+str(len(hits))+" إشارات / "+str(len(families))+" عائلات؛ لا توافق كافٍ.","LocalAuto",source="local",regime=state,quality=quality,checked=len(eligible),rejected_action=next(iter(directions)) if len(directions)==1 else None)
    candidate=max(hits,key=lambda r:(scores or {}).get(r["school"],0))
    return signal(candidate["action"],("قاعدة + تأكيد M5/M15 وM1: " if confirmed else "توافق ")+", ".join(r["school"] for r in hits),"LocalAuto",source="local",candidate=candidate["school"],regime=state,quality=quality,checked=len(eligible))

def strict_filter(result,market,config):
    if not result.get("ok") or result["action"]=="WAIT" or not config.get("strict_mode",False):return result
    frames=validate(market);state=regime(market);direction=1 if result["action"]=="BUY" else -1
    spread=market.get("ask",0)-market.get("bid",0)
    # Spread is measured against the actual rule horizon, not every M5 rule against M1.
    chosen=result.get("candidate") or result.get("school") or config.get("school","ICT")
    vol=atr(frames[decision_frame(chosen)])
    if state=="volatile":reason="حماية الدقة: تذبذب غير اعتيادي"
    elif not vol or spread<0 or spread>vol*.25:reason="حماية الدقة: السبريد مرتفع نسبةً إلى ATR "+decision_frame(chosen)+""
    elif state=="trend" and trend(frames["M15"])!=direction:reason="حماية الدقة: اتجاه M15 معاكس"
    else:return {**result,"regime":state}
    return {**result,"action":"WAIT","rejected_action":result["action"],"reason":reason,"regime":state}

class StrategyEngine:
    def __init__(self,ai): self.ai=ai
    def decide(self,market,c,scores=None):
        result=self._decide(market,c,scores)
        try:return strict_filter(result,market,c)
        except (ValueError,TypeError,KeyError,OverflowError) as exc:return signal("WAIT",str(exc),c.get("school","ICT"),False)
    def _decide(self,market,c,scores=None):
        school=c.get("school","ICT")
        if school==ULTRA:
            try:validate(market)
            except (ValueError,TypeError,KeyError,OverflowError) as exc:return signal("WAIT",str(exc),school,False)
            return ultra_decide(market,c,trend,regime)
        if school in RULES: return evaluate(school,market)
        if school=="LocalAuto":
            try:return local_auto(market,scores,adaptive=c.get("adaptive_confirmation",False) and not c.get("live_account",False))
            except (ValueError,TypeError,KeyError,OverflowError) as exc:return signal("WAIT",str(exc),school,False)
        try: validate(market)
        except (ValueError,TypeError,KeyError,OverflowError) as exc: return signal("WAIT",str(exc),school,False,source="validation")
        if school=="AI_Autonomous":
            s=self.ai.analyze(market,c);return {**s,"school":school,"source":"AI"}
        if school in ("SmartAuto","SmartScalp"):
            candidate,state=local_candidate(market,school,scores)
            if not candidate:return signal("WAIT","حالة السوق: "+state+"؛ لا فرصة محلية متوافقة.",school,source="auto")
            result=self.ai.analyze({**market,"local_candidate":{"action":candidate["action"],"rules":[candidate["school"]],"regime":state}},c)
            if not result.get("ok"):return {**result,"school":school,"source":"AI"}
            if result["action"]!=candidate["action"]:return signal("WAIT","AI لم يؤكد الفرصة المحلية.",school,source="auto")
            return signal(candidate["action"],candidate["reason"]+" | "+result["reason"],school,source="auto",candidate=candidate["school"],regime=state,model=result.get("model"))
        if school=="Hybrid":
            decisions=[evaluate(k,market) for k in RULES]
            buys=[r["school"] for r in decisions if r["ok"] and r["action"]=="BUY"]
            sells=[r["school"] for r in decisions if r["ok"] and r["action"]=="SELL"]
            if len({family(k) for k in buys})>=2 and not sells: action,agree="BUY",buys
            elif len({family(k) for k in sells})>=2 and not buys: action,agree="SELL",sells
            else: return signal("WAIT","لا يوجد اتفاق واضح بين القواعد المحلية؛ لم يُرسل طلب AI.",school,source="hybrid")
            compact={**market,"local_candidate":{"action":action,"rules":agree}}
            result=self.ai.analyze(compact,c)
            if not result.get("ok"): return {**result,"school":school,"source":"AI"}
            if result["action"]!=action: return signal("WAIT","الذكاء الاصطناعي لم يؤكد الإشارة المحلية.",school,source="hybrid",model=result.get("model"))
            return signal(action,"توافق القواعد: "+", ".join(agree)+" | "+result["reason"],school,source="hybrid",candidate=max(agree,key=lambda k:(scores or {}).get(k,0)),model=result.get("model"))
        return signal("WAIT","استراتيجية غير معروفة.",school,False)
