"""S2 响应缓存：按 DOI/ArXiv 缓存到本地 JSON，避免重复请求触发限流."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _cache_path() -> Path:
    # 默认放 ~/.cache/robotics-papers/s2_cache.json
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    p = Path(base) / "robotics-papers" / "s2_cache.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def _load() -> dict[str, Any]:
    p = _cache_path()
    if not p.exists():
        return {}
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save(d: dict[str, Any]) -> None:
    p = _cache_path()
    tmp = p.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    tmp.replace(p)


def key(s2_id: str) -> str:
    return hashlib.sha1(s2_id.encode("utf-8")).hexdigest()[:16]


def get(s2_id: str) -> dict[str, Any] | None:
    d = _load()
    entry = d.get(key(s2_id))
    if not entry:
        return None
    # 缓存 7 天
    age = time.time() - entry.get("ts", 0)
    if age > 7 * 24 * 3600:
        return None
    return entry.get("data")


def put(s2_id: str, data: dict[str, Any] | None) -> None:
    d = _load()
    d[key(s2_id)] = {"ts": time.time(), "data": data}
    _save(d)


def stats() -> dict[str, int]:
    d = _load()
    valid = 0
    for v in d.values():
        if v.get("data"):
            valid += 1
    return {"total": len(d), "valid": valid, "path": str(_cache_path())}
