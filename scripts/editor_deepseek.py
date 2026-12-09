#!/usr/bin/env python3
"""DeepSeek API editor with strict schema, URL grounding, and fallback mode."""

from __future__ import annotations

import json
import os
import re
import ssl
import urllib.error
import urllib.request
from typing import Any

CATEGORY_META = {
    "us_journalists": "美国与记者",
    "china_macro_fund": "中国与基金",
    "world": "世界大事",
    "ai_github": "AI与开源",
    "bigtech_deals": "大厂与额度",
}


def build_prompt_payload(
    slot: str,
    slot_cfg: dict[str, Any],
    bj_date: str,
    bj_time: str,
    fetched: dict[str, Any],
    recent_titles: list[str],
) -> tuple[str, str, dict[str, dict[str, Any]]]:
    """Build system prompt, user prompt, and an index map of valid candidate items."""
    grouped = fetched["grouped_items"]
    priority = slot_cfg.get("priority_groups", list(grouped.keys()))

    # Keep total prompt lean (~6k-12k tokens) for fast, low-cost DeepSeek calls.
    per_group_cap = {
        priority[0]: 24,
        priority[1]: 20,
        priority[2]: 18,
        priority[3]: 14,
        priority[4]: 12,
    }

    catalog: dict[str, dict[str, Any]] = {}
    lines: list[str] = []
    idx = 1

    def _add_item(gkey: str, it: dict[str, Any]) -> None:
        nonlocal idx
        cid = f"C{idx:03d}"
        idx += 1
        catalog[cid] = {
            "id": cid,
            "group": gkey,
            "source_id": it.get("source_id", ""),
            "title": it["title"],
            "url": it["url"],
            "summary": it.get("summary", ""),
            "source": it.get("source", ""),
            "published_at": it.get("published_at", ""),
            "extra": it.get("extra", {}),
        }
        summary_snippet = it.get("summary", "")[:420]
        lines.append(
            f"- [{cid}] ({it.get('source', '')}) {it['title']}\n"
            f"  摘要: {summary_snippet}\n"
            f"  链接: {it['url']}"
        )

    # Always reserve a dedicated GitHub Trending section so Hacker News never crowds it out
    gh_trending_items = [
        it for it in grouped.get("ai_github", [])
        if str(it.get("source_id", "")).startswith("github-trending")
    ][:10]
    if gh_trending_items:
        lines.append("\n### 分类: github_trending (GitHub 今日热门开源 — 必须从中挑选 3 个写入 github_hot)")
        for it in gh_trending_items:
            _add_item("ai_github", it)

    for gkey in priority:
        raw_items = grouped.get(gkey, [])
        if gkey == "ai_github":
            raw_items = [it for it in raw_items if not str(it.get("source_id", "")).startswith("github-trending")]
        # Prefer fresher items first (keep undated items after dated ones)
        sorted_items = sorted(raw_items, key=lambda x: x.get("published_at") or "", reverse=True)
        items = sorted_items[: per_group_cap.get(gkey, 12)]
        if not items:
            continue
        lines.append(f"\n### 分类: {gkey} ({CATEGORY_META.get(gkey, gkey)})")
        for it in items:
            _add_item(gkey, it)

    dedup_block = ""
    if recent_titles:
        dedup_block = (
            "\n\n## 前一期已报过的标题（除非有实质新进展，否则不要重复）：\n"
            + "\n".join(f"- {t}" for t in recent_titles[:20])
        )

    system_prompt = """你是一名冷静、克制、高信噪比的全球政经与科技总编，只为一位个人读者编写移动端简报。
读者画像：
1. 不炒短线个股，但持有 **A股 科技 / AI / 半导体** 方向基金，关心真正影响大盘、流动性、政策定调、中美出口管制、算力/芯片周期、美股科技映射的硬信号。
2. 想通过顶级记者/跑口视角看懂美国与中国局势、世界大事，不被情绪化标题党和噪音带偏。
3. 高度关注 AI 行业大事、GitHub 热门开源项目，以及科技大厂（Google、Nvidia、OpenAI、Anthropic、Meta、Microsoft 等）的 CEO 发言、战略变化、定价调整、优惠政策、免费额度或额度重置动态。

严格编辑纪律：
- **绝不编造**：每一条入选内容必须严格对应输入素材中的 `[Cxxx]` 编号，不得虚构新闻、数据、CEO 发言或优惠额度。若本时段素材里没有明确的大厂优惠/额度变化，就在 `bigtech_watch` 里如实返回空数组或只列真实出现的大厂动态。
- **事实与 AI 观点严格分离**：`detail` 只写客观事实与完整脉络；`ai_analysis` 与 `ai_overview` 才输出你的深度解析、底层逻辑、反向风险提示与直白判断（不讲客套话、不喊具体买卖点，直接说逻辑、取舍和代价）。
- **少而硬**：宁缺毋滥，砍掉花边、鸡汤、水稿；全部用简洁、直接的中文输出。
- **只输出合法 JSON**，不要包裹 markdown 代码块以外的多余文字。"""

    user_prompt = f"""请为北京时间 {bj_date} {bj_time} 的【{slot_cfg['label']}（{slot_cfg['display_time']}档）】编审本期个人简报。
本期定位：{slot_cfg['role']}
精选条数目标：{min(8, slot_cfg['max_items'])} 到 {slot_cfg['max_items']} 条（覆盖中美局势/记者、世界、金融/半导体、AI/大厂）。

请严格按以下 JSON 结构返回：
{{
  "headline": "一句话定调本时段全球与中美最核心的变化（35字以内，不要套话）",
  "tldr": [
    "核心结论1（25-45字，带主语和结论）",
    "核心结论2",
    "核心结论3"
  ],
  "ai_overview": "AI 本时段深度总评与看法（100-180字）：不要简单复述标题，而是把本时段中美政经、科技半导体与大厂动向串起来，直接给出你的核心判断——背后真正的博弈主线是什么、市场可能忽略了什么风险或机会。",
  "fund_radar": {{
    "stance": "偏暖 / 中性观望 / 偏谨慎（三选一）",
    "summary": "面向 A股 科技/AI/半导体基金持有者的 2-3 句硬核观察（如美债/美联储预期、英伟达/台积电映射、国内政策与国产替代信号；不喊买卖）",
    "watch_points": ["今日关注点1", "今日关注点2"]
  }},
  "items": [
    {{
      "ref_id": "C001",
      "category": "us_journalists | china_macro_fund | world | ai_github | bigtech_deals",
      "tag": "2-5字标签，如：顶级记者 / 美联储 / 国内政策 / 半导体催化 / CEO发言 / 额度政策 / 国际局势 / AI动向",
      "title": "精准中文标题（28字以内，直奔主题）",
      "summary": "小卡片折叠态简介：1-2句凝练中文（45字以内），让人扫一眼就懂发生了什么",
      "detail": "小卡片点击展开后的站内完整事实精读（120-200字中文）：仅陈述基于素材的客观背景、关键主体、具体数字/措辞变化与事件脉络，让读者不跳外网也能看懂全貌（绝不编造细节）",
      "ai_analysis": "AI 解析与看法（80-150字中文）：剥开表面看底层动机、二阶影响与潜在风险；直白判断这是短期噪音还是中长期趋势拐点，以及对A股科技/AI/半导体基金或个人使用AI工具的真实意义",
      "why_it_matters": "1句极简核心 takeaway（30字以内）",
      "importance": 3
    }}
  ],
  "github_hot": [
    {{
      "ref_id": "C050",
      "repo": "owner/repo",
      "pitch": "一句话说明解决什么痛点（35字以内）",
      "ai_take": "AI 锐评：它火的真正原因、值不值得普通人/开发者跟进或观望（45字以内）",
      "language": "Python",
      "stars_today": "+500"
    }}
  ],
  "bigtech_watch": [
    {{
      "ref_id": "C070",
      "company": "Google / NVIDIA / OpenAI / Anthropic / Meta / Microsoft",
      "kind": "CEO发言 | 优惠/额度 | 模型/产品 | 财报/监管",
      "title": "简短中文要点（24字以内）",
      "detail": "1-2句关键事实（如具体价格、额度调整、发言原意）",
      "ai_take": "AI 看法：对用户/行业意味着什么、是真让利还是商业卡位（45字以内）"
    }}
  ],
  "deep_note": {{
    "ref_id": "C010",
    "title": "1条值得慢读的深度/排雷视角标题（若无合适可填空字符串）",
    "takeaway": "2-3句提炼其核心反共识/风险提示（如财务泡沫、产业瓶颈、政策深意）"
  }}
}}

要求：
1. `importance` 严格区分 3 档并合理分布（不要全给同一级）：
   - `3`（红色·重大）：真正影响全球格局、美联储/央行政策、中美重大博弈、科技/半导体主线大变动的事件，每期 2-3 条。
   - `2`（橙色·关注）：重要行业进展、大厂 CEO 关键发言、重要额度/定价变化或值得跟进的记者深度报道，每期 4-5 条。
   - `1`（绿色·常规）：背景补充、常规开源/技术动态或次级参考信息，每期 2-4 条。
2. 读者在国内手机上经常打不开外媒原网页，因此 `detail` 必须尽量写扎实、信息完整、逻辑清楚，做到“展开小卡片即可看懂全貌，免去跳转原网页”。
3. `github_hot` 严格从 `ai_github` 里的 GitHub Trending 素材中挑选最多 3 个最有实用或技术价值的开源项目。
4. `bigtech_watch` 严格从素材中挑选 0-4 条涉及 Google / Nvidia / OpenAI / Anthropic / Meta / Microsoft 的 CEO 发言、优惠政策、定价或额度重置动态，没有就返回 `[]`。
5. 所有 `ref_id` 必须严格是下方素材列表里真实存在的 `[Cxxx]`。{dedup_block}

## 本时段抓取的原始素材：
{"".join(lines)}
"""
    return system_prompt, user_prompt, catalog


def _extract_json_block(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]
    return json.loads(text)


def call_deepseek_api(
    system_prompt: str,
    user_prompt: str,
    api_key: str,
    model: str | None = None,
    base_url: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    endpoint_base = (base_url or os.getenv("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").rstrip("/")
    if not endpoint_base.endswith("/v1"):
        url = f"{endpoint_base}/v1/chat/completions"
    else:
        url = f"{endpoint_base}/chat/completions"

    preferred = model or os.getenv("DEEPSEEK_MODEL") or "deepseek-flash"
    candidates = [preferred]
    if preferred != "deepseek-chat":
        candidates.append("deepseek-chat")

    last_err: Exception | None = None
    ctx = ssl.create_default_context()

    for chosen_model in candidates:
        payload = {
            "model": chosen_model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=120, context=ctx) as resp:
                resp_obj = json.loads(resp.read().decode("utf-8"))
            content = resp_obj["choices"][0]["message"]["content"]
            parsed = _extract_json_block(content)
            meta = {
                "mode": "deepseek",
                "model": resp_obj.get("model", chosen_model),
                "usage": resp_obj.get("usage", {}),
            }
            return parsed, meta
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:500]
            last_err = RuntimeError(f"DeepSeek HTTP {exc.code} ({chosen_model}): {err_body}")
            # Retry with fallback model if model name is not found/invalid
            if exc.code in (400, 404) and chosen_model != candidates[-1]:
                continue
            raise last_err
        except Exception as exc:
            last_err = exc
            raise

    raise last_err or RuntimeError("DeepSeek API call failed")


def hydrate_and_validate(
    draft: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Attach verified source URLs and source names from catalog; drop hallucinated refs."""
    valid_items: list[dict[str, Any]] = []
    seen_urls: set[str] = set()

    for idx, raw in enumerate(draft.get("items", []), start=1):
        ref_id = str(raw.get("ref_id", "")).strip()
        src = catalog.get(ref_id)
        if not src:
            continue
        if src["url"] in seen_urls:
            continue
        seen_urls.add(src["url"])
        cat = raw.get("category")
        if cat not in CATEGORY_META:
            cat = src["group"]
        imp = raw.get("importance", 2)
        if not isinstance(imp, int) or imp not in (1, 2, 3):
            imp = 2
        valid_items.append(
            {
                "id": f"item-{idx:02d}",
                "category": cat,
                "category_label": CATEGORY_META.get(cat, cat),
                "tag": str(raw.get("tag") or CATEGORY_META.get(cat, "要闻"))[:10],
                "title": str(raw.get("title") or src["title"]).strip(),
                "summary": str(raw.get("summary") or src["summary"]).strip(),
                "detail": str(raw.get("detail") or raw.get("summary") or src["summary"]).strip(),
                "ai_analysis": str(raw.get("ai_analysis") or "").strip(),
                "why_it_matters": str(raw.get("why_it_matters") or "").strip(),
                "importance": imp,
                "source_name": src["source"],
                "url": src["url"],
                "published_at": src.get("published_at", ""),
            }
        )

    valid_github: list[dict[str, Any]] = []
    seen_gh_urls: set[str] = set()
    for raw in draft.get("github_hot", [])[:4]:
        ref_id = str(raw.get("ref_id", "")).strip()
        src = catalog.get(ref_id)
        if not src or "github.com/" not in src["url"] or src["url"] in seen_gh_urls:
            continue
        seen_gh_urls.add(src["url"])
        extra = src.get("extra") or {}
        valid_github.append(
            {
                "repo": str(raw.get("repo") or extra.get("repo") or src["title"].replace("GitHub热榜: ", "")).strip(),
                "pitch": str(raw.get("pitch") or src["summary"]).strip(),
                "ai_take": str(raw.get("ai_take") or "").strip(),
                "language": str(raw.get("language") or extra.get("language") or "").strip(),
                "stars_today": str(raw.get("stars_today") or extra.get("stars_today") or "").strip(),
                "url": src["url"],
            }
        )

    # Safety net: backfill from fetched GitHub Trending if model returned fewer than 3
    if len(valid_github) < 3:
        for src in catalog.values():
            if not str(src.get("source_id", "")).startswith("github-trending"):
                continue
            if src["url"] in seen_gh_urls:
                continue
            seen_gh_urls.add(src["url"])
            extra = src.get("extra") or {}
            stars = str(extra.get("stars_today") or "").strip()
            valid_github.append(
                {
                    "repo": str(extra.get("repo") or src["title"].replace("GitHub热榜: ", "")).strip(),
                    "pitch": src["summary"],
                    "ai_take": "",
                    "language": str(extra.get("language") or "").strip(),
                    "stars_today": f"+{stars}" if stars and not stars.startswith("+") else stars,
                    "url": src["url"],
                }
            )
            if len(valid_github) >= 3:
                break

    valid_bigtech: list[dict[str, Any]] = []
    for raw in draft.get("bigtech_watch", [])[:5]:
        ref_id = str(raw.get("ref_id", "")).strip()
        src = catalog.get(ref_id)
        if not src:
            continue
        valid_bigtech.append(
            {
                "company": str(raw.get("company") or "Tech").strip(),
                "kind": str(raw.get("kind") or "动态").strip(),
                "title": str(raw.get("title") or src["title"]).strip(),
                "detail": str(raw.get("detail") or src["summary"]).strip(),
                "ai_take": str(raw.get("ai_take") or "").strip(),
                "source_name": src["source"],
                "url": src["url"],
            }
        )

    deep_raw = draft.get("deep_note") or {}
    deep_ref = catalog.get(str(deep_raw.get("ref_id", "")).strip())
    deep_note = None
    if deep_ref and str(deep_raw.get("title", "")).strip():
        deep_note = {
            "title": str(deep_raw.get("title")).strip(),
            "takeaway": str(deep_raw.get("takeaway") or deep_ref["summary"]).strip(),
            "source_name": deep_ref["source"],
            "url": deep_ref["url"],
        }

    fund_raw = draft.get("fund_radar") or {}
    fund_radar = {
        "stance": str(fund_raw.get("stance") or "中性观望").strip(),
        "summary": str(fund_raw.get("summary") or "本时段暂无显著新增宏观催化，继续跟踪半导体与算力产业链高频数据。").strip(),
        "watch_points": [str(x).strip() for x in (fund_raw.get("watch_points") or []) if str(x).strip()][:4],
    }

    tldr = [str(x).strip() for x in (draft.get("tldr") or []) if str(x).strip()][:3]

    return {
        "headline": str(draft.get("headline") or "本时段全球政经与科技要闻汇总").strip(),
        "tldr": tldr,
        "ai_overview": str(draft.get("ai_overview") or "").strip(),
        "fund_radar": fund_radar,
        "items": valid_items,
        "github_hot": valid_github,
        "bigtech_watch": valid_bigtech,
        "deep_note": deep_note,
    }


def build_fallback_brief(
    slot_cfg: dict[str, Any],
    fetched: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Rule-based fallback when DEEPSEEK_API_KEY is not provided (for local UI/pipeline testing)."""
    grouped = fetched["grouped_items"]
    priority = slot_cfg.get("priority_groups", list(grouped.keys()))
    max_items = int(slot_cfg.get("max_items", 10))

    picked: list[dict[str, Any]] = []
    # Round-robin pick from priority groups so every pillar is represented
    cursors = {g: 0 for g in priority}
    while len(picked) < max_items:
        progressed = False
        for g in priority:
            pool = [it for it in grouped.get(g, []) if not it.get("source_id", "").startswith("github-trending")]
            idx = cursors[g]
            if idx < len(pool):
                it = pool[idx]
                cursors[g] = idx + 1
                picked.append(
                    {
                        "id": f"item-{len(picked) + 1:02d}",
                        "category": g,
                        "category_label": CATEGORY_META.get(g, g),
                        "tag": CATEGORY_META.get(g, "要闻"),
                        "title": it["title"],
                        "summary": (it.get("summary") or "暂无简介")[:120],
                        "detail": it.get("summary") or "当前为未接入 DeepSeek API 的原始信源直出预览模式。",
                        "ai_analysis": "",
                        "why_it_matters": "配置 DEEPSEEK_API_KEY 后将自动生成完整中文精读与 AI 解析看法。",
                        "importance": 3 if len(picked) < 2 else (2 if len(picked) < 7 else 1),
                        "source_name": it.get("source", ""),
                        "url": it["url"],
                        "published_at": it.get("published_at", ""),
                    }
                )
                progressed = True
                if len(picked) >= max_items:
                    break
        if not progressed:
            break

    github_hot: list[dict[str, Any]] = []
    for it in grouped.get("ai_github", []):
        if it.get("source_id", "").startswith("github-trending"):
            extra = it.get("extra") or {}
            github_hot.append(
                {
                    "repo": extra.get("repo") or it["title"].replace("GitHub热榜: ", ""),
                    "pitch": it.get("summary", ""),
                    "language": extra.get("language", ""),
                    "stars_today": f"+{extra['stars_today']}" if extra.get("stars_today") else "",
                    "url": it["url"],
                }
            )
            if len(github_hot) >= 3:
                break

    bigtech_watch: list[dict[str, Any]] = []
    for it in grouped.get("bigtech_deals", [])[:3]:
        bigtech_watch.append(
            {
                "company": it.get("source", "BigTech"),
                "kind": "大厂动态",
                "title": it["title"][:48],
                "detail": it.get("summary", "")[:140],
                "source_name": it.get("source", ""),
                "url": it["url"],
            }
        )

    tldr = [p["title"] for p in picked[:3]] or ["当前暂无抓取到有效信源，请检查网络状态。"]

    brief = {
        "headline": f"【直出预览】{slot_cfg['label']}已抓取 {fetched['stats']['ok_sources']}/{fetched['stats']['total_sources']} 个信源",
        "tldr": tldr,
        "ai_overview": "",
        "fund_radar": {
            "stance": "中性观望",
            "summary": "当前为本地无 Key 降级模式，已真实抓回中美政经、科技与半导体原始信源；填入 DEEPSEEK_API_KEY 后会自动提炼中文基金催化与风险判断。",
            "watch_points": ["配置 GitHub Secret: DEEPSEEK_API_KEY", "检查定时任务 05:35 / 12:35 / 19:35 北京时间"],
        },
        "items": picked,
        "github_hot": github_hot,
        "bigtech_watch": bigtech_watch,
        "deep_note": None,
    }
    meta = {"mode": "fallback_raw", "model": "none", "usage": {}}
    return brief, meta
