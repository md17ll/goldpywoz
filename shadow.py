"""DEMO-only hypothetical tracking for rejected directional signals. Never sends orders."""
from risk_manager import atr,trade_levels,positive
from presets import entry_policy
from lab import net_at
from strategies import SCALP_MODES
from ultra import ULTRA
class ShadowWatch:
    def __init__(self,journal):self.journal=journal;self.identity="";self.position=None;self.last_bar=None
    def select(self,identity):
        if identity!=self.identity:self.identity=identity;self.position=None;self.last_bar=None
    def observe(self,identity,signal,market,config,contract):
        self.select(identity)
        if not identity.startswith("DEMO|") or self.position:return False
        side=signal.get("rejected_action") or signal.get("action")
        if side not in ("BUY","SELL"):return False
        school=signal.get("candidate") or signal.get("school") or config.get("school")
        bar=market["candles"]["M1"][-1]["time"]
        if bar==self.last_bar:return False
        self.last_bar=bar
        scalp=school in SCALP_MODES;c=entry_policy(config,{**market,"scalp":scalp,"ultra":school==ULTRA,"ultra_distance":signal.get("ultra_distance") or market.get("ultra_distance")})
        v=atr(market["candles"]["M1" if scalp else "M5"])
        lot=c.get("fixed_lot") or contract["min"]
        if not positive(v) or not positive(lot) or lot<contract["min"] or lot>contract["max"] or abs(round(lot/contract["step"])*contract["step"]-lot)>1e-8:return False
        price=market["ask"] if side=="BUY" else market["bid"]
        levels=trade_levels(side,price,v*c.get("atr_stop_mult",1 if scalp else 1.5),(contract["stops"]+2)*contract["point"]+market["ask"]-market["bid"],contract["digits"],c.get("target_rr",2))
        if not levels:return False
        self.position={"side":side,"price":price,"sl":levels[0],"tp":levels[1],"volume":lot,"school":school,"time":market["quote_time"],"contract":contract["size"],"fee":c.get("exit_fee_buffer_usd",0)+c.get("paper_fee_usd",0),"hold":min(1800,c.get("max_hold_seconds") or 600),"target":c.get("scalp_profit_usd",0),"reason":str(signal.get("reason",""))[:200]}
        return True
    def mark(self,identity,quote):
        self.select(identity);p=self.position
        if not p or not identity.startswith("DEMO|"):return
        price=quote["bid"] if p["side"]=="BUY" else quote["ask"]
        if not positive(price) or quote["time"]<p["time"]:return
        hit=price<=p["sl"] or price>=p["tp"] if p["side"]=="BUY" else price>=p["sl"] or price<=p["tp"]
        if hit or quote["time"]-p["time"]>=p["hold"] or p.get("target",0)>0 and net_at(p,price)>=p["target"]:
            self.journal.add_paper({**p,"exit_price":price,"shadow":True},net_at(p,price),"shadow|"+identity);self.position=None
    def stats(self,identity):
        return self.journal.paper_stats("shadow|"+identity)
