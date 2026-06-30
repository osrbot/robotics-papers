---
name: robotics-papers
description: 机器人顶会/顶刊论文后端检索服务（ICRA/IROS/RSS/CoRL/Humanoids + T-RO/RA-L/IJRR）。从 DBLP 拉取 + Semantic Scholar 补全 + 三维评分，支持 CLI 定时任务和 OpenClaw agent 调用。提供去重状态和可选的飞书群推送。
---

# robotics-papers

机器人顶会/顶刊论文后端检索服务。基于 [evil-read-arxiv](https://github.com/juliye2025/evil-read-arxiv) 的 `conf-papers` skill 改造，从「面向 Obsidian 笔记生成」改为「结构化 JSON 后端」。

## 适用场景

- 每天/每周自动抓取机器人顶会论文，生成结构化数据
- 给其他 agent / skill 提供论文检索能力
- 通过 cron 推到飞书群
- 二次开发为开源项目

## 数据流

```
DBLP search API (toc + venue+year)
  ↓ 拉取全量论文（标题、作者、DOI、dblp_url）
关键词粗筛（标题命中）
  ↓ 缩到 30% 左右
标题预评分（relevance + popularity 退化版）
  ↓ 取前 N=20 候选
Semantic Scholar 补全（abstract / tldr / citation / arxiv_id）
  ↓
三维评分（相关性 40% + 热门度 40% + 质量 20%）
  ↓
去重（state.json 持久化指纹）
  ↓
中文摘要翻译（可选，需 LLM API key）
  ↓
输出：JSON 文件 / 飞书群 / 控制台
```

## 支持的会议/期刊

| 类别 | 名称 | 类型 | DBLP key |
|------|------|------|----------|
| 会议 | ICRA | IEEE Int. Conf. on Robotics and Automation | conf/icra |
| 会议 | IROS | IEEE/RSJ Int. Conf. on Intelligent Robots and Systems | conf/iros |
| 会议 | RSS | Robotics: Science and Systems | conf/rss |
| 会议 | CoRL | Conference on Robot Learning | conf/corl |
| 会议 | Humanoids | IEEE-RAS Int. Conf. on Humanoid Robots | conf/humanoids |
| 期刊 | T-RO | IEEE Transactions on Robotics | journals/trob |
| 期刊 | RA-L | IEEE Robotics and Automation Letters | journals/ral |
| 期刊 | IJRR | International Journal of Robotics Research | journals/ijrr |

可在 `robotics-papers.yaml` 中增删 venue。

## 快速开始

### CLI 用法

```bash
# 安装依赖
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

# 抓取 ICRA 2024 的机器人相关论文 Top 10（跳过 S2 以避免免费层限流）
.venv/bin/python -m scripts.search \
  --config robotics-papers.yaml \
  --year 2024 --venues ICRA \
  --top-n 10 --no-enrich

# 启用 S2 补全（需要 S2 API key 才能稳定跑，免费层 6 个请求就 429）
.venv/bin/python -m scripts.search \
  --year 2024 --venues ICRA,IROS,RSS,CoRL \
  --top-n 10
# 在 robotics-papers.yaml 中填入 semantic_scholar.api_key

# 推送到飞书群（需要环境变量 FEISHU_TENANT_ACCESS_TOKEN 或 FEISHU_WEBHOOK_URL）
.venv/bin/python -m scripts.search \
  --year 2024 --venues ICRA --top-n 10 \
  --feishu --feishu-chat oc_xxx
```

### 作为 OpenClaw skill 调用

在 OpenClaw agent 对话中：

> 帮我用 robotics-papers 抓一下 ICRA 2024 的机器人论文 Top 5

agent 会自动：
1. 运行 CLI
2. 读取 `data/papers.json` 输出
3. （可选）调用中文摘要翻译
4. 按需推送到群

### 作为 cron 任务

```cron
# 每天早上 9:05 抓前一天范围内的机器人顶会论文
5 9 * * * cd /home/osrbot/robotics-papers && .venv/bin/python -m scripts.search \
  --year 2025 --venues ICRA,IROS,RSS,CoRL,Humanoids,T-RO,RA-L,IJRR \
  --top-n 10 --no-dedup
```

## CLI 参数

```
--config, -c    配置文件路径（默认 robotics-papers.yaml）
--year, -y      检索年份
--venues, -v    逗号分隔的会议/期刊列表
--top-n, -n     返回论文数量
--output, -o    JSON 输出路径
--state         状态文件路径
--no-enrich     跳过 S2 补全（避免免费层限流）
--no-translate  跳过中文摘要翻译
--no-dedup      强制全量输出（不去重）
--print-only    只打印控制台，不写文件
--feishu        推送到飞书
--feishu-chat   飞书群 chat_id
--verbose, -V   DEBUG 日志
```

## 输出格式（JSON）

```json
{
  "meta": {
    "year": 2024,
    "venues_searched": ["ICRA"],
    "total_found": 500,
    "total_filtered": 156,
    "total_enriched": 20,
    "top_n": 5,
    "generated_at": "2026-06-30T13:01:17",
    "count": 5
  },
  "papers": [
    {
      "title": "Bi-KVIL: Keypoints-based Visual Imitation Learning of Bimanual Manipulation Tasks",
      "authors": ["Jianfeng Gao", "Xiaoshu Jin", "Franziska Krebs", "Noémie Jaquier", "Tamim Asfour"],
      "year": 2024,
      "venue": "ICRA",
      "venue_short": "ICRA",
      "venue_type": "conference",
      "doi": "10.1109/ICRA57147.2024.10610763",
      "arxiv_id": "2404.xxxxx",
      "dblp_key": "conf/icra/0002JKJA24",
      "dblp_url": "https://dblp.org/rec/conf/icra/0002JKJA24",
      "s2_url": "https://www.semanticscholar.org/paper/...",
      "abstract": "...",
      "tldr": "...",
      "abstract_zh": "中文翻译...",
      "citationCount": 12,
      "influentialCitationCount": 3,
      "scores": {
        "relevance": 6.0,
        "popularity": 1.2,
        "quality": 5.4,
        "recommendation": 3.96
      },
      "matched_keywords": ["manipulation", "bimanual", "imitation learning"]
    }
  ]
}
```

## 已知限制

- **Semantic Scholar 免费层限流严重**：约 6 个请求就 429，建议配 API key 或用 `--no-enrich` 模式
- **DBLP 拉取速度**：500 篇约 30 秒（间隔 0.3s）
- **中文翻译**：需要外部 LLM API（OpenAI / Anthropic / Ollama），未配置时 abstract_zh 为 null
- **作者名清理**：DBLP 返回的作者可能带 `0002` 消歧后缀（如 `Jianfeng Gao 0002`），未来需清理

## 开发路线

- [ ] 期刊（journals）按卷号拉取（DBLP toc 不按年）
- [ ] arXiv 实时数据源补充（cs.RO 分类）
- [ ] Crossref API 反查 arxiv_id
- [ ] HTTP API 服务（FastAPI）
- [ ] Web UI（论文卡片浏览）
- [ ] 论文关系图谱
- [ ] 飞书卡片渲染优化

## License

MIT
