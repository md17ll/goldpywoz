"""Windows-only official MetaTrader 5 adapter: no fabricated status, quotes, or P&L."""
import threading, time, math, datetime
from risk_manager import calculate_volume, trade_levels, atr, risk_config_valid, positive

SYMBOL="XAUUSDm"
MAGIC=28122601
class BridgeError(RuntimeError): pass

class GoldMT5Connector:
    def __init__(self, api=None):
        self.import_error=""
        if api is None:
            try:
                # The native MT5 extension loads NumPy dynamically. Import it explicitly
                # so its Python modules and native DLLs are included in the Windows build.
                import numpy
                import MetaTrader5 as api
            except Exception as exc:
                self.import_error=f"{type(exc).__name__}: {exc}"
                api=None
        self.api=api
        self.lock=threading.RLock()
        self.connected=False
        self.expected_login=None
        self.recovery=None
        self.last_recovery=0.0
    def connect(self, login=None, password="", server="", path="", recovering=False):
        with self.lock:
            if self.api is None: raise BridgeError("تعذر تحميل مكتبة الربط الداخلية: "+(self.import_error or "MetaTrader5 unavailable"))
            self.connected=False
            self.expected_login=None
            if not recovering: self.recovery=None
            self.api.shutdown()
            kw={"timeout":15000}
            if login:
                kw.update(login=int(login))
                if password: kw["password"]=password
                if server: kw["server"]=server
            ok=self.api.initialize(path,**kw) if path else self.api.initialize(**kw)
            if not ok: raise BridgeError(f"MT5 initialization failed: {self.api.last_error()[0]}")
            try:
                account=self.api.account_info()
                terminal=self.api.terminal_info()
                if not account or not terminal or not terminal.connected: raise BridgeError("No connected MT5 account.")
                if login and int(account.login)!=int(login): raise BridgeError("Account login mismatch.")
                if "exness" not in (str(account.server)+" "+str(account.company)).lower(): raise BridgeError("Only Exness accounts are supported.")
                if not self.api.symbol_select(SYMBOL,True): raise BridgeError("Standard gold symbol XAUUSDm unavailable.")
                self.expected_login=int(account.login)
                self.connected=True
                result=self.snapshot()
                self.recovery=(int(account.login),str(account.server),path)
                return result
            except Exception:
                self.api.shutdown()
                self.connected=False
                self.expected_login=None
                raise
    def recover(self):
        with self.lock:
            if self.connected or self.recovery is None or time.monotonic()-self.last_recovery<30: return False
            self.last_recovery=time.monotonic()
            login,server,path=self.recovery
            self.connect(login=login,server=server,path=path,recovering=True)
            return True
    def disconnect(self):
        with self.lock:
            self.recovery=None
            self.connected=False
            self.expected_login=None
            if self.api: self.api.shutdown()
    def _account(self):
        if not self.api or not self.connected: raise BridgeError("MT5 is disconnected.")
        a=self.api.account_info(); t=self.api.terminal_info()
        if a and a.login!=self.expected_login:
            self.connected=False
            self.recovery=None
            raise BridgeError("Account changed. Reconnect locally.")
        if not a or not t or not t.connected:
            self.connected=False
            raise BridgeError("MT5 connection lost.")
        if "exness" not in (str(a.server)+" "+str(a.company)).lower(): raise BridgeError("Broker mismatch.")
        return a,t
    def snapshot(self):
        with self.lock:
            a,t=self._account()
            tick=self.api.symbol_info_tick(SYMBOL)
            positions=self.api.positions_get(symbol=SYMBOL)
            if positions is None: raise BridgeError("Could not read positions.")
            return {"login":str(a.login),"server":a.server,"balance":float(a.balance),"equity":float(a.equity),
                    "currency":a.currency,"demo":a.trade_mode==self.api.ACCOUNT_TRADE_MODE_DEMO,
                    "trade_allowed":bool(a.trade_allowed and a.trade_expert and t.trade_allowed and not t.tradeapi_disabled),
                    "positions":len(positions),"bid":float(tick.bid) if tick else None,
                    "ask":float(tick.ask) if tick else None,"quote_time":int(tick.time) if tick else None}
    def market(self):
        with self.lock:
            self._account()
            api=self.api
            frames={}
            for name in ("M1","M5","M15","H1"):
                rows=api.copy_rates_from_pos(SYMBOL,getattr(api,"TIMEFRAME_"+name),1,60)
                if rows is None or len(rows)<20: raise BridgeError("Insufficient candle history: "+name)
                frames[name]=[{k:int(row[k]) if k in ("time","tick_volume") else float(row[k]) for k in ("time","open","high","low","close","tick_volume")} for row in rows]
            tick=api.symbol_info_tick(SYMBOL)
            if not tick or not positive(tick.bid) or not positive(tick.ask) or tick.ask<tick.bid or not 0<=time.time()-tick.time<=30:
                raise BridgeError("Quote unavailable or stale.")
            if not 0<=time.time()-frames["M1"][-1]["time"]<=150: raise BridgeError("Completed candle is stale.")
            return {"symbol":SYMBOL,"bid":float(tick.bid),"ask":float(tick.ask),"quote_time":int(tick.time),"candles":frames}
    def daily_pnl(self):
        with self.lock:
            self._account()
            end=datetime.datetime.now(datetime.timezone.utc)
            start=end.replace(hour=0,minute=0,second=0,microsecond=0)
            deals=self.api.history_deals_get(start,end)
            if deals is None: raise BridgeError("Deal history unavailable.")
            own=[d for d in deals if d.symbol==SYMBOL and d.magic==MAGIC]
            pnl=sum(float(d.profit)+float(d.commission)+float(d.swap)+float(getattr(d,"fee",0)) for d in own)
            exits=sum(1 for d in own if d.entry in (self.api.DEAL_ENTRY_OUT,self.api.DEAL_ENTRY_INOUT,self.api.DEAL_ENTRY_OUT_BY))
            entries=[d for d in own if d.entry in (getattr(self.api,"DEAL_ENTRY_IN",0),self.api.DEAL_ENTRY_INOUT)]
            return {"net":pnl,"closed_deals":exits,
                    "entries":len({getattr(d,"order",getattr(d,"ticket",idx)) for idx,d in enumerate(entries)}),
                    "last_entry":max((int(getattr(d,"time",0)) for d in entries),default=0)}
    def _limits(self,config):
        daily=self.daily_pnl(); pnl=daily["net"]
        if not math.isfinite(pnl): raise BridgeError("Daily P&L unavailable.")
        if pnl<=-config["max_daily_loss"]: raise BridgeError("Daily loss threshold reached.")
        target=config.get("daily_profit_limit",0)
        if positive(target) and pnl>=target: raise BridgeError("Daily profit threshold reached.")
        limit=config.get("max_daily_trades",0)
        if limit and daily["entries"]>=limit: raise BridgeError("Daily trade count threshold reached.")
        cooldown=config.get("cooldown_seconds",60)
        if daily["last_entry"] and time.time()-daily["last_entry"]<cooldown:
            return pnl,"فترة التهدئة بعد آخر دخول."
        return pnl,""
    def portfolio(self):
        """Read-only broker positions and recent exit deals, restricted to this bot."""
        with self.lock:
            self._account()
            api=self.api; positions=api.positions_get(symbol=SYMBOL)
            if positions is None: raise BridgeError("Position state unavailable.")
            current=[]
            for p in positions:
                if getattr(p,"magic",None)!=MAGIC: continue
                current.append({"ticket":int(p.ticket),"side":"BUY" if p.type==api.POSITION_TYPE_BUY else "SELL",
                                "volume":float(p.volume),"price":float(p.price_open),"sl":float(p.sl),"tp":float(p.tp),
                                "profit":float(p.profit),"time":int(p.time)})
            now=datetime.datetime.now(datetime.timezone.utc)
            deals=api.history_deals_get(now-datetime.timedelta(days=7),now)
            if deals is None: raise BridgeError("Deal history unavailable.")
            exits=[]
            for d in deals:
                if d.symbol!=SYMBOL or d.magic!=MAGIC or d.entry not in (api.DEAL_ENTRY_OUT,api.DEAL_ENTRY_INOUT,api.DEAL_ENTRY_OUT_BY): continue
                exits.append({"ticket":int(getattr(d,"ticket",0)),"time":int(getattr(d,"time",0)),
                              "volume":float(getattr(d,"volume",0)),"price":float(getattr(d,"price",0)),
                              "profit":float(d.profit)+float(d.commission)+float(d.swap)+float(getattr(d,"fee",0))})
            return {"positions":current,"exits":sorted(exits,key=lambda x:x["time"],reverse=True)[:100],"daily":self.daily_pnl()}
    def chart(self):
        with self.lock:
            self._account()
            rows=self.api.copy_rates_from_pos(SYMBOL,self.api.TIMEFRAME_M5,1,48)
            if rows is None or len(rows)<2: return []
            result=[]
            for row in rows:
                candle={k:float(row[k]) for k in ("open","high","low","close")}
                candle["time"]=int(row["time"])
                if all(math.isfinite(x) and x>0 for x in candle.values()) and candle["high"]>=max(candle["open"],candle["close"],candle["low"]) and candle["low"]<=min(candle["open"],candle["close"]): result.append(candle)
            return result
    def auto_gate(self, config):
        """Check execution eligibility before spending credits on automatic analysis."""
        with self.lock:
            a,t=self._account()
            if a.trade_mode!=self.api.ACCOUNT_TRADE_MODE_DEMO or a.currency!="USD" or not self.snapshot()["trade_allowed"]:
                raise BridgeError("Demo USD account and Algo Trading required.")
            if not risk_config_valid(config): raise BridgeError("Invalid risk configuration.")
            pnl,blocked=self._limits(config)
            if blocked: return blocked
            positions=self.api.positions_get(symbol=SYMBOL)
            orders=self.api.orders_get(symbol=SYMBOL)
            if positions is None or orders is None: raise BridgeError("Position/order state unavailable.")
            if positions or orders: return "صفقة أو أمر ذهب موجود؛ لا طلب AI جديد."
            tick=self.api.symbol_info_tick(SYMBOL)
            if not tick or not positive(tick.bid) or not positive(tick.ask) or tick.ask<tick.bid or not 0<=time.time()-tick.time<=30:
                return "لا يوجد سعر حديث صالح؛ انتظار السوق."
            if tick.ask-tick.bid>config["max_spread"]: return "السبريد يتجاوز الحد؛ لا طلب AI جديد."
            return ""
    def execute_demo(self, action, market, config, journal, allowed=lambda: True):
        """One demo-only order; validate independently, never retry uncertain execution."""
        with self.lock:
            api=self.api
            a,t=self._account()
            if a.trade_mode!=api.ACCOUNT_TRADE_MODE_DEMO: raise BridgeError("Real-account execution locked in this release.")
            if a.currency!="USD": raise BridgeError("Demo risk controls currently require USD account currency.")
            if not self.snapshot()["trade_allowed"]: raise BridgeError("Enable Algo Trading and Python API access in MT5.")
            if not risk_config_valid(config): raise BridgeError("Set explicit positive risk and loss limits before trading.")
            pnl,blocked=self._limits(config)
            if blocked: raise BridgeError(blocked)
            positions=api.positions_get(symbol=SYMBOL)
            orders=api.orders_get(symbol=SYMBOL)
            if positions is None or orders is None or positions or orders: raise BridgeError("Existing gold position/order or unavailable state.")
            tick=api.symbol_info_tick(SYMBOL); info=api.symbol_info(SYMBOL)
            if tick is None or info is None or not 0<=time.time()-tick.time<=10: raise BridgeError("Stale quote.")
            if not 0<=time.time()-market["quote_time"]<=45: raise BridgeError("Signal expired.")
            if not positive(tick.ask) or not positive(tick.bid) or tick.ask<tick.bid or tick.ask-tick.bid>config["max_spread"]:
                raise BridgeError("Invalid quote or spread exceeds limit.")
            if action not in ("BUY","SELL"): raise BridgeError("Invalid direction.")
            volatility=atr(market["candles"]["M5"])
            if volatility is None: raise BridgeError("Insufficient volatility data.")
            order_type=api.ORDER_TYPE_BUY if action=="BUY" else api.ORDER_TYPE_SELL
            price=float(tick.ask if action=="BUY" else tick.bid)
            levels=trade_levels(action,price,volatility*1.5,(info.trade_stops_level+2)*info.point+float(tick.ask-tick.bid),info.digits)
            if not levels: raise BridgeError("Invalid stop levels.")
            sl,tp=levels
            loss=api.order_calc_profit(order_type,SYMBOL,1.0,price,sl)
            if loss is None or not math.isfinite(loss) or loss>=0: raise BridgeError("Broker risk calculation failed.")
            budget=min(config["risk_budget"],config["max_daily_loss"]+pnl)
            volume=calculate_volume(budget,abs(loss),info.volume_min,info.volume_max,info.volume_step,config["max_lot"])
            if volume is None: raise BridgeError("Minimum lot exceeds risk limit.")
            fill=api.ORDER_FILLING_FOK if info.filling_mode & 1 else api.ORDER_FILLING_IOC if info.filling_mode & 2 else api.ORDER_FILLING_RETURN
            req={"action":api.TRADE_ACTION_DEAL,"symbol":SYMBOL,"volume":volume,"type":order_type,
                 "price":price,"sl":sl,"tp":tp,"deviation":10,"magic":MAGIC,"comment":"GoldAI demo",
                 "type_time":api.ORDER_TIME_GTC,"type_filling":fill}
            check=api.order_check(req)
            if not check or check.retcode!=0: raise BridgeError(f"Broker rejected preflight ({getattr(check,'retcode','none')}).")
            bar=market.get("execution_bar",market["candles"]["M1"][-1]["time"])
            if not journal.reserve(a.login,bar): raise BridgeError("This candle already has an execution attempt.")
            # Revalidate the actual active terminal after broker preflight.
            fresh,terminal=self._account()
            if fresh.trade_mode!=api.ACCOUNT_TRADE_MODE_DEMO or fresh.currency!="USD" or not (fresh.trade_allowed and fresh.trade_expert and terminal.trade_allowed and not terminal.tradeapi_disabled):
                raise BridgeError("Demo account or trade permission changed before submission.")
            positions=api.positions_get(symbol=SYMBOL);orders=api.orders_get(symbol=SYMBOL)
            if positions is None or orders is None or positions or orders:raise BridgeError("Position/order state changed before submission.")
            if not allowed(): raise BridgeError("Trading stopped before submission.")
            result=api.order_send(req)
            if result is None: raise BridgeError("Uncertain order result. Inspect MT5; do not retry.")
            if result.retcode!=api.TRADE_RETCODE_DONE: raise BridgeError(f"Order not confirmed (retcode {result.retcode}); inspect terminal.")
            return {"order":int(result.order),"deal":int(result.deal),"volume":float(result.volume),"price":float(result.price),"sl":sl,"tp":tp}
    def emergency_close(self):
        """Close only our own demo positions; do not close manual trades."""
        with self.lock:
            api=self.api; a,t=self._account()
            if a.trade_mode!=api.ACCOUNT_TRADE_MODE_DEMO: raise BridgeError("Real account locked; close manually in MT5.")
            positions=api.positions_get(symbol=SYMBOL)
            if positions is None: raise BridgeError("Position state unavailable.")
            results=[]
            for p in positions:
                if p.magic!=MAGIC: continue
                current,terminal=self._account()
                if current.trade_mode!=api.ACCOUNT_TRADE_MODE_DEMO: raise BridgeError("Real account locked; close manually in MT5.")
                tick=api.symbol_info_tick(SYMBOL); info=api.symbol_info(SYMBOL)
                if not tick or not info or not positive(tick.bid) or not positive(tick.ask) or tick.ask<tick.bid or not 0<=time.time()-tick.time<=10: raise BridgeError("Quote unavailable; inspect MT5.")
                sell=p.type==api.POSITION_TYPE_BUY
                fill=api.ORDER_FILLING_FOK if info.filling_mode&1 else api.ORDER_FILLING_IOC if info.filling_mode&2 else api.ORDER_FILLING_RETURN
                result=api.order_send({"action":api.TRADE_ACTION_DEAL,"position":p.ticket,"symbol":SYMBOL,
                     "volume":p.volume,"type":api.ORDER_TYPE_SELL if sell else api.ORDER_TYPE_BUY,
                     "price":tick.bid if sell else tick.ask,"deviation":10,"magic":MAGIC,
                     "type_filling":fill,"type_time":api.ORDER_TIME_GTC,"comment":"GoldAI demo stop"})
                results.append((p.ticket,getattr(result,"retcode",None)==api.TRADE_RETCODE_DONE))
            return results
