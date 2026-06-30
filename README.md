# 🤖 robotics-papers

> 机器人顶会/顶刊论文后端检索服务 · Backend service for top robotics conference & journal papers

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/)
[![Status: v0.1.0](https://img.shields.io/badge/status-v0.1.0-orange)]()

## 简介

`robotics-papers` 是一个 CLI 优先的论文检索服务，专门面向机器人领域。从 DBLP 权威拉取顶会/顶刊论文元数据，用 Semantic Scholar 补充摘要、引用、TLDR，按相关性 + 热门度 + 质量三维评分后输出结构化 JSON。

**典型用途**：
- 📰 每天早上定时抓取前一天发布的机器人顶会论文，推送到飞书群
- 🔌 给其他 Agent / skill 提供论文检索能力
- 🗄️ 收集机器人领域高质量论文数据集
- 🚀 二次开发为开源项目

## 特性

- ✅ **多数据源**：DBLP（权威列表）+ Semantic Scholar（摘要/引用）
- ✅ **覆盖 5 顶会 + 3 顶刊**：ICRA、IROS、RSS、CoRL、Humanoids、T-RO、RA-L、IJRR
- ✅ **三维评分**：相关性 40% + 热门度 40% + 质量 20%
- ✅ **状态去重**：内置 state.json 持久化已推送论文指纹
- ✅ **可选中文摘要**：支持 OpenAI / Anthropic / Ollama 翻译
- ✅ **可选飞书推送**：支持 webhook 或 OpenAPI，自动渲染卡片
- ✅ **CLI + Skill 双形态**：可独立运行，也可作为 OpenClaw skill 被 agent 调用

## 快速开始

### 安装

```bash
git clone https://github.com/your-org/robotics-papers.git
cd robotics-papers
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

### 最小使用（不依赖 S2）

```bash
# 抓 ICRA 2024 的机器人相关论文 Top 10
.venv/bin/python -m scripts.search \
  --year 2024 --venues ICRA \
  --top-n 10 --no-enrich
```

输出：
- 控制台：格式化文本
- `data/papers.json`：结构化数据
- `data/state.json`：去重状态（自动维护）

### 启用 S2 补全

在 `robotics-papers.yaml` 中填入 Semantic Scholar API key：

```yaml
semantic_scholar:
  api_key: "${S2_API_KEY}"   # 或直接写明文
```

申请地址：https://www.semanticscholar.org/product/api

### 启用中文摘要翻译

```yaml
translation:
  enabled: true
  provider: openai            # 或 anthropic / ollama
  openai:
    api_key: "${OPENAI_API_KEY}"
    model: "gpt-4o-mini"
```

翻译结果会自动缓存到 `data/translations.json`。

### 启用飞书推送

**方式 A：Webhook**（最简单）
```bash
export FEISHU_WEBHOOK_URL="https://open.feishu.cn/open-apis/bot/v2/hook/xxxxx"
.venv/bin/python -m scripts.search --year 2024 --venues ICRA --feishu
```

**方式 B：OpenAPI**（需要 tenant_access_token）
```bash
export FEISHU_TENANT_ACCESS_TOKEN="t-xxx"
.venv/bin/python -m scripts.search --year 2024 --venues ICRA --feishu --feishu-chat oc_xxx
```

## 配置文件

`robotics-papers.yaml` 的关键字段：

```yaml
venues:
  conferences:
    - name: ICRA
      full_name: "..."
      dblp_toc: "conf/icra/icra{year}.bht"
      dblp_venue: "ICRA"
      # ...
  journals:
    - name: T-RO
      # 期刊 toc 按卷号，不是年份
      toc_usable: false

keywords:           # 相关性关键词
  - "manipulation"
  - "humanoid"
  - "VLA"
  # ...

excluded_keywords:   # 排除词
  - "survey"
  - "tutorial"

defaults:
  year: 2025
  top_n: 10
  venues: ["ICRA", "IROS", "RSS", "CoRL", "Humanoids", "T-RO", "RA-L", "IJRR"]
  max_per_venue: 500   # 单 venue 最多拉多少篇
```

## 作为 OpenClaw Skill

本项目既是独立 CLI，也是 OpenClaw skill。安装到 OpenClaw：

```bash
# 软链到 plugin-skills 目录
ln -s /path/to/robotics-papers ~/.openclaw/plugin-skills/robotics-papers
```

然后在 agent 对话中：

> 帮我用 robotics-papers 抓 ICRA 2025 的机器人论文 Top 10

agent 会自动调用 CLI 并按需处理结果。

## 数据流

```
DBLP search API
  ↓
[关键词粗筛] → 156 篇
  ↓
[标题预评分] → 20 篇候选
  ↓
[S2 补全]（abstract / tldr / citation）
  ↓
[三维评分] → 排序
  ↓
[去重]（state.json）
  ↓
[中文翻译]（可选）
  ↓
[输出 sink] → JSON / 飞书 / 控制台
```

## 项目结构

```
robotics-papers/
├── SKILL.md                    # OpenClaw skill 入口
├── README.md
├── LICENSE
├── requirements.txt
├── pyproject.toml
├── robotics-papers.yaml        # 配置
├── scripts/
│   ├── __init__.py
│   ├── search.py               # CLI 入口 + 主流程
│   ├── sources.py              # DBLP + S2 数据源
│   ├── scoring.py              # 评分函数
│   ├── state.py                # 去重状态
│   ├── s2_cache.py             # S2 响应缓存
│   ├── translate.py            # 中文翻译（多 provider）
│   ├── sinks.py                # JSON / 飞书 输出
│   └── _openclaw_bridge.py     # 飞书推送桥接
├── data/                       # 输出目录
│   ├── papers.json
│   ├── state.json
│   └── translations.json
├── tests/
│   └── test_basic.py
└── examples/
    └── cron_usage.md
```

## 开发路线

- [ ] 期刊（journals）按卷号拉取
- [ ] arXiv 实时数据源（cs.RO 分类）
- [ ] Crossref API 反查 arxiv_id
- [ ] HTTP API 服务（FastAPI）
- [ ] Web UI（论文卡片浏览）
- [ ] 论文关系图谱
- [ ] 中文翻译优化（多模型支持）
- [ ] 作者名清理（DBLP 消歧后缀）

## 致谢

基于 [juliye2025/evil-read-arxiv](https://github.com/juliye2025/evil-read-arxiv) 的 `conf-papers` skill 改造。

## License

MIT
