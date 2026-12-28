"""Local settings; secrets are stored with Windows DPAPI for the current user."""
import os, json, base64, ctypes, threading
from pathlib import Path
from ctypes import wintypes

ROOT = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "GoldAIBridge"
ROOT.mkdir(parents=True, exist_ok=True)
DEFAULTS = {"owner_id": "", "telegram_token": "", "openrouter_key": "",
            "model": "openrouter/auto", "school": "ICT", "terminal_path": "",
            "risk_budget": 0.0, "max_daily_loss": 0.0, "daily_profit_limit": 0.0,
            "max_daily_trades": 0, "cooldown_seconds": 60,
            "max_loss_streak": 0, "max_drawdown_usd": 0.0, "max_deviation_points": 10,
            "scalp_profit_usd": 0.0, "max_hold_seconds": 0, "exit_fee_buffer_usd": 0.0,
            "break_even_usd": 0.0, "trailing_start_usd": 0.0, "trailing_distance": 0.0,
            "session_enabled": False, "session_start_utc": 0, "session_end_utc": 24,
            "news_enabled": False, "news_file": "", "news_before_min": 15, "news_after_min": 15,
            "ai_low_reasoning": True, "ai_strict_json": False, "fallback_model": "",
            "chart_frame": "M5", "paper_fee_usd": 0.0,
            "max_daily_ai_calls": 0, "remote_demo_enabled": False, "max_lot": 0.01, "max_spread": 0.5, "interval": 60}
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
            except Exception:
                self.warning = "Settings could not be read; defaults loaded."
    def snapshot(self):
        with self.lock: return self.data.copy()
    def save(self, updates):
        with self.lock:
            data = self.data | updates
            disk = data.copy()
            for key in SECRET_KEYS:
                disk[key] = base64.b64encode(_dpapi(data[key].encode())).decode() if data[key] else ""
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(disk, indent=2, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
            self.data = data
