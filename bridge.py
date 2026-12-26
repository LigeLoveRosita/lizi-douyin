import json
import re
import sys
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener

PAGES = {"v.douyin.com", "www.douyin.com", "www.iesdouyin.com"}


def trusted(url, media=False):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    return (parsed.scheme == "https" and parsed.port in {None, 443}
            and not parsed.username and not parsed.password
            and (host in PAGES or (media and host.endswith((".douyinvod.com", ".douyin.com", ".bytecdn.cn")))))


class Redirect(HTTPRedirectHandler):
    def __init__(self, media):
        self.media = media

    def redirect_request(self, req, fp, code, msg, headers, url):
        if not trusted(url, self.media):
            raise ValueError("跳转到了不支持的域名")
        return super().redirect_request(req, fp, code, msg, headers, url)


def fetch(url, media=False):
    if not trusted(url, media):
        raise ValueError("链接域名不受支持")
    headers = {"Range": "bytes=0-31"} if media else {}
    return build_opener(Redirect(media)).open(Request(url, headers=headers), timeout=7)


class VideoLinks(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("property") in {"og:video", "og:video:url", "og:video:secure_url"}:
            self.links.append(attrs.get("content"))
        if tag in {"video", "source"}:
            self.links.append(attrs.get("src"))


def resolve(text):
    url = next((u for u in re.findall(r'https://[^\s<>"，。！？）]+', text) if trusted(u)), None)
    if not url:
        raise ValueError("请粘贴抖音作品链接或完整分享文案")
    with fetch(url) as page:
        final_url = page.geturl()
        parser = VideoLinks()
        parser.feed(page.read(2_000_000).decode("utf-8", errors="replace"))
    parsed = urlsplit(final_url)
    result = {"作品链接": urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", "")), "VRC播放链接": None}
    for candidate in list(dict.fromkeys(parser.links))[:3]:
        if not candidate:
            continue
        try:
            with fetch(urljoin(final_url, candidate), media=True) as response:
                start = response.read(32)
                if start[4:8] == b"ftyp":
                    result["VRC播放链接"] = response.geturl()
                    result["说明"] = "本机匿名请求已验证为 MP4。链接可能过期，VRChat 需允许不受信任的 URL，具体取决于播放器。"
                    return result
        except (OSError, ValueError):
            continue
    result["说明"] = "公开页面未提供可验证的匿名 MP4。可打开作品链接观看。"
    return result


TOOL = {"name": "douyin_to_vrc", "description": "从抖音分享文案提取作品链接，并检查能否用于 VRChat 播放。",
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}


def serve():
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        method = request.get("method")
        params = request.get("params", {})
        response = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "douyin-vrc", "version": "0.1.0"}}
        elif method == "tools/list":
            result = {"tools": [TOOL]}
        elif method == "tools/call" and params.get("name") == TOOL["name"]:
            try:
                payload = resolve(params["arguments"]["text"])
                result = {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}
            except (KeyError, OSError, ValueError, TypeError):
                result = {"isError": True, "content": [{"type": "text", "text": "没有读到公开视频页面，请检查分享链接或稍后重试。"}]}
        elif method == "ping":
            result = {}
        else:
            response["error"] = {"code": -32601, "message": "Method not found"}
            result = None
        if result is not None:
            response["result"] = result
        print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve()
