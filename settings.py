"""Local settings; secrets are stored with Windows DPAPI for the current user."""
import os, json, base64, ctypes, threading
from pathlib import Path
from ctypes import wintypes

ROOT = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "GoldAIBridge"
ROOT.mkdir(parents=True, exist_ok=True)
DEFAULTS = {"owner_id": "", "telegram_token": "", "openrouter_key": "",
            "model": "openrouter/auto", "school": "ICT", "terminal_path": "",
            "strict_mode": True, "min_reward_risk": 1.0, "risk_equity_pct": 0.0,
            "risk_budget": 0.0, "max_daily_loss": 0.0, "daily_profit_limit": 0.0,
            "max_daily_trades": 0, "cooldown_seconds": 60,
            "goal_lot": 0.0, "ultra_profit_usd": 0.0, "ultra_hold_seconds": 30, "weekly_profit_limit": 0.0, "max_weekly_loss": 0.0,
            "profit_lock_start": 0.0, "profit_lock_fraction": 0.0, "max_floating_loss": 0.0,
            "max_loss_streak": 0, "max_drawdown_usd": 0.0, "max_deviation_points": 10,
            "scalp_profit_usd": 0.0, "max_hold_seconds": 0, "exit_fee_buffer_usd": 0.0,
            "break_even_usd": 0.0, "trailing_start_usd": 0.0, "trailing_distance": 0.0,
            "session_enabled": False, "session_start_utc": 0, "session_end_utc": 24,
            "news_enabled": False, "news_file": "", "news_before_min": 15, "news_after_min": 15,
            "ai_low_reasoning": True, "ai_strict_json": False, "fallback_model": "",
            "chart_frame": "M5", "paper_fee_usd": 0.0,
            "max_daily_ai_calls": 0, "remote_demo_enabled": False, "max_lot": 0.01, "max_spread": 0.5, "interval": 60}
DEFAULTS.update(risk_preset="custom",adaptive_deviation=True,lab_virtual_balance=100.0,coach_auto=True,training_enabled=False,training_lot=0.01,training_balance=100.0,chart_count=48,overlay=True,chart_offset=0,days=3,spread=0.5,slippage=0.0,manual_lot=0.0,
                auto_connect=False,auto_telegram=False,restore_demo=False,window_size="",last_page="Overview",last_profile="",profiles={},bookmarks={},resume_id="",workspace_mode="")
GLOBAL={"profiles","last_profile","bookmarks","auto_connect","auto_telegram","terminal_path","telegram_token","openrouter_key","owner_id","window_size","last_page","resume_id","workspace_mode"}
LOCAL=set(DEFAULTS)-GLOBAL
SECRET_KEYS = {"telegram_token", "openrouter_key"}

class Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

def _dpapi(data: bytes, decrypt=False):
    if os.name != "nt":
        raise RuntimeError("Encrypted settings require Windows.")
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.windll.crypt32
    function = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise OSError("Windows encryption failed")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(target.pbData)

class Settings:
    def __init__(self, path=None):
        self.path = Path(path or ROOT / "settings.json")
        self.lock = threading.RLock()
        self.data = DEFAULTS.copy()
        self.warning = ""
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                for key in DEFAULTS:
                    if key not in raw: continue
                    if key in SECRET_KEYS and raw[key]:
                        try: self.data[key] = _dpapi(base64.b64decode(raw[key]), True).decode()
                        except Exception: self.warning = "Encrypted keys could not be read; re-enter them."
                    else: self.data[key] = raw[key]
                if "risk_preset" not in raw and not str(raw.get("last_profile","")).startswith("LIVE|"):
                    self.data["risk_preset"]="conservative"
                for identity, profile in self.data["profiles"].items():
                    if "risk_preset" not in profile and identity.startswith("DEMO|"):
                        profile["risk_preset"]="conservative"
            except Exception:
                self.warning = "Settings could not be read; defaults loaded."
    def snapshot(self):
        with self.lock: return self.data.copy()
    def select(self,identity,live):
        with self.lock:
            old=self.data["last_profile"]
            if old==identity:return
            profiles=dict(self.data["profiles"])
            current={k:self.data[k] for k in LOCAL}
            if old:profiles[old]=current
            elif "legacy" not in profiles:profiles["legacy"]=current
            defaults={k:DEFAULTS[k] for k in LOCAL}
            if not live and identity not in profiles and "legacy" in profiles:defaults.update(profiles.pop("legacy"))
            defaults.update(profiles.get(identity,{}))
            if not live and identity not in profiles and defaults.get("risk_preset")=="custom" and not defaults.get("risk_budget"):
                defaults["risk_preset"]="conservative"
            self.save({**defaults,"profiles":profiles,"last_profile":identity,"resume_id":""})
    def save(self, updates):
        with self.lock:
            data = self.data | updates
            if self.warning:raise RuntimeError("تعذر قراءة الإعدادات السابقة. لم نكتب فوقها. راجع ملف settings.json")
            if data["last_profile"]:
                data["profiles"]={**data["profiles"],data["last_profile"]:{k:data[k] for k in LOCAL}}
            disk = data.copy()
            for key in SECRET_KEYS:
                disk[key] = base64.b64encode(_dpapi(data[key].encode())).decode() if data[key] else ""
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(disk, indent=2, ensure_ascii=False,allow_nan=False), encoding="utf-8")
            os.replace(tmp, self.path)
            self.data = data
