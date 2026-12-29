"""Windows-only official MetaTrader 5 adapter: no fabricated status, quotes, or P&L."""
import threading, time, math, datetime
from market_guard import entry_guard
from presets import effective, exit_policy, entry_policy
from ultra import ULTRA,setup_valid,live_candle,clean_ticks
from risk_manager import calculate_volume, trade_levels, atr, risk_config_valid, positive, strict_volume, strict_order_plan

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
        self.identity="";self.live=False;self.permit=None
        self._bar_cache={};self._chart_cache={};self._history_cache=None
    def account_key(self):
        return self.identity
    def authorize_live(self,identity):
        with self.lock:
            a,t=self._account()
            if not self.live or identity!=self.identity or a.currency!="USD":raise BridgeError("تحقق من الحساب الحقيقي")
            self.permit=identity
    def eligible(self,a):
        if self.live:
            return self.permit==self.identity and a.trade_mode==getattr(self.api,"ACCOUNT_TRADE_MODE_REAL",2)
        return a.trade_mode==self.api.ACCOUNT_TRADE_MODE_DEMO
    def identify(self,a):
        mode="DEMO" if a.trade_mode==self.api.ACCOUNT_TRADE_MODE_DEMO else "LIVE" if a.trade_mode==getattr(self.api,"ACCOUNT_TRADE_MODE_REAL",2) else "UNKNOWN"
        return f"{mode}|{a.server}|{a.login}"
    def connect(self, login=None, password="", server="", path="", recovering=False):
        with self.lock:
            if self.api is None: raise BridgeError("تعذر تحميل مكتبة الربط الداخلية: "+(self.import_error or "MetaTrader5 unavailable"))
            self.connected=False
            self.expected_login=None
            if not recovering: self.recovery=None;self.permit=None
            self.api.shutdown()
            self._bar_cache.clear();self._chart_cache.clear();self._history_cache=None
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
                key=self.identify(account)
                if key.startswith("UNKNOWN"):raise BridgeError("نوع الحساب غير مدعوم")
                if server and account.server!=server:raise BridgeError("Server mismatch.")
                if recovering and key!=self.identity:
                    self.permit=None;self.recovery=None
                    raise BridgeError("Account changed. Reconnect locally.")
                self.identity=key;self.live=key.startswith("LIVE|")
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
            self.connect(path=path,recovering=True)
            return True
    def disconnect(self):
        with self.lock:
            self.recovery=None;self.permit=None
            self.connected=False
            self.expected_login=None
            if self.api: self.api.shutdown()
    def _account(self):
        if not self.api or not self.connected: raise BridgeError("MT5 is disconnected.")
        a=self.api.account_info(); t=self.api.terminal_info()
        if a and (a.login!=self.expected_login or self.identify(a)!=self.identity):
            self.permit=None
            self.connected=False
            self.recovery=None
            raise BridgeError("Account changed. Real-account execution locked. Real account requires confirmation. Reconnect locally.")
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
            return {"identity":self.identity,"leverage":getattr(a,"leverage",0),"login":str(a.login),"server":a.server,"balance":float(a.balance),"equity":float(a.equity),
                    "currency":a.currency,"demo":a.trade_mode==self.api.ACCOUNT_TRADE_MODE_DEMO,
                    "trade_allowed":bool(a.trade_allowed and a.trade_expert and t.trade_allowed and not t.tradeapi_disabled),
                    "positions":len(positions),"bid":float(tick.bid) if tick else None,
                    "ask":float(tick.ask) if tick else None,"quote_time":int(tick.time) if tick else None}
    def risk_snapshot(self):
        with self.lock:
            a,_=self._account()
            return {"balance":float(a.balance),"equity":float(a.equity),"demo":not self.live}
    def market(self,ultra=False,ticks=True):
        with self.lock:
            self._account()
            api=self.api
            frames={}
            for name in ("M1","M5","M15","H1"):
                duration={"M1":60,"M5":300,"M15":900,"H1":3600}[name]
                stamp=time.time();cached=self._bar_cache.get(name)
                if cached and cached[0]==self.identity and stamp//duration==cached[1] and 0<=stamp-cached[2]<min(duration,15 if name=="M1" else 60):
                    frames[name]=cached[3];continue
                rows=api.copy_rates_from_pos(SYMBOL,getattr(api,"TIMEFRAME_"+name),1,60)
                if rows is None or len(rows)<20: raise BridgeError("Insufficient candle history: "+name)
                frames[name]=[{k:int(row[k]) if k in ("time","tick_volume") else float(row[k]) for k in ("time","open","high","low","close","tick_volume")} for row in rows]
                self._bar_cache[name]=(self.identity,stamp//duration,stamp,frames[name])
            tick=api.symbol_info_tick(SYMBOL)
            if not tick or not positive(tick.bid) or not positive(tick.ask) or tick.ask<tick.bid or not 0<=time.time()-tick.time<=30:
                raise BridgeError("Quote unavailable or stale.")
            for name,duration in (("M1",60),("M5",300),("M15",900),("H1",3600)):
                age=int(tick.time)-frames[name][-1]["time"]
                if not duration-1<=age<=2*duration+30:raise BridgeError("شمعة "+name+" قديمة أو غير مقفلة؛ انتظار بيانات حديثة.")
            data={"symbol":SYMBOL,"bid":float(tick.bid),"ask":float(tick.ask),"quote_time":int(tick.time),"candles":frames}
            now_ms=int(getattr(tick,"time_msc",int(tick.time)*1000));data["quote_msc"]=now_ms
            if (ticks or ultra) and hasattr(api,"COPY_TICKS_INFO"):
                try:
                    start=datetime.datetime.fromtimestamp((now_ms-8000)/1000,datetime.timezone.utc)
                    end=datetime.datetime.fromtimestamp(now_ms/1000,datetime.timezone.utc)
                    raw=api.copy_ticks_range(SYMBOL,start,end,api.COPY_TICKS_INFO) if hasattr(api,"copy_ticks_range") else api.copy_ticks_from(SYMBOL,start,2048,api.COPY_TICKS_INFO)
                    if raw is not None:
                        data["ticks"]=clean_ticks(({"bid":float(x["bid"]),"ask":float(x["ask"]),"time_msc":int(x["time_msc"])} for x in raw[-128:]),now_ms,8000)
                except Exception:pass
            if ultra:
                if abs(time.time()*1000-now_ms)>1500:raise BridgeError("Ultra: quote is stale; waiting.")
                data["live_m1"]=self._forming("M1",tick,frames["M1"])
            return data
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
            cum=peak=drawdown=0.0; streak=0
            totals={}
            ordered=sorted(own,key=lambda d:(getattr(d,"time_msc",getattr(d,"time",0)*1000),getattr(d,"ticket",0)))
            for d in ordered:
                net=float(d.profit)+float(d.commission)+float(d.swap)+float(getattr(d,"fee",0))
                cum+=net;peak=max(peak,cum);drawdown=max(drawdown,peak-cum)
                pid=getattr(d,"position_id",None)
                if pid:totals[pid]=totals.get(pid,0)+net
            closed_ids=[]
            for d in reversed(ordered):
                pid=getattr(d,"position_id",None)
                if pid and d.entry in (self.api.DEAL_ENTRY_OUT,self.api.DEAL_ENTRY_INOUT,self.api.DEAL_ENTRY_OUT_BY) and pid not in closed_ids:closed_ids.append(pid)
            for pid in closed_ids:
                if totals[pid]<0:streak+=1
                else:break
            return {"net":pnl,"closed_deals":exits,"drawdown":drawdown,"peak":peak,"loss_streak":streak,
                    "entries":len({getattr(d,"order",getattr(d,"ticket",idx)) for idx,d in enumerate(entries)}),
                    "last_entry":max((int(getattr(d,"time",0)) for d in entries),default=0)}
    def weekly_pnl(self):
        with self.lock:
            self._account()
            end=datetime.datetime.now(datetime.timezone.utc)
            start=(end-datetime.timedelta(days=end.weekday())).replace(hour=0,minute=0,second=0,microsecond=0)
            deals=self.api.history_deals_get(start,end)
            if deals is None:raise BridgeError("Weekly deal history unavailable.")
            value=sum(float(d.profit)+float(d.commission)+float(d.swap)+float(getattr(d,"fee",0)) for d in deals if d.symbol==SYMBOL and d.magic==MAGIC)
            if not math.isfinite(value):raise BridgeError("Weekly P&L unavailable.")
            return value
    def _limits(self,config,daily=None,week=None):
        daily=self.daily_pnl() if daily is None else daily; pnl=daily["net"]
        if not math.isfinite(pnl): raise BridgeError("Daily P&L unavailable.")
        if config.get("max_loss_streak",0) and daily["loss_streak"]>=config["max_loss_streak"]:raise BridgeError("Consecutive loss guard reached.")
        if config.get("max_drawdown_usd",0) and daily["drawdown"]>=config["max_drawdown_usd"]:raise BridgeError("Daily realized drawdown guard reached.")
        if pnl<=-config["max_daily_loss"]: raise BridgeError("Daily loss threshold reached.")
        target=config.get("daily_profit_limit",0)
        if positive(target) and pnl>=target: raise BridgeError("Daily profit threshold reached.")
        lock_start=config.get("profit_lock_start",0);lock_fraction=config.get("profit_lock_fraction",0)
        if lock_start>0 and lock_fraction>0 and daily.get("peak",0)>=lock_start and pnl<=daily["peak"]*lock_fraction:
            raise BridgeError("Daily profit protection guard reached.")
        week_target=config.get("weekly_profit_limit",0);week_loss=config.get("max_weekly_loss",0)
        if week_target>0 or week_loss>0:
            week=self.weekly_pnl() if week is None else week
            if week_target>0 and week>=week_target:raise BridgeError("Weekly profit threshold reached.")
            if week_loss>0 and week<=-week_loss:raise BridgeError("Weekly loss threshold reached.")
        if config.get("max_floating_loss",0)>0:
            a,_=self._account()
            if not all(math.isfinite(float(x)) for x in (a.balance,a.equity)):raise BridgeError("Account equity unavailable.")
            if a.balance-a.equity>=config["max_floating_loss"]:raise BridgeError("Floating loss guard reached.")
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
            cache=self._history_cache
            if cache and cache[0]==self.identity and time.monotonic()-cache[1]<20:
                exits=cache[2]
            else:
                deals=api.history_deals_get(now-datetime.timedelta(days=7),now)
                if deals is None: raise BridgeError("Deal history unavailable.")
                exits=self._exit_rows(deals)
                self._history_cache=(self.identity,time.monotonic(),exits)
            return {"positions":current,"exits":exits[:100],"daily":self.daily_pnl()}
    def _exit_rows(self,deals):
        api=self.api;exits=[]
        for d in deals:
            if d.symbol!=SYMBOL or d.magic!=MAGIC or d.entry not in (api.DEAL_ENTRY_OUT,api.DEAL_ENTRY_INOUT,api.DEAL_ENTRY_OUT_BY):continue
            dtype=getattr(d,"type",None)
            side="—"
            if d.entry==api.DEAL_ENTRY_OUT:
                if dtype==getattr(api,"DEAL_TYPE_BUY",0):side="SELL"
                elif dtype==getattr(api,"DEAL_TYPE_SELL",1):side="BUY"
            exits.append({"ticket":int(getattr(d,"ticket",0)),"position":int(getattr(d,"position_id",0)),"side":side,"time":int(getattr(d,"time",0)),"volume":float(getattr(d,"volume",0)),"price":float(getattr(d,"price",0)),"profit":float(d.profit)+float(d.commission)+float(d.swap)+float(getattr(d,"fee",0))})
        return sorted(exits,key=lambda x:(x["time"],x["ticket"]),reverse=True)
    def history(self,start,end):
        with self.lock:
            self._account()
            deals=self.api.history_deals_get(start,end)
            if deals is None:raise BridgeError("تعذر الحصول على سجل الوسيط للفترة المحددة.")
            return self._exit_rows(deals)
    def _forming(self,frame,tick,closed=()):
        duration={"M1":60,"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400}[frame]
        rows=self.api.copy_rates_from_pos(SYMBOL,getattr(self.api,"TIMEFRAME_"+frame),0,1)
        if rows is None or not len(rows):return None
        r=rows[-1];c={k:int(r[k]) if k in ("time","tick_volume") else float(r[k]) for k in ("time","open","high","low","close","tick_volume")}
        return live_candle(closed,c,{"time":int(tick.time),"bid":float(tick.bid)},duration)
    def chart_live(self,frame,timeout=None):
        if timeout is None:self.lock.acquire()
        elif not self.lock.acquire(timeout=timeout):return None
        try:
            self._account();tick=self.api.symbol_info_tick(SYMBOL)
            if not tick or not positive(tick.bid) or not positive(tick.ask) or tick.ask<tick.bid or not 0<=time.time()-tick.time<=10:return None
            c=self._forming(frame,tick)
            if not c:return None
            return {"candle":c,"bid":float(tick.bid),"ask":float(tick.ask),"time":int(tick.time),"identity":self.identity}
        finally:self.lock.release()
    def chart(self,frame="M5",count=48):
        with self.lock:
            self._account()
            if frame not in ("M1","M5","M15","M30","H1","H4"):raise BridgeError("Invalid timeframe.")
            size=min(240,max(2,int(count)));stamp=time.time()
            duration={"M1":60,"M5":300,"M15":900,"M30":1800,"H1":3600,"H4":14400}[frame]
            cache=self._chart_cache.get((frame,size))
            if cache and cache[0]==self.identity and stamp//duration==cache[1] and 0<=stamp-cache[2]<min(duration,15 if frame=="M1" else 60):
                return cache[3]
            rows=self.api.copy_rates_from_pos(SYMBOL,getattr(self.api,"TIMEFRAME_"+frame),1,size)
            if rows is None or len(rows)<2: return []
            result=[]
            for row in rows:
                candle={k:float(row[k]) for k in ("open","high","low","close")}
                candle["time"]=int(row["time"]);candle["tick_volume"]=int(row["tick_volume"])
                if all(math.isfinite(x) and x>0 for x in candle.values()) and candle["high"]>=max(candle["open"],candle["close"],candle["low"]) and candle["low"]<=min(candle["open"],candle["close"]): result.append(candle)
            if len(self._chart_cache)>=16:self._chart_cache.clear()
            self._chart_cache[(frame,size)]=(self.identity,stamp//duration,stamp,result)
            return result
    def effective_config(self,config,snapshot=None):
        if config.get("risk_preset","custom")=="custom":return {**config,"adaptive_deviation_active":False}
        try:return effective(config,snapshot or self.snapshot())
        except (ValueError,TypeError) as exc:raise BridgeError(str(exc)) from exc
    def auto_gate(self, config):
        """Check execution eligibility before spending credits on automatic analysis."""
        with self.lock:
            a,t=self._account()
            if not self.eligible(a) or a.currency!="USD" or not (a.trade_allowed and a.trade_expert and t.trade_allowed and not t.tradeapi_disabled):
                raise BridgeError("تحقق من تفعيل الحساب وصلاحية التداول الآلي وعملة USD")
            config=self.effective_config(config,{"balance":a.balance,"equity":a.equity,"demo":not self.live})
            if config.get("school")==ULTRA and (self.live or not setup_valid(config)):raise BridgeError("Ultra: Demo فقط؛ حدد الهدف واللوت وهدف الصفقة.")
            if not risk_config_valid(config): raise BridgeError("Invalid risk configuration.")
            guard=entry_guard(config)
            if guard:return guard
            positions=self.api.positions_get(symbol=SYMBOL)
            orders=self.api.orders_get(symbol=SYMBOL)
            if positions is None or orders is None: raise BridgeError("Position/order state unavailable.")
            if positions or orders: return "صفقة أو أمر ذهب موجود؛ لا طلب AI جديد."
            tick=self.api.symbol_info_tick(SYMBOL)
            if not tick or not positive(tick.bid) or not positive(tick.ask) or tick.ask<tick.bid or not 0<=time.time()-tick.time<=30:
                return "لا يوجد سعر حديث صالح؛ انتظار السوق."
            if tick.ask-tick.bid>config["max_spread"]: return "السبريد يتجاوز الحد؛ لا طلب AI جديد."
            daily=self.daily_pnl();week=self.weekly_pnl() if config.get("max_weekly_loss",0)>0 or config.get("weekly_profit_limit",0)>0 else None
            pnl,blocked=self._limits(config,daily,week)
            return blocked or ""
    def risk_preview(self,market,config):
        """Indicative broker-calculated stop cost, no order check/send or reservations."""
        with self.lock:
            a,_=self._account();api=self.api;info=api.symbol_info(SYMBOL)
            if info is None:return "مواصفات العقد غير متاحة"
            from strategies import SCALP_MODES
            scalp=config.get("school") in SCALP_MODES;c=entry_policy(config,{**market,"scalp":scalp})
            v=atr(market["candles"]["M1" if scalp else "M5"]);lot=c.get("fixed_lot") or info.volume_min
            if not positive(v):return "بيانات ATR غير كافية"
            levels=trade_levels("BUY",market["ask"],v*c.get("atr_stop_mult",1 if scalp else 1.5),(info.trade_stops_level+2)*info.point+market["ask"]-market["bid"],info.digits,c.get("target_rr",2))
            if not levels:return "لا يمكن تقدير الوقف"
            if c.get("strict_mode",False):
                spec={"point":info.point,"min":info.volume_min,"max":info.volume_max,"step":info.volume_step}
                profit=lambda volume,p1,p2:api.order_calc_profit(api.ORDER_TYPE_BUY,SYMBOL,volume,p1,p2)
                plan,detail=strict_order_plan(c,c["risk_budget"],market["ask"],*levels,spec,profit,c.get("fixed_lot",0),a.equity)
                if not plan:return "تقدير BUY فقط: "+detail["reason"]
                return f"تقدير BUY فقط: {plan['volume']:g} lot · مخاطرة {plan['risk']:.2f} / {c['risk_budget']:.2f} USD · انحراف {plan['deviation_points']} / {c.get('max_deviation_points',10)} نقطة"
            loss=api.order_calc_profit(api.ORDER_TYPE_BUY,SYMBOL,lot,market["ask"],levels[0])
            if loss is None or not math.isfinite(loss) or loss>=0:return "تقدير المخاطرة غير متاح"
            return f"تقدير BUY فقط {lot:g}: {abs(loss):.2f} USD / سقف {c['risk_budget']:.2f} USD"
    def execute_demo(self, action, market, config, journal, allowed=lambda: True):
        """One demo-only order; validate independently, never retry uncertain execution."""
        with self.lock:
            api=self.api
            a,t=self._account()
            if not self.eligible(a):raise BridgeError("Real-account execution locked.")
            ultra=bool(market.get("ultra")) or (config.get("school")==ULTRA and not market.get("manual"))
            if ultra and (self.live or not market.get("ultra") or not setup_valid(config)):raise BridgeError("Ultra: DEMO فقط؛ يلزم هدف ولوت ثابتان وإشارة حية.")
            if a.currency!="USD": raise BridgeError("Risk controls require USD account currency.")
            if not (a.trade_allowed and a.trade_expert and t.trade_allowed and not t.tradeapi_disabled): raise BridgeError("Enable Algo Trading and Python API access in MT5.")
            config=self.effective_config(config,{"balance":a.balance,"equity":a.equity,"demo":not self.live})
            if not risk_config_valid(config): raise BridgeError("Set explicit positive risk and loss limits before trading.")
            guard=entry_guard(config)
            if guard:raise BridgeError(guard)
            daily=self.daily_pnl();week=self.weekly_pnl() if config.get("max_weekly_loss",0)>0 or config.get("weekly_profit_limit",0)>0 else None
            pnl,blocked=self._limits(config,daily,week)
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
            if ultra or market.get("execution_rule")=="Micro":
                now_ms=int(getattr(tick,"time_msc",int(tick.time)*1000))
                if now_ms//60000!=market.get("quote_msc",0)//60000 or not 0<=now_ms-market.get("quote_msc",0)<=1500 or not 0<=time.time()*1000-now_ms<=1500:raise BridgeError("Tick: stale tick signal.")
                if (action=="BUY" and tick.ask>market["ask"]+info.point) or (action=="SELL" and tick.bid<market["bid"]-info.point):raise BridgeError("Tick: تحرك السعر قبل التنفيذ.")
            try:config=entry_policy(config,market)
            except ValueError as exc:raise BridgeError(str(exc)) from exc
            volatility=atr(market["candles"].get("M1" if market.get("scalp") else "M5",[]))
            if volatility is None: raise BridgeError("Insufficient volatility data.")
            order_type=api.ORDER_TYPE_BUY if action=="BUY" else api.ORDER_TYPE_SELL
            price=float(tick.ask if action=="BUY" else tick.bid)
            levels=trade_levels(action,price,volatility*config.get("atr_stop_mult",1.0 if market.get("scalp") else 1.5),(info.trade_stops_level+2)*info.point+float(tick.ask-tick.bid),info.digits,config.get("target_rr",2))
            if not levels: raise BridgeError("Invalid stop levels.")
            sl,tp=levels
            loss=api.order_calc_profit(order_type,SYMBOL,1.0,price,sl)
            if loss is None or not math.isfinite(loss) or loss>=0: raise BridgeError("Broker risk calculation failed.")
            budget=min(config["risk_budget"],config["max_daily_loss"]+pnl)
            if config.get("risk_equity_pct",0):
                budget=min(budget,a.equity*config["risk_equity_pct"]/100)
            if config.get("max_drawdown_usd",0)>0:
                budget=min(budget,config["max_drawdown_usd"]-daily["drawdown"])
            if config.get("max_weekly_loss",0)>0:budget=min(budget,config["max_weekly_loss"]+week)
            fixed=config.get("fixed_lot",0)
            if fixed and (fixed<info.volume_min or fixed>info.volume_max or abs(round(fixed/info.volume_step)*info.volume_step-fixed)>1e-9):
                raise BridgeError(f"اللوت المحدد {fixed:g} غير متوافق مع الوسيط: الحد الأدنى {info.volume_min:g} والخطوة {info.volume_step:g}.")
            volume=calculate_volume(budget,abs(loss),info.volume_min,info.volume_max,info.volume_step,config["max_lot"])
            if volume is None: raise BridgeError(f"{'اللوت المحدد' if fixed else 'أصغر عقد'} {fixed or info.volume_min:g} يحتاج مخاطرة {abs(loss)*(fixed or info.volume_min):.2f} USD؛ المتاح {budget:.2f} USD. انتظار.")
            desired=market.get("manual_lot",0)
            if fixed:
                if desired and abs(desired-fixed)>1e-9:raise BridgeError("اللوت اليدوي مختلف عن اللوت الثابت؛ عدّل الملف أولاً.")
                desired=fixed
                if abs(loss)*fixed>budget:raise BridgeError(f"اللوت المحدد {fixed:g} يحتاج مخاطرة {abs(loss)*fixed:.2f} USD؛ المتاح {budget:.2f} USD. لم يغيَّر اللوت.")
            if desired:
                from risk_manager import floor_volume
                if not positive(desired) or desired>volume+1e-10 or desired<info.volume_min or abs(floor_volume(desired,info.volume_step)-desired)>1e-9:raise BridgeError("Requested lot exceeds risk or broker volume step.")
                volume=float(desired)
            estimates={}
            if config.get("strict_mode",False):
                spec={"point":info.point,"min":info.volume_min,"max":info.volume_max,"step":info.volume_step}
                profit=lambda lot,p1,p2:api.order_calc_profit(order_type,SYMBOL,lot,p1,p2)
                plan,detail=strict_order_plan(config,budget,price,sl,tp,spec,profit,desired,getattr(a,"equity",None))
                if not plan:raise BridgeError(detail["reason"])
                volume,risk,reward=plan["volume"],plan["risk"],plan["reward"]
                requested_deviation=config.get("max_deviation_points",10)
                config={**config,"max_deviation_points":plan["deviation_points"]}
                worst_stop=plan["worst_stop"];deviation=plan["deviation_points"]*info.point
                estimates={"risk_estimate":risk,"reward_estimate":reward,"deviation_points":plan["deviation_points"],"deviation_cap":requested_deviation}
                if ultra:
                    direction=1 if action=="BUY" else -1
                    reserve=profit(volume,price,price-direction*deviation)
                    if reserve is None or not math.isfinite(reserve):raise BridgeError("Ultra: cost estimate unavailable.")
                    config["ultra_slippage_reserve"]=abs(reserve)
                estimates["policy"]=exit_policy(config,risk,volatility)
            if config.get("margin_fraction"):
                margin=api.order_calc_margin(order_type,SYMBOL,volume,price) if hasattr(api,"order_calc_margin") else None
                if not positive(margin) or not positive(getattr(a,"margin_free",None)) or margin>a.margin_free*config["margin_fraction"]:
                    raise BridgeError("حماية الهامش: الهامش غير متاح أو يتجاوز حد الملف.")
            fill=api.ORDER_FILLING_FOK if info.filling_mode & 1 else api.ORDER_FILLING_IOC if info.filling_mode & 2 else api.ORDER_FILLING_RETURN
            req={"action":api.TRADE_ACTION_DEAL,"symbol":SYMBOL,"volume":volume,"type":order_type,
                 "price":price,"sl":sl,"tp":tp,"deviation":int(config.get("max_deviation_points",10)),"magic":MAGIC,"comment":"GoldAI order",
                 "type_time":api.ORDER_TIME_GTC,"type_filling":fill}
            check=api.order_check(req)
            if not check or check.retcode!=0: raise BridgeError(f"Broker rejected preflight ({getattr(check,'retcode','none')}).")
            bar=market.get("execution_bar",market["candles"]["M1"][-1]["time"])
            # Revalidate the actual active terminal after broker preflight.
            fresh,terminal=self._account()
            if not self.eligible(fresh) or fresh.currency!="USD" or not (fresh.trade_allowed and fresh.trade_expert and terminal.trade_allowed and not terminal.tradeapi_disabled):
                raise BridgeError("Demo account or trade permission changed before submission.")
            positions=api.positions_get(symbol=SYMBOL);orders=api.orders_get(symbol=SYMBOL)
            if positions is None or orders is None or positions or orders:raise BridgeError("Position/order state changed before submission.")
            if config.get("risk_preset","custom")!="custom":
                latest=self.effective_config(config,{"balance":fresh.balance,"equity":fresh.equity,"demo":not self.live})
                if estimates.get("risk_estimate",float("inf"))>latest["risk_budget"]+1e-8:
                    raise BridgeError("تغيرت قيمة الحساب قبل الإرسال.")
                if margin>getattr(fresh,"margin_free",0)*latest["margin_fraction"]:raise BridgeError("تغير الهامش قبل الإرسال.")
            if ultra or market.get("execution_rule")=="Micro":
                fresh_tick=api.symbol_info_tick(SYMBOL)
                if fresh_tick is None or not positive(fresh_tick.ask) or not positive(fresh_tick.bid) or fresh_tick.ask<fresh_tick.bid or int(getattr(fresh_tick,"time_msc",int(fresh_tick.time)*1000))//60000!=market.get("quote_msc",0)//60000 or not 0<=time.time()*1000-market.get("quote_msc",0)<=1500 or fresh_tick.ask-fresh_tick.bid>config["max_spread"] or (action=="BUY" and fresh_tick.ask>price+info.point) or (action=="SELL" and fresh_tick.bid<price-info.point):raise BridgeError("Tick: quote changed before send.")
            if not ultra and not market.get("manual"):
                q=api.symbol_info_tick(SYMBOL)
                if q is None or not positive(q.bid) or not positive(q.ask) or q.ask<q.bid or not 0<=time.time()-q.time<=10 or q.ask-q.bid>config["max_spread"]:
                    raise BridgeError("Quote changed or stale before submission.")
                current=float(q.ask if action=="BUY" else q.bid)
                if abs(current-price)>max(info.point,req["deviation"]*info.point)+1e-8:
                    raise BridgeError("السعر تغير قبل الإرسال؛ انتظار فحص جديد.")
            if not allowed(): raise BridgeError("Trading stopped before submission.")
            reservation=journal.reserve_submission(self.account_key(),bar)
            if reservation=="candle":raise BridgeError("This candle already has an execution attempt.")
            if reservation!="ok":raise BridgeError("Uncertain order pending. Inspect MT5.")
            start=time.monotonic();result=api.order_send(req);latency_ms=round((time.monotonic()-start)*1000)
            if result is None: raise BridgeError("Uncertain order result. Inspect MT5; do not retry.")
            if result.retcode!=api.TRADE_RETCODE_DONE: raise BridgeError(f"Order not confirmed (retcode {result.retcode}); inspect terminal.")
            journal.clear_send(self.account_key())
            self._history_cache=None
            position_id=0
            try:
                deals=api.history_deals_get(ticket=int(result.deal))
                if deals:position_id=int(deals[0].position_id)
            except Exception:pass
            if not position_id:
                try:
                    own=[p for p in (api.positions_get(symbol=SYMBOL) or []) if p.magic==MAGIC]
                    if len(own)==1:position_id=int(getattr(own[0],"identifier",own[0].ticket))
                except Exception:pass
            if config.get("risk_preset","custom")!="custom":
                try:
                    actual_volume=float(result.volume);actual_price=float(result.price)
                    fill_loss=api.order_calc_profit(order_type,SYMBOL,actual_volume,actual_price,worst_stop)
                    if fill_loss is None or not math.isfinite(fill_loss) or fill_loss>=0:raise ValueError("could not estimate fill risk")
                    estimates["filled_risk_estimate"]=abs(fill_loss)+config["exit_fee_buffer_usd"]
                    estimates["policy"]=exit_policy(config,estimates["filled_risk_estimate"],volatility)
                    if estimates["filled_risk_estimate"]>budget+1e-8:
                        estimates["safety_warning"]="تجاوز تقدير المخاطرة بعد التنفيذ؛ أوقف الدخول وراجع المركز لدى الوسيط."
                    positions=api.positions_get(symbol=SYMBOL)
                    owned=[p for p in (positions or []) if p.magic==MAGIC and int(getattr(p,"identifier",p.ticket))==position_id]
                    if len(owned)!=1 or not positive(getattr(owned[0],"sl",None)) or not positive(getattr(owned[0],"tp",None)) or abs(owned[0].sl-sl)>info.point+1e-8 or abs(owned[0].tp-tp)>info.point+1e-8:
                        estimates["safety_warning"]="لم تؤكد حماية SL/TP للمركز بعد التنفيذ؛ أوقف الدخول وراجع MT5."
                    if abs(actual_price-price)>req["deviation"]*info.point+1e-8:
                        estimates["safety_warning"]="انزلاق التنفيذ تجاوز الحد المطلوب؛ أوقف الدخول وراجع MT5."
                    if abs(actual_volume-volume)>1e-9:estimates["safety_warning"]="حجم التنفيذ مختلف؛ أوقف الدخول وراجع MT5."
                except Exception:
                    estimates["safety_warning"]="تعذر التحقق من المخاطر بعد التنفيذ؛ أوقف الدخول وراجع MT5."
            return {**estimates,"order":int(result.order),"deal":int(result.deal),"volume":float(result.volume),"price":float(result.price),"sl":sl,"tp":tp,"position":position_id,"account":self.account_key(),"requested_price":price,"latency_ms":latency_ms,"point":float(info.point),"slippage":abs(float(result.price)-price)}
    def _demo_account(self):
        a,t=self._account()
        if not self.eligible(a) or a.currency!="USD":raise BridgeError("الحساب غير مفعل للتنفيذ")
        if not (a.trade_allowed and a.trade_expert and t.trade_allowed and not t.tradeapi_disabled):raise BridgeError("Trading permission unavailable.")
        return a,t
    def quote(self):
        with self.lock:
            self._account();t=self.api.symbol_info_tick(SYMBOL)
            if not t or not positive(t.bid) or not positive(t.ask) or t.ask<t.bid or not 0<=time.time()-t.time<=10:raise BridgeError("Stale quote.")
            return {"bid":float(t.bid),"ask":float(t.ask),"time":int(t.time)}
    def training_packet(self,identity,cursor,scan=False):
        """Bounded read-only DEMO feed. Skip busy MT5 lock; do not queue training behind orders."""
        if not self.lock.acquire(blocking=False):return None
        try:
            a,_=self._account()
            if self.live or self.identity!=identity or a.trade_mode!=self.api.ACCOUNT_TRADE_MODE_DEMO:
                raise BridgeError("Shadow training requires the same verified DEMO account.")
            market=self.market(ultra=True,ticks=True) if scan else None
            if market:
                stamp=int(market["quote_msc"]);bid=market["bid"];ask=market["ask"]
            else:
                q=self.api.symbol_info_tick(SYMBOL)
                if not q:raise BridgeError("Training quote unavailable.")
                stamp=int(getattr(q,"time_msc",int(q.time)*1000));bid=float(q.bid);ask=float(q.ask)
            if not positive(bid) or not positive(ask) or ask<bid or not -1000<=time.time()*1000-stamp<=5000:
                raise BridgeError("Training quote stale.")
            if cursor and stamp<cursor:raise BridgeError("Training quote time regressed.")
            end={"time_msc":stamp,"bid":bid,"ask":ask}
            if not cursor or stamp-cursor>5000:return {"gap":bool(cursor),"ticks":[end],"market":market}
            if stamp==cursor:return {"gap":False,"ticks":[],"market":market}
            if not hasattr(self.api,"copy_ticks_range") or not hasattr(self.api,"COPY_TICKS_INFO"):
                raise BridgeError("Training requires MT5 quote history.")
            start=datetime.datetime.fromtimestamp(cursor/1000,datetime.timezone.utc)
            until=datetime.datetime.fromtimestamp(stamp/1000,datetime.timezone.utc)
            raw=self.api.copy_ticks_range(SYMBOL,start,until,self.api.COPY_TICKS_INFO)
            if raw is None or len(raw)>2048:return {"gap":True,"ticks":[end],"market":market}
            ticks=[]
            for row in raw:
                ts=int(row["time_msc"]);b=float(row["bid"]);a=float(row["ask"])
                if not cursor<ts<=stamp:continue
                if not positive(b) or not positive(a) or a<b:return {"gap":True,"ticks":[end],"market":market}
                if ticks and ts<ticks[-1]["time_msc"]:return {"gap":True,"ticks":[end],"market":market}
                ticks.append({"time_msc":ts,"bid":b,"ask":a})
            if not ticks or ticks[-1]!=end:
                # A missing endpoint cannot establish complete stop/target ordering.
                return {"gap":True,"ticks":[end],"market":market}
            return {"gap":False,"ticks":ticks,"market":market}
        finally:self.lock.release()
    def contract(self):
        with self.lock:
            self._account();i=self.api.symbol_info(SYMBOL)
            if i is None or not positive(getattr(i,"trade_contract_size",None)):raise BridgeError("Broker contract details unavailable.")
            return {"size":float(i.trade_contract_size),"min":float(i.volume_min),"max":float(i.volume_max),"step":float(i.volume_step),"point":float(i.point),"digits":int(i.digits),"stops":int(i.trade_stops_level)}
    def historical_ticks(self,cancel=lambda:False):
        """Up to the last two hours, bounded chunks; real quotes only."""
        identity=self.identity;end=datetime.datetime.now(datetime.timezone.utc).replace(second=0,microsecond=0);start=end-datetime.timedelta(hours=2);out=[]
        if not hasattr(self.api,"copy_ticks_range"):raise BridgeError("Tick history unavailable.")
        while start<end:
            if cancel():raise BridgeError("Tick replay cancelled.")
            boundary=min(start+datetime.timedelta(minutes=5),end)
            with self.lock:
                self._account()
                if self.identity!=identity:raise BridgeError("Account changed during tick history.")
                rows=self.api.copy_ticks_range(SYMBOL,start,boundary,self.api.COPY_TICKS_INFO)
            if rows is None:raise BridgeError("Tick history download failed.")
            for r in rows:
                t=int(r["time_msc"]);b=float(r["bid"]);a=float(r["ask"])
                if not (positive(b) and positive(a) and a>=b):continue
                if out and t<out[-1]["time_msc"]:raise BridgeError("Unordered tick history.")
                q={"time_msc":t,"bid":b,"ask":a}
                if not out or q!=out[-1]:out.append(q)
                if len(out)>150000:raise BridgeError("Tick history exceeds safe local limit; try a quieter period.")
            start=boundary+datetime.timedelta(milliseconds=1)
        return out
    def historical(self,days):
        """Read closed bars in bounded requests, yielding the connector lock per frame."""
        data={};identity=self.identity
        for name,minutes in (("M1",1),("M5",5),("M15",15),("H1",60)):
            with self.lock:
                self._account()
                if self.identity!=identity:raise BridgeError("Account changed during history download.")
                count=min(16000,int(days*1440/minutes)+70)
                rows=self.api.copy_rates_from_pos(SYMBOL,getattr(self.api,"TIMEFRAME_"+name),1,count)
            if rows is None or len(rows)<60:raise BridgeError("Insufficient history for "+name)
            converted=[]
            for row in rows:
                item={k:int(row[k]) if k in ("time","tick_volume") else float(row[k]) for k in ("time","open","high","low","close","tick_volume")}
                try:item["spread"]=int(row["spread"])
                except (KeyError,ValueError,TypeError,IndexError):item["spread"]=0
                converted.append(item)
            data[name]=converted
        if self.identity!=identity or not self.connected:raise BridgeError("Account changed during history download.")
        return data
    def managed_positions(self):
        """Lightweight read for independent exit worker."""
        with self.lock:
            a,t=self._account()
            if not self.eligible(a) or a.currency!="USD":return []
            positions=self.api.positions_get(symbol=SYMBOL)
            if positions is None:raise BridgeError("Position state unavailable.")
            return [{"account":self.account_key(),"position":int(getattr(p,"identifier",p.ticket)),"ticket":int(p.ticket),
                     "side":"BUY" if p.type==self.api.POSITION_TYPE_BUY else "SELL","volume":float(p.volume),"price":float(p.price_open),
                     "profit":float(p.profit),"swap":float(getattr(p,"swap",0)),"sl":float(p.sl),"tp":float(p.tp),"time":int(p.time)}
                    for p in positions if getattr(p,"magic",None)==MAGIC]
    def deal_costs(self,position):
        with self.lock:
            self._account();deals=self.api.history_deals_get(position=int(position))
            if deals is None or not len(deals):return None
            return sum(float(d.commission)+float(getattr(d,"fee",0)) for d in deals)
    def position_outcome(self,position,with_time=False):
        with self.lock:
            self._account()
            pos=self.api.positions_get(symbol=SYMBOL)
            if pos is None or any(int(getattr(p,"identifier",p.ticket))==int(position) for p in pos):return None
            deals=self.api.history_deals_get(position=int(position))
            if deals is None or not any(d.entry in (self.api.DEAL_ENTRY_OUT,self.api.DEAL_ENTRY_INOUT,self.api.DEAL_ENTRY_OUT_BY) for d in deals):return None
            net=sum(float(d.profit)+float(d.commission)+float(d.swap)+float(getattr(d,"fee",0)) for d in deals)
            end=max((int(getattr(d,"time",0)) for d in deals if d.entry in (self.api.DEAL_ENTRY_OUT,self.api.DEAL_ENTRY_INOUT,self.api.DEAL_ENTRY_OUT_BY)),default=0)
            return (net,end or int(time.time())) if with_time else net
    def _own_position(self,ticket):
        a,t=self._demo_account()
        rows=self.api.positions_get(symbol=SYMBOL)
        if rows is None:raise BridgeError("Position state unavailable.")
        p=next((x for x in rows if int(x.ticket)==int(ticket) and x.magic==MAGIC),None)
        if p is None:raise BridgeError("No matching position owned by this app.")
        return a,p
    def close_demo(self,ticket,journal,config,reason):
        """Close a specific app-owned Demo position; no retry of uncertain requests."""
        with self.lock:
            a,p=self._own_position(ticket);api=self.api;q=self.quote();info=api.symbol_info(SYMBOL)
            if info is None:raise BridgeError("Symbol info unavailable.")
            sell=p.type==api.POSITION_TYPE_BUY
            fill=api.ORDER_FILLING_FOK if info.filling_mode&1 else api.ORDER_FILLING_IOC if info.filling_mode&2 else api.ORDER_FILLING_RETURN
            req={"action":api.TRADE_ACTION_DEAL,"position":p.ticket,"symbol":SYMBOL,"volume":p.volume,
                 "type":api.ORDER_TYPE_SELL if sell else api.ORDER_TYPE_BUY,"price":q["bid"] if sell else q["ask"],
                 "deviation":int(config.get("max_deviation_points",10)),"magic":MAGIC,"type_filling":fill,"type_time":api.ORDER_TIME_GTC,"comment":"GoldAI exit"}
            check=api.order_check(req)
            if not check or check.retcode!=0:raise BridgeError("Close preflight rejected.")
            fresh,fp=self._own_position(ticket)
            if int(fresh.login)!=int(a.login) or fp.volume!=p.volume:raise BridgeError("Position changed before close.")
            if config.get("ultra") and reason=="target":
                costs=self.deal_costs(getattr(fp,"identifier",fp.ticket))
                estimate=float(fp.profit)+float(getattr(fp,"swap",0))+costs-config.get("exit_fee_buffer_usd",0)-config.get("ultra_slippage_reserve",0) if costs is not None else None
                latest=self.quote();latest_price=latest["bid"] if sell else latest["ask"]
                if (sell and latest_price<req["price"]-info.point) or (not sell and latest_price>req["price"]+info.point) or estimate is None or not math.isfinite(estimate) or estimate<config["scalp_profit_usd"]:raise BridgeError("Ultra: تغير صافي الربح قبل الإغلاق.")
            if not journal.reserve_close(self.account_key(),getattr(p,"identifier",p.ticket)):raise BridgeError("Close already attempted; inspect MT5 before another request.")
            if not journal.mark_send(self.account_key()):raise BridgeError("Uncertain order pending. Inspect MT5.")
            result=api.order_send(req)
            if result is None or result.retcode!=api.TRADE_RETCODE_DONE:raise BridgeError("Close not confirmed; inspect MT5. No automatic retry.")
            journal.clear_send(self.account_key())
            return {"ticket":int(ticket),"reason":reason,"deal":int(result.deal),"price":float(result.price)}
    def tighten_stop(self,ticket,stop):
        """Only improve protection, keep TP, verify broker limits and live account."""
        with self.lock:
            a,p=self._own_position(ticket);api=self.api;info=api.symbol_info(SYMBOL);q=self.quote()
            if info is None or not positive(stop):return False
            direction=1 if p.type==api.POSITION_TYPE_BUY else -1
            stop=round(float(stop),info.digits)
            distance=(max(info.trade_stops_level,getattr(info,"trade_freeze_level",0))+2)*info.point
            if direction==1 and (stop>=q["bid"]-distance or (p.sl and stop<=p.sl+info.point)):return False
            if direction==-1 and (stop<=q["ask"]+distance or (p.sl and stop>=p.sl-info.point)):return False
            req={"action":api.TRADE_ACTION_SLTP,"position":p.ticket,"symbol":SYMBOL,"sl":stop,"tp":p.tp,"magic":MAGIC}
            check=api.order_check(req)
            if not check or check.retcode!=0:return False
            fresh,fp=self._own_position(ticket)
            if int(fresh.login)!=int(a.login) or fp.sl!=p.sl or fp.tp!=p.tp:return False
            result=api.order_send(req)
            if result is None or result.retcode!=api.TRADE_RETCODE_DONE:raise BridgeError("Stop modification not confirmed; inspect MT5.")
            return True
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
