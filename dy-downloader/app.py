# -*- coding: utf-8 -*-
"""抖音下载器（网页界面版）。

运行后会在这台电脑上开一个小网站，并自动用浏览器打开：
  python app.py          只有这台电脑能用
  python app.py --lan    同一个 Wi-Fi 下的手机也能打开（启动时会显示手机该打开的网址）

只用 Python 标准库，不用装任何东西。
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import douyin  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
INDEX_FILE = os.path.join(HERE, "index.html")
DEFAULT_PORT = 8765
CACHE_SECONDS = 20 * 60   # 解析结果记 20 分钟，下载按钮直接用，不用再问抖音
MAX_LINKS = 20            # 一次最多解析这么多条
KINDS = ("video", "image", "live", "music", "cover")
_ID_RE = re.compile(r"\d{6,24}")


class Backend:
    """记住解析结果，并负责调用 douyin.py。

    网页上的下载按钮只带作品 id，真正的视频地址留在这里，浏览器拿不到，
    所以别人也没法借这个程序去下载任意网址的东西。"""

    def __init__(self, http: Optional[douyin.Http] = None):
        self.http = http or douyin.Http()
        self._cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def auth() -> Tuple[str, Optional[str]]:
        """用户保存的 Cookie，以及复制它的那个浏览器的 User-Agent（可能没有）。"""
        config = douyin.load_config()
        return config.get("cookie") or "", config.get("user_agent")

    def _remember(self, info: Dict[str, Any]) -> None:
        with self._lock:
            now = time.time()
            for key in [k for k, (t, _) in self._cache.items() if now - t > CACHE_SECONDS]:
                del self._cache[key]
            self._cache[info["id"]] = (now, info)

    def get(self, aweme_id: str) -> Dict[str, Any]:
        with self._lock:
            hit = self._cache.get(aweme_id)
        if hit and time.time() - hit[0] < CACHE_SECONDS:
            return hit[1]
        info = douyin.parse_id(aweme_id, self.http, *self.auth())
        self._remember(info)
        return info

    def parse_text(self, text: str) -> Dict[str, Any]:
        links = douyin.extract_links(text)
        items: List[Dict[str, Any]] = []
        errors: List[Dict[str, str]] = []
        need_cookie = False
        auth = self.auth()
        for link in links[:MAX_LINKS]:
            try:
                info = douyin.parse_link(link, self.http, *auth)
            except douyin.NeedCookie as e:
                need_cookie = True
                errors.append({"link": link, "message": str(e)})
            except douyin.DouyinError as e:
                errors.append({"link": link, "message": str(e)})
            except Exception as e:  # 程序自己的毛病，也别让整个页面挂掉
                errors.append({"link": link, "message": f"出了意外的错误：{e!r}"})
            else:
                self._remember(info)
                items.append(public_view(info, link))
        if len(links) > MAX_LINKS:
            errors.append({"link": "", "message": f"一次最多解析 {MAX_LINKS} 条，后面的 {len(links) - MAX_LINKS} 条请分批再贴。"})
        return {"found": len(links), "items": items, "errors": errors, "need_cookie": need_cookie}


def public_view(info: Dict[str, Any], link: str) -> Dict[str, Any]:
    """给网页看的信息：不含真实下载地址。"""
    return {
        "id": info["id"],
        "type": info["type"],
        "desc": info["desc"],
        "author": info["author"],
        "duration": info["duration"],
        "has_cover": bool(info["cover"]),
        "has_music": bool(info["music"]),
        "music_title": info["music_title"],
        "images": [{"has_image": bool(i["url"]), "live": bool(i["live"])} for i in info["images"]],
        "link": link,
    }


def pick_media(info: Dict[str, Any], kind: str, index: int) -> Tuple[List[str], str, str]:
    """返回（候选地址，默认扩展名，文件名后缀）。"""
    if kind == "video" and info["videos"]:
        return info["videos"], ".mp4", ""
    if kind == "cover" and info["cover"]:
        return [info["cover"]], ".jpg", "_封面"
    if kind == "music" and info["music"]:
        return [info["music"]], ".mp3", "_音乐"
    if kind in ("image", "live") and 0 <= index < len(info["images"]):
        image = info["images"][index]
        if kind == "image" and image["url"]:
            return [image["url"]], ".jpg", f"_{index + 1:02d}"
        if kind == "live" and image["live"]:
            return image["live"], ".mp4", f"_{index + 1:02d}_实况"
    raise douyin.DouyinError("这个作品里没有这个文件。")


def content_disposition(filename: str, attachment: bool) -> str:
    """文件名里有中文，按 RFC 6266 同时给一个英文的备用名。"""
    stem, ext = os.path.splitext(filename)
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("_.-")
    fallback = (stem if re.search(r"[A-Za-z0-9]", stem) else "douyin") + re.sub(r"[^A-Za-z0-9.]", "", ext)
    kind = "attachment" if attachment else "inline"
    return f"{kind}; filename=\"{fallback}\"; filename*=UTF-8''{urllib.parse.quote(filename, safe='')}"


def settings_view() -> Dict[str, Any]:
    cookie = douyin.load_config().get("cookie") or ""
    return {"cookie_set": bool(cookie), "cookie_items": len(douyin.cookie_names(cookie)),
            "warning": douyin.cookie_problem(cookie)}


def _host_allowed(host_header: str) -> bool:
    """只认 IP 地址、localhost 和 .local，防止别的网站借 DNS 重绑定来调用这个程序。"""
    host = (host_header or "").strip().lower()
    if host.startswith("["):
        name = host[1:host.find("]")] if "]" in host else ""
    else:
        name = host.split(":")[0]
    if name == "localhost" or name.endswith(".local"):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


_DISCONNECTED = (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)


class Handler(BaseHTTPRequestHandler):
    server_version = "dy-downloader/1.0"

    @property
    def backend(self) -> Backend:
        return self.server.backend  # type: ignore[attr-defined]

    def log_message(self, format: str, *args: Any) -> None:  # 默认每个请求都打一行，太吵
        pass

    # ---------- 路由

    def do_GET(self) -> None:
        if not self._check_host():
            return
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path in ("/", "/index.html"):
            self._send_index()
        elif url.path == "/api/file":
            self._send_media(query)
        elif url.path == "/api/zip":
            self._send_zip(query)
        elif url.path == "/api/settings":
            self._send_json(settings_view())
        elif url.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        else:
            self._send_text(404, "找不到这个页面。")

    def do_POST(self) -> None:
        if not self._check_host():
            return
        path = urllib.parse.urlsplit(self.path).path
        if path not in ("/api/parse", "/api/settings"):
            self._send_text(404, "找不到这个页面。")
            return
        body = self._read_json()
        if body is None:
            return
        if path == "/api/parse":
            self._send_json(self.backend.parse_text(str(body.get("text") or "")[:20000]))
        else:
            try:
                douyin.set_cookie(str(body.get("cookie") or ""))
            except douyin.DouyinError as e:  # 贴的不是 Cookie：告诉用户贴错了什么
                self._send_text(400, str(e))
                return
            self._send_json(settings_view())

    # ---------- 工具

    def _check_host(self) -> bool:
        if _host_allowed(self.headers.get("Host", "")):
            return True
        self._send_text(403, "为了安全，请用 IP 地址或 localhost 打开这个页面。")
        return False

    def _read_json(self) -> Optional[Dict[str, Any]]:
        # 只收 JSON：别的网站没法悄悄用表单往这里提交
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            self._send_text(415, "只接受 JSON。")
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 < length <= 256 * 1024:
            self._send_text(400, "内容太长或为空。")
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            data = None
        if not isinstance(data, dict):
            self._send_text(400, "数据格式不对。")
            return None
        return data

    def _send_bytes(self, status: int, body: bytes, content_type: str, extra: Optional[Dict[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except _DISCONNECTED:
            pass

    def _send_json(self, data: Any, status: int = 200) -> None:
        self._send_bytes(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                         "application/json; charset=utf-8")

    def _send_text(self, status: int, text: str) -> None:
        self._send_bytes(status, text.encode("utf-8"), "text/plain; charset=utf-8")

    def _send_index(self) -> None:
        try:
            with open(INDEX_FILE, "rb") as f:
                body = f.read()
        except OSError:
            self._send_text(500, "找不到 index.html，请确认它和 app.py 在同一个文件夹里。")
            return
        self._send_bytes(200, body, "text/html; charset=utf-8", {
            "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; "
                                       "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'",
            "Referrer-Policy": "no-referrer",
        })

    def _send_failure_page(self, message: str) -> None:
        """下载失败时浏览器会停在这一页，所以给一个能看懂的页面。"""
        page = (
            "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>下载失败</title><body style='font:16px/1.6 system-ui,sans-serif;max-width:560px;margin:40px auto;padding:0 16px'>"
            f"<h2>下载失败</h2><p>{_html_escape(message)}</p><p><a href='/'>返回</a></p>"
        )
        self._send_bytes(502, page.encode("utf-8"), "text/html; charset=utf-8")

    def _query_id(self, query: Dict[str, List[str]]) -> Optional[str]:
        aweme_id = (query.get("id") or [""])[0]
        return aweme_id if _ID_RE.fullmatch(aweme_id) else None

    # ---------- 下载

    def _send_media(self, query: Dict[str, List[str]]) -> None:
        aweme_id = self._query_id(query)
        kind = (query.get("kind") or [""])[0]
        try:
            index = int((query.get("i") or ["0"])[0])
        except ValueError:
            index = -1
        if not aweme_id or kind not in KINDS:
            self._send_text(400, "参数不对。")
            return
        attachment = (query.get("dl") or [""])[0] == "1"
        try:
            info = self.backend.get(aweme_id)
            urls, default_ext, suffix = pick_media(info, kind, index)
            resp = douyin.open_media(urls, self.backend.http)
        except douyin.DouyinError as e:
            self._send_failure_page(str(e))
            return
        with resp:
            content_type = resp.headers.get("Content-Type") or "application/octet-stream"
            filename = douyin.base_name(info) + suffix + douyin.guess_ext(content_type, default_ext)
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            length = resp.headers.get("Content-Length")
            if length and length.isdigit():
                self.send_header("Content-Length", length)
            self.send_header("Content-Disposition", content_disposition(filename, attachment))
            self.send_header("Cache-Control", "private, max-age=600")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "sandbox")
            self.end_headers()
            try:
                shutil.copyfileobj(resp, self.wfile, 64 * 1024)
            except _DISCONNECTED:
                pass  # 用户取消了下载
            except (urllib.error.URLError, OSError):
                self.close_connection = True  # 抖音那边断了：文件不完整，浏览器会显示下载失败

    def _send_zip(self, query: Dict[str, List[str]]) -> None:
        aweme_id = self._query_id(query)
        if not aweme_id:
            self._send_text(400, "参数不对。")
            return
        try:
            info = self.backend.get(aweme_id)
        except douyin.DouyinError as e:
            self._send_failure_page(str(e))
            return
        if info["type"] != "images":
            self._send_failure_page("只有图文作品可以打包下载。")
            return
        with tempfile.SpooledTemporaryFile(max_size=64 * 1024 * 1024) as spool:
            added = failed = 0
            with zipfile.ZipFile(spool, "w", zipfile.ZIP_STORED) as zf:
                for n, image in enumerate(info["images"], 1):
                    jobs = []
                    if image["url"]:
                        jobs.append(([image["url"]], f"{n:02d}", ".jpg"))
                    if image["live"]:
                        jobs.append((image["live"], f"{n:02d}_实况", ".mp4"))
                    for urls, name, default_ext in jobs:
                        try:
                            with douyin.open_media(urls, self.backend.http) as resp:
                                ext = douyin.guess_ext(resp.headers.get("Content-Type"), default_ext)
                                data = resp.read()
                        except (douyin.DouyinError, urllib.error.URLError, OSError):
                            failed += 1
                            continue
                        zf.writestr(name + ext, data)
                        added += 1
            if not added:
                self._send_failure_page("图片都没下载下来，地址可能过期了，请重新解析一次再试。")
                return
            size = spool.tell()
            spool.seek(0)
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Length", str(size))
            self.send_header("Content-Disposition", content_disposition(douyin.base_name(info) + ".zip", True))
            if failed:
                self.send_header("X-Failed-Files", str(failed))
            self.end_headers()
            try:
                shutil.copyfileobj(spool, self.wfile, 64 * 1024)
            except _DISCONNECTED:
                pass


def _html_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows 上 SO_REUSEADDR 会让两个程序抢同一个端口，所以只在别的系统上打开
    allow_reuse_address = os.name != "nt"

    def __init__(self, address: Tuple[str, int], backend: Backend):
        super().__init__(address, Handler)
        self.backend = backend


def make_server(host: str, port: int, backend: Backend) -> Server:
    """端口被占用（比如已经开着一个）就往后找一个空的。"""
    last: Optional[OSError] = None
    for candidate in range(port, port + 20):
        try:
            return Server((host, candidate), backend)
        except OSError as e:
            last = e
    raise SystemExit(f"端口 {port}～{port + 19} 都被占用了（{last}）。可以用 --port 换一个。")


def lan_ip() -> Optional[str]:
    """这台电脑在局域网里的 IP（不会真的发数据出去）。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.254.254.254", 1))
        ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None
    finally:
        s.close()


def main(argv: Optional[List[str]] = None) -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(description="抖音下载器（网页界面）")
    parser.add_argument("--lan", action="store_true", help="让同一个 Wi-Fi 下的手机也能打开")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"端口（默认 {DEFAULT_PORT}）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    args = parser.parse_args(argv)

    server = make_server("0.0.0.0" if args.lan else "127.0.0.1", args.port, Backend())
    port = server.server_address[1]
    local_url = f"http://127.0.0.1:{port}/"
    print("=" * 56)
    print("  抖音下载器已经启动")
    print(f"  电脑上用：浏览器打开 {local_url}")
    if args.lan:
        ip = lan_ip()
        if ip:
            print(f"  手机上用：手机连上和电脑同一个 Wi-Fi，用浏览器打开 http://{ip}:{port}/")
        else:
            print("  没找到这台电脑的局域网 IP，请确认电脑连着 Wi-Fi 或网线。")
        print("  （如果电脑弹出防火墙提示，请选「允许」，手机才能连上）")
    else:
        print("  想在手机上用：关掉这个窗口，改用「手机也能用」的那个启动文件。")
    print("  用完直接关掉这个窗口就行（或者按 Ctrl+C）。")
    print("=" * 56)
    if not args.no_browser:
        threading.Timer(0.6, webbrowser.open, args=(local_url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已退出。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
