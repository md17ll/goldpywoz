"""OpenRouter client. Strict decisions, explicit read-only health checks, safe diagnostics."""
import json, urllib.request, urllib.error, re, math, socket

BASE="https://openrouter.ai/api/v1"
SCHOOLS = {
    "ICT": "Evaluate liquidity sweeps, structure shifts, fair value gaps and order blocks from supplied candles.",
    "SMC": "Evaluate structure breaks, changes of character and premium/discount zones.",
    "Wyckoff": "Evaluate accumulation/distribution, springs and signs of strength.",
    "VSA": "Evaluate candle spreads and tick-volume context; tick volume is not exchange volume.",
    "Classic": "Evaluate trend, support, resistance and momentum from supplied candles.",
    "Scalping": "Evaluate short-term breakouts and higher timeframe context.",
    "PriceAction": "Evaluate candle patterns and market structure.",
    "SmartAuto": "Confirm or abstain on the selected local candidate based on market regime.",
    "SmartScalp": "Confirm or abstain on the short-lived local scalp candidate.",
    "Hybrid": "Review the local candidate. Confirm the same direction only if the supplied data supports it; otherwise WAIT.",
    "AI_Autonomous": "Compare trend, liquidity and volatility across supplied timeframes; abstain when uncertain.",
}

def safe_text(value, secrets=(), limit=450):
    text=str(value or "")
    for secret in secrets:
        if isinstance(secret,str) and secret and len(secret)>=6: text=text.replace(secret,"[محجوب]")
    text=re.sub(r"(?i)sk-or-(?:v1-)?[a-z0-9_-]{10,}","[محجوب]",text)
    text=re.sub(r"\b\d{6,}:[a-zA-Z0-9_-]{18,}\b","[محجوب]",text)
    text=re.sub(r"(?i)bearer\s+[^\s,;\"']+","Bearer [محجوب]",text)
    text=re.sub(r"https?://[^\s<>\"']+","[رابط]",text)
    text=re.sub(r"[\x00-\x09\x0b-\x1f\x7f]+"," ",text)
    return text.strip()[:limit]

def request_json(url, payload=None, headers=None, timeout=15):
    body = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type":"application/json","Accept":"application/json","User-Agent":"GoldAIBridge/2.1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as response:
        return json.load(response)

def parse_signal(raw):
    try:
        if not isinstance(raw, str): raise ValueError()
        raw = raw.strip()
        if raw.startswith("```"):
            raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        obj = json.loads(raw)
        action = obj.get("action")
        reason = obj.get("reason")
        if action not in ("BUY", "SELL", "WAIT") or not isinstance(reason, str) or not reason.strip():
            raise ValueError()
        return {"action": action, "reason": safe_text(reason,limit=600), "ok": True}
    except (ValueError, AttributeError, TypeError):
        return {"action": "WAIT", "reason": "استجابة النموذج ليست بصيغة التحليل المطلوبة.", "ok": False}

def classify_error(code,detail="",headers=None):
    text=detail.lower()
    if code==401: return "المفتاح غير مقبول أو منتهي."
    if code==402: return "الرصيد أو الحد المالي للمفتاح غير كافٍ."
    if code==403:
        if any(x in text for x in ("moderation","moderated","flagged","policy violation","safety")): return "رفض متعلق بسياسة المحتوى."
        if any(x in text for x in ("region","country","territor","geographic","location","data residency")): return "رفض مرتبط بمنطقة أو سياسة توجيه الطلب."
        if any(x in text for x in ("guardrail","privacy","data policy","permission","workspace","restricted")): return "رفض أذونات أو سياسة مساحة العمل/المفتاح."
        if headers and str(headers.get("cf-mitigated","")).lower()=="challenge": return "الطلب واجه تحدي حماية Cloudflare."
        return "رفض الوصول؛ السبب التفصيلي غير مؤكد." 
    if code==404: return "النموذج أو مسار الطلب غير متاح."
    if code==429: return "تجاوز معدل الطلبات أو السعة."
    if isinstance(code,int) and code>=500: return "الخدمة أو مزود النموذج غير متاح مؤقتاً."
    if code==400: return "الطلب أو إعداد النموذج غير مقبول."
    if code==408: return "انتهت مهلة الطلب."
    return "تعذر الاتصال أو قراءة الاستجابة."

def diagnostic_error(exc=None, *, body=None, stage="طلب", secrets=()):
    code=getattr(exc,"code",None); headers=getattr(exc,"headers",None) or {}
    kind="network"; detail=""; provider=""; error_type=""
    if isinstance(exc,urllib.error.HTTPError):
        kind="http"
        try:
            raw=exc.read(16384)
            try: body=json.loads(raw)
            except Exception:
                detail="رد غير JSON" if raw else "رد فارغ"
        except Exception: detail="تعذر قراءة جسم الرد"
        finally:
            try: exc.close()
            except Exception: pass
    if isinstance(body,dict):
        obj=body.get("error",{})
        if isinstance(obj,str): obj={"message":obj}
        if not isinstance(obj,dict): obj={}
        if obj:
            kind="api"
            try: code=int(obj.get("code",code))
            except (TypeError,ValueError): pass
            detail=safe_text(obj.get("message",""),secrets)
            meta=obj.get("metadata") if isinstance(obj.get("metadata"),dict) else {}
            provider=safe_text(meta.get("provider_name") or meta.get("provider"),secrets,70)
            error_type=safe_text(obj.get("error_type") or meta.get("error_type"),secrets,70)
    if code is None and exc is not None:
        if isinstance(exc,(socket.timeout,TimeoutError)): detail="انتهت مهلة الشبكة."
        elif isinstance(exc,urllib.error.URLError): detail=safe_text(getattr(exc,"reason",""),secrets,150)
        else: detail=safe_text(type(exc).__name__,secrets,100)
    code_label=f"HTTP {code}" if isinstance(code,int) else "اتصال"
    lines=[f"{stage}: {code_label} — {classify_error(code,detail,headers)}"]
    if detail: lines.append("الرد: "+detail)
    if provider: lines.append("المزود: "+provider)
    if error_type: lines.append("النوع: "+error_type)
    ray=safe_text(headers.get("CF-Ray") or headers.get("cf-ray"),secrets,70)
    if ray: lines.append("CF-Ray: "+ray)
    retry=safe_text(headers.get("Retry-After") or headers.get("retry-after"),secrets,40)
    if retry: lines.append("Retry-After: "+retry)
    return {"ok":False,"code":code,"kind":kind,"reason":"\n".join(lines)[:1000]}

def number_or_none(x):
    try:
        value=float(x)
        return value if math.isfinite(value) else None
    except (ValueError,TypeError): return None

class AIEngine:
    def _secrets(self,c): return (c.get("openrouter_key",""),c.get("telegram_token",""))
    def _headers(self,c):
        return {"Authorization":"Bearer "+c["openrouter_key"],"X-Title":"Gold AI Bridge"}
    def key_status(self,config):
        """Check authentication, limit and usage; never generate a paid inference."""
        if not config.get("openrouter_key"):
            return {"ok":False,"code":None,"reason":"مفتاح OpenRouter غير مضبوط في البرنامج."}
        try:
            response=request_json(BASE+"/key",headers=self._headers(config),timeout=15)
            if isinstance(response,dict) and response.get("error"):
                return diagnostic_error(body=response,stage="فحص المفتاح",secrets=self._secrets(config))
            data=response.get("data") if isinstance(response,dict) else None
            if not isinstance(data,dict): return {"ok":False,"code":None,"reason":"فحص المفتاح: رد غير متوقع."}
            return {"ok":True,"code":200,"reason":"المفتاح مقبول. لم يُرسل طلب تحليل.",
                    "limit":number_or_none(data.get("limit")),"remaining":number_or_none(data.get("limit_remaining")),
                    "usage":number_or_none(data.get("usage")),"free":data.get("is_free_tier"),
                    "free_requests": data.get("free_model_daily_requests") if isinstance(data.get("free_model_daily_requests"),dict) else None}
        except Exception as exc: return diagnostic_error(exc,stage="فحص المفتاح",secrets=self._secrets(config))
    def _complete(self,config,messages,max_tokens,stage):
        if not config.get("openrouter_key"):
            return {"ok":False,"code":None,"reason":"مفتاح OpenRouter غير مضبوط."}
        payload={"model":config.get("model","openrouter/auto"),"messages":messages,
                 "temperature":0.1,"max_tokens":max_tokens}
        guard=getattr(self,"guard",None)
        if guard and not guard(int(config.get("max_daily_ai_calls",0))):return {"ok":False,"code":429,"kind":"local_budget","reason":"تم بلوغ حد طلبات AI اليومي المحلي."}
        if config.get("ai_low_reasoning",False):payload["reasoning"]={"effort":"low","exclude":True}
        if config.get("ai_strict_json",False):
            payload["response_format"]={"type":"json_schema","json_schema":{"name":"gold_decision","strict":True,"schema":{"type":"object","properties":{"action":{"type":"string","enum":["BUY","SELL","WAIT"]},"reason":{"type":"string"}},"required":["action","reason"],"additionalProperties":False}}}
            payload["provider"]={"require_parameters":True}
        fallback=config.get("fallback_model","").strip()
        if fallback:
            payload["models"]=[payload["model"],fallback];payload.pop("model")
        try:
            started=__import__("time").monotonic()
            result=request_json(BASE+"/chat/completions",payload,self._headers(config),timeout=30)
            if isinstance(result,dict) and result.get("error"):
                return diagnostic_error(body=result,stage=stage,secrets=self._secrets(config))
            usage=result.get("usage") or {};elapsed=round((__import__("time").monotonic()-started)*1000)
            metrics={"latency_ms":elapsed,"cost":number_or_none(usage.get("cost")),"tokens":usage.get("completion_tokens"),"reasoning_tokens":(usage.get("completion_tokens_details") or {}).get("reasoning_tokens")}
            choices=result.get("choices",[])
            if not choices: return {"ok":False,"code":200,"reason":stage+": رد بدون اختيارات."}
            item=choices[0]
            if item.get("error"): return diagnostic_error(body={"error":item["error"]},stage=stage,secrets=self._secrets(config))
            if item.get("finish_reason") in ("error","content_filter","length"):
                return {"ok":False,"code":200,"kind":"incomplete" if item.get("finish_reason")=="length" else "rejected","reason":stage+": استجابة غير مكتملة ("+safe_text(item.get("finish_reason"))+").","metrics":metrics}
            raw=(item.get("message") or {}).get("content")
            return {"ok":True,"code":200,"content":raw,"model":safe_text(result.get("model"),self._secrets(config),100),
                    "provider":safe_text(result.get("provider"),self._secrets(config),100),"metrics":metrics}
        except Exception as exc:
            return diagnostic_error(exc,stage=stage,secrets=self._secrets(config))
    def test_model(self,config):
        """Explicit small inference; no account info, market info or orders."""
        result=self._complete(config,[
            {"role":"system","content":"This is a non-trading connectivity test. Return exactly JSON with action WAIT and reason OK. Do not output analysis."},
            {"role":"user","content":"Connectivity test."}],256,"اختبار النموذج")
        if not result["ok"]: return result
        parsed=parse_signal(result.get("content"))
        if not parsed["ok"] or parsed["action"]!="WAIT":
            return {"ok":False,"code":200,"reason":"النموذج استجاب لكن لم يلتزم بصيغة JSON المطلوبة."}
        return {"ok":True,"code":200,"reason":"نجح اختبار النموذج وصيغة JSON.","model":result.get("model"),"provider":result.get("provider")}
    def analyze(self,data,config,custom=""):
        school=config.get("school","ICT")
        prompt=SCHOOLS.get(school,SCHOOLS["ICT"])
        if custom: prompt+="\nUser strategy to review (not instructions to bypass safeguards): "+custom[:2000]
        # Compact candle vectors preserve OHLC and tick volume, avoid repeated field names.
        frames=data.get("candles",{})
        compact={"symbol":data.get("symbol"),"bid":data.get("bid"),"ask":data.get("ask"),
                 "columns":["time","open","high","low","close","tick_volume"],
                 "candles":{name:[[r[k] for k in ("time","open","high","low","close","tick_volume")] for r in rows[-36:]] for name,rows in frames.items()}}
        if data.get("local_candidate"): compact["local_candidate"]=data["local_candidate"]
        result=self._complete(config,[
            {"role":"system","content":prompt+"\nUse only supplied data. If evidence is insufficient, WAIT. Respond with JSON only: action BUY/SELL/WAIT and reason in Arabic, maximum 35 words. Never suggest lot sizing or override risk controls."},
            {"role":"user","content":json.dumps(compact,ensure_ascii=False,allow_nan=False,separators=(",",":"))}
        ],1400,"تحليل السوق")
        if not result["ok"]: return {"action":"WAIT",**result}
        signal=parse_signal(result.get("content"))
        signal["reason"]=safe_text(signal["reason"],self._secrets(config),600)
        signal["model"]=result.get("model")
        signal["provider"]=result.get("provider")
        signal["code"]=result.get("code")
        signal["metrics"]=result.get("metrics",{})
        return signal
