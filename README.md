# Gold AI Bridge — 2.0.0 (Windows / Exness Standard)

نسخة محلية على Windows x64 لربط بوت الذهب الحالي بمنصة MetaTrader 5. لا تحتاج إلى VPS أو MetaApi أو منفذ شبكة مفتوح. هذه نسخة تجربة تكامل: **التنفيذ على حساب Demo فقط، والحساب الحقيقي للقراءة فقط**. لا توجد ضمانات ربح أو حماية مطلقة من الخسارة.

## التشغيل

1. ثبّت [MetaTrader 5 الخاص بـ Exness](https://get.exness.help/hc/en-us/articles/360011514572-MT5-Trading-guide-Desktop) على Windows 10/11 x64. افتح حساب Standard Demo.
2. شغّل Gold-AI-Bridge.exe إن كانت نسخة البناء متاحة من GitHub Actions، أو ثبّت Python 3.11/3.12 x64 وشغّل Launch-Gold-AI-Bridge.bat من ملفات المصدر. يتطلب التحميل الأول الإنترنت.
3. من «حساب التداول» اختر اكتشاف تلقائي، أو أدخل رقم الحساب وسيرفر Exness وكلمة مرور التداول. كلمة المرور لا تحفظ في ملفات البرنامج ولا ترسل لأي خدمة؛ قد يحفظها MT5 نفسه طبقاً لإعداداته.
4. من «الخدمات والربط» أدخل توكن Telegram ومعرّف Telegram الرقمي الخاص بك ومفتاح OpenRouter واسم نموذج صالح. احفظ ثم شغّل البوت. **أوقف نسخة Railway القديمة أولاً** حتى لا يحدث تضارب في polling. لا ترفع الأسرار إلى GitHub. تخزن المفاتيح محلياً باستخدام DPAPI الخاص بمستخدم Windows.
5. من «فحص حالة النظام» نفّذ الفحوص. لا ترسل هذه الفحوص أوامر تداول. فحص OpenRouter يتحقق من المفتاح، لا من نجاح استدعاء النموذج. «تحليل الآن» يختبر الاستدعاء باستخدام بيانات السوق.
6. لمتابعة التداول التجريبي، اضبط حدود المخاطرة التي تختارها بنفسك (بالدولار) وفعّل Algo Trading في MT5 ومن إعدادات Expert Advisors لا تمنع التداول عبر Python API. اختر بدء Demo من البرنامج. يبدأ البرنامج متوقفاً عند كل تشغيل أو فقد الاتصال. لا يبدأ التداول من Telegram.
7. حافظ على تشغيل الكمبيوتر والإنترنت والمنصة والبرنامج. لا حاجة إلى إدخال بيانات MT5 في تيليغرام.

## المكونات

- desktop.py: لوحة التحكم ورسائل الحالة وفحص النظام والحساب وإدارة الأسرار والمخاطر.
- mt5_connector.py: مكتبة MT5 الرسمية، رمز XAUUSDm، شموع M1/M5/M15/H1 المكتملة، محاسبة صفقات البوت الفعلية، واكتشاف اتصال الحساب.
- ai_engine.py: OpenRouter، التحقق من مخرجات BUY/SELL/WAIT، عدم التنفيذ عند فشل التحليل.
- risk_manager.py: حدود مسبقة، حساب قيمة المخاطرة من خصائص الوسيط، التقريب إلى الأسفل، اتجاه SL/TP بحسب الصفقة.
- controller.py: تنسيق التحليل والتنفيذ التجريبي، الإيقاف ومنع تداخل التحليلات.
- bot.py: تحكم ومراقبة مالك البوت فقط، واجهة تيليغرام بالأقسام الأساسية السابقة.
- settings.py وjournal.py: إعدادات مشفرة للأسرار وسجل SQLite دائم لمنع تكرار المحاولة على الشمعة نفسها.

## القيود المهمة

- XAUUSDm على Exness فقط. التداول التجريبي يحتاج حساب USD. التنفيذ الحقيقي مقفل برمجياً.
- إعادة الاتصال تحاول استخدام نفس الحساب/السيرفر بعد الانقطاع دون استئناف التداول تلقائياً؛ تغيير الحساب يتطلب تأكيداً محلياً.
- حدود الخسارة والربح تحسب الصفقات الخاصة بالبوت (magic number) من منتصف الليل UTC، وتشمل الرسوم المتاحة. لا تضمن حدوداً مطلقة أمام الانزلاق والفجوات أو الصفقات المفتوحة.
- زر إيقاف التداول يمنع إرسال أوامر جديدة؛ الأمر الذي تم إرساله بالفعل قد يكتمل، والصفقات القائمة تبقى مفتوحة. إغلاق الطوارئ يحاول إغلاق صفقات Demo الخاصة بالبوت فقط ويعيد نتيجة الوسيط، لا يضمن الإغلاق.
- التحليل يستخدم تعليمات استراتيجية وبيانات شموع فعلية، وليس نماذج ICT/SMC حتمية مدربة أو محرك تعلم ذاتي. المختبر المخصص تقييم نصي على البيانات الحالية، وليس Backtest تاريخياً. فلترة الأخبار واختبار الأداء التاريخي غير مدمجين في هذه النسخة. 
- المثبت يدعم بدء البرنامج مع Windows اختيارياً، لكن إخفاء النافذة في منطقة الإشعارات غير مدعوم. أبقِ البرنامج مفتوحاً. 
- لا تُشارك كلمة المرور أو مفاتيح API في المحادثات. لا يوجد اتصال وارد من الإنترنت؛ Telegram وOpenRouter اتصالات HTTPS صادرة.
- نفذت الاختبارات باستخدام MT5 وهمي خاص بالاختبار، وليس وسيطاً فعلياً. يلزم اختبار Windows وExness Demo على جهازك قبل الاعتماد على أي وظيفة تنفيذ.

## بناء Windows

شغّل Build-Windows-EXE.bat على Windows x64 (Python 3.11/3.12). سيشغّل الاختبارات ثم يبني dist\Gold-AI-Bridge\Gold-AI-Bridge.exe. بناء GitHub Actions، عند توفر صلاحية تعديل workflows، يقوم بالشيء نفسه على Windows runner. لا يوجد توقيع رقمي للملف التنفيذي.

## اختبارات
```bash
python -m unittest discover -s tests -v
```

الملفات المحلية: %LOCALAPPDATA%\GoldAIBridge\ (settings.json ومفاتيح مشفرة، journal.db). لا تحذفها إذا أردت حفظ السجل. 

## برنامج التثبيت الرسمي للمشروع

من GitHub Actions نزّل Gold-AI-Bridge-Setup-2.0.0.exe ثم ثبّته على Windows 10/11 x64. 
يُثبّت البرنامج للمستخدم الحالي دون صلاحيات المدير، ويتيح اختصار سطح المكتب والتشغيل مع تسجيل الدخول إلى ويندوز (اختياري).
يستخدم مثبت Inno Setup معرف تطبيق ثابتاً للتحديث فوق التثبيت السابق. بيانات %LOCALAPPDATA%\GoldAIBridge لا يحذفها المثبت أو برنامج إلغاء التثبيت.
أغلق البرنامج يدوياً قبل التحديث أو إلغاء التثبيت؛ لا تغلق المنصة أو صفقاتك تلقائياً. بدء البرنامج مع Windows لا يفعّل التداول من تلقاء نفسه.

### 1.0.1
إصلاح تجميع مكتبة MetaTrader5 وNumPy داخل المثبت. يختبر مسار CI تحميل المكتبات من EXE المثبت نفسه بدون حساب أو إرسال صفقات. لا يحتاج المستخدم إلى تثبيت Python.


### 1.0.2
- Telegram uses one editable owner-only private panel, persisted in local SQLite; every submenu has navigation back. Trade alerts remain separate. Use /start once after upgrading.
- OpenRouter key status, credit usage, provider/HTTP diagnostics and explicit model inference test; no credentials printed. The full health check does not generate an inference.
- Automatic Demo trading stops on AI failure and skips inference for an existing gold order/position, excessive spread or stale quotes. Same completed M1 candle is analyzed automatically at most once per process.
- Strategy/model/settings changes stop automatic trading. Remote Demo start is opt-in on Windows and confirmed in Telegram. Real accounts remain read-only.
- External provider restrictions cannot be bypassed by this update. No live-broker execution was tested. The strategy lab reviews recent candle data; it is not a historical backtester.

### 2.0.0 — Trading Terminal (Demo)
- Windows is the main control center. Telegram edits one private panel for the same controller and settings; no Railway or duplicate worker.
- Seven deterministic closed-candle rule prototypes: ICT-inspired sweep, SMC-inspired break, Wyckoff-inspired sweep/volume, VSA-inspired candle spread/tick volume, EMA cross, short breakout, engulfing. These are deliberately simplified interpretations, not proprietary or complete trading systems.
- AI Trade selects from supplied closed candles; Hybrid requires at least two agreeing local rules, no opposed rule, and AI confirmation. Local modes do not require or spend OpenRouter credits. No strategy is validated for profitability.
- The compact AI request has a 1,400-token output cap; no automatic retries on errors and no execution for incomplete output.
- Added real MT5 chart, positions and seven-day exits, optional daily entry count limit and 60-second default cooldown. Risk inputs must still be set explicitly; existing limits and encrypted settings are kept. Real account stays read-only. Only one gold position/order at a time; stop prevents new orders, emergency closes only own Demo positions. Broker gaps/slippage can exceed configured risk.
- No manual analysis button in the main UI. Trading must be consciously started; it never auto-starts after restart.
- CI tests native MT5 import, frozen Tk page navigation and DPAPI, installer/reinstall and persistence; live broker execution remains to be verified on a user Demo account.
