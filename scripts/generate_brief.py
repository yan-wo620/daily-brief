#!/usr/bin/env python3
"""Main pipeline: fetch sources -> DeepSeek edit -> publish static JSON for PWA."""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

# Ensure local sibling imports work regardless of CWD
SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
ROOT_DIR = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from editor_deepseek import (
    build_fallback_brief,
    build_prompt_payload,
    call_deepseek_api,
    hydrate_and_validate,
)
from fetch_sources import fetch_all_sources

BJ_TZ = timezone(timedelta(hours=8))
SLOT_ORDER = {"morning": 0, "noon": 1, "evening": 2}
KEEP_DAYS = 45


def detect_slot(bj_now: datetime) -> str:
    hour = bj_now.hour
    if hour < 10:
        return "morning"
    if hour < 17:
        return "noon"
    return "evening"


def load_recent_titles(data_dir: pathlib.Path, current_edition_id: str) -> list[str]:
    latest_path = data_dir / "latest.json"
    if not latest_path.exists():
        return []
    try:
        latest = json.loads(latest_path.read_text(encoding="utf-8"))
        if latest.get("edition_id") == current_edition_id:
            return []
        return [it.get("title", "") for it in latest.get("items", []) if it.get("title")]
    except Exception:
        return []


def prune_old_editions(data_dir: pathlib.Path, bj_today: datetime.date) -> list[str]:
    cutoff = bj_today - timedelta(days=KEEP_DAYS)
    removed: list[str] = []
    for path in data_dir.glob("????-??-??-*.json"):
        date_part = path.name[:10]
        try:
            d = datetime.strptime(date_part, "%Y-%m-%d").date()
            if d < cutoff:
                path.unlink(missing_ok=True)
                removed.append(path.name)
        except ValueError:
            continue
    return removed


def rebuild_index(data_dir: pathlib.Path) -> list[dict[str, Any]]:
    editions: list[dict[str, Any]] = []
    for path in data_dir.glob("????-??-??-*.json"):
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            editions.append(
                {
                    "edition_id": obj["edition_id"],
                    "date": obj["date"],
                    "slot": obj["slot"],
                    "slot_label": obj["slot_label"],
                    "display_time": obj["display_time"],
                    "headline": obj.get("headline", ""),
                    "item_count": len(obj.get("items", [])),
                    "generated_at_bj": obj.get("generated_at_bj", ""),
                    "file": f"data/{path.name}",
                }
            )
        except Exception:
            continue

    editions.sort(
        key=lambda e: (e["date"], SLOT_ORDER.get(e["slot"], 0)),
        reverse=True,
    )
    index_payload = {
        "updated_at_bj": datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M"),
        "count": len(editions),
        "editions": editions,
    }
    (data_dir / "index.json").write_text(
        json.dumps(index_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return editions


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate scheduled daily brief JSON for PWA.")
    parser.add_argument(
        "--slot",
        choices=["auto", "morning", "noon", "evening"],
        default="auto",
        help="Target edition slot (default: auto by Beijing time).",
    )
    parser.add_argument(
        "--date",
        default="",
        help="Override Beijing date YYYY-MM-DD (optional).",
    )
    parser.add_argument(
        "--allow-fallback",
        action="store_true",
        help="Allow rule-based raw fallback if DEEPSEEK_API_KEY is missing.",
    )
    args = parser.parse_args()

    cfg_path = ROOT_DIR / "config" / "sources.json"
    config = json.loads(cfg_path.read_text(encoding="utf-8"))

    bj_now = datetime.now(BJ_TZ)
    bj_date = args.date.strip() or bj_now.strftime("%Y-%m-%d")
    bj_time = bj_now.strftime("%H:%M")
    slot = detect_slot(bj_now) if args.slot == "auto" else args.slot
    slot_cfg = config["meta"]["slots"][slot]
    edition_id = f"{bj_date}-{slot}"

    data_dir = ROOT_DIR / "docs" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)

    print(f"[1/4] Fetching sources for {edition_id} ({slot_cfg['label']})...")
    fetched = fetch_all_sources(config)
    stats = fetched["stats"]
    print(f"      Fetched {stats['total_items']} deduplicated items from {stats['ok_sources']}/{stats['total_sources']} sources.")

    if stats["total_items"] == 0:
        print("ERROR: Zero items fetched from all sources. Aborting without overwriting latest brief.", file=sys.stderr)
        return 1

    api_key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
    recent_titles = load_recent_titles(data_dir, edition_id)

    if api_key:
        print("[2/4] Calling DeepSeek API for editorial curation...")
        sys_prompt, usr_prompt, catalog = build_prompt_payload(
            slot=slot,
            slot_cfg=slot_cfg,
            bj_date=bj_date,
            bj_time=bj_time,
            fetched=fetched,
            recent_titles=recent_titles,
        )
        draft, llm_meta = call_deepseek_api(sys_prompt, usr_prompt, api_key=api_key)
        curated = hydrate_and_validate(draft, catalog)
        if not curated["items"]:
            print("WARN: DeepSeek returned 0 grounded items; falling back to raw preview.", file=sys.stderr)
            curated, llm_meta = build_fallback_brief(slot_cfg, fetched)
    else:
        if not args.allow_fallback:
            print("ERROR: DEEPSEEK_API_KEY is not set. Pass --allow-fallback for local raw preview.", file=sys.stderr)
            return 2
        print("[2/4] DEEPSEEK_API_KEY not set -> building local fallback preview...")
        curated, llm_meta = build_fallback_brief(slot_cfg, fetched)

    edition_doc: dict[str, Any] = {
        "edition_id": edition_id,
        "date": bj_date,
        "slot": slot,
        "slot_label": slot_cfg["label"],
        "display_time": slot_cfg["display_time"],
        "slot_role": slot_cfg["role"],
        "fund_focus": config["meta"]["fund_focus"],
        "generated_at_bj": bj_now.strftime("%Y-%m-%d %H:%M"),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "llm": llm_meta,
        "source_stats": stats,
        "source_status": fetched["source_status"],
        **curated,
    }

    print(f"[3/4] Writing docs/data/{edition_id}.json and updating index/latest...")
    edition_path = data_dir / f"{edition_id}.json"
    edition_json = json.dumps(edition_doc, ensure_ascii=False, indent=2)
    edition_path.write_text(edition_json, encoding="utf-8")

    # Prune old files and rebuild index
    removed = prune_old_editions(data_dir, bj_now.date())
    editions = rebuild_index(data_dir)

    # Latest always points to the newest edition in index
    if editions:
        newest_file = ROOT_DIR / "docs" / editions[0]["file"]
        (data_dir / "latest.json").write_text(
            newest_file.read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    else:
        (data_dir / "latest.json").write_text(edition_json, encoding="utf-8")

    print(
        f"[4/4] Done! Edition={edition_id}, items={len(curated['items'])}, "
        f"github={len(curated['github_hot'])}, bigtech={len(curated['bigtech_watch'])}, "
        f"mode={llm_meta['mode']}, pruned={len(removed)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
