# -*- coding: utf-8 -*-
"""抖音作品解析与下载（只用 Python 标准库，Python 3.8 及以上都能跑）。

两种用法：
  1. 给 app.py（网页界面）调用；
  2. 直接在命令行用：
       python douyin.py "从抖音复制来的分享内容"
       python douyin.py "链接1 链接2" -o 下载目录 --music

作品数据从哪里拿（抖音经常改，所以按顺序试）：
  1. 作品分享页 www.iesdouyin.com/share/video/<作品id>/ 里内嵌的 window._ROUTER_DATA。
     不需要 Cookie。但现在（2026 年下半年）抖音已经不往这里放作品数据，只剩页面框架，
     多半会落到第 2 步；留着它是为了抖音哪天改回来时不用 Cookie 也能用。
  2. 抖音网页版接口 www.douyin.com/aweme/v1/web/aweme/detail/。
     要带上你自己浏览器里的抖音 Cookie（网页界面的「设置」里填，或者命令行用 --cookie）。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36"
)
REFERER = "https://www.douyin.com/"
TIMEOUT = 20

SHARE_PAGE = "https://www.iesdouyin.com/share/{kind}/{id}/"
DETAIL_API = "https://www.douyin.com/aweme/v1/web/aweme/detail/"

# 只有这些域名下的链接才会被当成抖音链接去请求，别的网址一律不碰。
LINK_HOSTS = ("douyin.com", "iesdouyin.com", "amemv.com")

# Cookie 等设置保存在这里（只在这台电脑上）。
CONFIG_PATH = os.path.join(os.path.expanduser("~"), ".dy-downloader.json")


class DouyinError(Exception):
    """可以直接给用户看的错误，消息是中文。"""


class NeedCookie(DouyinError):
    """抖音不给匿名访问，需要用户自己的 Cookie。"""


# ---------------------------------------------------------------- 网络请求

class Response:
    def __init__(self, status: int, headers: Any, body: bytes, url: str):
        self.status = status
        self.headers = headers
        self.body = body
        self.url = url

    @property
    def text(self) -> str:
        return self.body.decode("utf-8", "replace")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: D401
        return None  # 不自动跳转，让调用方自己看 Location


def _reason(exc: BaseException) -> str:
    reason = getattr(exc, "reason", None) or exc
    return str(reason) or exc.__class__.__name__


class Http:
    """对 urllib 的一层薄封装。测试时换成假的，就不用真的连抖音。"""

    def __init__(self, timeout: float = TIMEOUT):
        self.timeout = timeout
        self._follow = urllib.request.build_opener()
        self._nofollow = urllib.request.build_opener(_NoRedirect)

    def get(self, url: str, headers: Optional[Dict[str, str]] = None,
            follow_redirects: bool = True, max_bytes: Optional[int] = 8 * 1024 * 1024) -> Response:
        opener = self._follow if follow_redirects else self._nofollow
        req = urllib.request.Request(url, headers=headers or {})
        try:
            with opener.open(req, timeout=self.timeout) as resp:
                return Response(resp.status, resp.headers, resp.read(max_bytes), resp.geturl())
        except urllib.error.HTTPError as e:  # 4xx/5xx，以及不跟随跳转时的 3xx
            try:
                body = e.read(max_bytes) or b""
            except Exception:
                body = b""
            return Response(e.code, e.headers, body, url)
        except (urllib.error.URLError, OSError) as e:
            raise DouyinError(f"连不上抖音（{_reason(e)}），请检查网络后再试。") from e

    def open(self, url: str, headers: Optional[Dict[str, str]] = None):
        """打开一个下载流（会跟随跳转），调用方负责 close()。出错时抛 urllib 的原始异常。"""
        req = urllib.request.Request(url, headers=headers or {})
        return self._follow.open(req, timeout=self.timeout)


# ---------------------------------------------------------------- 找链接、找作品 id

_STOP = "\\s\"'<>\u3000-\u303f\u4e00-\u9fff\uff00-\uffef"  # 空白、引号、中文和全角标点
_URL_RE = re.compile(r"https?://[^" + _STOP + r"]+", re.I)
_BARE_RE = re.compile(
    r"(?<![\w.])(?:v\.douyin\.com|(?:www\.|m\.)?(?:ies)?douyin\.com)/[^" + _STOP + r"]+", re.I)
_TRAILING = ".,;:!?)]}>'\"`"


def is_douyin_host(host: Optional[str]) -> bool:
    host = (host or "").lower().rstrip(".")
    return any(host == h or host.endswith("." + h) for h in LINK_HOSTS)


def _host(url: str) -> str:
    try:
        return urllib.parse.urlsplit(url).hostname or ""
    except ValueError:
        return ""


def extract_links(text: str) -> List[str]:
    """从一段文字（抖音的分享口令、聊天记录等）里找出所有抖音链接，去重、保持顺序。"""
    text = text or ""
    found: List[str] = []

    def add(url: str) -> None:
        url = url.rstrip(_TRAILING)
        if is_douyin_host(_host(url)) and url not in found:
            found.append(url)

    for m in _URL_RE.finditer(text):
        add(m.group(0))
    if not found:  # 有人会漏掉 https://
        for m in _BARE_RE.finditer(text):
            add("https://" + m.group(0))
    return found


_ID_IN_PATH = re.compile(r"/(?:video|note|slides|gallery|lvdetail)/(\d{6,24})(?:/|$)")
_ID_IN_QUERY = re.compile(r"(?:^|&)(?:modal_id|aweme_id|item_id|item_ids|vid|group_id)=(\d{6,24})(?:&|$)")
_ID_LOOSE = re.compile(r"(?<!\d)(\d{19})(?!\d)")
_ID_IN_HTML = (
    re.compile(r'"itemId"\s*:\s*"(\d{6,24})"'),
    re.compile(r'"aweme_id"\s*:\s*"(\d{6,24})"'),
    re.compile(r"/(?:share/)?(?:video|note|slides)/(\d{6,24})"),
)

_NOT_A_WORK = (
    (re.compile(r"^/(?:share/)?user/"), "这是用户主页的链接。请打开具体的某个作品，再点「分享 → 复制链接」。"),
    (re.compile(r"^/(?:share/)?(?:live|webcast)/|^/follow/live"), "这是直播间的链接，直播没法下载。"),
    (re.compile(r"^/(?:share/)?music/"), "这是音乐页面的链接，请复制具体作品的链接。"),
    (re.compile(r"^/(?:share/)?(?:challenge|hashtag)/"), "这是话题页面的链接，请复制具体作品的链接。"),
)


def find_aweme_id(url: str) -> Optional[str]:
    """从作品网址里取出作品 id（一串数字）；取不到就返回 None。"""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    m = _ID_IN_PATH.search(parts.path) or _ID_IN_QUERY.search(parts.query)
    if not m:
        m = _ID_LOOSE.search(parts.path)
    return m.group(1) if m else None


def _not_a_work(url: str) -> Optional[str]:
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if (parts.hostname or "").lower().startswith("live."):
        return "这是直播间的链接，直播没法下载。"
    for pattern, message in _NOT_A_WORK:
        if pattern.search(parts.path):
            return message
    return None


def resolve_aweme_id(link: str, http: Http) -> str:
    """把分享链接（包括 v.douyin.com 短链接）变成作品 id。只会请求抖音自己的域名。"""
    url = link
    for _ in range(8):
        aweme_id = find_aweme_id(url)
        if aweme_id:
            return aweme_id
        problem = _not_a_work(url)
        if problem:
            raise DouyinError(problem)
        if not is_douyin_host(_host(url)):
            raise DouyinError("这个链接跳转到了别的网站，看起来不是抖音作品。")
        r = http.get(url, {"User-Agent": MOBILE_UA}, follow_redirects=False, max_bytes=1024 * 1024)
        location = r.headers.get("Location") if r.status in (301, 302, 303, 307, 308) else None
        if location:
            url = urllib.parse.urljoin(url, location)
            continue
        if r.status == 200 and _host(url).lower() == "v.douyin.com":
            for pattern in _ID_IN_HTML:
                m = pattern.search(r.text)
                if m:
                    return m.group(1)
        if r.status == 404:
            raise DouyinError("这个链接已经失效了，请在抖音里重新复制一次。")
        break
    raise DouyinError("这个链接不是视频或图文作品，或者已经失效了。")


# ---------------------------------------------------------------- 拿作品数据

def _walk(obj: Any, depth: int = 0) -> Iterator[Dict[str, Any]]:
    if depth > 14:
        return
    if isinstance(obj, dict):
        yield obj
        for value in obj.values():
            yield from _walk(value, depth + 1)
    elif isinstance(obj, list):
        for value in obj:
            yield from _walk(value, depth + 1)


_ROUTER_RE = re.compile(r"window\._ROUTER_DATA\s*=\s*")


def extract_router_data(html: str) -> Optional[Any]:
    """取出分享页里 window._ROUTER_DATA = {...} 的 JSON；没有就返回 None。"""
    m = _ROUTER_RE.search(html or "")
    if not m:
        return None
    try:
        data, _ = json.JSONDecoder().raw_decode(html, m.end())
    except ValueError:
        return None
    return data


def find_item(data: Any, aweme_id: str) -> Optional[Dict[str, Any]]:
    """在一大坨 JSON 里找到这个作品本身（有 aweme_id，并且有 video 或 images）。"""
    for d in _walk(data):
        if str(d.get("aweme_id", "")) == aweme_id and ("video" in d or "images" in d):
            return d
    return None


def find_filter_reason(data: Any) -> Tuple[Optional[str], Optional[str]]:
    """作品看不了时，抖音会给出原因（filter_list / filter_detail）。"""
    for d in _walk(data):
        for key in ("filter_list", "filter_detail"):
            value = d.get(key)
            for entry in value if isinstance(value, list) else [value]:
                if isinstance(entry, dict) and (entry.get("filter_reason") or entry.get("detail_msg")):
                    return entry.get("filter_reason"), entry.get("detail_msg")
    return None, None


_FILTER_TEXT = {
    "status_deleted": "这个作品已经被删除了，没法下载。",
    "status_self_see": "这个作品被作者设成了仅自己可见，没法下载。",
    "status_friend_see": "这个作品只对作者的朋友可见，没法下载。",
    "status_reviewing": "这个作品还在审核中，暂时没法下载。",
}


def explain_filter(reason: Optional[str], message: Optional[str] = None) -> str:
    if reason in _FILTER_TEXT:
        return _FILTER_TEXT[reason]
    if message:
        return message.strip()
    return f"这个作品现在看不了（{reason}），可能被删除或设为私密了。"


def _from_share_page(aweme_id: str, http: Http) -> Optional[Dict[str, Any]]:
    for kind in ("video", "note"):
        r = http.get(SHARE_PAGE.format(kind=kind, id=aweme_id),
                     {"User-Agent": MOBILE_UA, "Referer": REFERER})
        if r.status != 200:
            return None
        data = extract_router_data(r.text)
        if data is None:
            return None
        item = find_item(data, aweme_id)
        if item:
            return item
        reason, message = find_filter_reason(data)
        if reason or message:
            raise DouyinError(explain_filter(reason, message))
        if not any("item_list" in d for d in _walk(data)):
            return None  # 只有页面框架、没有作品数据：换一种页面也一样，不用再试
    return None


def _from_web_api(aweme_id: str, http: Http, cookie: str, user_agent: Optional[str] = None) -> Dict[str, Any]:
    query = urllib.parse.urlencode({
        "aweme_id": aweme_id,
        "device_platform": "webapp",
        "aid": "6383",
        "channel": "channel_pc_web",
    })
    headers = {
        "User-Agent": user_agent or DESKTOP_UA,  # 尽量用复制 Cookie 的那个浏览器自己的 User-Agent
        "Referer": f"https://www.douyin.com/video/{aweme_id}",
        "Accept": "application/json, text/plain, */*",
        "Cookie": cookie,
    }
    uifid = _cookie_value(cookie, "UIFID")
    if uifid:
        # 抖音的报错是「Uifid Not Found」，不确定它查的是 Cookie 还是请求头，所以两处都带上
        headers["uifid"] = uifid
    r = http.get(f"{DETAIL_API}?{query}", headers)
    body = r.text.strip()
    if r.status in (401, 403) or not body.startswith("{"):
        # 实测：Cookie 里没有 UIFID 时，抖音回 403「Blocked by ArgusSecurityPlugin Uifid Not Found」
        if "uifid" in body.lower():
            raise NeedCookie("抖音说 Cookie 里缺少 UIFID 这一项。请登录抖音网页版后，"
                             "按「设置」里的步骤重新复制完整的 Cookie。")
        raise NeedCookie("抖音拒绝了这次请求：填的 Cookie 可能过期了，或者复制得不完整。"
                         "请按「设置」里的步骤重新复制一份。")
    try:
        data = json.loads(body)
    except ValueError:
        raise DouyinError("抖音返回的数据看不懂，可能是接口又改了。") from None
    detail = data.get("aweme_detail")
    if isinstance(detail, dict) and detail:
        return detail
    reason, message = find_filter_reason(data)
    if reason or message:
        raise DouyinError(explain_filter(reason, message))
    raise DouyinError(f"抖音没有返回这个作品的数据（status_code={data.get('status_code')}），"
                      "可能作品不存在。")


def fetch_item(aweme_id: str, http: Http, cookie: Optional[str] = None,
               user_agent: Optional[str] = None) -> Dict[str, Any]:
    """拿到作品的原始数据（抖音自己的 JSON 格式）。"""
    item = _from_share_page(aweme_id, http)
    if item is not None:
        return item
    cookie = clean_cookie(cookie)
    if not cookie:
        raise NeedCookie("抖音现在不让匿名直接拿作品数据了。请在「设置」里填一次你自己的抖音 Cookie，"
                         "然后重新解析（只需要填一次）。")
    return _from_web_api(aweme_id, http, cookie, user_agent)


# ---------------------------------------------------------------- 整理成好用的格式

def _urls(addr: Any) -> List[str]:
    if not isinstance(addr, dict):
        return []
    urls = [u for u in addr.get("url_list") or [] if isinstance(u, str) and u.startswith(("https://", "http://"))]
    uri = addr.get("uri")
    if not urls and isinstance(uri, str) and uri.startswith(("https://", "http://")):
        urls.append(uri)
    return urls


def _first_url(addr: Any) -> Optional[str]:
    urls = _urls(addr)
    return urls[0] if urls else None


def video_urls(video: Dict[str, Any]) -> List[str]:
    """一个视频所有可用的下载地址，好的排前面：
    先是各清晰度的直链（H.264 优先，因为 Windows 自带播放器放不了 H.265），
    再是播放地址（playwm 换成 play 就是无水印），最后才是带水印的下载地址。"""
    out: List[str] = []

    def add(url: Optional[str]) -> None:
        if url and url not in out:
            out.append(url)

    rates = [b for b in video.get("bit_rate") or []
             if isinstance(b, dict) and isinstance(b.get("play_addr"), dict)
             and (b.get("format") or "mp4") == "mp4"]

    def rank(b: Dict[str, Any]) -> Tuple[bool, int, int]:
        addr = b["play_addr"]
        hevc = bool(b.get("is_h265") or b.get("is_bytevc1"))
        pixels = int(addr.get("width") or 0) * int(addr.get("height") or 0)
        return hevc, -pixels, -int(b.get("bit_rate") or 0)

    for b in sorted(rates, key=rank):
        for url in _urls(b["play_addr"]):
            add(url)

    for key in ("play_addr_h264", "play_addr", "play_addr_265"):
        addr = video.get(key)
        for url in _urls(addr):
            add(url.replace("/playwm/", "/play/"))
        uri = addr.get("uri") if isinstance(addr, dict) else None
        if isinstance(uri, str) and uri and not uri.startswith("http") and key != "play_addr_265":
            add("https://aweme.snssdk.com/aweme/v1/play/?" + urllib.parse.urlencode(
                {"video_id": uri, "ratio": "1080p", "line": "0"}))

    for url in _urls(video.get("download_addr")):
        add(url)
    return out


def _pick_image_url(image: Dict[str, Any]) -> Optional[str]:
    urls = [u for u in image.get("url_list") or [] if isinstance(u, str) and u.startswith(("https://", "http://"))]
    for url in urls:  # 优先 jpeg，哪里都能打开
        if urllib.parse.urlsplit(url).path.lower().endswith((".jpeg", ".jpg")):
            return url
    if urls:
        return urls[0]
    fallback = [u for u in image.get("download_url_list") or [] if isinstance(u, str) and u.startswith("http")]
    return fallback[0] if fallback else None


def normalize(item: Dict[str, Any]) -> Dict[str, Any]:
    """把抖音的原始数据整理成：类型、标题、作者、视频地址、图片、音乐、封面。"""
    video = item.get("video") if isinstance(item.get("video"), dict) else {}
    images = []
    for raw in item.get("images") or []:
        if not isinstance(raw, dict):
            continue
        url = _pick_image_url(raw)
        live = video_urls(raw["video"]) if isinstance(raw.get("video"), dict) else []
        if url or live:
            images.append({"url": url, "live": live})
    kind = "images" if images else "video"
    music = item.get("music") if isinstance(item.get("music"), dict) else {}
    author = item.get("author") if isinstance(item.get("author"), dict) else {}
    duration_ms = video.get("duration") or item.get("duration") or 0
    try:
        duration = round(float(duration_ms) / 1000) if kind == "video" else 0
    except (TypeError, ValueError):
        duration = 0
    return {
        "id": str(item.get("aweme_id") or ""),
        "type": kind,
        "desc": str(item.get("desc") or item.get("preview_title") or "").strip(),
        "author": str(author.get("nickname") or "").strip(),
        "duration": duration,
        "cover": (_first_url(video.get("origin_cover")) or _first_url(video.get("cover"))
                  or (images[0]["url"] if images else None)),
        "videos": video_urls(video) if kind == "video" else [],
        "images": images,
        "music": _first_url(music.get("play_url")),
        "music_title": str(music.get("title") or "").strip(),
    }


def parse_id(aweme_id: str, http: Http, cookie: Optional[str] = None,
             user_agent: Optional[str] = None) -> Dict[str, Any]:
    info = normalize(fetch_item(aweme_id, http, cookie, user_agent))
    info["id"] = info["id"] or aweme_id
    if info["type"] == "video" and not info["videos"]:
        raise DouyinError("找到了这个作品，但里面没有可以下载的视频地址。")
    return info


def parse_link(link: str, http: Http, cookie: Optional[str] = None,
               user_agent: Optional[str] = None) -> Dict[str, Any]:
    """分享链接 → 整理好的作品信息。"""
    return parse_id(resolve_aweme_id(link, http), http, cookie, user_agent)


# ---------------------------------------------------------------- 文件名和下载

_BAD_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)}


def safe_name(text: str, limit: int = 60) -> str:
    """去掉文件名里不允许的字符，太长就截断。"""
    text = re.sub(r"\s+", " ", _BAD_CHARS.sub(" ", text or "")).strip(" .")
    if len(text) > limit:
        text = text[:limit].rstrip(" .")
    if text.upper() in _RESERVED:
        text = "_" + text
    return text


def base_name(info: Dict[str, Any]) -> str:
    """下载文件的名字：作者-标题；都没有就用作品 id。"""
    desc = safe_name(info.get("desc") or "", 50)
    author = safe_name(info.get("author") or "", 20)
    name = f"{author}-{desc}" if desc and author else (desc or author)
    return name or f"douyin_{info.get('id') or 'unknown'}"


_EXT_BY_TYPE = {
    "video/mp4": ".mp4", "video/quicktime": ".mov",
    "image/jpeg": ".jpg", "image/jpg": ".jpg", "image/webp": ".webp", "image/png": ".png",
    "image/heic": ".heic", "image/avif": ".avif", "image/gif": ".gif",
    "audio/mpeg": ".mp3", "audio/mp3": ".mp3", "audio/mp4": ".m4a", "audio/x-m4a": ".m4a", "audio/aac": ".aac",
}


def guess_ext(content_type: Optional[str], default: str) -> str:
    return _EXT_BY_TYPE.get((content_type or "").split(";")[0].strip().lower(), default)


_MEDIA_HEADERS = ({"User-Agent": MOBILE_UA, "Referer": REFERER}, {"User-Agent": MOBILE_UA})


def open_media(urls: List[str], http: Http):
    """按顺序试这些地址，返回第一个能下载的响应（调用方负责 close）。"""
    last = "没有可用的地址"
    for url in urls:
        for headers in _MEDIA_HEADERS:  # 有的地址带 Referer 会被拒，不带就行
            try:
                resp = http.open(url, dict(headers))
            except urllib.error.HTTPError as e:
                last = f"HTTP {e.code}"
                e.close()
                if e.code == 403:
                    continue
                break
            except (urllib.error.URLError, OSError) as e:
                last = _reason(e)
                break
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if ctype.startswith("text/") or "json" in ctype or resp.headers.get("Content-Length") == "0":
                resp.close()
                last = f"返回的不是文件（{ctype or '空内容'}）"
                break
            return resp
    raise DouyinError(f"文件下载失败（{last}）。地址可能过期了，请重新解析一次再试。")


Progress = Callable[[int, int, bool], None]


def _unique(path: str) -> str:
    stem, ext = os.path.splitext(path)
    n = 2
    while os.path.exists(path):
        path = f"{stem} ({n}){ext}"
        n += 1
    return path


def save(urls: List[str], path_no_ext: str, http: Http, default_ext: str,
         progress: Optional[Progress] = None) -> str:
    """下载到本地文件，返回保存的路径。先写 .part，下完再改名，中断了也不会留下坏文件。"""
    resp = open_media(urls, http)
    with resp:
        path = _unique(path_no_ext + guess_ext(resp.headers.get("Content-Type"), default_ext))
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        part = path + ".part"
        try:
            with open(part, "wb") as f:
                while True:
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total, False)
        except (urllib.error.URLError, OSError) as e:
            try:
                os.remove(part)
            except OSError:
                pass
            raise DouyinError(f"下载到一半断了（{_reason(e)}），请再试一次。") from e
        os.replace(part, path)
    if progress:
        progress(done, total, True)
    return path


def download_info(info: Dict[str, Any], out_dir: str, http: Http, music: bool = False,
                  progress: Optional[Progress] = None) -> List[str]:
    """把一个作品下载到 out_dir：视频存成一个文件，图文存进一个文件夹。"""
    os.makedirs(out_dir, exist_ok=True)
    base = base_name(info)
    saved = []
    if info["type"] == "video":
        saved.append(save(info["videos"], os.path.join(out_dir, base), http, ".mp4", progress))
    else:
        folder = _unique(os.path.join(out_dir, base))
        os.makedirs(folder)
        for n, image in enumerate(info["images"], 1):
            if image["url"]:
                saved.append(save([image["url"]], os.path.join(folder, f"{n:02d}"), http, ".jpg", progress))
            if image["live"]:
                saved.append(save(image["live"], os.path.join(folder, f"{n:02d}_实况"), http, ".mp4", progress))
    if music and info["music"]:
        saved.append(save([info["music"]], os.path.join(out_dir, base + "_音乐"), http, ".mp3", progress))
    return saved


# ---------------------------------------------------------------- Cookie 和设置

_COOKIE_NAME = re.compile(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+")
_PS_COOKIE = re.compile(r'System\.Net\.Cookie\(\s*"((?:[^"`]|`.)*)"\s*,\s*"((?:[^"`]|`.)*)"')
_PS_AGENT = re.compile(r'\.UserAgent\s*=\s*"((?:[^"`]|`.)*)"')
_CURL_ARG = re.compile(r"""(?:^|\s)(-b|--cookie|-H|--header|-A|--user-agent)\s+"""
                       r"""(?:(\$?)'((?:[^'\\]|\\.)*)'|"((?:[^"\\]|\\.)*)")""")


def _header_value(text: str, name: str) -> Optional[str]:
    """在一段请求标头里找某一项。认得「名字: 值」，也认得开发者工具里名字和值分成两行的样子，
    还有 Node.js fetch 里的 "名字": "值"。"""
    n = re.escape(name)
    m = (re.search(rf'"{n}"\s*:\s*"((?:[^"\\]|\\.)*)"', text, re.I)
         or re.search(rf"^[ \t]*{n}[ \t]*:[ \t]*(\S.*)$", text, re.I | re.M)
         or re.search(rf"^[ \t]*{n}[ \t]*:?[ \t]*\r?\n[ \t]*(\S.*)$", text, re.I | re.M))
    return m.group(1).replace('\\"', '"').strip() if m else None


def _from_curl(text: str) -> Tuple[Optional[str], Optional[str]]:
    """开发者工具「以 cURL 格式复制」的内容 → (Cookie, User-Agent)。bash 和 Windows cmd 两种写法都认。"""
    if '^"' in text:  # cmd 写法：特殊字符前面加 ^，行尾的 ^ 是续行；去掉 ^ 后就和双引号写法一样了
        text = re.sub(r"\^\r?\n", " ", text)
        text = re.sub(r"\^(.)", r"\1", text, flags=re.S)
    text = re.sub(r"\\\r?\n", " ", text)  # bash 写法的续行
    cookie = agent = None
    for m in _CURL_ARG.finditer(text):
        flag, dollar, single, double = m.groups()
        if double is not None:
            value = re.sub(r"\\(.)", r"\1", double)
        else:
            value = re.sub(r"\\(.)", r"\1", single) if dollar else single
        if flag in ("-b", "--cookie"):
            cookie = value
        elif flag in ("-A", "--user-agent"):
            agent = value
        else:
            name, _, rest = value.partition(":")
            if name.strip().lower() == "cookie":
                cookie = rest.strip()
            elif name.strip().lower() == "user-agent":
                agent = rest.strip()
    return cookie, agent


def _latin1(text: str) -> str:
    # HTTP 头只能放 latin-1 字符；Cookie 和 User-Agent 本来也都是英文
    return " ".join(text.split()).encode("latin-1", "ignore").decode("latin-1")


def read_cookie_input(raw: Optional[str]) -> Tuple[str, Optional[str]]:
    """把用户粘贴的内容整理成 (Cookie, 浏览器的 User-Agent)。认得这些格式：
    直接复制的 Cookie 值、一整段请求标头、开发者工具里「以 cURL 格式复制」（bash 或 cmd）、
    「以 PowerShell 格式复制」、「以 Node.js fetch 格式复制」、Cookie 插件导出的 JSON、cookies.txt。"""
    text = (raw or "").strip()
    if not text:
        return "", None
    cookie: Optional[str] = None
    agent: Optional[str] = None
    pairs: List[str] = []
    if text.startswith("["):
        try:
            for c in json.loads(text):
                if isinstance(c, dict) and c.get("name"):
                    pairs.append(f"{c['name']}={c.get('value', '')}")
        except (ValueError, TypeError):
            pass
    elif "System.Net.Cookie(" in text:
        def unescape(value: str) -> str:
            return re.sub(r"`(.)", r"\1", value)
        pairs = [f"{unescape(n)}={unescape(v)}" for n, v in _PS_COOKIE.findall(text)]
        m = _PS_AGENT.search(text)
        agent = unescape(m.group(1)) if m else None
    elif "\t" in text:
        for line in text.splitlines():
            fields = line.split("\t")
            if len(fields) >= 7 and not line.startswith("#"):
                pairs.append(f"{fields[5]}={fields[6].strip()}")
    if pairs:
        cookie = "; ".join(pairs)
    elif re.match(r"curl(?:\.exe)?\s", text, re.I):
        cookie, agent = _from_curl(text)
    else:
        cookie = _header_value(text, "cookie")
        agent = _header_value(text, "user-agent")
        if cookie is None and "\n" not in text and not re.match(r"(?:await\s+)?fetch\(", text):
            cookie = text  # 一行字、又没写「cookie:」：当成直接复制的 Cookie 值
    return _latin1(cookie or "").strip(" ;"), (_latin1(agent) or None) if agent else None


def clean_cookie(cookie: Optional[str]) -> str:
    """只要整理后的 Cookie 部分。"""
    return read_cookie_input(cookie)[0]


def cookie_names(cookie: Optional[str]) -> List[str]:
    names = []
    for part in (cookie or "").split(";"):
        name, sep, _ = part.partition("=")
        if sep and _COOKIE_NAME.fullmatch(name.strip()):
            names.append(name.strip())
    return names


def _cookie_value(cookie: str, name: str) -> Optional[str]:
    for part in cookie.split(";"):
        key, sep, value = part.partition("=")
        if sep and key.strip() == name:
            return value.strip()
    return None


def cookie_problem(cookie: Optional[str]) -> Optional[str]:
    """粗查一下 Cookie 缺不缺抖音要的项；没发现问题就返回 None。"""
    if cookie and "UIFID" not in cookie_names(cookie):
        return ("这份 Cookie 里没有 UIFID 这一项，抖音很可能会拒绝。"
                "如果解析时提示缺少 UIFID，请登录抖音网页版后重新复制一次。")
    return None


_HOW_TO_COPY = ("请在开发者工具「网络」列表最上面那一行上点右键，选「复制」→「以 cURL 格式复制」，"
                "再把复制到的内容整段粘贴过来。")


def not_a_cookie_message(raw: Optional[str]) -> str:
    """用户粘贴的东西不像 Cookie 时，告诉他贴错了什么。"""
    text = (raw or "").strip()
    if re.fullmatch(r"\d{6,}", text):
        return "你粘贴的是一串数字，那是这一行的名字（也就是视频编号），不是 Cookie。" + _HOW_TO_COPY
    if re.match(r"(?:await\s+)?fetch\(", text):
        return "「以 fetch 格式复制」的内容里不带 Cookie。请改选「以 cURL 格式复制」，再把复制到的内容整段粘贴过来。"
    if re.match(r"https?://\S+$", text, re.I):
        return "你粘贴的是网址，不是 Cookie。" + _HOW_TO_COPY
    return "这看起来不是 Cookie（Cookie 是一长串「名字=值」，比如 ttwid=…; UIFID=…）。" + _HOW_TO_COPY


def load_config() -> Dict[str, Any]:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_config(data: Dict[str, Any]) -> None:
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(tmp, 0o600)  # Cookie 只给自己看
    except OSError:
        pass
    os.replace(tmp, CONFIG_PATH)


def set_cookie(raw: Optional[str]) -> str:
    """保存用户粘贴的 Cookie（传空就是删除），返回整理后的 Cookie。看不出是 Cookie 时抛 DouyinError。
    如果粘贴的内容里有浏览器的 User-Agent（比如 cURL 格式），也一起记下，请求时和 Cookie 配套使用。"""
    data = load_config()
    if not (raw or "").strip():
        data.pop("cookie", None)
        data.pop("user_agent", None)
        save_config(data)
        return ""
    cookie, agent = read_cookie_input(raw)
    if not cookie_names(cookie):
        raise DouyinError(not_a_cookie_message(raw))
    data["cookie"] = cookie
    if agent:
        data["user_agent"] = agent
    else:
        data.pop("user_agent", None)
    save_config(data)
    return cookie


# ---------------------------------------------------------------- 命令行

def _print_progress(done: int, total: int, finished: bool) -> None:
    mb = done / 1048576
    if total:
        line = f"  下载中 {done * 100 // total:3d}%  {mb:.1f}/{total / 1048576:.1f} MB"
    else:
        line = f"  下载中 {mb:.1f} MB"
    print("\r" + line + ("\n" if finished else ""), end="", flush=True)


def main(argv: Optional[List[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="douyin.py", description="下载抖音视频和图文（命令行版）。")
    parser.add_argument("text", nargs="*", help="从抖音复制的分享内容或链接，可以一次给多个；不填就等你粘贴")
    parser.add_argument("-o", "--out", default="downloads", help="保存到哪个文件夹（默认 downloads）")
    parser.add_argument("--music", action="store_true", help="顺便下载背景音乐")
    parser.add_argument("--cookie", help="你自己的抖音 Cookie（也可以是「以 cURL 格式复制」的整段内容）。会保存下来，以后不用再填")
    args = parser.parse_args(argv)

    if args.cookie is not None:
        try:
            saved = set_cookie(args.cookie)
        except DouyinError as e:
            print(f"Cookie 没有保存：{e}")
            return 1
        print("Cookie 已保存。" if saved else "Cookie 已删除。")
        if cookie_problem(saved):
            print("注意：" + cookie_problem(saved))
    text = " ".join(args.text)
    if not text:
        if args.cookie is not None:
            return 0
        print("把抖音的分享内容粘贴到这里，然后按回车：")
        text = sys.stdin.readline()
    links = extract_links(text)
    if not links:
        print("没有找到抖音链接。在抖音里点「分享 → 复制链接」，再把复制到的整段内容粘贴进来。")
        return 1

    http = Http()
    config = load_config()
    cookie, user_agent = config.get("cookie"), config.get("user_agent")
    failed = 0
    for link in links:
        print(f"\n解析：{link}")
        try:
            info = parse_link(link, http, cookie, user_agent)
            kind = "视频" if info["type"] == "video" else f"图文（{len(info['images'])} 张）"
            print(f"  {kind}：{info['desc'] or '（没有标题）'}  @{info['author'] or '未知作者'}")
            for path in download_info(info, args.out, http, music=args.music, progress=_print_progress):
                print(f"  已保存：{path}")
        except NeedCookie as e:
            failed += 1
            print(f"  失败：{e}")
            print('  命令行里这样填 Cookie：python douyin.py --cookie "你的Cookie" "分享内容"')
        except DouyinError as e:
            failed += 1
            print(f"  失败：{e}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
