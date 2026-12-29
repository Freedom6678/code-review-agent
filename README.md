# Code Review Agent

把 ruff / bandit / pylint / semgrep 跑出来的告警，用 LLM 逐条判断「这条到底该不该看」，
输出带理由与修复建议的审查报告。

> 在线演示：<https://www.modelscope.cn/studios/freedom6678/code-review-agent>（输入 GitHub 仓库地址，或直接上传 .py 文件，30–90 秒出结果）

## 为什么做这个

静态分析器的问题是**告警太多**：一个中型 Python 仓库轻松上千条，
其中大量是「工具说对了但在这个语境里不值得改」，还有一部分是工具理解错了意图。
开发者看几条假警报之后就学会了忽略所有告警。

这个项目做的就是「告警收敛」：

1. 四个静态分析器并行跑出候选告警；
2. 跨工具去重（同一行、同一问题只留一条）；
3. 把同一文件的告警合并成**一次** LLM 请求；
4. 模型输出「真 / 假 / 不确定」+ 理由 + 修复建议；
5. 每条结果都附带**告警行前后 12 行源码上下文**（告警行高亮），无论真假都可展开核对；
6. 只有「真」的告警会保留下来。

输入方式两种：GitHub 仓库 URL（浅克隆），或直接上传若干 `.py` 文件（最多 40 个 / 2 MB，落临时目录后走同一条流水线）。

## 关键结果（120 条人工标注）

| 方案 | LLM 请求 | 输入 token | 输出 token | 保留率 | 精确率 | 召回率 | F1 | 严格命中 |
|---|---|---|---|---|---|---|---|---|
| v6 基线（逐条判断） | 120 | 194758 | 45209 | 19.2% | 82.6% | 95.0% | 0.884 | 97/120 = 80.8% |
| D4 预过滤 + 并发 | 74 | 120046 | 28498 | 15.8% | 100.0% | 95.0% | 0.974 | 113/120 = 94.2% |
| **D4 + 按文件批处理（当前默认）** | **47** | **92823** | **25334** | **15.8%** | **100.0%** | **95.0%** | **0.974** | **112/120 = 93.3%** |

- 请求数 120 → 47（-61%），输入 token -52%，单条有效告警从 19.2% 降到 15.8%，
  精确率 82.6% → 100%，召回率保持 95.0%。
- 另做了两个消融并**否决**：上下文窗口 12 行压到 6 行（省 9.9% 输入但准确率下降、耗时翻倍）、
  换 deepseek-v4-pro（5 条硬样本只修对 1 条、单条 83 秒、输出 token 3.7 倍）。
- 详细口径、置信区间、按类别/工具召回见 [`eval/score_report.md`](eval/score_report.md)，
  标注标准与复现步骤见 [`eval/README.md`](eval/README.md)。

> 诚实说明：120 条样本既用于诊断也用于报告，严格说不是 held-out；
> 预过滤规则的收益也来自同一批样本。这是小样本学生项目，数字仅用于展示方法，
> 不构成对真实生产误报率的承诺。

## 架构

```
GitHub 仓库 URL ──► git clone --depth 1
上传 .py 文件    ──► 写临时目录
      │（体积/文件数/超时限制）
      ▼
收集 .py 文件（iter_py_files）
      ▼
ruff / bandit / pylint / semgrep 并行扫描（线程池）
      ▼
跨工具去重（等价族映射，34 条 → 20 条）
      ▼
同文件告警合并 ──► 一次 LLM 请求（deepseek-flash）
      │              输出 真/假/不确定 + 理由 + 修复建议
      ▼
每条结果附 ±12 行源码上下文 ──► FastAPI 任务 ──► 前端报告页 / JSON 导出
```

## 目录结构

```
app/
  analyzers/      ruff / bandit / pylint / semgrep 适配器 + 自动发现
  pipeline/       收集、并行执行、去重
  triage/         LLM triage：上下文、prompt v6、缓存、预过滤、按文件批处理、并发
  api/            FastAPI：设置、任务表、限流、仓库审查编排、入口
  models.py       Finding 数据模型
  cli.py          命令行入口
eval/             评测：导出、标注表、评分、消融报告、标注工具
frontend/         Vite + React + TypeScript 单页前端
samples/          故意埋了问题的 demo.py
Dockerfile        多阶段构建（Node 构建前端 → Python 运行）
render.yaml       Render 部署配置
```

## 本地运行

```powershell
# 后端（需要先在 .env 里配 DEEPSEEK_API_KEY）
.\.venv\Scripts\python.exe -m uvicorn app.api.main:app --reload --port 8000

# 前端开发（另开一个终端，/api 代理到 8000）
cd frontend
npm install --registry=https://registry.npmmirror.com
npm run dev
```

前端构建后（`npm run build`）会被 FastAPI 直接托管在 `http://127.0.0.1:8000/`。

本地想直接用目录路径测试（而不是 GitHub URL）：

```powershell
$env:REVIEW_ALLOW_LOCAL="1"
```

## Docker

```powershell
docker build -t code-review-agent .
docker run -p 7860:7860 -e DEEPSEEK_API_KEY=你的key code-review-agent
```

## 部署（魔搭创空间，国内免费直连）

项目自带 `Dockerfile` 与 `ms_deploy.json`（Docker 类型、免费 CPU 2vCPU/8GB、端口 7860），
可以直接部署到魔搭创空间（ModelScope Studio）。本项目已部署在
<https://www.modelscope.cn/studios/freedom6678/code-review-agent>，复现步骤如下：

1. 注册 https://www.modelscope.cn（手机号），并按提示完成实名认证
   （Docker 类型创空间仅对实名用户开放）；
2. 打开 https://www.modelscope.cn/studios/create ，SDK 类型选 **Docker**，可见性选公开，
   资源配置选免费 CPU（2v CPU / 8G）；
3. 把本仓库推到创空间的 `master` 分支（或在该页面用「导入仓库」选择 GitHub 仓库）；
4. 在创空间「设置 → 环境变量」里添加 `DEEPSEEK_API_KEY`（保存为 secret）；
   可选添加 `REVIEW_GIT_MIRROR`（例如 `https://ghfast.top/`），云端访问 GitHub 慢时用来加速克隆；
5. 点「上线 / 部署」，等状态变成「运行中」后打开
   `https://www.modelscope.cn/studios/<用户名>/<空间名>`，访问 `/api/health` 确认分析器与模型正常。

本地 Docker 验证：

```bash
docker build -t code-review-agent .
docker run -p 7860:7860 -e DEEPSEEK_API_KEY=你的key code-review-agent
```

## 配置项

| 变量 | 默认 | 说明 |
|---|---|---|
| `DEEPSEEK_API_KEY` | 空 | 大模型 API key（必填；空缺时只返回静态告警并标「未判定」） |
| `DEEPSEEK_MODEL` | `deepseek-flash` | 模型名 |
| `REVIEW_ALLOW_LOCAL` | 空 | 设为 `1` 时允许用本地目录路径代替 GitHub URL（仅开发用） |
| `REVIEW_MAX_FILES` | 40 | 最多扫描的 Python 文件数 |
| `REVIEW_MAX_LLM_CALLS` | 40 | 单任务 LLM 调用上限 |
| `REVIEW_RATE_LIMIT` | 10 | 单 IP 在窗口内的请求上限 |
| `REVIEW_MAX_PENDING_JOBS` | 8 | 同时排队/运行的任务上限 |
| `REVIEW_GIT_MIRROR` | 空 | 克隆仓库时给 GitHub URL 加前缀（如 `https://ghfast.top/`），云端访问慢时使用 |

## 已知限制

- 任务状态存在内存里，单进程 demo 够用；重启或水平扩展需要换 Redis。
- 只做 Python；只判断静态分析器能发现的告警，不做类型推断、性能分析或自动修复。
- LLM 判断失败的单条告警会降级成「未判定」，不会静默丢弃。
