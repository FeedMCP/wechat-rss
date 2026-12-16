#!/usr/bin/env python3
"""
wechat_rss.py — 微信公众号免扫码转标准 RSS 2.0 / OPML 工具与轻量本地 RSS 服务（基于 FeedMCP）
免微信读书扫码、免公众号后台、免 Cookie 失效、零第三方依赖，支持全文输出、本地缓存防重复扣费、
OPML 一键导入（Follow / Reeder / NetNewsWire / FreshRSS / Miniflux）以及 GitHub Pages 定时托管。
"""

from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import http.server
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

DEFAULT_BASE_URL = "https://api.feedmcp.com"
VERSION = "0.1.0"
PRICES = {
    "wechat.accounts.search": 0.03,
    "wechat_mp.accounts.articles.list": 0.03,
    "wechat_mp.articles.get": 0.03,
}

_ILLEGAL_XML_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x84\x86-\x9f]")
_GH_ID_RE = re.compile(r"^gh_[0-9a-zA-Z]+$")


def _ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _clean_xml(value: Any) -> str:
    return _ILLEGAL_XML_RE.sub("", str(value or ""))


def _cdata(text: str) -> str:
    safe = _clean_xml(text).replace("]]>", "]]]]><![CDATA[>")
    return f"<![CDATA[{safe}]]>"


def slugify(name: str) -> str:
    s = re.sub(r"[^\w\u4e00-\u9fff-]+", "-", (name or "").strip()).strip("-").lower()
    return s or "wechat-feed"


def format_rfc2822(value: str | int | float | None) -> str:
    if value is None or value == "":
        return email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        return email.utils.format_datetime(dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc))
    s = str(value).strip()
    if s.isdigit():
        return format_rfc2822(int(s))
    try:
        parsed = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return email.utils.format_datetime(parsed)
    except Exception:
        return email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))


def text_to_html(text: str) -> str:
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text or "") if p.strip()]
    if not paragraphs:
        return ""
    return "\n".join(f"<p>{xml_escape(p).replace(chr(10), '<br/>')}</p>" for p in paragraphs)


def build_rss_xml(
    *,
    account_name: str,
    account_id: str,
    account_desc: str,
    feed_url: str | None,
    articles: list[dict[str, Any]],
) -> str:
    now_str = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    title = _clean_xml(account_name or account_id)
    desc = _clean_xml(account_desc or f"微信公众号「{title}」RSS 订阅源（由 FeedMCP wechat-rss 自动生成）")
    home_link = f"https://mp.weixin.qq.com/"

    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/" xmlns:atom="http://www.w3.org/2005/Atom">',
        "  <channel>",
        f"    <title>{xml_escape(title)}</title>",
        f"    <link>{xml_escape(home_link)}</link>",
        f"    <description>{xml_escape(desc)}</description>",
        "    <language>zh-CN</language>",
        f"    <lastBuildDate>{now_str}</lastBuildDate>",
        f"    <generator>FeedMCP wechat-rss/{VERSION} (https://github.com/FeedMCP/wechat-rss)</generator>",
    ]
    if feed_url:
        lines.append(f'    <atom:link href="{xml_escape(feed_url)}" rel="self" type="application/rss+xml"/>')

    for art in articles:
        a_title = _clean_xml(art.get("title") or "无标题文章")
        a_link = _clean_xml(art.get("url") or "")
        a_guid = _clean_xml(art.get("url") or art.get("id") or a_title)
        a_author = _clean_xml((art.get("author") or {}).get("name") or art.get("account_name") or title)
        a_pub = format_rfc2822(art.get("created_at") or art.get("published_at"))
        summary = _clean_xml(art.get("summary") or art.get("digest") or (art.get("text") or "")[:240])
        full_text = art.get("full_text") or art.get("text") or ""
        cover = _clean_xml(art.get("cover_url") or art.get("cover") or "")

        lines.append("    <item>")
        lines.append(f"      <title>{xml_escape(a_title)}</title>")
        if a_link:
            lines.append(f"      <link>{xml_escape(a_link)}</link>")
        is_permalink = "true" if a_guid.startswith("http") else "false"
        lines.append(f'      <guid isPermaLink="{is_permalink}">{xml_escape(a_guid)}</guid>')
        lines.append(f"      <pubDate>{a_pub}</pubDate>")
        lines.append(f"      <author>{xml_escape(a_author)}</author>")
        lines.append(f"      <description>{_cdata(summary or a_title)}</description>")
        if full_text:
            html_body = (f'<p><img src="{xml_escape(cover)}" alt=""/></p>\n' if cover else "") + text_to_html(full_text)
            lines.append(f"      <content:encoded>{_cdata(html_body)}</content:encoded>")
        lines.append("    </item>")

    lines.extend(["  </channel>", "</rss>"])
    return "\n".join(lines) + "\n"


def build_opml_xml(feeds: list[dict[str, str]], title: str = "微信公众号 RSS 订阅列表 (FeedMCP)") -> str:
    now_str = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<opml version="2.0">',
        "  <head>",
        f"    <title>{xml_escape(_clean_xml(title))}</title>",
        f"    <dateCreated>{now_str}</dateCreated>",
        "  </head>",
        "  <body>",
        '    <outline text="微信公众号" title="微信公众号">',
    ]
    for f in feeds:
        t = xml_escape(_clean_xml(f["title"]))
        u = xml_escape(_clean_xml(f["xml_url"]))
        lines.append(f'      <outline type="rss" text="{t}" title="{t}" xmlUrl="{u}"/>')
    lines.extend(["    </outline>", "  </body>", "</opml>"])
    return "\n".join(lines) + "\n"


class FeedMCPHttpClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DEFAULT_BASE_URL,
        max_price: str | None = None,
        opener: Any = None,
    ) -> None:
        self.api_key = (api_key if api_key is not None else os.environ.get("FEEDMCP_API_KEY", "")).strip()
        self.base_url = base_url.rstrip("/")
        self.max_price = max_price
        self._opener = opener

    def call(self, endpoint: str, params: dict[str, Any], *, max_price: str | None = None) -> dict[str, Any]:
        if not self.api_key:
            raise RuntimeError(
                "未设置 FEEDMCP_API_KEY。请先前往 https://feedmcp.com/zh/console/keys/?utm_source=github-wechat-rss "
                "获取 API Key（邮箱注册即送 $0.10 试用额度，无需绑卡）。"
            )
        clean_params = {k: str(v) for k, v in params.items() if v is not None and v != ""}
        path = "/v1/" + endpoint.replace(".", "/")
        query = urllib.parse.urlencode(clean_params)
        url = f"{self.base_url}{path}" + (f"?{query}" if query else "")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
            "User-Agent": f"feedmcp-wechat-rss/{VERSION}",
            "Idempotency-Key": str(uuid.uuid4()),
        }
        effective_max = max_price or self.max_price
        if effective_max:
            headers["X-Max-Price"] = str(effective_max)
        req = urllib.request.Request(url, headers=headers, method="GET")
        try:
            if self._opener is not None:
                resp_cm = self._opener(req, timeout=60)
            else:
                ctx = _ssl_context() if url.startswith("https://") else None
                resp_cm = urllib.request.urlopen(req, timeout=60, context=ctx)
            with resp_cm as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"FeedMCP HTTP {exc.code}: {detail}") from exc


class LocalCache:
    """Persist resolved gh_ IDs and fetched fulltext articles so repeated runs never double-bill."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.data: dict[str, Any] = {"accounts": {}, "articles": {}}
        if path and path.exists():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self.data["accounts"] = dict(loaded.get("accounts") or {})
                    self.data["articles"] = dict(loaded.get("articles") or {})
            except Exception:
                pass

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")


def resolve_account(client: FeedMCPHttpClient, account: str, cache: LocalCache) -> dict[str, str]:
    s = account.strip()
    if _GH_ID_RE.match(s):
        return {"id": s, "name": s, "description": ""}
    if s in cache.data["accounts"]:
        return dict(cache.data["accounts"][s])
    res = client.call("wechat.accounts.search", {"keyword": s, "type": "official"}, max_price="0.04")
    items = (res.get("data") or {}).get("items") or []
    if not items:
        raise RuntimeError(f"未找到微信公众号：{s!r}，请检查名称或直接传入 gh_ 原始 ID。")
    chosen = items[0]
    for it in items:
        if str(it.get("name") or "").strip() == s:
            chosen = it
            break
    resolved = {
        "id": str(chosen.get("id") or chosen.get("gh_id") or chosen.get("handle") or s),
        "name": str(chosen.get("name") or s),
        "description": str(chosen.get("bio") or chosen.get("description") or ""),
    }
    cache.data["accounts"][s] = resolved
    cache.save()
    return resolved


def fetch_account_feed(
    client: FeedMCPHttpClient,
    account: str,
    cache: LocalCache,
    *,
    pages: int = 1,
    limit: int = 20,
    fulltext: bool = False,
    feed_url: str | None = None,
) -> tuple[dict[str, str], list[dict[str, Any]], str]:
    info = resolve_account(client, account, cache)
    articles: list[dict[str, Any]] = []
    cursor: str | None = None
    for _ in range(max(1, pages)):
        if len(articles) >= limit:
            break
        params: dict[str, Any] = {"id": info["id"]}
        if cursor:
            params["cursor"] = cursor
        res = client.call("wechat_mp.accounts.articles.list", params, max_price="0.04")
        items = (res.get("data") or {}).get("items") or []
        if not items:
            break
        for it in items:
            if len(articles) >= limit:
                break
            art = dict(it)
            url = str(art.get("url") or "")
            if fulltext and url:
                if url in cache.data["articles"]:
                    art["full_text"] = cache.data["articles"][url]
                else:
                    art_res = client.call("wechat_mp.articles.get", {"url": url}, max_price="0.04")
                    full = str(((art_res.get("data") or {}).get("item") or {}).get("text") or "")
                    if full:
                        art["full_text"] = full
                        cache.data["articles"][url] = full
                        cache.save()
            articles.append(art)
        page = res.get("page") or {}
        cursor = page.get("next_cursor")
        if not cursor or not page.get("has_more", True):
            break

    xml = build_rss_xml(
        account_name=info["name"],
        account_id=info["id"],
        account_desc=info["description"],
        feed_url=feed_url,
        articles=articles,
    )
    return info, articles, xml


def _parse_accounts_file(path: Path) -> list[str]:
    result = []
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#"):
            result.append(s)
    return result


def cmd_generate(args: argparse.Namespace, client: FeedMCPHttpClient) -> int:
    cache = LocalCache(Path(args.cache_file) if args.cache_file else None)
    need_search = not _GH_ID_RE.match(args.account.strip()) and args.account.strip() not in cache.data["accounts"]
    est = (0.03 if need_search else 0.0) + 0.03 * args.pages + (0.03 * args.limit if args.fulltext else 0.0)
    if args.dry_run:
        ft = f" + 最多 {args.limit} 篇正文（已缓存自动跳过）" if args.fulltext else ""
        print(f"[DRY RUN] 生成公众号 {args.account!r} RSS（拉取 {args.pages} 页列表{ft}），上限费用约 ${est:.4f} USD。")
        return 0

    info, articles, xml = fetch_account_feed(
        client,
        args.account,
        cache,
        pages=args.pages,
        limit=args.limit,
        fulltext=args.fulltext,
        feed_url=args.feed_url,
    )
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(xml, encoding="utf-8")
    print(f"完成！公众号「{info['name']}」({info['id']}) 共写入 {len(articles)} 篇文章 -> {out_path}")
    return 0


def cmd_batch(args: argparse.Namespace, client: FeedMCPHttpClient) -> int:
    accounts = _parse_accounts_file(Path(args.accounts_file))
    if not accounts:
        raise RuntimeError(f"账号列表为空：{args.accounts_file}")
    cache = LocalCache(Path(args.cache_file) if args.cache_file else None)
    est = sum(
        (0.03 if (not _GH_ID_RE.match(a) and a not in cache.data["accounts"]) else 0.0)
        + 0.03 * args.pages
        + (0.03 * args.limit if args.fulltext else 0.0)
        for a in accounts
    )
    if args.dry_run:
        print(f"[DRY RUN] 批量生成 {len(accounts)} 个公众号 RSS（每个 {args.pages} 页），上限费用约 ${est:.4f} USD。")
        return 0

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    opml_feeds: list[dict[str, str]] = []
    base = (args.base_url or "").rstrip("/")

    for acc in accounts:
        slug = slugify(acc)
        filename = f"{slug}.xml"
        feed_url = f"{base}/{filename}" if base else None
        info, articles, xml = fetch_account_feed(
            client,
            acc,
            cache,
            pages=args.pages,
            limit=args.limit,
            fulltext=args.fulltext,
            feed_url=feed_url,
        )
        (out_dir / filename).write_text(xml, encoding="utf-8")
        opml_feeds.append({"title": info["name"], "xml_url": feed_url or str((out_dir / filename).resolve())})
        print(f"  ✓ {info['name']} ({len(articles)} 篇) -> {out_dir / filename}")

    if args.opml:
        opml_path = Path(args.opml)
        opml_path.parent.mkdir(parents=True, exist_ok=True)
        opml_path.write_text(build_opml_xml(opml_feeds), encoding="utf-8")
        print(f"OPML 订阅文件已生成 -> {opml_path}")
    return 0


def cmd_serve(args: argparse.Namespace, client: FeedMCPHttpClient) -> int:
    cache = LocalCache(Path(args.cache_file) if args.cache_file else None)
    accounts = _parse_accounts_file(Path(args.accounts_file)) if args.accounts_file else []
    slug_map = {slugify(a): a for a in accounts}
    mem_cache: dict[str, tuple[float, str]] = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            host_base = f"http://{args.host}:{args.port}"
            if parsed.path == "/opml.xml":
                feeds = [{"title": acc, "xml_url": f"{host_base}/feed/{slug}.xml"} for slug, acc in slug_map.items()]
                body = build_opml_xml(feeds).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/x-opml; charset=utf-8")
                self.end_headers()
                self.wfile.write(body)
                return

            if parsed.path.startswith("/feed/") and parsed.path.endswith(".xml"):
                key = urllib.parse.unquote(parsed.path[len("/feed/") : -len(".xml")])
                account = slug_map.get(key, key)
                now = time.time()
                cached = mem_cache.get(account)
                if cached and (now - cached[0]) < args.cache_ttl:
                    xml = cached[1]
                else:
                    try:
                        _, _, xml = fetch_account_feed(
                            client,
                            account,
                            cache,
                            pages=args.pages,
                            limit=args.limit,
                            fulltext=args.fulltext,
                            feed_url=f"{host_base}{parsed.path}",
                        )
                        mem_cache[account] = (now, xml)
                    except Exception as exc:
                        self.send_response(502)
                        self.send_header("Content-Type", "text/plain; charset=utf-8")
                        self.end_headers()
                        self.wfile.write(f"Error: {exc}\n".encode("utf-8"))
                        return
                self.send_response(200)
                self.send_header("Content-Type", "application/rss+xml; charset=utf-8")
                self.end_headers()
                self.wfile.write(xml.encode("utf-8"))
                return

            links = "".join(f'<li><a href="/feed/{s}.xml">{xml_escape(a)}</a></li>' for s, a in slug_map.items())
            html = (
                "<!doctype html><meta charset='utf-8'><h1>FeedMCP WeChat RSS Server</h1>"
                f"<p>OPML: <a href='/opml.xml'>/opml.xml</a> | 动态订阅: <code>/feed/公众号名称或gh_ID.xml</code> (TTL={args.cache_ttl}s)</p>"
                f"<ul>{links}</ul>"
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html)

    server = http.server.ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"WeChat RSS 服务已启动：http://{args.host}:{args.port}/ （缓存 TTL={args.cache_ttl}s）")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="wechat_rss.py",
        description="微信公众号免扫码转标准 RSS 2.0 / OPML 工具与本地缓存 RSS 服务（基于 FeedMCP API）",
    )
    p.add_argument("--api-base", default=DEFAULT_BASE_URL, help="FeedMCP API 地址")
    p.add_argument("--max-price", default=None, help="单次最高单价保护 (X-Max-Price, USD)")
    p.add_argument("--cache-file", default=".wechat_rss_cache.json", help="本地缓存文件（缓存 gh_ ID 与已抓取正文，避免重复扣费）")
    sub = p.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="为单个微信公众号生成标准 RSS 2.0 XML 文件")
    p_gen.add_argument("--account", required=True, help="公众号中文名、微信号或 gh_ 原始 ID")
    p_gen.add_argument("--pages", type=int, default=1, help="拉取文章列表页数（默认 1 页约 10 篇，$0.03/页）")
    p_gen.add_argument("--limit", type=int, default=20, help="最多写入 RSS 条数（默认 20）")
    p_gen.add_argument("--fulltext", action="store_true", help="抓取全文写入 <content:encoded>（自动缓存不重复扣费）")
    p_gen.add_argument("--feed-url", default=None, help="RSS 自引用 URL（atom:link，用于静态托管）")
    p_gen.add_argument("--out", default="./feed.xml", help="输出 XML 路径")
    p_gen.add_argument("--dry-run", action="store_true", help="仅预估费用，不发起请求")

    p_batch = sub.add_parser("batch", help="批量为多个公众号生成 RSS 文件并导出 OPML 订阅表")
    p_batch.add_argument("--accounts-file", required=True, help="公众号列表文本文件（每行一个名称或 gh_ ID）")
    p_batch.add_argument("--out-dir", default="./feeds", help="RSS XML 输出目录")
    p_batch.add_argument("--base-url", default="", help="托管基础 URL（如 https://you.github.io/wechat-rss/feeds）")
    p_batch.add_argument("--opml", default="./feeds/subscriptions.opml", help="导出的 OPML 2.0 文件路径")
    p_batch.add_argument("--pages", type=int, default=1, help="每个公众号拉取列表页数（默认 1）")
    p_batch.add_argument("--limit", type=int, default=20, help="每个公众号最多条数（默认 20）")
    p_batch.add_argument("--fulltext", action="store_true", help="同时抓取文章正文写入 RSS 全文")
    p_batch.add_argument("--dry-run", action="store_true", help="仅预估费用，不发起请求")

    p_srv = sub.add_parser("serve", help="启动内置轻量 HTTP RSS 服务（带 TTL 内存缓存防重复扣费）")
    p_srv.add_argument("--host", default="127.0.0.1", help="监听地址（默认 127.0.0.1）")
    p_srv.add_argument("--port", type=int, default=8765, help="监听端口（默认 8765）")
    p_srv.add_argument("--accounts-file", default=None, help="预置公众号列表（用于首页与 /opml.xml）")
    p_srv.add_argument("--cache-ttl", type=int, default=3600, help="单个 Feed 内存缓存秒数（默认 3600 秒）")
    p_srv.add_argument("--pages", type=int, default=1, help="拉取列表页数（默认 1）")
    p_srv.add_argument("--limit", type=int, default=20, help="最多文章条数（默认 20）")
    p_srv.add_argument("--fulltext", action="store_true", help="输出全文 <content:encoded>")
    return p


def main(argv: list[str] | None = None, client: FeedMCPHttpClient | None = None) -> int:
    args = build_parser().parse_args(argv)
    http_client = client or FeedMCPHttpClient(base_url=args.api_base, max_price=args.max_price)
    if args.command == "generate":
        return cmd_generate(args, http_client)
    if args.command == "batch":
        return cmd_batch(args, http_client)
    return cmd_serve(args, http_client)


if __name__ == "__main__":
    raise SystemExit(main())
