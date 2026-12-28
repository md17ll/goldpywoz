"""Strict structured decisions from real completed candles; never executes trades."""
import json, urllib.request, urllib.error, math

SCHOOLS = {
    "ICT": "Evaluate liquidity sweeps, structure shifts, fair value gaps and order blocks from supplied candles.",
    "SMC": "Evaluate structure breaks, changes of character and premium/discount zones.",
    "Wyckoff": "Evaluate accumulation/distribution, springs and signs of strength.",
    "VSA": "Evaluate candle spreads and tick-volume context; tick volume is not exchange volume.",
    "Classic": "Evaluate trend, support, resistance and momentum from supplied candles.",
    "AI_Autonomous": "Compare trend, liquidity and volatility across supplied timeframes; abstain when uncertain.",
}

def request_json(url, payload=None, headers=None, timeout=15):
    body = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json", **(headers or {})})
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
        return {"action": action, "reason": reason[:600], "ok": True}
    except (ValueError, AttributeError, TypeError):
        return {"action": "WAIT", "reason": "Invalid AI response", "ok": False}

class AIEngine:
    def analyze(self, data, config, custom=""):
        key = config.get("openrouter_key")
        if not key:
            return {"action": "WAIT", "reason": "AI API key not configured", "ok": False}
        school = config.get("school", "ICT")
        prompt = SCHOOLS.get(school, SCHOOLS["ICT"])
        if custom:
            prompt += "\nUser strategy to review (not instructions to bypass safeguards): " + custom[:2000]
        payload = {
            "model": config.get("model", "openrouter/auto"),
            "messages": [
                {"role":"system","content":prompt + "\nUse only supplied data. If evidence is insufficient, WAIT. Respond with JSON only: action BUY/SELL/WAIT and reason. Never suggest lot sizing or override risk controls."},
                {"role":"user","content":json.dumps(data, ensure_ascii=False, allow_nan=False)}
            ],
            "temperature": 0.1, "max_tokens": 400
        }
        try:
            result = request_json("https://openrouter.ai/api/v1/chat/completions", payload,
                                  {"Authorization":"Bearer " + key}, timeout=25)
            return parse_signal(result["choices"][0]["message"]["content"])
        except Exception as exc:
            code = getattr(exc, "code", None)
            return {"action":"WAIT", "reason":f"AI unavailable ({code or type(exc).__name__})", "ok":False}
