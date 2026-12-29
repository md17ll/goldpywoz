"""Deterministic artificial quotes, deliberately NOT market data or evidence of profit."""
import math,random
from lab import DURATIONS,backtest
from tick_replay import replay
from strategies import TICK_RULES
from presets import effective

def generate(seed=430,minutes=360,spread=.08,cancel=lambda:False):
    rng=random.Random(seed);start=1704067200+72*3600;price=3500.;rows=[];ticks=[]
    for i in range(-72*60,minutes):
        if i%120==0 and cancel():raise RuntimeError("Simulation cancelled")
        t=start+i*60;phase=(i//60)%6
        drift=(.045,-.045,0,.07,-.07,0)[phase];noise=(.05,.05,.025,.12,.12,.15)[phase]
        o=price;h=l=o;count=12 if i<0 else 300
        for j in range(count):
            if i>=0:
                move=drift/count+math.sin(j/20)*.012+rng.gauss(0,noise/8)
                # Occasional sharp jumps and spread stress, not fitted to any strategy.
                if phase>=3 and j==150 and i%9==0:move+=(.24 if phase==3 else -.24)
            else:move=drift/count+rng.gauss(0,noise/3)
            price=max(1.,round(price+move,4));h=max(h,price);l=min(l,price)
            if i>=0:
                sp=spread*(3 if phase==5 and j>=190 else 1)
                ticks.append({"time_msc":t*1000+j*200,"bid":price,"ask":round(price+sp,4)})
        rows.append({"time":t,"open":o,"high":h,"low":l,"close":price,"tick_volume":count,"spread":math.ceil(spread*(3 if i>=0 and phase==5 else 1)/.01-1e-10)})
    frames={"M1":rows}
    for key,d in DURATIONS.items():
        if key=="M1":continue
        groups=[]
        for r in rows:
            stamp=r["time"]//d*d
            if not groups or groups[-1]["time"]!=stamp:groups.append({**r,"time":stamp})
            else:
                g=groups[-1];g["close"]=r["close"];g["high"]=max(g["high"],r["high"]);g["low"]=min(g["low"],r["low"]);g["tick_volume"]+=r["tick_volume"]
        frames[key]=groups
    return frames,ticks,start
def run(config,balance,spread,slippage,cancel=lambda:False):
    if not math.isfinite(balance) or balance<=0:raise ValueError("الرصيد الافتراضي يجب أن يكون موجباً.")
    cfg=effective(config,{"balance":balance,"equity":balance,"demo":True})
    cfg={**cfg,"live_account":False,"profile_balance":balance,"profile_demo":True}
    frames,ticks,start=generate(spread=spread,cancel=cancel)
    contract={"size":100.,"min":.01,"max":10.,"step":.01,"point":.01,"digits":2,"stops":2}
    school=cfg["school"]
    if school in TICK_RULES:r=replay(frames,ticks,cfg,contract,slippage,cancel,school)
    else:r=backtest(frames,cfg,contract,school,spread,slippage,cancel=cancel,start_at=start)
    r["method"]="سوق اصطناعي بالكامل · رصيد "+str(balance)+" USD · 6 ساعات: اتجاه/نطاق/تذبذب. لفحص المنطق وليس ربحية فعلية. "+r["method"]
    return r
