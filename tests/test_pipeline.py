#!/usr/bin/env python3
"""Unit tests for RSS/Atom/GitHub Trending parsing, grounding, and slot detection."""

from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from editor_deepseek import build_prompt_payload, hydrate_and_validate
from fetch_sources import parse_github_trending, parse_rss_or_atom
from generate_brief import detect_slot, rebuild_index

BJ = timezone(timedelta(hours=8))


class TestDailyBriefPipeline(unittest.TestCase):
    def test_parse_rss2(self) -> None:
        xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <rss version="2.0"><channel><title>Test</title>
          <item>
            <title>Nvidia &amp; AI Chips Update</title>
            <link>https://example.com/nvda</link>
            <description>&lt;p&gt;New Rubin roadmap announced.&lt;/p&gt;</description>
            <pubDate>Wed, 09 Dec 2026 08:00:00 GMT</pubDate>
          </item>
        </channel></rss>"""
        items = parse_rss_or_atom(xml, "TestFeed", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "Nvidia & AI Chips Update")
        self.assertEqual(items[0]["url"], "https://example.com/nvda")
        self.assertIn("Rubin roadmap", items[0]["summary"])

    def test_parse_atom(self) -> None:
        xml = b"""<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <title>Simon</title>
          <entry>
            <title>DeepSeek V4 Notes</title>
            <link rel="alternate" href="https://example.com/ds"/>
            <updated>2026-12-09T09:00:00Z</updated>
            <summary>Fast and cheap off-peak.</summary>
          </entry>
        </feed>"""
        items = parse_rss_or_atom(xml, "Simon", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://example.com/ds")

    def test_parse_github_trending(self) -> None:
        html = b"""
        <article class="Box-row">
          <h2><a href="/deepseek-ai/awesome-tool">deepseek-ai / awesome-tool</a></h2>
          <p>Fast local agent toolkit.</p>
          <span itemprop="programmingLanguage">Python</span>
          <a href="/deepseek-ai/awesome-tool/stargazers">12,345</a>
          <span>1,234 stars today</span>
        </article>
        """
        items = parse_github_trending(html, "GitHub Trending", limit=5)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["url"], "https://github.com/deepseek-ai/awesome-tool")
        self.assertEqual(items[0]["extra"]["stars_today"], "1,234")
        self.assertEqual(items[0]["extra"]["language"], "Python")

    def test_hydrate_drops_hallucinated_refs(self) -> None:
        catalog = {
            "C001": {
                "id": "C001",
                "group": "us_journalists",
                "title": "Real Story",
                "url": "https://example.com/real",
                "summary": "Real summary",
                "source": "WSJ",
                "published_at": "2026-12-09T00:00:00+00:00",
                "extra": {},
            }
        }
        draft = {
            "headline": "Test headline",
            "tldr": ["A", "B"],
            "ai_overview": "AI 串讲全局主线看法",
            "fund_radar": {"stance": "偏暖", "summary": "Good", "watch_points": ["算力"]},
            "items": [
                {"ref_id": "C001", "category": "us_journalists", "tag": "记者", "title": "真新闻", "summary": "简述", "detail": "详细站内精读内容", "ai_analysis": "AI 底层逻辑拆解与风险判断", "why_it_matters": "重要", "importance": 3},
                {"ref_id": "C999", "category": "world", "tag": "伪造", "title": "假新闻", "summary": "胡编", "detail": "胡编详情", "ai_analysis": "", "why_it_matters": "", "importance": 3},
            ],
            "github_hot": [],
            "bigtech_watch": [],
            "deep_note": {"ref_id": "C999", "title": "Fake", "takeaway": "Fake"},
        }
        res = hydrate_and_validate(draft, catalog)
        self.assertEqual(len(res["items"]), 1)
        self.assertEqual(res["items"][0]["url"], "https://example.com/real")
        self.assertEqual(res["items"][0]["detail"], "详细站内精读内容")
        self.assertEqual(res["items"][0]["ai_analysis"], "AI 底层逻辑拆解与风险判断")
        self.assertEqual(res["ai_overview"], "AI 串讲全局主线看法")
        self.assertIsNone(res["deep_note"])

    def test_detect_slot(self) -> None:
        self.assertEqual(detect_slot(datetime(2026, 12, 9, 5, 35, tzinfo=BJ)), "morning")
        self.assertEqual(detect_slot(datetime(2026, 12, 9, 12, 35, tzinfo=BJ)), "noon")
        self.assertEqual(detect_slot(datetime(2026, 12, 9, 19, 35, tzinfo=BJ)), "evening")

    def test_rebuild_index_sorting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            for eid, date, slot in [
                ("2026-12-08-evening", "2026-12-08", "evening"),
                ("2026-12-09-morning", "2026-12-09", "morning"),
                ("2026-12-09-noon", "2026-12-09", "noon"),
            ]:
                (d / f"{eid}.json").write_text(
                    json.dumps({
                        "edition_id": eid,
                        "date": date,
                        "slot": slot,
                        "slot_label": slot,
                        "display_time": "06:00",
                        "headline": eid,
                        "items": [],
                        "generated_at_bj": "2026-12-09 12:35",
                    }),
                    encoding="utf-8",
                )
            editions = rebuild_index(d)
            self.assertEqual([e["edition_id"] for e in editions], [
                "2026-12-09-noon",
                "2026-12-09-morning",
                "2026-12-08-evening",
            ])


    def test_github_trending_not_crowded_out(self) -> None:
        hn = [
            {"title": f"HN {i}", "url": f"https://news.ycombinator.com/{i}", "summary": "s", "source": "HN", "source_id": "hackernews-top", "published_at": "2026-12-09T12:00:00+00:00"}
            for i in range(18)
        ]
        gh = [
            {"title": "GitHub热榜: org/repo1", "url": "https://github.com/org/repo1", "summary": "cool repo", "source": "GitHub Trending", "source_id": "github-trending-all", "published_at": "2026-12-09T10:00:00+00:00", "extra": {"repo": "org/repo1", "language": "Python", "stars_today": "500"}}
        ]
        fetched = {"grouped_items": {"us_journalists": [], "china_macro_fund": [], "bigtech_deals": [], "world": [], "ai_github": hn + gh}}
        slot_cfg = {"label": "晚报", "display_time": "20:00", "role": "test", "max_items": 10, "priority_groups": ["us_journalists", "china_macro_fund", "bigtech_deals", "world", "ai_github"]}
        _, user_prompt, catalog = build_prompt_payload("evening", slot_cfg, "2026-12-09", "20:00", fetched, [])
        self.assertIn("org/repo1", user_prompt)
        res = hydrate_and_validate({"headline": "h", "items": [], "github_hot": []}, catalog)
        self.assertEqual(len(res["github_hot"]), 1)
        self.assertEqual(res["github_hot"][0]["repo"], "org/repo1")


if __name__ == "__main__":
    unittest.main()
