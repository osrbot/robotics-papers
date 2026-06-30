"""中文摘要翻译（可选，需要外部 LLM 接入）.

支持的 provider:
- MiniMax（默认，OpenAI 兼容）
- openai
- anthropic
- ollama（本地）
- none（关闭）

MiniMax 默认 base_url 假设为 https://api.minimaxi.com/v1
（兼容 OpenAI 协议，可用 OPENAI Python SDK 或 requests 调用）。
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


def _load_cache(path: str | Path) -> dict[str, str]:
    p = Path(path)
    if not p.exists():
        return {}
    try:
        with p.open("r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_cache(path: str | Path, cache: dict[str, str]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    tmp.replace(p)


def _call_openai_compatible(
    base_url: str,
    api_key: str,
    model: str,
    text: str,
    target_lang: str,
    system_prompt: str | None = None,
    timeout: float = 30.0,
) -> str | None:
    """调用任何 OpenAI 兼容的 chat completions 接口（适用于 MiniMax / OpenAI / 国产模型等）."""
    try:
        import requests
    except ImportError:
        return None
    if not api_key:
        logger.warning("未提供 api_key，跳过")
        return None
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    prompt = (
        f"Translate the following academic abstract to {target_lang}. "
        "Keep technical terms (e.g., SLAM, VLA, manipulation, humanoid) in English where appropriate. "
        "Output ONLY the translation, no preamble or commentary."
    )
    messages: list[dict[str, str]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": f"{prompt}\n\n{text}"})
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": 1024,
    }
    try:
        r = requests.post(url, headers=headers, json=payload, timeout=timeout)
        r.raise_for_status()
        data = r.json()
        return (data["choices"][0]["message"]["content"] or "").strip()
    except Exception as e:
        logger.warning("OpenAI 兼容接口调用失败: %s", e)
        return None


def _call_llm(text: str, target_lang: str, cfg: dict[str, Any]) -> str | None:
    provider = cfg.get("provider", "none")
    if provider == "none" or not text:
        return None

    # 1) MiniMax（OpenAI 兼容，国产模型，可走 HTTPS）
    if provider == "MiniMax":
        c = cfg.get("MiniMax", {})
        env_name = c.get("api_key_env", "MINIMAX_API_KEY")
        api_key = c.get("api_key") or os.environ.get(env_name, "")
        base_url = c.get("base_url", "https://api.minimaxi.com/v1")
        model = c.get("model", "MiniMax-Text-01")
        return _call_openai_compatible(base_url, api_key, model, text, target_lang)

    # 2) OpenAI
    if provider == "openai":
        try:
            from openai import OpenAI
        except ImportError:
            logger.warning("openai 包未安装，请 pip install openai，或改用 provider=MiniMax (OpenAI 兼容)")
            return None
        c = cfg.get("openai", {})
        api_key = c.get("api_key") or os.environ.get("OPENAI_API_KEY", "")
        client = OpenAI(api_key=api_key, base_url=c.get("base_url"))
        model = c.get("model", "gpt-4o-mini")
        prompt = f"Translate the following academic abstract to {target_lang}. Keep technical terms in English where appropriate. Output ONLY the translation:\n\n{text}"
        try:
            r = client.chat.completions.create(
                model=model,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.2,
            )
            return (r.choices[0].message.content or "").strip()
        except Exception as e:
            logger.warning("OpenAI 翻译失败: %s", e)
            return None

    # 3) Anthropic
    if provider == "anthropic":
        try:
            import anthropic
        except ImportError:
            logger.warning("anthropic 包未安装，跳过翻译")
            return None
        c = cfg.get("anthropic", {})
        api_key = c.get("api_key") or os.environ.get("ANTHROPIC_API_KEY", "")
        client = anthropic.Anthropic(api_key=api_key)
        model = c.get("model", "claude-3-5-haiku-20241022")
        prompt = f"Translate the following academic abstract to {target_lang}. Keep technical terms in English where appropriate. Output ONLY the translation:\n\n{text}"
        try:
            r = client.messages.create(
                model=model,
                max_tokens=1024,
                messages=[{"role": "user", "content": prompt}],
            )
            return r.content[0].text.strip()
        except Exception as e:
            logger.warning("Anthropic 翻译失败: %s", e)
            return None

    # 4) Ollama（本地）
    if provider == "ollama":
        try:
            import requests
        except ImportError:
            return None
        c = cfg.get("ollama", {})
        base = c.get("base_url", "http://localhost:11434")
        model = c.get("model", "qwen2.5")
        prompt = f"Translate the following academic abstract to {target_lang}. Keep technical terms in English where appropriate. Output ONLY the translation:\n\n{text}"
        try:
            r = requests.post(
                f"{base}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False},
                timeout=60,
            )
            r.raise_for_status()
            return r.json().get("response", "").strip()
        except Exception as e:
            logger.warning("Ollama 翻译失败: %s", e)
            return None

    logger.warning("未知 provider: %s", provider)
    return None


def translate_abstracts(
    papers: list[dict[str, Any]],
    cfg: dict[str, Any],
) -> None:
    """为每篇论文添加 abstract_zh 字段，in-place 修改.

    - 已翻译过的走缓存
    - 翻译失败保留 None，不抛错
    """
    if not cfg.get("enabled", False):
        return
    target = cfg.get("target_lang", "zh")
    cache_path = cfg.get("cache_file", "data/translations.json")
    cache = _load_cache(cache_path)
    translated = 0

    for p in papers:
        abstract = p.get("abstract") or p.get("tldr") or ""
        if not abstract:
            p["abstract_zh"] = None
            continue
        # 用 (venue + year + 标题前 80 字符) 做 key
        ck = f"{p.get('venue_short', '')}-{p.get('year', '')}-{p.get('title', '')[:80]}"
        if ck in cache:
            p["abstract_zh"] = cache[ck]
            translated += 1
            continue
        zh = _call_llm(abstract, target, cfg)
        if zh:
            cache[ck] = zh
            p["abstract_zh"] = zh
            translated += 1
        else:
            p["abstract_zh"] = None

    _save_cache(cache_path, cache)
    logger.info("[Translate] %d 篇已翻译/缓存命中", translated)
