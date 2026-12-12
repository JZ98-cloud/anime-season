# -*- coding: utf-8 -*-
"""测试用的假网络和假数据：测试不连抖音，按抖音返回的格式造数据。"""
from __future__ import annotations

import email.message
import io
import json
import os
import sys
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import douyin  # noqa: E402

VIDEO_ID = "7300000000000000001"
NOTE_ID = "7300000000000000002"
SHORT_VIDEO = "https://v.douyin.com/iAbCdEf1/"
SHORT_NOTE = "https://v.douyin.com/iAbCdEf2/"


def _headers(values):
    msg = email.message.Message()
    for key, value in (values or {}).items():
        msg[key] = value
    return msg


class FakeStream(io.BytesIO):
    """像 urllib 打开的响应：有 status、headers、geturl()。"""

    def __init__(self, url, content_type, body):
        super().__init__(body)
        self.status = 200
        self.url = url
        self.headers = _headers({"Content-Type": content_type, "Content-Length": str(len(body))})

    def geturl(self):
        return self.url


class FakeHttp:
    """pages：网址（或网址前缀）→ (状态码, 响应头, 内容)，给 get() 用；
    files：网址 → (Content-Type, 内容)、状态码、或者根据请求头返回这两者之一的函数，给 open() 用。"""

    def __init__(self, pages=None, files=None):
        self.pages = dict(pages or {})
        self.files = dict(files or {})
        self.calls = []

    def get(self, url, headers=None, follow_redirects=True, max_bytes=None):
        self.calls.append(("get", url, dict(headers or {})))
        for key in sorted(self.pages, key=len, reverse=True):
            if url == key or url.startswith(key):
                status, hdrs, body = self.pages[key]
                if isinstance(body, str):
                    body = body.encode("utf-8")
                return douyin.Response(status, _headers(hdrs), body, url)
        return douyin.Response(404, _headers({}), b"", url)

    def open(self, url, headers=None):
        self.calls.append(("open", url, dict(headers or {})))
        spec = self.files.get(url)
        if callable(spec):
            spec = spec(headers or {})
        if spec is None:
            raise urllib.error.URLError("没有这个地址")
        if isinstance(spec, int):
            raise urllib.error.HTTPError(url, spec, "error", _headers({}), io.BytesIO(b""))
        content_type, body = spec
        return FakeStream(url, content_type, body)

    def urls(self, method):
        return [url for m, url, _ in self.calls if m == method]


def video_item(aweme_id=VIDEO_ID):
    return {
        "aweme_id": aweme_id,
        "desc": "周末去海边看日落 #旅行",
        "author": {"nickname": "小明", "uid": "1"},
        "music": {
            "title": "海浪声",
            "play_url": {"uri": "https://sf3-cdn.douyinstatic.com/obj/music/1.mp3",
                         "url_list": ["https://sf3-cdn.douyinstatic.com/obj/music/1.mp3"]},
        },
        "video": {
            "duration": 15300,
            "cover": {"url_list": ["https://p3-sign.douyinpic.com/cover.jpeg?x=1"]},
            "origin_cover": {"url_list": ["https://p3-sign.douyinpic.com/origin_cover.jpeg?x=1"]},
            "play_addr": {
                "uri": "v0200fg10000abc",
                "url_list": ["https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200fg10000abc&ratio=720p&line=0"],
            },
            "download_addr": {"url_list": ["https://aweme.snssdk.com/aweme/v1/playwm/?video_id=v0200fg10000abc&watermark=1"]},
            "bit_rate": [
                {"gear_name": "normal_1080_0", "bit_rate": 2000000, "is_h265": 1, "format": "mp4",
                 "play_addr": {"width": 1080, "height": 1920, "url_list": ["https://v26-web.douyinvod.com/h265_1080.mp4"]}},
                {"gear_name": "normal_720_0", "bit_rate": 1200000, "is_h265": 0, "format": "mp4",
                 "play_addr": {"width": 720, "height": 1280, "url_list": [
                     "https://v26-web.douyinvod.com/h264_720.mp4", "https://v3-web.douyinvod.com/h264_720.mp4"]}},
                {"gear_name": "normal_1080_0", "bit_rate": 2500000, "is_h265": 0, "format": "mp4",
                 "play_addr": {"width": 1080, "height": 1920, "url_list": ["https://v26-web.douyinvod.com/h264_1080.mp4"]}},
                {"gear_name": "adapt_dash", "bit_rate": 9, "format": "dash",
                 "play_addr": {"url_list": ["https://v26-web.douyinvod.com/dash.mpd"]}},
            ],
        },
    }


def note_item(aweme_id=NOTE_ID):
    return {
        "aweme_id": aweme_id,
        "desc": "今天的早餐",
        "author": {"nickname": "小红"},
        "images": [
            {"url_list": ["https://p3-sign.douyinpic.com/img1~tplv-dy-aweme-images:q75.webp?x=1",
                          "https://p3-sign.douyinpic.com/img1~tplv-dy-aweme-images:q75.jpeg?x=1"],
             "download_url_list": ["https://p3-sign.douyinpic.com/img1_wm.jpeg"]},
            {"url_list": ["https://p3-sign.douyinpic.com/img2~tplv-dy-aweme-images:q75.webp?x=2"],
             "video": {"play_addr": {"url_list": ["https://v26-web.douyinvod.com/live2.mp4"]}}},
            {"url_list": [], "download_url_list": ["https://p3-sign.douyinpic.com/img3_wm.jpeg"]},
        ],
        "video": {"duration": 9000,
                  "play_addr": {"uri": "slideshow", "url_list": ["https://aweme.snssdk.com/aweme/v1/playwm/?video_id=slideshow"]}},
        "music": {"title": "早餐歌", "play_url": {"url_list": ["https://sf3-cdn.douyinstatic.com/obj/music/2.mp3"]}},
    }


def _page(router_data):
    # 和抖音一样：JSON 里的 / 写成 /，后面紧跟 </script>
    data = json.dumps(router_data, ensure_ascii=False).replace("/", "\\u002F")
    return f"<!doctype html><html><body><div id=root></div><script>window._ROUTER_DATA = {data}</script></body></html>"


def shell_page(aweme_id=VIDEO_ID):
    """现在（2026 年下半年）分享页返回的样子：只有页面框架，没有作品数据。"""
    return _page({"loaderData": {"video_layout": None, "video_(id)/page": {
        "isSpider": False, "renderInSSR": 1, "itemId": aweme_id, "lastPath": aweme_id}}, "errors": None})


def old_share_page(items, filter_list=None):
    """以前分享页返回的样子：作品数据在 videoInfoRes.item_list 里。"""
    return _page({"loaderData": {"video_layout": None, "video_(id)/page": {
        "videoInfoRes": {"item_list": items, "filter_list": filter_list or [], "status_code": 0}}}})


def share_url(aweme_id, kind="video"):
    return douyin.SHARE_PAGE.format(kind=kind, id=aweme_id)


def redirect(location):
    return (302, {"Location": location}, b"")


def api_json(data, status=200):
    return (status, {"Content-Type": "application/json"}, json.dumps(data, ensure_ascii=False))


VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"v" * 5000
LIVE_BYTES = b"\x00\x00\x00\x18ftypmp42" + b"l" * 800
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"j" * 300
WEBP_BYTES = b"RIFF\x00\x00\x00\x00WEBPVP8 " + b"w" * 300
MP3_BYTES = b"ID3" + b"m" * 400


def standard_files():
    """作品里各个文件的假下载结果。"""
    return {
        "https://v26-web.douyinvod.com/h264_1080.mp4": ("video/mp4", VIDEO_BYTES),
        "https://p3-sign.douyinpic.com/origin_cover.jpeg?x=1": ("image/jpeg", JPEG_BYTES),
        "https://sf3-cdn.douyinstatic.com/obj/music/1.mp3": ("audio/mpeg", MP3_BYTES),
        "https://sf3-cdn.douyinstatic.com/obj/music/2.mp3": ("audio/mpeg", MP3_BYTES),
        "https://p3-sign.douyinpic.com/img1~tplv-dy-aweme-images:q75.jpeg?x=1": ("image/jpeg", JPEG_BYTES),
        "https://p3-sign.douyinpic.com/img2~tplv-dy-aweme-images:q75.webp?x=2": ("image/webp", WEBP_BYTES),
        "https://v26-web.douyinvod.com/live2.mp4": ("video/mp4", LIVE_BYTES),
        "https://p3-sign.douyinpic.com/img3_wm.jpeg": ("image/jpeg", JPEG_BYTES),
    }
