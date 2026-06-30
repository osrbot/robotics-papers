"""核心搜索流程：拉取 → 过滤 → 补全 → 评分 → 翻译 → 去重 → 输出."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

from . import __version__
from .openalex import search_openalex_journal
from .scoring import score_papers
from .sources import enrich_with_s2, search_dblp_venue
from .state import filter_new, load_state, mark_pushed, save_state
from .translate import translate_abstracts

logger = logging.getLogger(__name__)


def load_config(path: str | Path) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"配置文件不存在: {p}")
    with p.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def get_venue(cfg: dict[str, Any], name: str) -> dict[str, Any] | None:
    for v in cfg["venues"]["conferences"] + cfg["venues"]["journals"]:
        if v["name"].upper() == name.upper():
            return v
    return None


def fetch_venue_papers(venue: dict[str, Any], year: int, cfg: dict[str, Any], max_results: int) -> list[dict[str, Any]]:
    """根据 venue 类型选择数据源.

    - conference: DBLP
    - journal: OpenAlex（DBLP 期刊支持不完善）
    """
    v_type = venue.get("type", "conference")
    if v_type == "journal":
        if not venue.get("enabled", True):
            logger.info("期刊 %s 未启用（enabled=false）", venue["name"])
            return []
        oa_cfg = cfg.get("openalex", {})
        return search_openalex_journal(venue, year, oa_cfg, max_results=max_results)
    return search_dblp_venue(venue, year, max_results=max_results)


def search(
    cfg: dict[str, Any],
    *,
    year: int | None = None,
    venues: list[str] | None = None,
    top_n: int | None = None,
    skip_enrichment: bool = False,
    skip_translation: bool = False,
    skip_dedup: bool = False,
    state_path: str | Path | None = None,
    mark_on_pushed: bool = True,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """主入口：执行一次完整检索，返回 (papers, meta)."""
    defaults = cfg.get("defaults", {})
    year = year or defaults.get("year")
    top_n = top_n or defaults.get("top_n", 10)
    venues = venues or defaults.get("venues") or []
    if not year:
        raise ValueError("未指定年份（CLI --year 或配置 defaults.year）")
    if not venues:
        raise ValueError("未指定会议（CLI --venues 或配置 defaults.venues）")

    venue_objs = []
    for vname in venues:
        v = get_venue(cfg, vname)
        if v:
            if v.get("enabled", True):
                venue_objs.append(v)
            else:
                logger.info("跳过未启用的 venue: %s", vname)
        else:
            logger.warning("未知会议/期刊: %s", vname)

    # 1. 按 venue 类型选择数据源拉取（会议走 DBLP，期刊走 OpenAlex）
    all_papers: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for v in venue_objs:
        papers = fetch_venue_papers(v, year, cfg, defaults.get("max_per_venue", 500))
        for p in papers:
            # 论文指纹：dblp_key / doi / openalex_id
            k = p.get("dblp_key") or p.get("doi") or p.get("openalex_id") or p.get("title_norm")
            if k in seen_keys:
                continue
            seen_keys.add(k)
            all_papers.append(p)
    total_found = len(all_papers)
    logger.info("拉取共 %d 篇（会议 DBLP + 期刊 OpenAlex）", total_found)

    # 2. 关键词轻量过滤（粗筛，按标题）
    keywords = cfg.get("keywords", [])
    excluded = cfg.get("excluded_keywords", [])
    coarse: list[dict[str, Any]] = []
    for p in all_papers:
        title_lower = (p.get("title") or "").lower()
        if any(ex.lower() in title_lower for ex in excluded):
            continue
        # 至少一个关键词命中标题（避免对全量做 S2 查询）
        if any(kw.lower() in title_lower for kw in keywords):
            coarse.append(p)
    # 如果粗筛结果太少（< 20），回退保留全部非排除的（让 S2 补全后再过滤）
    if len(coarse) < 20:
        logger.info("粗筛过少 (%d)，回退保留全部 %d 篇", len(coarse), len(all_papers))
        coarse = [p for p in all_papers if not any(ex.lower() in (p.get("title") or "").lower() for ex in excluded)]
    total_filtered = len(coarse)
    logger.info("粗筛后剩余 %d 篇", total_filtered)

    # 3. 标题预评分 + 取 S2 候选（仅补全 top_candidates 个，控制 S2 调用量）
    s2_cfg = cfg.get("semantic_scholar", {})
    top_candidates = s2_cfg.get("top_candidates_for_enrichment", 30)
    # 用标题先打分
    prelim = score_papers(coarse, keywords, excluded, cfg.get("scoring", {}))
    prelim.sort(key=lambda x: x["scores"]["recommendation"], reverse=True)
    candidates_for_s2 = prelim[:top_candidates]

    # 4. S2 补全（只对候选）
    if not skip_enrichment:
        candidates_for_s2 = enrich_with_s2(candidates_for_s2, s2_cfg)
    total_enriched = sum(1 for p in candidates_for_s2 if p.get("s2_matched"))

    # 5. 用 abstract 重新评分
    scored = score_papers(candidates_for_s2, keywords, excluded, cfg.get("scoring", {}))
    if not scored:
        return [], {
            "year": year,
            "venues_searched": [v["name"] for v in venue_objs],
            "total_found": total_found,
            "total_filtered": total_filtered,
            "total_enriched": total_enriched,
        }
    filtered = scored  # 后续使用 filtered 别名

    # 6. 翻译（如果启用）
    if not skip_translation:
        translate_abstracts(scored, cfg.get("translation", {}))

    # 7. 去重 + 更新状态
    st_path = state_path or cfg.get("state", {}).get("file", "data/state.json")
    priority = cfg.get("state", {}).get("id_field_priority", ["dblp_key", "doi", "arxiv_id"])
    if skip_dedup:
        final = filtered
    else:
        st = load_state(st_path)
        final = filter_new(filtered, st, priority)
        # 立即保存（去重即记录）
        if mark_on_pushed:
            mark_pushed(st, final, priority)
            save_state(st_path, st)

    # 8. 取 top N
    final = final[:top_n]

    meta = {
        "year": year,
        "venues_searched": [v["name"] for v in venue_objs],
        "total_found": total_found,
        "total_filtered": total_filtered,
        "total_enriched": total_enriched,
        "top_n": top_n,
        "version": __version__,
    }
    return final, meta


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="robotics-papers",
        description="🤖 机器人顶会/顶刊论文后端检索服务",
    )
    p.add_argument("--config", "-c", default="robotics-papers.yaml", help="配置文件路径")
    p.add_argument("--year", "-y", type=int, help="检索年份（覆盖配置）")
    p.add_argument(
        "--venues",
        "-v",
        help="逗号分隔的会议/期刊列表（覆盖配置），如 ICRA,IROS,RSS,T-RO",
    )
    p.add_argument("--top-n", "-n", type=int, help="返回论文数量（覆盖配置）")
    p.add_argument("--output", "-o", help="JSON 输出文件路径（覆盖配置）")
    p.add_argument("--state", help="状态文件路径（覆盖配置）")
    p.add_argument("--no-enrich", action="store_true", help="跳过 Semantic Scholar 补全")
    p.add_argument("--no-translate", action="store_true", help="跳过中文摘要翻译")
    p.add_argument("--no-dedup", action="store_true", help="不去重，强制全量输出")
    p.add_argument("--print-only", action="store_true", help="只打印控制台摘要，不写文件")
    p.add_argument("--feishu", action="store_true", help="推送到飞书（需要在环境或配置中提供 chat_id）")
    p.add_argument("--feishu-chat", help="飞书群 chat_id（覆盖配置）")
    p.add_argument("--verbose", "-V", action="store_true", help="DEBUG 日志")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stderr,
    )


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    setup_logging(args.verbose)

    cfg = load_config(args.config)
    venues = [v.strip() for v in args.venues.split(",")] if args.venues else None

    papers, meta = search(
        cfg,
        year=args.year,
        venues=venues,
        top_n=args.top_n,
        skip_enrichment=args.no_enrich,
        skip_translation=args.no_translate,
        skip_dedup=args.no_dedup,
        state_path=args.state,
    )

    # 控制台输出
    from .sinks import format_console
    print(format_console(papers, meta))

    # JSON 输出
    if not args.print_only:
        from .sinks import write_json
        sink_cfg = cfg.get("sinks", {}).get("file", {})
        if args.output:
            sink_cfg = {**sink_cfg, "path": args.output}
        if sink_cfg.get("enabled", True):
            write_json(papers, meta, sink_cfg)

    # 飞书推送
    if args.feishu or cfg.get("sinks", {}).get("feishu", {}).get("enabled", False):
        feishu_cfg = {**cfg.get("sinks", {}).get("feishu", {})}
        if args.feishu_chat:
            feishu_cfg["chat_id"] = args.feishu_chat
        if feishu_cfg.get("chat_id"):
            try:
                # 尝试加载 OpenClaw message 工具
                from ._openclaw_bridge import send_feishu  # type: ignore
                ok = send_feishu(papers, meta, feishu_cfg)
                if ok:
                    logger.info("已推送到飞书群")
            except ImportError:
                logger.warning("未找到 _openclaw_bridge，飞书推送跳过")
        else:
            logger.warning("feishu 推送未配置 chat_id，跳过")

    return 0


if __name__ == "__main__":
    sys.exit(main())
