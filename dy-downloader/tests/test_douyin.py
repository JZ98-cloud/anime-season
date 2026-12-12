# -*- coding: utf-8 -*-
"""douyin.py 的测试。运行：在 dy-downloader 文件夹里执行 python -m unittest discover -s tests"""
from __future__ import annotations

import contextlib
import io
import json
import os
import stat
import tempfile
import unittest
from unittest import mock

from fakes import (JPEG_BYTES, LIVE_BYTES, NOTE_ID, SHORT_NOTE, SHORT_VIDEO, VIDEO_BYTES, VIDEO_ID, WEBP_BYTES,
                   FakeHttp, api_json, note_item, old_share_page, redirect, shell_page, share_url,
                   standard_files, video_item)

import douyin


class ExtractLinksTest(unittest.TestCase):
    def test_share_text(self):
        text = "7.94 复制打开抖音，看看【小明的作品】周末去海边看日落 # 旅行 https://v.douyin.com/iRNBho5m/ a@A.go 01/02 wSl:/"
        self.assertEqual(douyin.extract_links(text), ["https://v.douyin.com/iRNBho5m/"])

    def test_link_glued_to_chinese(self):
        text = "https://v.douyin.com/iRNBho5m/复制此链接，打开Dou音搜索，直接观看视频！"
        self.assertEqual(douyin.extract_links(text), ["https://v.douyin.com/iRNBho5m/"])

    def test_many_links_dedup_and_ignore_others(self):
        text = (f"看看 https://www.douyin.com/video/{VIDEO_ID} 和 https://example.com/x "
                "还有 https://v.douyin.com/abc123/ https://v.douyin.com/abc123/")
        self.assertEqual(douyin.extract_links(text),
                         [f"https://www.douyin.com/video/{VIDEO_ID}", "https://v.douyin.com/abc123/"])

    def test_trailing_punctuation(self):
        self.assertEqual(douyin.extract_links("(https://v.douyin.com/abc123/)."), ["https://v.douyin.com/abc123/"])
        self.assertEqual(douyin.extract_links("https://v.douyin.com/abc123/，好看"), ["https://v.douyin.com/abc123/"])

    def test_missing_scheme(self):
        self.assertEqual(douyin.extract_links("v.douyin.com/abc123/ 复制此链接"), ["https://v.douyin.com/abc123/"])

    def test_lookalike_domains_ignored(self):
        self.assertEqual(douyin.extract_links("https://douyin.com.evil.example/video/1 https://notdouyin.com/a"), [])
        self.assertEqual(douyin.extract_links(""), [])
        self.assertEqual(douyin.extract_links(None), [])


class FindIdTest(unittest.TestCase):
    def test_formats(self):
        cases = {
            f"https://www.douyin.com/video/{VIDEO_ID}": VIDEO_ID,
            f"https://www.iesdouyin.com/share/video/{VIDEO_ID}/?region=CN&mid=7299999999999999999": VIDEO_ID,
            f"https://www.douyin.com/note/{NOTE_ID}": NOTE_ID,
            f"https://www.iesdouyin.com/share/slides/{NOTE_ID}/": NOTE_ID,
            f"https://www.douyin.com/discover?modal_id={VIDEO_ID}": VIDEO_ID,
            f"https://www.douyin.com/user/MS4wLjABAAAA?from_tab_name=main&modal_id={VIDEO_ID}": VIDEO_ID,
        }
        for url, expected in cases.items():
            self.assertEqual(douyin.find_aweme_id(url), expected, url)

    def test_no_id(self):
        for url in ("https://v.douyin.com/abc123/",
                    "https://www.iesdouyin.com/share/user/MS4wLjABAAAA?mid=7299999999999999999",
                    "https://www.douyin.com/"):
            self.assertIsNone(douyin.find_aweme_id(url), url)


class ResolveTest(unittest.TestCase):
    def test_short_link_stops_at_first_url_with_id(self):
        target = f"https://www.iesdouyin.com/share/video/{VIDEO_ID}/?region=CN&mid=7299999999999999999"
        http = FakeHttp({SHORT_VIDEO: redirect(target)})
        self.assertEqual(douyin.resolve_aweme_id(SHORT_VIDEO, http), VIDEO_ID)
        self.assertEqual(http.urls("get"), [SHORT_VIDEO])  # 不用去下载分享页

    def test_relative_and_chained_redirects(self):
        http = FakeHttp({
            SHORT_VIDEO: redirect("/hop"),
            "https://v.douyin.com/hop": redirect(f"https://www.douyin.com/note/{NOTE_ID}"),
        })
        self.assertEqual(douyin.resolve_aweme_id(SHORT_VIDEO, http), NOTE_ID)

    def test_user_profile(self):
        http = FakeHttp({SHORT_VIDEO: redirect("https://www.iesdouyin.com/share/user/MS4wLjABAAAA?u_code=1")})
        with self.assertRaisesRegex(douyin.DouyinError, "主页"):
            douyin.resolve_aweme_id(SHORT_VIDEO, http)

    def test_live(self):
        with self.assertRaisesRegex(douyin.DouyinError, "直播"):
            douyin.resolve_aweme_id("https://live.douyin.com/123456", FakeHttp())

    def test_expired(self):
        with self.assertRaisesRegex(douyin.DouyinError, "失效"):
            douyin.resolve_aweme_id(SHORT_VIDEO, FakeHttp({SHORT_VIDEO: (404, {}, b"")}))

    def test_redirect_away_from_douyin(self):
        http = FakeHttp({SHORT_VIDEO: redirect("http://192.168.1.1/admin")})
        with self.assertRaisesRegex(douyin.DouyinError, "别的网站"):
            douyin.resolve_aweme_id(SHORT_VIDEO, http)
        self.assertEqual(http.urls("get"), [SHORT_VIDEO])  # 没有去请求那个网址


class FetchItemTest(unittest.TestCase):
    def test_old_share_page_needs_no_cookie(self):
        http = FakeHttp({share_url(VIDEO_ID): (200, {}, old_share_page([video_item()]))})
        self.assertEqual(douyin.fetch_item(VIDEO_ID, http)["desc"], "周末去海边看日落 #旅行")

    def test_old_share_page_note_on_second_try(self):
        http = FakeHttp({
            share_url(NOTE_ID): (200, {}, old_share_page([])),
            share_url(NOTE_ID, "note"): (200, {}, old_share_page([note_item()])),
        })
        self.assertEqual(douyin.fetch_item(NOTE_ID, http)["aweme_id"], NOTE_ID)

    def test_old_share_page_deleted(self):
        page = old_share_page([], [{"aweme_id": VIDEO_ID, "filter_reason": "status_deleted", "detail_msg": "x"}])
        with self.assertRaisesRegex(douyin.DouyinError, "删除"):
            douyin.fetch_item(VIDEO_ID, FakeHttp({share_url(VIDEO_ID): (200, {}, page)}))

    def test_shell_page_without_cookie(self):
        http = FakeHttp({share_url(VIDEO_ID): (200, {}, shell_page())})
        with self.assertRaises(douyin.NeedCookie):
            douyin.fetch_item(VIDEO_ID, http)
        self.assertEqual(http.urls("get"), [share_url(VIDEO_ID)])  # 只有框架时不再试 note 页

    def test_shell_page_with_cookie_uses_web_api(self):
        http = FakeHttp({
            share_url(VIDEO_ID): (200, {}, shell_page()),
            douyin.DETAIL_API: api_json({"status_code": 0, "aweme_detail": video_item()}),
        })
        item = douyin.fetch_item(VIDEO_ID, http, cookie="Cookie: ttwid=abc; UIFID=def")
        self.assertEqual(item["aweme_id"], VIDEO_ID)
        method, url, headers = http.calls[-1]
        self.assertTrue(url.startswith(douyin.DETAIL_API + "?aweme_id=" + VIDEO_ID))
        self.assertEqual(headers["Cookie"], "ttwid=abc; UIFID=def")
        self.assertEqual(headers["User-Agent"], douyin.DESKTOP_UA)

    def test_web_api_blocked_without_uifid(self):
        # 2026-12 实测：只带 ttwid 时抖音的原样回复
        http = FakeHttp({
            share_url(VIDEO_ID): (200, {}, shell_page()),
            douyin.DETAIL_API: (403, {}, b"Blocked by ArgusSecurityPlugin Uifid Not Found"),
        })
        with self.assertRaisesRegex(douyin.NeedCookie, "缺少 UIFID"):
            douyin.fetch_item(VIDEO_ID, http, cookie="ttwid=abc")

    def test_web_api_blocked_other_reason(self):
        http = FakeHttp({share_url(VIDEO_ID): (200, {}, shell_page()), douyin.DETAIL_API: (403, {}, b"Forbidden")})
        with self.assertRaisesRegex(douyin.NeedCookie, "过期"):
            douyin.fetch_item(VIDEO_ID, http, cookie="ttwid=abc; UIFID=x")

    def test_web_api_empty_body(self):
        http = FakeHttp({share_url(VIDEO_ID): (200, {}, shell_page()), douyin.DETAIL_API: (200, {}, b"")})
        with self.assertRaises(douyin.NeedCookie):
            douyin.fetch_item(VIDEO_ID, http, cookie="ttwid=abc")

    def test_web_api_deleted(self):
        http = FakeHttp({
            share_url(VIDEO_ID): (200, {}, shell_page()),
            douyin.DETAIL_API: api_json({"status_code": 0, "aweme_detail": None,
                                         "filter_detail": {"filter_reason": "status_self_see"}}),
        })
        with self.assertRaisesRegex(douyin.DouyinError, "仅自己可见"):
            douyin.fetch_item(VIDEO_ID, http, cookie="ttwid=abc")


class NormalizeTest(unittest.TestCase):
    def test_video(self):
        info = douyin.normalize(video_item())
        self.assertEqual(info["type"], "video")
        self.assertEqual(info["author"], "小明")
        self.assertEqual(info["duration"], 15)
        self.assertEqual(info["cover"], "https://p3-sign.douyinpic.com/origin_cover.jpeg?x=1")
        self.assertEqual(info["music"], "https://sf3-cdn.douyinstatic.com/obj/music/1.mp3")
        self.assertEqual(info["videos"], [
            # H.264 按清晰度从高到低，然后才是 H.265，dash 不要
            "https://v26-web.douyinvod.com/h264_1080.mp4",
            "https://v26-web.douyinvod.com/h264_720.mp4",
            "https://v3-web.douyinvod.com/h264_720.mp4",
            "https://v26-web.douyinvod.com/h265_1080.mp4",
            # 播放地址：playwm 换成 play
            "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200fg10000abc&ratio=720p&line=0",
            "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200fg10000abc&ratio=1080p&line=0",
            # 最后才是带水印的
            "https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200fg10000abc&watermark=1",
        ])
        self.assertEqual(info["images"], [])

    def test_share_page_style_video(self):
        item = video_item()
        del item["video"]["bit_rate"], item["video"]["download_addr"]
        self.assertEqual(douyin.normalize(item)["videos"][0],
                         "https://aweme.snssdk.com/aweme/v1/play/?video_id=v0200fg10000abc&ratio=720p&line=0")

    def test_images(self):
        info = douyin.normalize(note_item())
        self.assertEqual(info["type"], "images")
        self.assertEqual(info["duration"], 0)
        self.assertEqual(info["videos"], [])
        self.assertEqual(info["images"], [
            {"url": "https://p3-sign.douyinpic.com/img1~tplv-dy-aweme-images:q75.jpeg?x=1", "live": []},
            {"url": "https://p3-sign.douyinpic.com/img2~tplv-dy-aweme-images:q75.webp?x=2",
             "live": ["https://v26-web.douyinvod.com/live2.mp4"]},
            {"url": "https://p3-sign.douyinpic.com/img3_wm.jpeg", "live": []},
        ])
        self.assertEqual(info["cover"], info["images"][0]["url"])

    def test_messy_item(self):
        info = douyin.normalize({"aweme_id": 7, "desc": None, "author": None, "video": {"duration": "x"},
                                 "images": [None, {"url_list": ["ftp://nope"]}], "music": "?"})
        self.assertEqual((info["id"], info["type"], info["desc"], info["videos"]), ("7", "video", "", []))

    def test_parse_id_without_video(self):
        http = FakeHttp({share_url(VIDEO_ID): (200, {}, old_share_page([{"aweme_id": VIDEO_ID, "video": {}}]))})
        with self.assertRaisesRegex(douyin.DouyinError, "没有可以下载的视频"):
            douyin.parse_id(VIDEO_ID, http)


class NamesTest(unittest.TestCase):
    def test_safe_name(self):
        self.assertEqual(douyin.safe_name('a/b\\c:d*e?"f"<g>|h\n\ti'), "a b c d e f g h i")
        self.assertEqual(douyin.safe_name("  ..hi..  "), "hi")
        self.assertEqual(douyin.safe_name("x" * 100, 10), "x" * 10)
        self.assertEqual(douyin.safe_name("con"), "_con")

    def test_base_name(self):
        self.assertEqual(douyin.base_name({"desc": "看日落", "author": "小明", "id": "1"}), "小明-看日落")
        self.assertEqual(douyin.base_name({"desc": "看日落", "author": "", "id": "1"}), "看日落")
        self.assertEqual(douyin.base_name({"desc": "///", "author": "", "id": "1"}), "douyin_1")

    def test_guess_ext(self):
        self.assertEqual(douyin.guess_ext("image/webp", ".jpg"), ".webp")
        self.assertEqual(douyin.guess_ext("video/mp4; charset=x", ".bin"), ".mp4")
        self.assertEqual(douyin.guess_ext("application/octet-stream", ".mp4"), ".mp4")
        self.assertEqual(douyin.guess_ext(None, ".mp3"), ".mp3")


class CookieTest(unittest.TestCase):
    def test_clean(self):
        self.assertEqual(douyin.clean_cookie("Cookie: a=1; b=2\n"), "a=1; b=2")
        self.assertEqual(douyin.clean_cookie(json.dumps([{"name": "a", "value": "1"}, {"name": "b", "value": "2"}])),
                         "a=1; b=2")
        netscape = "# Netscape HTTP Cookie File\n.douyin.com\tTRUE\t/\tTRUE\t0\tttwid\tabc\n.douyin.com\tTRUE\t/\tFALSE\t0\tUIFID\tdef\n"
        self.assertEqual(douyin.clean_cookie(netscape), "ttwid=abc; UIFID=def")
        self.assertEqual(douyin.clean_cookie("a=中文1"), "a=1")
        self.assertEqual(douyin.clean_cookie("   "), "")
        self.assertEqual(douyin.clean_cookie(None), "")

    def test_names_and_problem(self):
        self.assertEqual(douyin.cookie_names("ttwid=a=b; UIFID=c;  odin_tt=d"), ["ttwid", "UIFID", "odin_tt"])
        self.assertIsNone(douyin.cookie_problem("ttwid=a; UIFID=c"))
        self.assertIsNone(douyin.cookie_problem(""))
        self.assertIn("UIFID", douyin.cookie_problem("ttwid=a; UIFID_TEMP=c"))

    def test_config_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(douyin, "CONFIG_PATH", os.path.join(tmp, "c.json")):
            self.assertEqual(douyin.load_config(), {})
            self.assertEqual(douyin.set_cookie("Cookie: ttwid=abc"), "ttwid=abc")
            self.assertEqual(douyin.load_config(), {"cookie": "ttwid=abc"})
            if os.name == "posix":
                self.assertEqual(stat.S_IMODE(os.stat(douyin.CONFIG_PATH).st_mode), 0o600)
            douyin.set_cookie("")
            self.assertEqual(douyin.load_config(), {})


class OpenMediaTest(unittest.TestCase):
    def test_retries_without_referer_on_403(self):
        url = "https://v26-web.douyinvod.com/a.mp4"
        http = FakeHttp(files={url: lambda h: 403 if "Referer" in h else ("video/mp4", VIDEO_BYTES)})
        with douyin.open_media([url], http) as resp:
            self.assertEqual(resp.read(), VIDEO_BYTES)
        self.assertEqual(len(http.urls("open")), 2)

    def test_skips_html_and_errors(self):
        good = "https://v3-web.douyinvod.com/c.mp4"
        http = FakeHttp(files={"https://a/1": ("text/html", b"<html>"), "https://a/2": 404, good: ("video/mp4", VIDEO_BYTES)})
        with douyin.open_media(["https://a/1", "https://a/2", "https://a/missing", good], http) as resp:
            self.assertEqual(resp.geturl(), good)

    def test_all_fail(self):
        with self.assertRaisesRegex(douyin.DouyinError, "下载失败"):
            douyin.open_media(["https://a/1"], FakeHttp(files={"https://a/1": 500}))


class DownloadTest(unittest.TestCase):
    def test_video_and_music(self):
        http = FakeHttp(files=standard_files())
        calls = []
        with tempfile.TemporaryDirectory() as tmp:
            info = douyin.normalize(video_item())
            paths = douyin.download_info(info, tmp, http, music=True, progress=lambda *a: calls.append(a))
            self.assertEqual([os.path.basename(p) for p in paths], ["小明-周末去海边看日落 #旅行.mp4",
                                                                    "小明-周末去海边看日落 #旅行_音乐.mp3"])
            with open(paths[0], "rb") as f:
                self.assertEqual(f.read(), VIDEO_BYTES)
            again = douyin.download_info(info, tmp, http)
            self.assertEqual(os.path.basename(again[0]), "小明-周末去海边看日落 #旅行 (2).mp4")
            self.assertEqual(sorted(os.listdir(tmp)), sorted(os.path.basename(p) for p in paths + again))
        self.assertTrue(calls[-1][2])

    def test_images(self):
        http = FakeHttp(files=standard_files())
        with tempfile.TemporaryDirectory() as tmp:
            paths = douyin.download_info(douyin.normalize(note_item()), tmp, http)
            folder = os.path.join(tmp, "小红-今天的早餐")
            self.assertEqual(sorted(os.listdir(folder)), ["01.jpg", "02.webp", "02_实况.mp4", "03.jpg"])
            self.assertEqual(len(paths), 4)
            with open(os.path.join(folder, "02.webp"), "rb") as f:
                self.assertEqual(f.read(), WEBP_BYTES)
            with open(os.path.join(folder, "02_实况.mp4"), "rb") as f:
                self.assertEqual(f.read(), LIVE_BYTES)

    def test_broken_download_leaves_no_file(self):
        class Broken(io.BytesIO):
            status = 200
            headers = {"Content-Type": "video/mp4"}

            def read(self, n=-1):
                raise ConnectionResetError("断了")

        http = FakeHttp()
        http.open = lambda url, headers=None: Broken()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(douyin.DouyinError, "断了"):
                douyin.save(["https://x/1.mp4"], os.path.join(tmp, "a"), http, ".mp4")
            self.assertEqual(os.listdir(tmp), [])


class CliTest(unittest.TestCase):
    def run_cli(self, http, *args):
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(douyin, "CONFIG_PATH", os.path.join(tmp, "c.json")), \
                mock.patch.object(douyin, "Http", lambda: http), contextlib.redirect_stdout(out):
            code = douyin.main(list(args) + ["-o", os.path.join(tmp, "dl")])
            files = sorted(os.listdir(os.path.join(tmp, "dl"))) if os.path.isdir(os.path.join(tmp, "dl")) else []
        return code, out.getvalue(), files

    def test_download(self):
        http = FakeHttp({share_url(VIDEO_ID): (200, {}, old_share_page([video_item()]))}, standard_files())
        code, out, files = self.run_cli(http, f"看看 https://www.douyin.com/video/{VIDEO_ID} 好看")
        self.assertEqual(code, 0, out)
        self.assertEqual(files, ["小明-周末去海边看日落 #旅行.mp4"])
        self.assertIn("已保存", out)

    def test_need_cookie(self):
        http = FakeHttp({SHORT_NOTE: redirect(f"https://www.iesdouyin.com/share/note/{NOTE_ID}/"),
                         share_url(NOTE_ID): (200, {}, shell_page(NOTE_ID))})
        code, out, files = self.run_cli(http, SHORT_NOTE)
        self.assertEqual(code, 1)
        self.assertIn("--cookie", out)
        self.assertEqual(files, [])

    def test_save_cookie_only(self):
        code, out, files = self.run_cli(FakeHttp(), "--cookie", "Cookie: ttwid=abc")
        self.assertEqual(code, 0)
        self.assertIn("Cookie 已保存", out)
        self.assertIn("UIFID", out)

    def test_no_link(self):
        code, out, _ = self.run_cli(FakeHttp(), "没有链接的文字")
        self.assertEqual(code, 1)
        self.assertIn("没有找到抖音链接", out)


if __name__ == "__main__":
    unittest.main()
