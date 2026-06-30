"""OpenAlex 数据源：期刊 + 备选补全.

OpenAlex (https://openalex.org) 提供免费的开放学术数据。
对机器人期刊（T-RO / RA-L / IJRR）的覆盖比 DBLP 完整。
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
except ImportError:
    raise SystemExit("缺少依赖 requests，请先 pip install requests")

logger = logging.getLogger(__name__)


def _restore_abstract(inverted: dict[str, list[int]] | None) -> str | None:
    """OpenAlex 的 abstract 是 inverted index（{word: [positions]}），还原成文本."""
    if not inverted:
        return None
    word_pos: list[tuple[int, str]] = []
    for word, positions in inverted.items():
        for p in positions:
            word_pos.append((p, word))
    word_pos.sort()
    return " ".join(w for _, w in word_pos)


def _norm_doi(doi: str | None) -> str:
    if not doi:
        return ""
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", doi).strip()


def search_openalex_journal(
    venue: dict[str, Any],
    year: int,
    cfg: dict[str, Any],
    max_results: int = 200,
) -> list[dict[str, Any]]:
    """从 OpenAlex 拉取指定期刊/年份的论文.

    Returns: 论文列表（结构与 DBLP 输出一致，含 doi/title/authors/abstract/cited_by_count）。
    """
    source_id = venue.get("openalex_source_id")
    if not source_id:
        logger.warning("[OpenAlex] %s 未配置 openalex_source_id", venue.get("name"))
        return []

    base = cfg["base_url"].rstrip("/")
    per_page = min(cfg.get("per_page", 50), 200)
    interval = cfg.get("request_interval", 0.2)
    select = cfg.get("select")
    mailto = cfg.get("mailto")
    api_key = cfg.get("api_key")
    api_key_header = cfg.get("api_key_header", "X-API-Key")

    # 过滤条件
    filters = [
        f"primary_location.source.id:{source_id}",
        f"publication_year:{year}",
        "type:article",
    ]
    params: dict[str, Any] = {
        "filter": ",".join(filters),
        "sort": "cited_by_count:desc",
        "per_page": per_page,
    }
    if select:
        params["select"] = select
    if mailto:
        params["mailto"] = mailto

    url = f"{base}/works?{urllib.parse.urlencode(params)}"
    logger.info("[OpenAlex] %s %d 拉取中...", venue.get("name"), year)

    papers: list[dict[str, Any]] = []
    try:
        headers = {"User-Agent": "robotics-papers/0.1"}
        if api_key:
            headers[api_key_header] = api_key
            logger.info("[OpenAlex] 使用 API key (header: %s)", api_key_header)
        resp = requests.get(url, headers=headers, timeout=30)
        if resp.status_code != 200:
            logger.warning("[OpenAlex] %s %d HTTP %d", venue.get("name"), year, resp.status_code)
            return []
        data = resp.json()
    except Exception as e:
        logger.warning("[OpenAlex] %s 失败: %s", venue.get("name"), e)
        return []

    total = data.get("meta", {}).get("count", 0)
    logger.info("[OpenAlex] %s %d: 总计 %d 篇", venue.get("name"), year, total)

    for item in data.get("results", []):
        if len(papers) >= max_results:
            break
        doi = _norm_doi(item.get("doi"))
        title = item.get("title") or ""
        if not title:
            continue
        # 作者
        authors: list[str] = []
        affs: list[str] = []
        for a in item.get("authorships") or []:
            name = (a.get("author") or {}).get("display_name", "")
            if name:
                authors.append(name)
            for inst in a.get("institutions") or []:
                n = inst.get("display_name", "")
                if n and n not in affs:
                    affs.append(n)
        # 摘要
        abstract = _restore_abstract(item.get("abstract_inverted_index"))
        # 引用数
        cited = item.get("cited_by_count") or 0
        # 出版日期
        pub_date = item.get("publication_date")
        # arxiv_id：尝试从 locations / ids 提取
        arxiv_id = None
        for loc in item.get("locations") or []:
            src = (loc.get("source") or {})
            if src and src.get("type") == "repository":
                # repository source might be arxiv
                issn_l = src.get("issn_l", "")
                if "arxiv" in (src.get("display_name", "") or "").lower():
                    # 提取 ID
                    lid = loc.get("id") or ""
                    m = re.search(r"/(?:abs|pdf)/([\w.\-]+)", lid)
                    if m:
                        arxiv_id = m.group(1).replace(".pdf", "")
                        break
        # open access url
        oa = item.get("open_access") or {}
        oa_url = oa.get("oa_url") if isinstance(oa, dict) else None

        paper = {
            "title": title,
            "title_norm": re.sub(r"[^a-z0-9\s]", "", title.lower()).strip(),
            "authors": authors,
            "year": int(item.get("publication_year") or year),
            "venue": venue.get("full_name", venue.get("name")),
            "venue_short": venue.get("name"),
            "venue_type": "journal",
            "doi": doi,
            "arxiv_id": arxiv_id,
            "dblp_key": None,  # OpenAlex 不用 dblp_key
            "dblp_url": f"https://doi.org/{doi}" if doi else "",
            "openalex_id": item.get("id"),
            "openalex_url": item.get("id"),  # 形如 https://openalex.org/W...
            "abstract": abstract,
            "tldr": None,
            "citationCount": cited,
            "influentialCitationCount": 0,  # OpenAlex 无此字段
            "publicationDate": pub_date,
            "affiliations": affs if affs else None,
            "oa_url": oa_url,
            "source": "openalex",
        }
        papers.append(paper)

    time.sleep(interval)
    return papers
