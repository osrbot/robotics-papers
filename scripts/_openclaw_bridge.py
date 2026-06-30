"""OpenClaw 桥接：CLI 调用时如果环境中有 OpenClaw 工具，直接推飞书.

MVP 阶段不强依赖，提供 fallback 行为。
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

logger = logging.getLogger(__name__)


def send_feishu(papers: list[dict[str, Any]], meta: dict[str, Any], cfg: dict[str, Any]) -> bool:
    """从 CLI 推送飞书.

    策略：
    1. 优先用环境变量 FEISHU_TENANT_ACCESS_TOKEN 调 OpenAPI
    2. 否则用 FEISHU_WEBHOOK_URL（飞书机器人 webhook）
    3. 都没有则失败
    """
    chat_id = cfg.get("chat_id")
    if not chat_id:
        logger.warning("未配置 chat_id，跳过推送")
        return False

    from .sinks import format_feishu_card, format_console

    fmt = cfg.get("format", "card")
    max_per = cfg.get("max_per_message", 8)

    webhook = os.environ.get("FEISHU_WEBHOOK_URL")
    token = os.environ.get("FEISHU_TENANT_ACCESS_TOKEN")

    if not webhook and not token:
        logger.warning(
            "未设置 FEISHU_WEBHOOK_URL 或 FEISHU_TENANT_ACCESS_TOKEN，无法推送"
        )
        return False

    success_all = True
    for start in range(0, len(papers), max_per):
        batch = papers[start : start + max_per]
        if fmt == "card":
            card = format_feishu_card(batch, meta)
            content = json.dumps(card, ensure_ascii=False)
            msg_type = "interactive"
        else:
            content = format_console(batch, meta)
            msg_type = "text"

        ok = False
        if webhook:
            ok = _send_webhook(webhook, msg_type, content)
        elif token and chat_id:
            ok = _send_openapi(token, chat_id, msg_type, content)
        if not ok:
            success_all = False
    return success_all


def _send_webhook(webhook_url: str, msg_type: str, content: str) -> bool:
    import requests

    if msg_type == "text":
        payload = {"msg_type": "text", "content": {"text": content}}
    else:
        payload = {"msg_type": "interactive", "card": json.loads(content)}
    try:
        r = requests.post(webhook_url, json=payload, timeout=15)
        r.raise_for_status()
        return True
    except Exception as e:
        logger.error("Webhook 推送失败: %s", e)
        return False


def _send_openapi(token: str, chat_id: str, msg_type: str, content: str) -> bool:
    import requests

    url = f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json; charset=utf-8",
    }
    body = {
        "receive_id": chat_id,
        "msg_type": msg_type,
        "content": content,
    }
    try:
        r = requests.post(url, headers=headers, json=body, timeout=15)
        r.raise_for_status()
        return True
    except Exception as e:
        logger.error("OpenAPI 推送失败: %s", e)
        return False
