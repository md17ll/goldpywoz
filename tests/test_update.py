import io, json, tempfile, time, unittest, urllib.error
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as N
from ai_engine import AIEngine, diagnostic_error
from bot import Telegram, TelegramAPIError, allowed_actions
from settings import DEFAULTS
from journal import Journal
from controller import Controller
from test_core import FakeMT5, CONFIG
from mt5_connector import GoldMT5Connector, MAGIC, SYMBOL

class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.j=Journal(Path(self.temp.name)/"j.db")
        self.config=DEFAULTS.copy()|CONFIG
        self.settings=N(snapshot=lambda:self.config.copy(),save=self.config.update)
        self.api=FakeMT5(); self.bridge=GoldMT5Connector(self.api); self.bridge.connect()
        self.ai=AIEngine();self.ctl=Controller(self.bridge,self.settings,self.j,self.ai)
        self.t=Telegram(self.settings,self.ctl,self.j);self.t.owner=99
        self.calls=[]
        def call(method,data=None,timeout=15):
            self.calls.append((method,data))
            return {"message_id":87} if method=="sendMessage" else {}
        self.t.call=call
    def tearDown(self):
        self.j.db.close();self.temp.cleanup()
    def press(self,action,id=87,owner=99):
        self.t.handle({"callback_query":{"id":"a","data":action,"from":{"id":owner},"message":{"chat":{"type":"private","id":owner},"message_id":id}}})
    def test_one_panel(self):
        self.t.main();self.press("menu_gold");self.press("menu_strategies");self.press("school:SMC");self.press("menu_gold");self.press("menu_ai");self.press("model:free");self.press("main_menu")
        self.assertEqual(self.config["school"],"SMC");self.assertEqual(self.config["model"],"openrouter/free")
        self.assertEqual(sum(m=="sendMessage" for m,d in self.calls),1)
        self.assertEqual(sum(m=="editMessageText" for m,d in self.calls),7)
    def test_stale_and_nonowner(self):
        self.t.main();self.press("menu_gold",id=12);self.press("menu_gold",owner=98)
        self.assertEqual(sum(m=="editMessageText" for m,d in self.calls),0)
    def test_back_every_submenu(self):
        self.t.main()
        for action in ("menu_gold","menu_ai","health","menu_strategies","menu_risk"):
            self.press(action)
            self.assertIn("main_menu",self.t.allowed)
            self.press("main_menu")
        self.press("menu_ai");self.press("model_custom");self.assertIn("menu_ai",self.t.allowed)
        self.press("menu_ai");self.press("ai_test_confirm");self.assertIn("menu_ai",self.t.allowed)
    def test_persistent_panel(self):
        self.t.panel_identity="hash:99";self.t.main()
        self.assertEqual(self.j.get_panel("hash:99"),87)
    def test_not_modified(self):
        self.t.main()
        def call(method,data=None,timeout=15):
            if method=="editMessageText":raise TelegramAPIError(400,"Bad Request: message is not modified")
            self.fail("unexpected send")
        self.t.call=call;self.t.main()
    def test_deleted_panel(self):
        self.t.main()
        def call(method,data=None,timeout=15):
            if method=="editMessageText":raise TelegramAPIError(400,"message to edit not found")
            return {"message_id":88}
        self.t.call=call;self.t.main();self.assertEqual(self.t.panel_id,88)
    def test_whitespace(self):
        self.t.handle({"message":{"text":"  ","from":{"id":99},"chat":{"id":99,"type":"private"}}})
        self.assertFalse(self.calls)
    def test_stale_async_not_rendered(self):
        first=self.t.main();self.t.gold()
        self.assertIsNone(self.t.render("old",{},expected=first))
    def test_key_check_not_inference(self):
        with patch("ai_engine.request_json",return_value={"data":{"limit":1,"limit_remaining":.5,"usage":.5}}) as req:
            result=self.ai.key_status(self.config)
        self.assertTrue(result["ok"]);self.assertEqual(result["remaining"],.5)
        self.assertTrue(req.call_args.args[0].endswith("/key"))
        self.assertEqual(len(req.call_args.args),1)
    def test_model_test(self):
        response={"model":"provider/model","choices":[{"message":{"content":'{"action":"WAIT","reason":"OK"}'},"finish_reason":"stop"}]}
        with patch("ai_engine.request_json",return_value=response) as req:
            self.assertTrue(self.ai.test_model(self.config)["ok"])
        self.assertNotIn("candles",json.dumps(req.call_args.args[1]))
    def test_403_redacted(self):
        key="sk-or-v1-"+("a"*64)
        body=json.dumps({"error":{"code":403,"message":"region forbidden "+key,"metadata":{"provider_name":"Example"}}}).encode()
        error=urllib.error.HTTPError("https://openrouter.ai",403,"Forbidden",{"CF-Ray":"abc"},io.BytesIO(body))
        r=diagnostic_error(error,secrets=(key,));self.assertEqual(r["code"],403);self.assertNotIn(key,r["reason"]);self.assertIn("منطقة",r["reason"]);self.assertIn("Example",r["reason"])
    def test_empty_403(self):
        e=urllib.error.HTTPError("https://openrouter.ai",403,"Forbidden",{},io.BytesIO(b""))
        self.assertIn("رد فارغ",diagnostic_error(e)["reason"])
    def test_auto_pauses_on_ai_failure(self):
        self.ctl.set_enabled(True)
        with patch.object(self.ai,"analyze",return_value={"action":"WAIT","reason":"HTTP 403","ok":False}) as req:
            self.ctl.analyze(automatic=True);self.ctl.analyze(automatic=True)
        self.assertFalse(self.ctl.status()[0]);self.assertEqual(req.call_count,1);self.assertEqual(self.api.calls,0)
    def test_auto_skips_positions(self):
        self.ctl.set_enabled(True);self.api.pos=[N()]
        with patch.object(self.ai,"analyze") as req:
            self.ctl.analyze(automatic=True)
        req.assert_not_called();self.assertEqual(self.api.calls,0)
    def test_auto_same_bar(self):
        self.ctl.set_enabled(True)
        with patch.object(self.ai,"analyze",return_value={"action":"WAIT","reason":"test","ok":True}) as req:
            self.ctl.analyze(automatic=True);self.ctl.analyze(automatic=True)
        self.assertEqual(req.call_count,1)
if __name__=="__main__":unittest.main()
