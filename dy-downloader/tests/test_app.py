# -*- coding: utf-8 -*-
"""app.py（网页界面）的测试：真的启动服务器，用假的抖音数据。"""
from __future__ import annotations

import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.parse
import zipfile
from unittest import mock

from fakes import (JPEG_BYTES, LIVE_BYTES, MP3_BYTES, NOTE_ID, SHORT_NOTE, SHORT_VIDEO, VIDEO_BYTES, VIDEO_ID,
                   WEBP_BYTES, FakeHttp, api_json, note_item, old_share_page, redirect, shell_page, share_url,
                   standard_files, video_item)

import app
import douyin

UNKNOWN_ID = "7300000000000000009"


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(douyin, "CONFIG_PATH", os.path.join(self.tmp.name, "c.json"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fake = FakeHttp({
            SHORT_VIDEO: redirect(f"https://www.iesdouyin.com/share/video/{VIDEO_ID}/?region=CN"),
            SHORT_NOTE: redirect(f"https://www.iesdouyin.com/share/note/{NOTE_ID}/?region=CN"),
            share_url(VIDEO_ID): (200, {}, shell_page(VIDEO_ID)),
            share_url(NOTE_ID): (200, {}, old_share_page([note_item()])),
            share_url(UNKNOWN_ID): (200, {}, shell_page(UNKNOWN_ID)),
            douyin.DETAIL_API: api_json({"status_code": 0, "aweme_detail": video_item()}),
        }, standard_files())
        self.server = app.Server(("127.0.0.1", 0), app.Backend(self.fake))
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            return resp.status, dict(resp.getheaders()), resp.read()
        finally:
            conn.close()

    def post_json(self, path, data):
        status, headers, body = self.request("POST", path, json.dumps(data).encode(),
                                             {"Content-Type": "application/json"})
        return status, json.loads(body)

    def test_index(self):
        status, headers, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn("抖音下载器", body.decode("utf-8"))

    def test_parse_needs_cookie_then_works(self):
        text = f"7.94 复制打开抖音，看看【小明的作品】 {SHORT_VIDEO} 复制此链接"
        status, data = self.post_json("/api/parse", {"text": text})
        self.assertEqual(status, 200)
        self.assertEqual((data["found"], data["items"], data["need_cookie"]), (1, [], True))
        self.assertIn("Cookie", data["errors"][0]["message"])

        status, settings = self.post_json("/api/settings", {"cookie": "Cookie: ttwid=abc; UIFID=secret-value"})
        self.assertEqual(settings, {"cookie_set": True, "cookie_items": 2, "warning": None})
        status, headers, body = self.request("GET", "/api/settings")
        self.assertNotIn(b"secret-value", body)  # 网页永远拿不回 Cookie 本身

        status, data = self.post_json("/api/parse", {"text": text})
        self.assertEqual((data["errors"], data["need_cookie"]), ([], False))
        item = data["items"][0]
        self.assertEqual((item["id"], item["type"], item["author"], item["duration"]), (VIDEO_ID, "video", "小明", 15))
        self.assertTrue(item["has_music"] and item["has_cover"])
        self.assertNotIn("douyinvod", json.dumps(data))  # 真实地址不交给浏览器
        api_call = [c for c in self.fake.calls if c[1].startswith(douyin.DETAIL_API)][-1]
        self.assertEqual(api_call[2]["Cookie"], "ttwid=abc; UIFID=secret-value")

    def test_settings_warn_when_uifid_missing(self):
        status, settings = self.post_json("/api/settings", {"cookie": "ttwid=abc; odin_tt=x"})
        self.assertTrue(settings["cookie_set"])
        self.assertIn("UIFID", settings["warning"])
        status, settings = self.post_json("/api/settings", {"cookie": ""})
        self.assertEqual(settings, {"cookie_set": False, "cookie_items": 0, "warning": None})

    def test_settings_from_curl_and_wrong_paste(self):
        from test_douyin import COOKIE, UA, chrome_curl
        status, headers, body = self.request("POST", "/api/settings", json.dumps({"cookie": VIDEO_ID}).encode(),
                                             {"Content-Type": "application/json"})
        self.assertEqual(status, 400)
        self.assertIn("一串数字", body.decode("utf-8"))
        status, settings = self.post_json("/api/settings", {"cookie": chrome_curl("cmd")})
        self.assertEqual(settings, {"cookie_set": True, "cookie_items": 3, "warning": None})
        status, data = self.post_json("/api/parse", {"text": SHORT_VIDEO})
        self.assertEqual(data["items"][0]["id"], VIDEO_ID)
        api_headers = [c for c in self.fake.calls if c[1].startswith(douyin.DETAIL_API)][-1][2]
        self.assertEqual((api_headers["Cookie"], api_headers["User-Agent"]), (COOKIE, UA))

    def test_parse_images_and_errors_together(self):
        status, data = self.post_json("/api/parse", {
            "text": f"{SHORT_NOTE} 还有 https://www.douyin.com/user/MS4wLjABAAAA 和 https://example.com/x"})
        self.assertEqual(data["found"], 2)
        self.assertEqual(data["items"][0]["type"], "images")
        self.assertEqual(data["items"][0]["images"],
                         [{"has_image": True, "live": False}, {"has_image": True, "live": True},
                          {"has_image": True, "live": False}])
        self.assertIn("主页", data["errors"][0]["message"])

    def test_parse_no_link(self):
        status, data = self.post_json("/api/parse", {"text": "随便一句话"})
        self.assertEqual((status, data["found"], data["items"]), (200, 0, []))

    def test_download_video(self):
        douyin.set_cookie("ttwid=abc")
        self.post_json("/api/parse", {"text": SHORT_VIDEO})
        status, headers, body = self.request("GET", f"/api/file?id={VIDEO_ID}&kind=video&dl=1")
        self.assertEqual(status, 200)
        self.assertEqual(body, VIDEO_BYTES)
        self.assertEqual(headers["Content-Type"], "video/mp4")
        self.assertEqual(headers["Content-Length"], str(len(VIDEO_BYTES)))
        disposition = headers["Content-Disposition"]
        self.assertTrue(disposition.startswith("attachment;"), disposition)
        self.assertIn("filename*=UTF-8''" + urllib.parse.quote("小明-周末去海边看日落 #旅行.mp4", safe=""), disposition)

    def test_cover_inline_and_music(self):
        douyin.set_cookie("ttwid=abc")
        status, headers, body = self.request("GET", f"/api/file?id={VIDEO_ID}&kind=cover")
        self.assertEqual((status, body), (200, JPEG_BYTES))
        self.assertTrue(headers["Content-Disposition"].startswith("inline;"))
        status, headers, body = self.request("GET", f"/api/file?id={VIDEO_ID}&kind=music&dl=1")
        self.assertEqual((status, body), (200, MP3_BYTES))
        self.assertIn(urllib.parse.quote("_音乐.mp3", safe=""), headers["Content-Disposition"])

    def test_cache_avoids_asking_douyin_again(self):
        self.post_json("/api/parse", {"text": SHORT_NOTE})
        before = len(self.fake.urls("get"))
        for i in range(3):
            self.request("GET", f"/api/file?id={NOTE_ID}&kind=image&i={i}")
        self.assertEqual(len(self.fake.urls("get")), before)

    def test_image_and_live(self):
        status, headers, body = self.request("GET", f"/api/file?id={NOTE_ID}&kind=image&i=1&dl=1")
        self.assertEqual((status, body, headers["Content-Type"]), (200, WEBP_BYTES, "image/webp"))
        self.assertIn(urllib.parse.quote("小红-今天的早餐_02.webp", safe=""), headers["Content-Disposition"])
        status, headers, body = self.request("GET", f"/api/file?id={NOTE_ID}&kind=live&i=1&dl=1")
        self.assertEqual((status, body), (200, LIVE_BYTES))

    def test_zip(self):
        status, headers, body = self.request("GET", f"/api/zip?id={NOTE_ID}")
        self.assertEqual((status, headers["Content-Type"]), (200, "application/zip"))
        with zipfile.ZipFile(io.BytesIO(body)) as zf:
            self.assertEqual(sorted(zf.namelist()), ["01.jpg", "02.webp", "02_实况.mp4", "03.jpg"])
            self.assertEqual(zf.read("02_实况.mp4"), LIVE_BYTES)

    def test_zip_of_video_refused(self):
        douyin.set_cookie("ttwid=abc")
        status, headers, body = self.request("GET", f"/api/zip?id={VIDEO_ID}")
        self.assertEqual(status, 502)
        self.assertIn("图文", body.decode("utf-8"))

    def test_bad_requests(self):
        for path in ("/api/file?id=abc&kind=video", f"/api/file?id={VIDEO_ID}&kind=passwd",
                     "/api/zip?id=../../etc"):
            self.assertEqual(self.request("GET", path)[0], 400, path)
        self.assertEqual(self.request("GET", f"/api/file?id={NOTE_ID}&kind=image&i=9")[0], 502)
        self.assertEqual(self.request("GET", "/nope")[0], 404)

    def test_download_failure_page(self):
        status, headers, body = self.request("GET", f"/api/file?id={UNKNOWN_ID}&kind=video&dl=1")
        self.assertEqual(status, 502)
        self.assertIn("Cookie", body.decode("utf-8"))

    def test_rejects_foreign_host_and_non_json(self):
        status, _, _ = self.request("GET", "/", headers={"Host": "evil.example:8765"})
        self.assertEqual(status, 403)
        status, _, _ = self.request("POST", "/api/settings", b"cookie=x",
                                    {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(status, 415)
        self.assertEqual(douyin.load_config(), {})
        for host in ("localhost:8765", "192.168.1.5:8765", "[::1]:8765", "mypc.local"):
            self.assertTrue(app._host_allowed(host), host)
        for host in ("evil.example", "127.0.0.1.evil.example", ""):
            self.assertFalse(app._host_allowed(host), host)


class HelpersTest(unittest.TestCase):
    def test_content_disposition(self):
        self.assertEqual(app.content_disposition("小明-看日落.mp4", True),
                         "attachment; filename=\"douyin.mp4\"; filename*=UTF-8''"
                         + urllib.parse.quote("小明-看日落.mp4", safe=""))
        self.assertTrue(app.content_disposition("abc 1.jpg", False).startswith('inline; filename="abc_1.jpg"'))

    def test_make_server_skips_busy_port(self):
        first = app.make_server("127.0.0.1", 0, app.Backend(FakeHttp()))
        try:
            port = first.server_address[1]
            second = app.make_server("127.0.0.1", port, app.Backend(FakeHttp()))
            self.assertNotEqual(second.server_address[1], port)
            second.server_close()
        finally:
            first.server_close()


if __name__ == "__main__":
    unittest.main()
