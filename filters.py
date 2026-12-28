"""Pure filters and realized-result summaries; UTC dates, no guessed directions."""
import datetime
UTC=datetime.timezone.utc

def bounds(period,now=None,custom=None):
    now=now or datetime.datetime.now(UTC)
    today=now.replace(hour=0,minute=0,second=0,microsecond=0)
    if period=="today":return today,now
    if period=="yesterday":return today-datetime.timedelta(days=1),today-datetime.timedelta(microseconds=1)
    if period=="all":return datetime.datetime(1970,1,1,tzinfo=UTC),now
    if period=="custom":
        a,b=custom
        start=datetime.datetime.fromisoformat(a).replace(tzinfo=UTC)
        end=datetime.datetime.fromisoformat(b).replace(tzinfo=UTC)+datetime.timedelta(days=1,microseconds=-1)
        if start>end:raise ValueError("تاريخ البداية بعد النهاية.")
        return start,min(now,end)
    return today-datetime.timedelta(days=int(period)-1),now

def match(d,side="all",result="all",query="",school="all"):
    p=d.get("profit",0)
    return (side=="all" or d.get("side")==side) and (result=="all" or result=="win" and p>0 or result=="loss" and p<0 or result=="flat" and p==0) and (not query or query in str(d.get("ticket","")) or query in str(d.get("position",""))) and (school=="all" or school==d.get("school","unknown"))

def summarize(results):
    groups={}
    for d in results:
        r=groups.setdefault(d["school"],dict(school=d["school"],count=0,wins=0,losses=0,net=0.,gross_win=0.,gross_loss=0.,peak=0.,drawdown=0.))
        x=d["net"];r["count"]+=1;r["wins"]+=x>0;r["losses"]+=x<0;r["net"]+=x;r["gross_win"]+=max(0,x);r["gross_loss"]+=max(0,-x);r["peak"]=max(r["peak"],r["net"]);r["drawdown"]=max(r["drawdown"],r["peak"]-r["net"])
    for r in groups.values():
        r["average"]=r["net"]/r["count"]
        r["factor"]=r["gross_win"]/r["gross_loss"] if r["gross_loss"] else None
    return list(groups.values())
