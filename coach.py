"""Chronological offline rule calibration and account-scoped observed outcome feedback.
No model/API requests, no broker sends, no changes to risk settings.
"""
import time, math
from lab import backtest

from strategies import RULES
CANDIDATES=tuple(k for k in RULES if k!="Micro")

def viable(stats,min_trades):
    return stats["trades"]>=min_trades and stats["net"]>0 and stats["drawdown"]<=stats["net"]*2

def calibrate(frames,config,contract,progress=lambda _:None,cancel=lambda:False):
    reports=[]
    for i,school in enumerate(CANDIDATES):
        if cancel():raise RuntimeError("Training cancelled.")
        progress(f"اختبار {i+1}/{len(CANDIDATES)} · {school}")
        # Historical cost floor is not the broker's exact fill cost.
        r=backtest(frames,config,contract,school,max(.20,config.get("spread",.5)),
                   max(.02,config.get("slippage",0)),three_way=True,cancel=cancel)
        reports.append(r)
    # Choose only from training + validation. Never select a different finalist using holdout.
    qualified=[r for r in reports if viable(r["train"],12) and viable(r["validation"],6)]
    chosen=max(qualified,key=lambda r:r["validation"]["net"]/(max(.1,r["validation"]["drawdown"])),default=None)
    accepted=chosen["school"] if chosen and viable(chosen["forward"],6) else None
    return {"ts":int(time.time()),"bars":len(frames["M1"]),"reports":reports,
            "candidate":chosen["school"] if chosen else None,"accepted":accepted,
            "method":"50% تدريب / 25% تحقق / 25% اختبار نهائي؛ شموع M1، تكاليف تقديرية، أولوية SL عند الالتباس. الوقف المتحرك عبر الإغلاق؛ لا تيك تاريخي، والتقويم يحتاج تغطية للفترة."}

def losses_by_school(rows):
    """Only confirmed closed positions. Filter persistently negative cohorts, not one loss."""
    groups={}
    for r in rows:
        try:
            net=float(r["net"]);risk=r.get("risk_estimate")
            if not math.isfinite(net):continue
            groups.setdefault(r["school"],[]).append((net,risk))
        except (ValueError,TypeError,KeyError):continue
    result={}
    for name,all_rows in groups.items():
        sample=all_rows[-40:];n=len(sample);net=sum(x[0] for x in sample)
        wins=sum(x[0]>0 for x in sample);bad=sum(1 for v,r in sample if r and r>0 and v < -1.2*r)
        result[name]={"count":n,"net":net,"wins":wins,"risk_overruns":bad,
                      "blocked":n>=10 and net<0}
    return result
