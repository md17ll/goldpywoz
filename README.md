# Gold AI Bridge 4.4.0 · Windows x64

This build can execute real XAUUSDm orders. Verify the MT5 account and server before authorizing. The same dashboard follows the account connected in MT5, one at a time. A new live profile has no risk budget. Enable locally by typing the account number and separately starting or confirming an order. Live permission is session-only. Telegram cannot enable live execution. A manual stop stops entries only. Locking live disables local exit management as well. Monitor existing positions in MT5.

## التحديث والتشغيل
أغلق النسخة السابقة وثبّت التحديث فوقها. في حساباتي اختر اكتشاف تلقائي. لبدء الديمو تلقائياً بعد إعادة الفتح، فعّل استعادة الاتصال واستئناف الديمو ثم احفظ وشغّل. تتطلب الاستعادة نفس الحساب والسيرفر والنوع. لا يحتفظ البرنامج بكلمة مرور التداول. تيليغرام ومفاتيح الخدمات مشتركة، وإعدادات المخاطر والاستراتيجية والشارت خاصة بالحساب. الإعدادات المالية تحتاج حفظاً صريحاً. إعدادات الخروج تطبق عند الدخول. خيار التشغيل مع ويندوز من المثبت.

تتعافى الجلسة بعد انقطاع مؤقت لنفس الحساب. يمنع بلوغ حد يومي الدخول لحين زوال الحظر. بعد أمر غير مؤكد راجع MT5 قبل رفع القفل من حساباتي. لا يعيد البرنامج إرسال الطلب تلقائياً. توقف الحاسوب أو إغلاق البرنامج يوقف المراقبة المحلية. الاختبارات الآلية لا تعتمد على حساب وسيط فعلي ولا تضمن سلامة التداول أو نتائجه.

## Historical documentation (2.1.0 and older only, superseded)
# Gold AI Bridge — 2.1.0 (Windows / Exness Standard)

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

من GitHub Actions نزّل Gold-AI-Bridge-Setup-2.1.0.exe ثم ثبّته على Windows 10/11 x64. 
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
- CI tests native MT5 import, frozen Qt page navigation and DPAPI, installer/reinstall and persistence; live broker execution remains to be verified on a user Demo account.

### 2.1.0 — Gold AI Trading Terminal
- Manual BUY/SELL and selected-position close from Windows, Demo only. Manual order pauses automated entry, same broker preflight and risk-sized lot, one position/order at a time; no repeated uncertain requests. MT5 must remain running.
- M1/M5/M15/M30/H1/H4 closed-bar chart with pan/zoom, EMA20, support/resistance range, volume, entry/SL/TP overlays; new navigation, filtered refresh and readable execution journal.
- Local Micro/Momentum/Reversal/Breakout/Range/Scalping rules, SmartScalp/SmartAuto local candidate plus AI confirmation. Scalp opportunity polling up to every 5 seconds (one decision per completed candle); independent exit monitor approximately 0.7 seconds while a managed position is open. Timing depends on MT5, Windows and network.
- User-configurable estimated net-profit exit, holding time, break-even and trailing protection; zero disables. Entry policy frozen for each newly identified app position. No guaranteed gain, fill price or loss ceiling. Broker SL/TP remain if app exits. Older/unidentified positions are not assigned new policies retroactively.
- Drawdown of realized bot P/L today, losing exit streak, entry count, cooldown, spread, deviation, AI call count and UTC session protections.
- News guard imports a user-maintained JSON file; not a live economic-calendar integration. Example structure (replace with verified actual data): `{"source":"source name","valid_from_utc":"2026-12-28T00:00:00Z","valid_to_utc":"2026-12-29T00:00:00Z","events":[]}`. Each event has utc (ISO timestamp), currency, importance (low/medium/high), title. Invalid or expired coverage blocks new entries if enabled. No invented event data.
- Trade memory ranks candidates using confirmed average realized outcomes after 20 closed positions per strategy/account. No neural retraining, auto risk escalation or automatic strategy parameter changes. Paper uses live quotes and local rules, no broker sends; estimates transaction costs. Historical lab uses completed M1/M5/M15/H1 OHLC, chronological 70/30 periods, conservative ambiguous-stop policy, estimated spread/slippage/fees; not exact tick replay, AI testing, optimization or validation of future returns. Historical result does not simulate news, trailing or all live gates.
- OpenRouter configurable low reasoning, strict JSON and optional explicitly selected fallback; logical daily analysis-call cap is not a monetary budget. Truncated responses skip candles; repeated failures pause execution. Telegram edits its own control panel and includes exit/risk/learning/paper/calendar status.
- In-place installer preserves data and DPAPI keys. No real-money order execution; no automatic restart of trading. Test on Demo only.

## 3.0.0 — Gold AI Terminal
- Native Qt 6 Widgets UI, fullscreen by default, F11 toggle and Escape leaves fullscreen.
- Demo / Live workspaces, verified account type from MT5 and new profile colors; switching disconnects the prior account and stops its local position management. A real account must be explicitly unlocked on Windows.
- No network, MT5 or SQLite operations on the GUI event loop. Main dashboard fits 1366×768; larger windows scale.
- Atomic settings changes invalidate old decisions without automatically enabling entry; safety locks and daily limits remain enforced. Transient or incomplete AI responses skip orders with backoff.
- Existing app ID and data directory are unchanged. The installer upgrades in place.


## 3.1.0
- LocalAuto: no OpenRouter use; local, regime-aware rule selection with conflicting directions rejected and at least two evidence families. Added opening ranges at fixed 07:00/13:00 UTC and eight additional deterministic strategies. Agreement score is not a probability.
- Strict entry (default on for new/migrated settings): relative spread, unusual volatility, higher-frame direction, estimated broker stop/target reward/risk with adverse deviation and configured fixed cost reserve, optional equity percentage cap. Fast close target caps estimated achievable reward. The minimum lot is rejected if the budget or ratio would be violated. Default minimum estimated reward/risk 1; optional equity cap defaults to off. No promise of profit, SL fill, or model accuracy.
- Daily limits, waiting for data, spread, cooldown, transient AI errors keep the engine armed; uncertain orders, changed account, explicit stop/emergency and unknown execution failures still disarm. Reconnecting does not unlock a different real account.
- Full broker exit-deal history by UTC period, direction/result/ticket/strategy filters; displayed up to 2000 matching deals, incomplete labels identified. Analytics reflect locally reconciled full positions, with source known on new entries and older entries filtered as unknown. Log filters cover last 1000 events. No automatic adjustment of risk from wins/losses.
- Documentation/help controls per risk field, AI red labels, local green, compact chart selector. Simulation is approximate and does not model all live safeguards or execution constraints; not a profitability test.

## 4.0.0 — automatic protection, local calibration and chart space
- Existing DEMO profiles migrate to Conservative; manually saved input values are retained under Custom. LIVE profiles retain prior settings and session authorization rules.
- Four automatic presets resolve ceilings from min(balance,equity); hard minimum-lot, cost, spread, drawdown and margin checks reject unsuitable trades. No guaranteed profit; small accounts may have no affordable order. Profiles use fixed DEMO engineering assumptions, not empirically optimal settings. News/calendar stays user-controlled.
- Automatic exit policies are frozen at entry: broker SL/TP, estimated break-even/trailing thresholds based on risk, maximum duration. No small fixed cash target with disproportionately large stop in auto profiles. Existing open positions keep previous policies.
- Adaptive DEMO + LocalAuto tests eight local rule sets: 50% train, 25% validation, 25% untouched final segment. A single finalist must pass all three. No adaptive changes to LIVE or risk ceiling. Negative completed-trade cohorts can block the finalist; insufficient evidence means WAIT. Explicit training and daily background refresh when enabled. OHLC replay approximates costs and cannot validate tick execution, dynamic trailing or news events.
- MT5 history fetched in bounded frame requests, account-specific completed-bar/exit caches, no cached order safety checks, lower GUI journal read frequency, snapshot latency indicator. Performance depends on terminal/network. Price axis gutter and future chart space.


## 4.1.0 — fixed-lot goal profile and entry observability
- Set an optional daily net-profit target and explicitly select an exact lot in the Goal workspace. The auto risk/exit policy uses broker SL/TP estimates and independent equity ceilings, not the desired profit as a reason to raise exposure. Incompatible volume or risk is rejected, never rounded up/down; real activation remains explicit.
- Optional **Demo-only execution lab** has broader test ceilings (2% per trade, 4% daily loss, 3% drawdown, 6% weekly loss), never usable in LIVE. The ordinary goal profile retains bounded .75%/2%/1.5% and 3% weekly ceilings. These are engineering test constraints, not validated optimal settings or recommendations. Both profiles have fixed lots, cost allowance, dynamic stop duration by scalp/non-scalp, and realized profit protection. On small accounts even a minimum lot may be unaffordable.
- The goal profiles permit a completed local rule plus aligned M5/M15 trend and closed M1 confirmation in DEMO; any opposite rule direction still rejects. Existing two-family strict consensus remains in other profiles and LIVE. Goal profile uses prior test/observed performance for candidate ranking without requiring a finalist just to begin DEMO evaluation. The original strict Adaptive profile retains the independent-finalist requirement. No AI used by LocalAuto.
- Separate goal/progress and opportunity tabs, weekly-profit/loss and realized profit-lock/floating loss entry guards, and broker indicative risk preview. All blocks have classified counts for this process/account and throttled GATE journal events. Daily/weekly limits stop new orders, not existing protection; USD estimates and fills can differ. Weekly periods start Monday UTC.
- Shadow research watches one rejected directional DEMO signal with real subsequent quotes and estimated costs, no broker sends. Shadow performance is stored separately from manual paper and confirmed trading results. It does not automatically unlock or alter risk; signals without a direction and blocked upstream gates are not simulated. The OHLC training approximates execution and does not simulate all weekly/profit-lock/news/trailing gates. No direct live broker trading tests.
- Existing account-scoped settings are kept; new profiles require explicit selection. Installer identity/path unchanged. The running engine remains armed on temporary guards; no automatic recovery of ambiguous orders or changes to LIVE permissions.

## 4.2.0 — Ultra Scalper M1 (experimental DEMO)
- Existing screens, account profiles, installer identity and data paths preserved. The chart adds a live broker forming candle (position 0) in a separate lightweight read worker (350 ms scheduling, actual frequency depends on MT5), with bid/ask and countdown. Closed-candle decision engines still receive position 1 history, never the displayed live candle.
- Ultra Scalper is an independent DEMO-only local mode, not included in legacy LocalAuto or AI candidate pools. Select the fixed-lot goal profile and explicitly set Ultra net target and maximum hold in Exit Management. It evaluates real recent synchronized Bid/Ask, intrabar M1 and M1/M5 trend; volatile/spread/no momentum/stale quotes wait. No claim of true exchange order-book flow or HFT. One attempt per current M1; existing daily limits/cooldown/uncertain order protection apply. Stop distance derived from recent tick movement and ATR floor, broker minimum stop distance, separately broker-calculated cost/lot/reward checks; too-small targets are rejected instead of raising risk or changing lot. Exit target uses actual observed entry costs, fee buffer and indicative deviation reserve, with a fresh target recheck before send. Time exits and broker SL may lose; no guarantee of exact close/net/latency. Real accounts cannot activate Ultra. Existing strategy/exit policies are preserved.
- Tick Replay uses up to the last two hours of genuine MT5 Bid/Ask history (bounded 150k ticks), chronological 70/30 partition, causally formed M1, earlier closed bars only, next-tick simulated entry, conservative fee/slippage floor, daily/weekly guard estimates and time/price exits. Results are hypothetical. It does not simulate full broker margin, permission, actual execution or calendar behavior; enabled news/session guards inhibit replay entries rather than invent coverage. Existing candle backtest remains separate. Live Ultra records tick evidence and realized outcomes, may block a persistently negative cohort; no autonomous risk relaxation or unvalidated adaptive threshold tuning.
- Reviewed all catalog rules: optimized MACD EMA calculation without changing its formula; widened SmartAuto candidate coverage by market regime, excluded Ultra from old consensus; Hybrid requires independent evidence families; old Micro rejects stale or unsynchronized quotes. Simplified strategies remain rule prototypes, not complete implementations of branded methodologies. Replay and tests do not establish profitability. Use Demo to verify on the actual broker.

## 4.3.0 — audited strategy & replay update
- The 27 strategies were exercised in synthetic BUY/SELL scenarios through the controller and mock MT5. The 54 qualifying test routes sent one mock order each with adequate risk capacity. With the test profile using $100, .01 lot and a $20 stop-after-profit target, 8 of 54 routes passed the strict gate; 46 were blocked. These numbers measure software paths, **not win rate** or expected returns.
- DEMO goal/goal-test profiles may tighten the requested price deviation if the configured maximum makes the trade infeasible. They never increase the selected lot, risk budget, stop distance or reduce required reward/risk. The broker may still reject or exceed requested deviation. LIVE does not use this adaptation.
- Micro reevaluates incoming ticks within the candle, and both bid and ask must confirm movement. Smart/Hybrid route stop sizing and candle deduplication to the selected local rule. Stale higher-frame bars are rejected.
- OHLC replay and Tick Replay share the monetary preflight with execution, account-equity-adjusted risk profiles and daily/weekly guard logic. Tick Replay supports Ultra and Micro; the next tick is rechecked. Offline artificial market test is available in Analytics > Lab. AI-assisted historical tests are local proxies only, not historical AI inference. Full AI and broker margin/latency/permissions are not simulated. Costs, close times and intrabar ordering are estimates. OHLC cannot precisely emulate fast exits.
- Coaching tests all non-tick local rules and ranks confirmed results using risk-normalized outcomes where the risk estimate is known. It does not retrain an AI model or guarantee that a rule will improve. Past confirmed losses may block a candidate; do not clear them just to force orders.
- DEMO journal keys now use account type, server and login. Old records with verified identity migrate on connection; ambiguous legacy records remain archived, not assigned to a guessed account. Old unresolved order locks remain conservative until explicitly reviewed. Close old open positions before updating if their historical identities cannot be verified; broker SL/TP remain in place.
- UI layout unchanged; chart polling uses a short lock wait, preserves a recent valid update and displays closed-candle status when live quotes are unavailable. Fewer unnecessary tick/history reads. Actual latency depends on the laptop, broker and connection.
- No live broker orders were used in automated checks. Start with Demo, inspect risk counters and test results. A profit target is a stop condition, not a financial forecast.

## 4.4.0 — adaptive shadow research
Optional Analytics > Live training: independent Demo-only virtual accounts per local entrance rule, 60/300-second fixed research exits and base/stress approximate execution costs. Recent closed outcomes weighted by age and regime; positive scores are research-only and cannot authorize orders. Starting/stopping the trainer does not start/stop trading. Local SQLite records survive restart; incomplete positions are marked aborted, not priced fictitiously. Same verified Demo profile auto-resumes if enabled. No OpenRouter; no losing research model is deployed.
