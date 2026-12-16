import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

import wechat_rss as mod


class FakeClient(mod.FeedMCPHttpClient):
    def __init__(self, responses):
        super().__init__(api_key="fmk_test")
        self.responses = responses
        self.calls = []

    def call(self, endpoint, params, *, max_price=None):
        self.calls.append((endpoint, dict(params), max_price))
        key = (endpoint, params.get("keyword") or params.get("id") or params.get("url"))
        return self.responses[key]


class TestWechatRss(unittest.TestCase):
    def test_generate_rss_fulltext_and_cache_dedup(self):
        url1 = "https://mp.weixin.qq.com/s/test_article_1"
        client = FakeClient({
            ("wechat.accounts.search", "晚点LatePost"): {
                "code": "ok",
                "data": {"items": [{"id": "gh_latepost123", "name": "晚点LatePost", "bio": "商业科技深度报道"}]},
            },
            ("wechat_mp.accounts.articles.list", "gh_latepost123"): {
                "code": "ok",
                "data": {
                    "items": [
                        {
                            "id": "a1",
                            "title": "大模型竞争下半场",
                            "url": url1,
                            "summary": "关于 Agent 落地与商业化的深度复盘",
                            "created_at": "2026-12-15T08:00:00Z",
                            "cover_url": "https://example.com/cover.jpg",
                        }
                    ]
                },
                "page": {"has_more": False},
            },
            ("wechat_mp.articles.get", url1): {
                "code": "ok",
                "data": {"item": {"title": "大模型竞争下半场", "text": "第一段正文。\n\n第二段正文。"}},
            },
        })

        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "cache.json"
            out_xml = Path(tmp) / "latepost.xml"
            rc = mod.main(
                ["--cache-file", str(cache_file), "generate", "--account", "晚点LatePost", "--fulltext", "--out", str(out_xml)],
                client=client,
            )
            self.assertEqual(rc, 0)
            xml_text = out_xml.read_text(encoding="utf-8")
            root = ET.fromstring(xml_text)
            self.assertEqual(root.tag, "rss")
            self.assertIn("晚点LatePost", xml_text)
            self.assertIn("第一段正文", xml_text)
            self.assertEqual(len(client.calls), 3)

            # Second run should reuse cached gh_ ID and cached fulltext -> only 1 articles.list call!
            rc2 = mod.main(
                ["--cache-file", str(cache_file), "generate", "--account", "晚点LatePost", "--fulltext", "--out", str(out_xml)],
                client=client,
            )
            self.assertEqual(rc2, 0)
            self.assertEqual(len(client.calls), 4)

    def test_batch_and_opml(self):
        client = FakeClient({
            ("wechat_mp.accounts.articles.list", "gh_abc123"): {
                "code": "ok",
                "data": {"items": [{"id": "1", "title": "测试文章", "url": "https://mp.weixin.qq.com/s/1", "created_at": "2026-12-15T00:00:00Z"}]},
                "page": {"has_more": False},
            }
        })
        with tempfile.TemporaryDirectory() as tmp:
            acc_file = Path(tmp) / "accounts.txt"
            acc_file.write_text("# 注释\ngh_abc123\n", encoding="utf-8")
            out_dir = Path(tmp) / "feeds"
            opml_path = out_dir / "subscriptions.opml"
            rc = mod.main(
                [
                    "--cache-file",
                    str(Path(tmp) / "cache.json"),
                    "batch",
                    "--accounts-file",
                    str(acc_file),
                    "--out-dir",
                    str(out_dir),
                    "--base-url",
                    "https://example.github.io/wechat-rss/feeds",
                    "--opml",
                    str(opml_path),
                ],
                client=client,
            )
            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "gh_abc123.xml").exists())
            opml = ET.fromstring(opml_path.read_text(encoding="utf-8"))
            self.assertEqual(opml.tag, "opml")


if __name__ == "__main__":
    unittest.main()
