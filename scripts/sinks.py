"""输出 sink：JSON 文件 / 飞书群推送."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def write_json(papers: list[dict[str, Any]], meta: dict[str, Any], cfg: dict[str, Any]) -> str:
    """把结果写到 JSON 文件，返回文件路径."""
    path = Path(cfg.get("path", "data/papers.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "meta": {
            **meta,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "count": len(papers),
        },
        "papers": papers,
    }
    if cfg.get("overwrite", True):
        # 写整个 payload
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        tmp.replace(path)
    else:
        # 追加模式：每篇一行 JSONL
        with path.open("a", encoding="utf-8") as f:
            for p in papers:
                row = {"meta": meta, "paper": p}
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
    logger.info("[Sink] JSON 写入 %s (%d 篇)", path, len(papers))
    return str(path)


def format_console(papers: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    """格式化控制台输出."""
    lines: list[str] = []
    lines.append("=" * 78)
    lines.append(f"  🤖 Robotics Papers · {meta.get('year')} · Top {len(papers)}")
    lines.append(f"  会议/期刊: {', '.join(meta.get('venues_searched', []))}")
    lines.append(f"  DBLP 命中: {meta.get('total_found', '?')} → 关键词过滤: {meta.get('total_filtered', '?')} → S2 补全: {meta.get('total_enriched', '?')}")
    lines.append("=" * 78)
    for i, p in enumerate(papers, 1):
        s = p.get("scores", {})
        title = p.get("title", "")
        venue = p.get("venue_short", "?")
        year = p.get("year", "?")
        cit = p.get("citationCount", 0)
        inf = p.get("influentialCitationCount", 0)
        lines.append(f"\n[{i}] ⭐{s.get('recommendation', 0):.2f}  ({venue} {year})  cites={cit} (inf={inf})")
        lines.append(f"    {title}")
        if p.get("tldr"):
            lines.append(f"    TLDR: {p['tldr']}")
        elif p.get("abstract"):
            lines.append(f"    Abs:  {p['abstract'][:200]}{'…' if len(p['abstract'])>200 else ''}")
        if p.get("abstract_zh"):
            lines.append(f"    中文: {p['abstract_zh'][:200]}{'…' if len(p['abstract_zh'])>200 else ''}")
        links = []
        if p.get("dblp_url"):
            links.append(f"[DBLP]({p['dblp_url']})")
        if p.get("arxiv_id"):
            links.append(f"[arXiv](https://arxiv.org/abs/{p['arxiv_id']})")
        if p.get("s2_url"):
            links.append(f"[S2]({p['s2_url']})")
        if p.get("doi"):
            links.append(f"[DOI](https://doi.org/{p['doi']})")
        if links:
            lines.append(f"    Links: {' · '.join(links)}")
        if p.get("matched_keywords"):
            lines.append(f"    KW: {', '.join(p['matched_keywords'][:6])}")
    lines.append("\n" + "=" * 78)
    return "\n".join(lines)


def format_feishu_card(papers: list[dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
    """生成飞书消息卡片（interactive card）payload."""
    elements: list[dict[str, Any]] = []
    for i, p in enumerate(papers, 1):
        s = p.get("scores", {})
        title = p.get("title", "")
        venue = p.get("venue_short", "?")
        year = p.get("year", "?")
        cit = p.get("citationCount", 0)

        # 主条目
        elements.append(
            {
                "tag": "div",
                "text": {
                    "tag": "lark_md",
                    "content": f"**[{i}] {title}**\n⭐ {s.get('recommendation', 0):.2f} · ({venue} {year}) · cites={cit}",
                },
            }
        )
        # 摘要
        tldr = p.get("tldr") or p.get("abstract")
        if tldr:
            short = tldr[:300] + ("…" if len(tldr) > 300 else "")
            elements.append({"tag": "div", "text": {"tag": "lark_md", "content": f"📝 {short}"}})
        zh = p.get("abstract_zh")
        if zh:
            short = zh[:200] + ("…" if len(zh) > 200 else "")
            elements.append({"tag": "div", "text": {"tag": "lark_md", "content": f"🇨🇳 {short}"}})
        # 链接
        links = []
        if p.get("dblp_url"):
            links.append(f"[DBLP]({p['dblp_url']})")
        if p.get("arxiv_id"):
            links.append(f"[arXiv](https://arxiv.org/abs/{p['arxiv_id']})")
        if p.get("s2_url"):
            links.append(f"[S2]({p['s2_url']})")
        if p.get("doi"):
            links.append(f"[DOI](https://doi.org/{p['doi']})")
        if links:
            elements.append({"tag": "div", "text": {"tag": "lark_md", "content": " · ".join(links)}})
        elements.append({"tag": "hr"})

    # 去掉最后一个 hr
    if elements and elements[-1].get("tag") == "hr":
        elements.pop()

    header_text = f"🤖 Robotics Papers · {meta.get('year')} · Top {len(papers)}"
    card = {
        "config": {"wide_screen_mode": True},
        "header": {
            "template": "blue",
            "title": {"tag": "plain_text", "content": header_text},
        },
        "elements": elements,
    }
    return card


def push_feishu(
    papers: list[dict[str, Any]],
    meta: dict[str, Any],
    cfg: dict[str, Any],
    sender: Any = None,
) -> bool:
    """推送到飞书群。需要外部传入 sender（callable，签名为 sender(chat_id, msg_type, content) -> bool）.

    为避免本模块依赖飞书 SDK，sender 由调用方注入。
    """
    chat_id = cfg.get("chat_id")
    if not chat_id:
        logger.warning("feishu sink 未配置 chat_id，跳过推送")
        return False
    max_per = cfg.get("max_per_message", 8)
    fmt = cfg.get("format", "card")
    if sender is None:
        logger.warning("feishu sink 未注入 sender，跳过推送")
        return False

    # 切批
    for start in range(0, len(papers), max_per):
        batch = papers[start : start + max_per]
        if fmt == "card":
            content = json.dumps(format_feishu_card(batch, meta), ensure_ascii=False)
            ok = sender(chat_id, "interactive", content)
        else:
            lines = [f"🤖 Robotics Papers · {meta.get('year')} (Top {len(batch)})\n"]
            for i, p in enumerate(batch, start + 1):
                s = p.get("scores", {})
                lines.append(
                    f"[{i}] {p.get('title','')}\n"
                    f"    ⭐{s.get('recommendation',0):.2f} · {p.get('venue_short','?')} {p.get('year','?')} · cites={p.get('citationCount',0)}"
                )
                if p.get("tldr"):
                    lines.append(f"    {p['tldr'][:200]}")
                links = []
                if p.get("dblp_url"):
                    links.append(p["dblp_url"])
                if p.get("arxiv_id"):
                    links.append(f"https://arxiv.org/abs/{p['arxiv_id']}")
                if links:
                    lines.append(f"    🔗 {'  '.join(links)}")
            content = "\n".join(lines)
            ok = sender(chat_id, "text", content)
        if not ok:
            return False
    return True
