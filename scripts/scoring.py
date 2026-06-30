"""评分：相关性 + 热门度 + 质量.

三维评分（与原 evil-read-arxiv/conf-papers 一致，无新近性维度）：
- relevance:  标题/摘要与关键词的匹配
- popularity: influential citation 优先
- quality:    abstract 长度/创新词
"""

from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger(__name__)


# 创新性 / 质量信号词
_QUALITY_POSITIVE = [
    "novel", "state-of-the-art", "sota", "first", "new", "propose", "introduce",
    "outperform", "achieve", "demonstrate", "effective", "efficient", "robust",
    "generalize", "real-world", "zero-shot", "few-shot", "large-scale",
    "we present", "we introduce", "we propose",
]
_QUALITY_NEGATIVE = [
    "preliminary", "work in progress", "ongoing", "limited", "fail to", "cannot",
    "unable to", "weak", "poor",
]


def _kw_hits(text: str, kws: list[str]) -> tuple[int, list[str]]:
    if not text:
        return 0, []
    t = text.lower()
    hits, matched = 0, []
    for kw in kws:
        kl = kw.lower()
        if kl in t:
            hits += 1
            matched.append(kw)
    return hits, matched


def calculate_relevance(
    paper: dict[str, Any],
    keywords: list[str],
    excluded_keywords: list[str],
    arxiv_categories: list[str] | None = None,
) -> tuple[float, list[str]]:
    """返回 (relevance_score 0-10, matched_keywords)."""
    title = paper.get("title", "") or ""
    abstract = paper.get("abstract", "") or ""
    tldr = paper.get("tldr", "") or ""

    # 排除关键词：直接置 0
    tl = title.lower()
    if any(ex.lower() in tl for ex in excluded_keywords):
        return 0.0, []

    title_hits, kw_title = _kw_hits(title, keywords)
    abs_hits, kw_abs = _kw_hits(abstract, keywords)
    tldr_hits, kw_tldr = _kw_hits(tldr, keywords)

    # 标题命中权重大
    score = title_hits * 2.0 + abs_hits * 1.0 + tldr_hits * 1.5

    # arXiv 分类匹配加分（如果有）
    if arxiv_categories:
        paper_cats = set(paper.get("arxiv_categories") or [])
        if paper_cats and any(c in paper_cats for c in arxiv_categories):
            score += 1.5

    # 限制在 0-10
    score = min(score, 10.0)
    matched = list(set(kw_title + kw_abs + kw_tldr))
    return score, matched


def calculate_popularity(paper: dict[str, Any], cfg: dict[str, Any]) -> float:
    """基于 influential + normal citation 的热门度，0-10."""
    inf = paper.get("influentialCitationCount") or 0
    cit = paper.get("citationCount") or 0
    inf_full = cfg.get("influential_citation_full_score", 100)
    nor_full = cfg.get("normal_citation_full_score", 200)

    if inf > 0:
        score = min(inf / (inf_full / 10.0), 10.0)
    elif cit > 0:
        score = min(cit / (nor_full / 10.0), 7.0)
    else:
        score = 0.0
    return round(score, 2)


def calculate_quality(paper: dict[str, Any]) -> float:
    """从 abstract/tldr 推断质量，0-10."""
    text = (paper.get("abstract") or "") + " " + (paper.get("tldr") or "")
    if not text.strip():
        return 0.0
    t = text.lower()
    pos = sum(1 for w in _QUALITY_POSITIVE if w in t)
    neg = sum(1 for w in _QUALITY_NEGATIVE if w in t)
    length = len(text)

    # 基础分：长度（500-3000 字符通常较完整）
    if length < 100:
        base = 2.0
    elif length < 500:
        base = 4.0
    elif length < 2000:
        base = 6.0
    else:
        base = 7.0

    score = base + pos * 0.4 - neg * 0.6
    return round(max(0.0, min(score, 10.0)), 2)


def score_papers(
    papers: list[dict[str, Any]],
    keywords: list[str],
    excluded_keywords: list[str],
    scoring_cfg: dict[str, Any],
) -> list[dict[str, Any]]:
    """给所有论文打分并附加 scores 字段，0 分会被过滤."""
    w_rel = scoring_cfg.get("relevance_weight", 0.4)
    w_pop = scoring_cfg.get("popularity_weight", 0.4)
    w_qual = scoring_cfg.get("quality_weight", 0.2)

    scored: list[dict[str, Any]] = []
    for p in papers:
        arxiv_cats = []
        if p.get("venue_type") == "conference" or p.get("venue_type") == "journal":
            # 顶会论文主要在 cs.RO
            arxiv_cats = ["cs.RO"]
        rel, matched_kws = calculate_relevance(p, keywords, excluded_keywords, arxiv_cats)
        if rel == 0:
            continue
        pop = calculate_popularity(p, scoring_cfg)
        qual = calculate_quality(p)
        final = round(rel * w_rel + pop * w_pop + qual * w_qual, 2)
        p["scores"] = {
            "relevance": round(rel, 2),
            "popularity": round(pop, 2),
            "quality": round(qual, 2),
            "recommendation": final,
        }
        p["matched_keywords"] = matched_kws
        scored.append(p)

    scored.sort(key=lambda x: x["scores"]["recommendation"], reverse=True)
    logger.info("[Score] %d 篇论文已评分", len(scored))
    return scored
