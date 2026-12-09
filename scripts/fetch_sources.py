#!/usr/bin/env python3
"""Concurrent multi-source fetcher (pure Python stdlib, zero external deps)."""

from __future__ import annotations

import concurrent.futures
import email.utils
import gzip
import html
import json
import re
import ssl
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36 DailyBriefBot/1.0"
)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")
INVALID_XML_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
UNESCAPED_AMP_RE = re.compile(r"&(?!(?:amp|lt|gt|quot|apos|#\d+|#x[0-9a-fA-F]+);)")


def clean_text(raw: str | None, max_len: int = 360) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    text = TAG_RE.sub(" ", text)
    text = WS_RE.sub(" ", text).strip()
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def parse_datetime_iso(raw: str | None) -> str:
    if not raw:
        return ""
    raw = raw.strip()
    # Try RFC 2822 (RSS pubDate)
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        pass
    # Try ISO 8601 (Atom updated/published)
    try:
        normalized = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    except Exception:
        return raw[:32]


def http_get(url: str, timeout: int = 16, accept: str | None = None) -> bytes:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Encoding": "gzip",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)
    ctx = ssl.create_default_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        data = resp.read()
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in encoding or (len(data) >= 2 and data[:2] == b"\x1f\x8b"):
            try:
                data = gzip.decompress(data)
            except Exception:
                pass
        return data


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def _child_text(elem: ET.Element, *names: str) -> str:
    targets = {n.lower() for n in names}
    for child in elem:
        if _local_name(child.tag) in targets:
            if child.text and child.text.strip():
                return child.text.strip()
            # Some Atom summaries contain nested HTML elements
            joined = "".join(child.itertext()).strip()
            if joined:
                return joined
    return ""


def parse_rss_or_atom(xml_bytes: bytes, source_name: str, limit: int = 8) -> list[dict[str, Any]]:
    text = xml_bytes.decode("utf-8", errors="replace")
    text = INVALID_XML_CTRL_RE.sub("", text).lstrip("\ufeff \r\n\t")
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except ET.ParseError:
        sanitized = UNESCAPED_AMP_RE.sub("&amp;", text)
        root = ET.fromstring(sanitized.encode("utf-8"))
    root_name = _local_name(root.tag)

    items: list[dict[str, Any]] = []

    if root_name in ("rss", "rdf"):
        # RSS 2.0 or RSS 1.0
        nodes = [el for el in root.iter() if _local_name(el.tag) == "item"]
        for node in nodes[:limit]:
            title = clean_text(_child_text(node, "title"), 220)
            link = _child_text(node, "link")
            if not link:
                guid = _child_text(node, "guid")
                if guid.startswith("http"):
                    link = guid
            summary = clean_text(
                _child_text(node, "description", "encoded", "summary"),
                320,
            )
            pub = parse_datetime_iso(_child_text(node, "pubdate", "date", "published"))
            if title and link:
                items.append(
                    {
                        "title": title,
                        "url": link.strip(),
                        "summary": summary,
                        "published_at": pub,
                        "source": source_name,
                    }
                )
    elif root_name == "feed":
        # Atom
        entries = [el for el in root if _local_name(el.tag) == "entry"]
        for entry in entries[:limit]:
            title = clean_text(_child_text(entry, "title"), 220)
            link = ""
            for child in entry:
                if _local_name(child.tag) == "link":
                    href = child.attrib.get("href", "").strip()
                    rel = child.attrib.get("rel", "alternate").lower()
                    if href and (rel == "alternate" or not link):
                        link = href
                        if rel == "alternate":
                            break
            summary = clean_text(_child_text(entry, "summary", "content"), 320)
            pub = parse_datetime_iso(_child_text(entry, "published", "updated"))
            if title and link:
                items.append(
                    {
                        "title": title,
                        "url": link,
                        "summary": summary,
                        "published_at": pub,
                        "source": source_name,
                    }
                )
    return items


def parse_github_trending(html_bytes: bytes, source_name: str, limit: int = 8) -> list[dict[str, Any]]:
    page = html_bytes.decode("utf-8", errors="replace")
    articles = re.findall(r"<article\b[^>]*class=\"[^\"]*Box-row[^\"]*\"[^>]*>(.*?)</article>", page, re.S)
    items: list[dict[str, Any]] = []
    for art in articles[:limit]:
        repo_match = re.search(r"<h2[^>]*>.*?<a[^>]*href=\"(/[^\"#?]+/[^\"#?]+)\"", art, re.S)
        if not repo_match:
            continue
        repo_path = repo_match.group(1).strip()
        repo_name = repo_path.lstrip("/")
        url = f"https://github.com{repo_path}"

        desc_match = re.search(r"<p[^>]*>(.*?)</p>", art, re.S)
        desc = clean_text(desc_match.group(1), 260) if desc_match else ""

        lang_match = re.search(r"itemprop=\"programmingLanguage\"[^>]*>(.*?)<", art, re.S)
        lang = clean_text(lang_match.group(1), 40) if lang_match else ""

        today_match = re.search(r"([\d,]+)\s+stars\s+today", art, re.I)
        stars_today = today_match.group(1) if today_match else ""

        total_match = re.search(r"href=\"/[^\"]+/stargazers\"[^>]*>.*?([\d,]+)", art, re.S)
        total_stars = total_match.group(1) if total_match else ""

        meta_parts = []
        if lang:
            meta_parts.append(f"语言: {lang}")
        if stars_today:
            meta_parts.append(f"今日 +{stars_today} stars")
        if total_stars:
            meta_parts.append(f"总计 {total_stars} stars")
        meta_prefix = f"[{' | '.join(meta_parts)}] " if meta_parts else ""

        items.append(
            {
                "title": f"GitHub热榜: {repo_name}",
                "url": url,
                "summary": f"{meta_prefix}{desc}".strip(),
                "published_at": datetime.now(timezone.utc).isoformat(),
                "source": source_name,
                "extra": {
                    "repo": repo_name,
                    "language": lang,
                    "stars_today": stars_today,
                    "total_stars": total_stars,
                },
            }
        )
    return items


def fetch_hackernews(url: str, source_name: str, limit: int = 18) -> list[dict[str, Any]]:
    raw = http_get(url, timeout=14, accept="application/json")
    story_ids = json.loads(raw.decode("utf-8"))[:limit]

    def _get_item(sid: int) -> dict[str, Any] | None:
        try:
            item_raw = http_get(
                f"https://hacker-news.firebaseio.com/v0/item/{sid}.json",
                timeout=10,
                accept="application/json",
            )
            obj = json.loads(item_raw.decode("utf-8"))
            if not obj or obj.get("type") != "story" or not obj.get("title"):
                return None
            link = obj.get("url") or f"https://news.ycombinator.com/item?id={sid}"
            score = obj.get("score", 0)
            comments = obj.get("descendants", 0)
            ts = obj.get("time")
            pub = (
                datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                if isinstance(ts, (int, float))
                else ""
            )
            return {
                "title": clean_text(obj.get("title"), 220),
                "url": link,
                "summary": f"HN 热度: {score} 分 / {comments} 评论 (讨论页: https://news.ycombinator.com/item?id={sid})",
                "published_at": pub,
                "source": source_name,
            }
        except Exception:
            return None

    items: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        for res in pool.map(_get_item, story_ids):
            if res:
                items.append(res)
    return items


def fetch_single_source(group_key: str, src: dict[str, Any]) -> tuple[str, dict[str, Any], list[dict[str, Any]], str | None]:
    src_type = src.get("type", "rss")
    url = src["url"]
    name = src["name"]
    limit = int(src.get("limit", 8))
    try:
        if src_type == "github_trending":
            body = http_get(url, timeout=18, accept="text/html")
            items = parse_github_trending(body, name, limit=limit)
        elif src_type == "hackernews":
            items = fetch_hackernews(url, name, limit=limit)
        else:
            body = http_get(url, timeout=16, accept="application/rss+xml,application/atom+xml,application/xml,text/xml,*/*")
            items = parse_rss_or_atom(body, name, limit=limit)
        for it in items:
            it["group"] = group_key
            it["source_id"] = src["id"]
        return group_key, src, items, None
    except Exception as exc:
        return group_key, src, [], f"{type(exc).__name__}: {exc}"


def normalize_url_key(url: str) -> str:
    cleaned = re.sub(r"^https?://(www\.)?", "", url.strip().lower())
    cleaned = cleaned.split("#", 1)[0].rstrip("/")
    return cleaned


def fetch_all_sources(config: dict[str, Any], max_workers: int = 12) -> dict[str, Any]:
    tasks: list[tuple[str, dict[str, Any]]] = []
    for group_key, group_cfg in config["groups"].items():
        for src in group_cfg["sources"]:
            tasks.append((group_key, src))

    grouped_items: dict[str, list[dict[str, Any]]] = {k: [] for k in config["groups"]}
    source_status: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()

    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(fetch_single_source, g, s) for g, s in tasks]
        for fut in concurrent.futures.as_completed(futures):
            group_key, src, items, err = fut.result()
            kept = 0
            for item in items:
                u_key = normalize_url_key(item["url"])
                t_key = re.sub(r"\W+", "", item["title"].lower())[:64]
                if u_key in seen_urls or (t_key and t_key in seen_titles):
                    continue
                seen_urls.add(u_key)
                if t_key:
                    seen_titles.add(t_key)
                grouped_items[group_key].append(item)
                kept += 1

            source_status.append(
                {
                    "id": src["id"],
                    "name": src["name"],
                    "group": group_key,
                    "ok": err is None and len(items) > 0,
                    "fetched": len(items),
                    "kept": kept,
                    "error": err,
                }
            )

    source_status.sort(key=lambda x: (x["group"], x["id"]))
    return {
        "fetched_at_utc": datetime.now(timezone.utc).isoformat(),
        "grouped_items": grouped_items,
        "source_status": source_status,
        "stats": {
            "total_sources": len(source_status),
            "ok_sources": sum(1 for s in source_status if s["ok"]),
            "total_items": sum(len(v) for v in grouped_items.values()),
        },
    }


if __name__ == "__main__":
    import pathlib

    cfg_path = pathlib.Path(__file__).resolve().parent.parent / "config" / "sources.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    result = fetch_all_sources(cfg)
    print(json.dumps(result["stats"], ensure_ascii=False, indent=2))
    failed = [s for s in result["source_status"] if not s["ok"]]
    if failed:
        print("Failed sources:")
        for f in failed:
            print(f" - {f['id']} ({f['name']}): {f['error']}")
