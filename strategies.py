"""Deterministic, closed-candle strategy prototypes; no performance promises."""
import math
from risk_manager import atr
from ai_engine import SCHOOLS

CATALOG={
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
    "SmartAuto":("SMART AUTO TRADE","اختيار قاعدة حسب حالة السوق وتقييم النتائج ثم تأكيد AI.","محلي + AI"),
    "PriceAction":("Price Action","ابتلاع سعري مع اتجاه M15.","محلي"),
    "AI_Autonomous":("AI Trade","قرار النموذج من بيانات الشموع المقفلة، مع حواجز التنفيذ المستقلة.","AI"),
    "Hybrid":("Hybrid AI","اتفاق قاعدتين محليتين على الأقل ثم موافقة AI على الاتجاه ذاته.","محلي + AI"),
}
AI_MODES=("AI_Autonomous","Hybrid","SmartScalp","SmartAuto")
RULES=tuple(k for k in CATALOG if k not in AI_MODES)
SCALP_RULES=("Scalping","Micro","Momentum","Reversal","Breakout","Range")
SCALP_MODES=SCALP_RULES+("SmartScalp","SmartAuto")
def decision_frame(school):return "M1" if school in SCALP_MODES+("AI_Autonomous","Hybrid") else "M5"

def requires_ai(school): return school in AI_MODES

def signal(action,reason,school,ok=True,**extra):
    return {"action":action,"reason":reason,"ok":ok,"school":school,**extra}

def ema(values,n):
    value=float(values[0]); alpha=2/(n+1)
    for x in values[1:]: value+=alpha*(x-value)
    return value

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
    if not atr(frames["M5"]): raise ValueError("لا يوجد قياس تذبذب صالح.")
    return frames

def evaluate(school,data):
    if school not in RULES: return signal("WAIT","استراتيجية غير معروفة.",school,False)
    try: frames=validate(data)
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
    if school=="ICT":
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
        ticks=data.get("ticks",[])
        # Require genuine recent bid/ask changes, not simulated candle ticks.
        if len(ticks)<6:return signal("WAIT","نبضات سعر حديثة غير كافية.",school,source="local")
        mids=[(x["bid"]+x["ask"])/2 for x in ticks[-8:]]
        steps=[b-a for a,b in zip(mids,mids[1:])]
        move=mids[-1]-mids[0]; spread=data["ask"]-data["bid"]
        up=move>spread and sum(x>0 for x in steps)>=len(steps)-2 and trend(rows)==1
        down=move < -spread and sum(x<0 for x in steps)>=len(steps)-2 and trend(rows)==-1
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
    if up==down: return signal("WAIT","لا توجد إشارة مكتملة وفق قواعد "+school+".",school,ok=True,source="local")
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
    hits=[evaluate(k,market) for k in names]
    buy=[x for x in hits if x["ok"] and x["action"]=="BUY"];sell=[x for x in hits if x["ok"] and x["action"]=="SELL"]
    if bool(buy)==bool(sell):return None,state
    candidates=buy or sell
    ranking=scores or {}
    # Use measured historical performance only to rank otherwise valid candidates.
    # No parameter/risk adjustment, and ignore insufficient samples.
    candidates.sort(key=lambda x:ranking.get(x["school"],0),reverse=True)
    return candidates[0],state

class StrategyEngine:
    def __init__(self,ai): self.ai=ai
    def decide(self,market,c,scores=None):
        school=c.get("school","ICT")
        if school in RULES: return evaluate(school,market)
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
            if len(buys)>=2 and not sells: action,agree="BUY",buys
            elif len(sells)>=2 and not buys: action,agree="SELL",sells
            else: return signal("WAIT","لا يوجد اتفاق واضح بين القواعد المحلية؛ لم يُرسل طلب AI.",school,source="hybrid")
            compact={**market,"local_candidate":{"action":action,"rules":agree}}
            result=self.ai.analyze(compact,c)
            if not result.get("ok"): return {**result,"school":school,"source":"AI"}
            if result["action"]!=action: return signal("WAIT","الذكاء الاصطناعي لم يؤكد الإشارة المحلية.",school,source="hybrid",model=result.get("model"))
            return signal(action,"توافق القواعد: "+", ".join(agree)+" | "+result["reason"],school,source="hybrid",model=result.get("model"))
        return signal("WAIT","استراتيجية غير معروفة.",school,False)
