# cron 用法示例

## 每天早上 9:05 抓取前一天的机器人顶会新论文

```cron
# 编辑 crontab
crontab -e

# 添加：
5 9 * * * cd /home/osrbot/robotics-papers && .venv/bin/python -m scripts.search \
  --year 2025 --venues ICRA,IROS,RSS,CoRL,Humanoids,T-RO,RA-L,IJRR \
  --top-n 10 --no-dedup \
  >> logs/cron.log 2>&1
```

## 每天早上 9:00 抓取 + 推送到飞书

```cron
0 9 * * * cd /home/osrbot/robotics-papers && \
  FEISHU_TENANT_ACCESS_TOKEN="t-xxxx" \
  .venv/bin/python -m scripts.search \
  --year 2025 --venues ICRA,IROS,RSS,CoRL \
  --top-n 8 --no-enrich \
  --feishu --feishu-chat oc_xxxxxxxxxxxxxxxxxxxx \
  >> logs/cron.log 2>&1
```

## 用 OpenClaw cron 调度（推荐）

参考已有的 osrbot GitHub 早报 cron 任务风格，把下面这段加到 OpenClaw 调度里：

```json
{
  "name": "robotics-papers-daily",
  "schedule": { "kind": "cron", "expr": "5 9 * * 1-5", "tz": "Asia/Shanghai" },
  "sessionTarget": "isolated",
  "payload": {
    "kind": "agentTurn",
    "message": "运行 cd /home/osrbot/robotics-papers && .venv/bin/python -m scripts.search --year 当前年 --venues ICRA,IROS,RSS,CoRL,Humanoids,T-RO,RA-L,IJRR --top-n 10 --no-enrich --no-dedup，然后把控制台输出（或 data/papers.json）整理成早报推到飞书群 oc_xxxx。\n\n注意：\n1. 不需要每次都抓全部 8 个 venue，按当日目标重点抓\n2. 论文按 venue 分组展示\n3. 每条论文展示：标题（中英）、作者、引用数、DBLP/ArXiv 链接、TLDR 摘要\n4. 控制总长度（< 4000 字）",
    "timeoutSeconds": 600
  },
  "delivery": {
    "mode": "announce",
    "channel": "feishu",
    "to": "oc_xxxxxxxxxxxxxxxxxxxx"
  }
}
```

## 增量更新（推荐生产用）

state.json 会记录已推送论文指纹。每次跑只推新增。

```cron
5 9 * * * cd /home/osrbot/robotics-papers && .venv/bin/python -m scripts.search \
  --year 2025 --venues ICRA,IROS,RSS,CoRL,Humanoids,T-RO,RA-L,IJRR \
  --top-n 20 --no-enrich \
  --feishu --feishu-chat oc_xxx
```

> 配合 `--no-enrich`（避免 S2 限流），前 20 篇里未推送的会推到群。
