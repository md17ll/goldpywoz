"""Entry-only UTC session/news gates. Imported event feed, never fabricate events."""
import datetime,json,time
from pathlib import Path
UTC=datetime.timezone.utc

def timestamp(value):
    dt=datetime.datetime.fromisoformat(str(value).replace("Z","+00:00"))
    if dt.tzinfo is None:raise ValueError("UTC offset required.")
    return dt.timestamp()

def read_calendar(path):
    p=Path(path)
    if not p.is_file() or p.stat().st_size>1000000:raise ValueError("ملف التقويم غير متاح أو كبير.")
    obj=json.loads(p.read_text(encoding="utf-8-sig"))
    start,end=timestamp(obj["valid_from_utc"]),timestamp(obj["valid_to_utc"])
    if not start<end or end-start>31*86400:raise ValueError("فترة تغطية غير صالحة.")
    events=[]
    for e in obj["events"]:
        t=timestamp(e["utc"]);cur=str(e["currency"]).upper();importance=str(e["importance"]).lower()
        if not start<=t<=end or len(cur)!=3 or importance not in ("low","medium","high"):raise ValueError("حدث غير صالح.")
        events.append({"time":t,"currency":cur,"importance":importance,"title":str(e["title"])[:150]})
    return {"start":start,"end":end,"events":sorted(events,key=lambda e:e["time"]),"source":str(obj.get("source","ملف مستورد"))[:150]}

def entry_guard(config,now=None,calendar=None,loaded=False):
    now=time.time() if now is None else now
    if config.get("session_enabled"):
        dt=datetime.datetime.fromtimestamp(now,UTC)
        hour=dt.hour+dt.minute/60
        start,end=config["session_start_utc"],config["session_end_utc"]
        if not (start<=hour<end if start<end else hour>=start or hour<end):return "خارج نافذة التداول UTC."
    if config.get("news_enabled"):
        try:cal=calendar if loaded else read_calendar(config.get("news_file",""))
        except (ValueError,TypeError,KeyError,OSError):cal=None
        if cal is None:return "فلتر الأخبار مفعّل لكن بيانات التقويم غير متاحة."
        # The imported coverage is checked against the historical/real clock.
        try:before=60*config.get("news_before_min",15);after=60*config.get("news_after_min",15)
        except (ValueError,TypeError,KeyError,OSError) as exc:return "فلتر الأخبار مفعّل لكن بيانات التقويم غير متاحة."
        if not cal["start"]<=now-after<=now+before<=cal["end"]:return "تغطية التقويم غير كافية؛ تم منع الدخول."
        for e in cal["events"]:
            if e["currency"]=="USD" and e["importance"]=="high" and e["time"]-before<=now<=e["time"]+after:return "فترة حماية خبر USD: "+e["title"]
    return ""
