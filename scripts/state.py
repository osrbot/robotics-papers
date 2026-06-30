"""状态/去重管理：已推送论文指纹持久化."""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def paper_fingerprint(paper: dict[str, Any], priority: list[str]) -> str | None:
    """按 priority 顺序取一个稳定 ID 作为论文指纹."""
    for key in priority:
        val = paper.get(key)
        if val:
            return f"{key}:{val}" if key != "title_norm" else f"title:{val}"
    return None


def load_state(path: str | Path) -> dict[str, Any]:
    """加载状态文件，不存在则返回空结构."""
    p = Path(path)
    if not p.exists():
        return {"version": 1, "seen": {}, "last_run": None}
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        logger.warning("状态文件读取失败: %s", e)
        return {"version": 1, "seen": {}, "last_run": None}


def save_state(path: str | Path, state: dict[str, Any]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    tmp.replace(p)
    logger.info("状态已保存: %s (累计已见 %d 篇)", p, len(state.get("seen", {})))


def filter_new(
    papers: list[dict[str, Any]],
    state: dict[str, Any],
    priority: list[str],
) -> list[dict[str, Any]]:
    """过滤掉已经推送过的论文，更新 state."""
    seen = state.setdefault("seen", {})
    fresh = []
    for p in papers:
        fp = paper_fingerprint(p, priority)
        if not fp:
            # 没有稳定 ID 的论文也要保留（不重复）
            fresh.append(p)
            continue
        if fp in seen:
            continue
        seen[fp] = {
            "title": p.get("title"),
            "venue": p.get("venue_short"),
            "year": p.get("year"),
            "pushed_at": None,  # 由调用方写入
        }
        fresh.append(p)
    logger.info("[State] 去重后剩余 %d 篇", len(fresh))
    return fresh


def mark_pushed(state: dict[str, Any], papers: list[dict[str, Any]], priority: list[str]) -> None:
    """在推送成功后更新 pushed_at 时间戳."""
    import datetime as _dt

    now = _dt.datetime.now(_dt.timezone.utc).isoformat()
    seen = state.setdefault("seen", {})
    for p in papers:
        fp = paper_fingerprint(p, priority)
        if fp and fp in seen:
            seen[fp]["pushed_at"] = now
    state["last_run"] = now
