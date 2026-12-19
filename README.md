# wechat-rss — 微信公众号免扫码转标准 RSS 2.0 / OPML 工具

**彻底告别微信读书扫码登录、Cookie 掉线、WeWe-RSS 封号风险！一行命令把任意微信公众号转为标准 RSS 2.0 XML 与 OPML 订阅表，支持 Follow / Reeder / NetNewsWire / FreshRSS / Miniflux，支持全文 `<content:encoded>`、本地缓存防重复扣费，以及 GitHub Pages 免费定时托管。**

> **🌐 只想单篇导出或查数据？免费免登录网页工具：[公众号文章导出 Markdown & 阅读数](https://feedmcp.com/zh/tools/wechat-article-export/?utm_source=github-wechat-rss)** · **[微信指数在线查询](https://feedmcp.com/zh/tools/wechat-index/?utm_source=github-wechat-rss)**

> 底层接入 [FeedMCP](https://feedmcp.com/zh/?utm_source=github-wechat-rss) 公开数据 API · [获取 API Key（邮箱注册即送 $0.10 试用额度，无需绑卡）](https://feedmcp.com/zh/console/keys/?utm_source=github-wechat-rss) · [微信公众号接口文档](https://feedmcp.com/zh/apis/wechat_mp/?utm_source=github-wechat-rss)

---

## 核心特性

- **真正免扫码、免个人微信账号**：无需绑定小号、无需频繁续期微信读书 Cookie，也不怕微信风控封号。
- **零第三方依赖**：仅用 Python 3.9+ 标准库即可运行，不装 Docker、不装 Node/Chrome。
- **三种使用模式**：
  1. `generate`：为单个公众号生成标准 RSS 2.0 `.xml` 文件（直接传中文名自动解析 `gh_` ID）。
  2. `batch`：按 `accounts.txt` 批量生成多个公众号 RSS，并自动汇总生成一键导入的 **`subscriptions.opml`**。
  3. `serve`：内置带 TTL 缓存（默认 3600 秒）的轻量 HTTP RSS 服务，本地或 VPS 启动即可让阅读器直接订阅 `/feed/<公众号>.xml` 和 `/opml.xml`。
- **本地缓存防重复扣费（`.wechat_rss_cache.json`）**：自动缓存已解析的 `gh_` 原始 ID 与已抓取的正文全文，定时刷新时只花列表更新费用，已拉过的文章正文绝不重复扣费。

---

## 快速上手（30 秒生成你的第一个公众号 RSS）

```bash
# 1. 下载脚本（零依赖，无需 pip install）
git clone https://github.com/FeedMCP/wechat-rss.git
cd wechat-rss

# 2. 设置 API Key（邮箱注册即送 $0.10 试用额度）
export FEEDMCP_API_KEY="fmk_live_your_api_key"

# 3. 为单个公众号生成 RSS 2.0 文件（可选加 --fulltext 写入全文）
python3 wechat_rss.py generate --account "晚点LatePost" --out ./feeds/latepost.xml

# 4. 批量生成多个公众号 RSS + 一键导入 OPML
printf "晚点LatePost\n机器之心\n少数派\n" > accounts.txt
python3 wechat_rss.py batch --accounts-file accounts.txt --out-dir ./feeds --opml ./feeds/subscriptions.opml

# 5. 或启动本地 RSS 服务（带 1 小时内存缓存，防阅读器高频轮询扣费）
python3 wechat_rss.py serve --accounts-file accounts.txt --port 8765 --cache-ttl 3600
# 浏览器打开 http://127.0.0.1:8765/ 或把 http://127.0.0.1:8765/opml.xml 导入 Follow / Reeder / NetNewsWire
```

---

## 进阶：搭配 GitHub Actions + GitHub Pages 免费云端托管

Fork 本仓库，在仓库 Secrets 添加 `FEEDMCP_API_KEY`，编辑 `accounts.txt` 放入你想订阅的公众号，每天定时执行：

```yaml
name: Update WeChat RSS
on:
  schedule:
    - cron: '0 1 * * *' # 每天北京时间 09:00 自动刷新
  workflow_dispatch:
jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: Generate RSS & OPML
        env:
          FEEDMCP_API_KEY: ${{ secrets.FEEDMCP_API_KEY }}
        run: |
          python3 wechat_rss.py batch \
            --accounts-file accounts.txt \
            --out-dir ./docs/feeds \
            --base-url "https://${{ github.repository_owner }}.github.io/wechat-rss/feeds" \
            --opml ./docs/feeds/subscriptions.opml
```

开启 GitHub Pages（指向 `/docs`）即可获得永久稳定的个人微信公众号 RSS 订阅源。

---

## 费用参考

| 接口 | 用途 | 单价（USD） |
|---|---|---|
| `wechat.accounts.search` | 首次按公众号名称解析 `gh_` ID（本地自动缓存，后续不再扣费） | **$0.03** / 次 |
| `wechat_mp.accounts.articles.list` | 拉取公众号最新文章列表（每页约 10 篇） | **$0.03** / 页 |
| `wechat_mp.articles.get` | 拉取单篇文章正文（仅开启 `--fulltext` 且未命中缓存时调用） | **$0.03** / 篇 |

- 邮箱注册即送 **$0.10 试用额度**（无需绑卡）；调用失败或空列表**不扣费**；无月费，余额永不过期。

---

## 相关工具

- **微信公众号历史文章批量导出 Markdown / Excel**：[FeedMCP/wechat-article-export](https://github.com/FeedMCP/wechat-article-export)
- **微信公开数据 CLI（公众号 + 视频号 + 微信指数）**：[FeedMCP/wechat-api](https://github.com/FeedMCP/wechat-api)
- **抖音 / 小红书 / B 站评论导出 Excel**：[FeedMCP/douyin-comments-export](https://github.com/FeedMCP/douyin-comments-export) · [FeedMCP/xiaohongshu-comments-export](https://github.com/FeedMCP/xiaohongshu-comments-export) · [FeedMCP/bilibili-comments-export](https://github.com/FeedMCP/bilibili-comments-export)

## 运行单元测试

```bash
python3 -m unittest discover -s tests -v
```

## License

MIT
