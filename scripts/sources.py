"""数据源：DBLP + Semantic Scholar.

- DBLP: 提供权威的会议/期刊论文列表
- Semantic Scholar: 补充 abstract、citation、TLDR、arxiv_id 等

S2 补全策略（从快到慢）：
1. 优先用 DOI/ArXiv ID 通过 S2 paper/batch endpoint 精确查询（几乎不限流）
2. 都没有再走 title 搜索（会限流）
"""

from __future__ import annotations

import json
import logging
import re
import time
import urllib.parse
from typing import Any

try:
    import requests
except ImportError:  # pragma: no cover - 显式报错优于运行时崩
    raise SystemExit("缺少依赖 requests，请先 pip install requests")

from . import s2_cache

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# DBLP
# ---------------------------------------------------------------------------

DBLP_SEARCH_URL = "https://dblp.org/search/publ/api"


def _norm_title(s: str) -> str:
    """归一化标题，用于去重."""
    return re.sub(r"[^a-z0-9\s]", "", s.lower()).strip()


def search_dblp_venue(
    venue: dict[str, Any],
    year: int,
    max_results: int = 1000,
    max_retries: int = 3,
) -> list[dict[str, Any]]:
    """从 DBLP search API 拉取指定 venue/year 的全部论文.

    优先用 toc 查询，失败则用 venue+year 兜底。期刊因为 toc 按卷号不是年份，
    所以对 toc_usable=false 的 venue 走 venue+year 模式。
    """
    name = venue["name"]
    toc_usable = venue.get("toc_usable", True)
    toc_tpl = venue.get("dblp_toc", "")
    venue_q = venue.get("dblp_venue", name)

    queries: list[str] = []
    if toc_usable and toc_tpl:
        toc_path = toc_tpl.format(year=year)
        queries.append(f"toc:db/{toc_path}:")
    # 总是加 venue+year 作为兜底
    queries.append(f"venue:{venue_q} year:{year}")

    papers: list[dict[str, Any]] = []
    seen_keys: set[str] = set()

    for q in queries:
        papers = []
        offset = 0
        batch = min(max_results, 1000)

        while offset < max_results:
            params = {"q": q, "format": "json", "h": batch, "f": offset}
            url = f"{DBLP_SEARCH_URL}?{urllib.parse.urlencode(params)}"
            logger.info("[DBLP] %s %d offset=%d q=%s", name, year, offset, q[:50])

            ok = False
            for attempt in range(max_retries):
                try:
                    resp = requests.get(url, headers={"User-Agent": "robotics-papers/0.1"}, timeout=60)
                    resp.raise_for_status()
                    data = resp.json()
                    ok = True
                    break
                except Exception as e:
                    wait = (2**attempt) * 3
                    logger.warning("[DBLP] %s 重试 %d/%d: %s", name, attempt + 1, max_retries, e)
                    if attempt < max_retries - 1:
                        time.sleep(wait)

            if not ok:
                logger.warning("[DBLP] %s query 失败: %s", name, q[:50])
                break

            hits = data.get("result", {}).get("hits", {})
            total = int(hits.get("@total", 0))
            hit_list = hits.get("hit", [])
            if not hit_list:
                break

            for hit in hit_list:
                info = hit.get("info", {})
                title = info.get("title", "").rstrip(".").strip()
                if not title:
                    continue

                # 作者
                authors_raw = info.get("authors", {}).get("author", [])
                if isinstance(authors_raw, dict):
                    authors_raw = [authors_raw]
                authors = [a.get("text", "") for a in authors_raw if a.get("text")]

                # 论文指纹
                key = info.get("key", "")
                doi = info.get("doi", "")
                ee_list = info.get("ee", [])
                if isinstance(ee_list, str):
                    ee_list = [ee_list]
                arxiv_id = None
                for ee in ee_list:
                    m = re.search(r"arxiv\.org/(?:abs|pdf)/([\w./\-]+)", ee)
                    if m:
                        arxiv_id = m.group(1).replace(".pdf", "")
                        break

                paper = {
                    "title": title,
                    "title_norm": _norm_title(title),
                    "authors": authors,
                    "year": int(info.get("year") or year),
                    "venue": info.get("venue", name),
                    "venue_short": name,
                    "venue_type": venue.get("type", "conference"),
                    "doi": doi,
                    "arxiv_id": arxiv_id,
                    "dblp_key": key,
                    "dblp_url": info.get("url", ""),
                    "source": "dblp",
                }
                # 去重：dblp_key 优先
                if key and key in seen_keys:
                    continue
                if key:
                    seen_keys.add(key)
                papers.append(paper)

            offset += len(hit_list)
            if offset >= total or offset >= max_results:
                break
            time.sleep(0.3)

        if papers:
            logger.info("[DBLP] %s %d: 找到 %d 篇", name, year, len(papers))
            return papers
        # 0 结果，尝试下一个 query

    logger.warning("[DBLP] %s %d: 无结果", name, year)
    return []


# ---------------------------------------------------------------------------
# Semantic Scholar
# ---------------------------------------------------------------------------


def _title_similarity(a: str, b: str) -> float:
    a_norm = _norm_title(a)
    b_norm = _norm_title(b)
    if not a_norm or not b_norm:
        return 0.0
    wa, wb = set(a_norm.split()), set(b_norm.split())
    if not wa or not wb:
        return 0.0
    return len(wa & wb) / len(wa | wb)


def _apply_s2_data(paper: dict[str, Any], data: dict[str, Any]) -> bool:
    """把 S2 返回的 paper 数据写回到原 paper dict。返回是否成功写入。"""
    if not data:
        return False
    paper["abstract"] = data.get("abstract")
    tldr = data.get("tldr")
    paper["tldr"] = tldr.get("text") if isinstance(tldr, dict) else tldr
    paper["citationCount"] = data.get("citationCount") or 0
    paper["influentialCitationCount"] = data.get("influentialCitationCount") or 0
    paper["s2_url"] = data.get("url", "")
    paper["fieldsOfStudy"] = data.get("fieldsOfStudy") or []
    paper["publicationDate"] = data.get("publicationDate")
    ext = data.get("externalIds") or {}
    if ext.get("ArXiv") and not paper.get("arxiv_id"):
        paper["arxiv_id"] = ext["ArXiv"]
    if ext.get("DOI") and not paper.get("doi"):
        paper["doi"] = ext["DOI"]
    # 机构
    affs: list[str] = []
    for a in data.get("authors") or []:
        for af in a.get("affiliations") or []:
            name = af.get("name", "") if isinstance(af, dict) else str(af)
            if name and name not in affs:
                affs.append(name)
    if affs:
        paper["affiliations"] = affs
    paper["s2_matched"] = True
    return True


def _s2_id_for(paper: dict[str, Any]) -> str | None:
    """生成 S2 batch 接受的 ID（DOI:xxx / ArXiv:xxx 优先）。"""
    if paper.get("doi"):
        d = paper["doi"].strip()
        # S2 不接受 URL 形式，要纯 DOI
        d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
        return f"DOI:{d}"
    if paper.get("arxiv_id"):
        a = paper["arxiv_id"]
        a = re.sub(r"v\d+$", "", a)  # 去掉版本号
        return f"ArXiv:{a}"
    return None


def enrich_with_s2(
    papers: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """用 Semantic Scholar 补全每篇论文.

    策略：
    1. 优先用 DOI/ArXiv ID 走 batch endpoint（快、几乎不限流）
    2. 失败/无 ID 的再走 title 搜索（慢、可能限流）
    """
    base = cfg["base_url"].rstrip("/")
    batch_url = base + cfg["batch_endpoint"]
    search_url = base + cfg["search_endpoint"]
    fields = cfg["fields"]
    headers = {"User-Agent": "robotics-papers/0.1"}
    if cfg.get("api_key"):
        headers["x-api-key"] = cfg["api_key"]
    wait_429 = cfg.get("rate_limit_wait_seconds", 30)
    interval = cfg.get("request_interval", 1.2)
    max_429_retries = cfg.get("max_429_retries", 3)  # 连续 429 几次后跳过
    enriched = 0
    total = len(papers)

    # 准备默认值
    for p in papers:
        p.setdefault("abstract", None)
        p.setdefault("tldr", None)
        p.setdefault("citationCount", 0)
        p.setdefault("influentialCitationCount", 0)
        p.setdefault("s2_matched", False)

    # 1) ID 精确查询阶段：优先用 DOI/ArXiv ID 走 paper endpoint（限流比搜索松）
    by_id: dict[str, dict[str, Any]] = {}
    for p in papers:
        sid = _s2_id_for(p)
        if sid:
            by_id.setdefault(sid, p)

    if by_id:
        logger.info("[S2] ID 阶段: %d 篇有 ID", len(by_id))
        cache_hits = 0
        for sid, p in by_id.items():
            # 先查缓存
            cached = s2_cache.get(sid)
            if cached is not None:
                if _apply_s2_data(p, cached):
                    enriched += 1
                    cache_hits += 1
                continue
            # 缓存未命中，走网络
            url = f"{base}{cfg['paper_endpoint']}/{urllib.parse.quote(sid, safe=':')}"
            params = {"fields": fields}
            ok = False
            data = None
            for attempt in range(3):
                try:
                    resp = requests.get(url, params=params, headers=headers, timeout=15)
                    if resp.status_code == 429:
                        logger.warning("[S2] 限流，等待 %ds...", wait_429)
                        time.sleep(wait_429)
                        continue
                    if resp.status_code == 404:
                        s2_cache.put(sid, None)  # 缓存负结果
                        break
                    resp.raise_for_status()
                    data = resp.json()
                    ok = True
                    break
                except Exception as e:
                    if attempt < 2:
                        time.sleep(2**attempt)
                    else:
                        logger.debug("[S2] ID 失败: %s | %s", sid, e)
                time.sleep(interval)
            if data is not None:
                s2_cache.put(sid, data)
                if _apply_s2_data(p, data):
                    enriched += 1
            time.sleep(interval)
        logger.info("[S2] ID 补全 %d 篇（缓存命中 %d）", enriched, cache_hits)

    # 2) title 搜索阶段：剩下没匹配上的用 title 搜索（限流严格，仅作 fallback）
    unmatched = [p for p in papers if not p.get("s2_matched")]
    if not unmatched:
        logger.info("[S2] 全部 ID 命中，无需 title 搜索")
        return papers

    logger.info("[S2] title 搜索阶段: %d 篇", len(unmatched))
    for i, paper in enumerate(unmatched, 1):
        title = paper.get("title", "")
        if not title:
            continue
        if i % 10 == 0:
            logger.info("[S2] title 进度 %d/%d", i, len(unmatched))
        # title 也走缓存
        cache_key = "title:" + _norm_title(title)
        cached = s2_cache.get(cache_key)
        if cached is not None:
            if _apply_s2_data(paper, cached):
                enriched += 1
            continue
        params = {"query": title, "limit": 3, "fields": fields}
        matched = False
        data = None
        for attempt in range(3):
            try:
                resp = requests.get(search_url, params=params, headers=headers, timeout=15)
                if resp.status_code == 429:
                    logger.warning("[S2] 限流，等待 %ds...", wait_429)
                    time.sleep(wait_429)
                    continue
                resp.raise_for_status()
                data = resp.json()
                break
            except Exception as e:
                if attempt < 2:
                    time.sleep(2**attempt)
                else:
                    logger.debug("[S2] title 失败: %s | %s", title[:50], e)
                break
        if data is not None:
            s2_cache.put(cache_key, data)
            results = (data or {}).get("data", [])
            best, best_sim = None, 0.0
            for r in results:
                sim = _title_similarity(title, r.get("title", ""))
                if sim > best_sim:
                    best, best_sim = r, sim
            if best and best_sim >= 0.6:
                if _apply_s2_data(paper, best):
                    paper["s2_title_similarity"] = round(best_sim, 2)
                    enriched += 1
        time.sleep(interval)

    logger.info("[S2] 补全完成 %d/%d", enriched, total)
    return papers
