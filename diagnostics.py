"""Shared on-demand diagnostics for Telegram and the desktop. No order placement."""
from ai_engine import safe_text
from risk_manager import risk_config_valid
from strategies import CATALOG,requires_ai

def key_summary(result):
    if not result.get("ok"): return result.get("reason","فشل فحص المفتاح")
    lines=[result["reason"]]
    if result.get("limit") is not None: lines.append(f"حد المفتاح: {result['limit']:.4g} USD")
    if result.get("remaining") is not None: lines.append(f"المتبقي من حد المفتاح: {result['remaining']:.4g} USD")
    if result.get("usage") is not None: lines.append(f"الاستخدام: {result['usage']:.4g} USD")
    free=result.get("free_requests")
    if isinstance(free,dict):
        remaining=free.get("remaining")
        if isinstance(remaining,(int,float)): lines.append(f"الطلبات المجانية المتبقية وفق المفتاح: {remaining}")
    return "\n".join(lines)

def model_summary(result):
    rows=[result.get("reason","تعذر الاختبار")]
    if result.get("model"): rows.append("النموذج: "+result["model"])
    if result.get("provider"): rows.append("المزود: "+result["provider"])
    return "\n".join(rows)

def system_report(controller,telegram_state=None,check_key=True,check_model=False,telegram_check=None):
    cfg=controller.settings.snapshot()
    secrets=(cfg.get("openrouter_key",""),cfg.get("telegram_token",""))
    bridge=controller.bridge; journal=controller.journal
    rows=[]
    def add(name,outcome,detail): rows.append((name,outcome,safe_text(detail,secrets,1000)))
    def check(name,fn):
        try: add(name,"PASS",fn())
        except Exception as exc: add(name,"FAIL",str(exc))
    check("قاعدة البيانات",lambda: f"السجل قابل للقراءة ({len(journal.recent(5))} أحداث حديثة)")
    if bridge.api is not None: add("مكتبة MT5","PASS",getattr(bridge.api,"__version__","Loaded"))
    else: add("مكتبة MT5","FAIL",bridge.import_error or "غير محملة")
    try:
        import time
        stamp=time.monotonic();s=bridge.snapshot()
        add("زمن قراءة MT5","PASS",f"{(time.monotonic()-stamp)*1000:.0f} ms (قراءة الحساب والسعر والمراكز؛ ليس زمن تنفيذ الأمر)")
        add("اتصال Exness","PASS",s["server"]+" | "+("Demo" if s["demo"] else "LIVE · "+("مفعّل" if bridge.permit else "مقفل")))
        add("إذن التداول الآلي","PASS" if s["trade_allowed"] and (s["demo"] or bridge.permit) else "WARN",
            "مسموح · "+controller.mode() if s["trade_allowed"] and (s["demo"] or bridge.permit) else "غير جاهز للتنفيذ — لا تنفذ صفقات")
    except Exception as exc:
        add("اتصال Exness","FAIL",str(exc));add("إذن التداول الآلي","WARN","لم يتحقق الاتصال")
    check("الأسعار والشموع",lambda: bridge.market()["symbol"]+" | M1 · M5 · M15 · H1")
    check("سجل الصفقات",lambda: f"صافي صفقات البوت اليوم UTC: {bridge.daily_pnl()['net']:.2f}")
    if telegram_check:
        check("Telegram",telegram_check)
    elif telegram_state: add("Telegram","PASS" if telegram_state=="متصل" else "WARN",telegram_state)
    try:
        resolved=controller.effective(cfg)
        ok=risk_config_valid(resolved)
        add("إدارة المخاطر","PASS" if ok else "WARN",f"{resolved.get('risk_preset','custom')} | {resolved['risk_budget']:.2f} USD / صفقة" if ok else "تحتاج ضبط الحدود قبل بدء التداول")
    except Exception as exc:add("إدارة المخاطر","WARN",str(exc))
    add("التدريب المحلي","PASS",controller.coach_status if controller.mode()=="Demo" else "لا تعديل تكيفي في LIVE")
    enabled,signal=controller.status()
    add("التداول","WARN" if enabled else "PASS",controller.mode()+" نشط" if enabled else "متوقف؛ لا يوجد تنفيذ آلي")
    school=cfg.get("school","ICT")
    add("محرك الاستراتيجية","PASS" if school in CATALOG else "FAIL",CATALOG.get(school,("غير معروفة","",""))[0])
    from market_guard import entry_guard
    guard=entry_guard(cfg);add("الجلسة والأخبار","WARN" if guard else "PASS",guard or "لا حظر دخول من هذه المرشحات")
    add("مراقب الخروج","PASS" if bridge.connected else "WARN",controller.monitor_status)
    add("طلبات AI اليوم","PASS",str(journal.ai_count())+" / "+str(cfg.get("max_daily_ai_calls") or "غير محدد"))
    if getattr(controller,"last_ai_metrics",{}):add("آخر طلب AI","PASS",str(controller.last_ai_metrics))
    if check_key:
        result=controller.ai.key_status(cfg); add("مفتاح OpenRouter","PASS" if result.get("ok") else "FAIL" if requires_ai(school) else "WARN",key_summary(result))
    if check_model:
        result=controller.ai.test_model(cfg); add("اختبار النموذج","PASS" if result.get("ok") else "FAIL",model_summary(result))
    return rows

def report_text(rows):
    symbols={"PASS":"✅","FAIL":"❌","WARN":"⚠️"}
    return "\n\n".join(f"{symbols.get(state,'•')} {name}\n{detail}" for name,state,detail in rows)
