# 招标智能体

采购人侧招标智能体 MVP，后端基于 FastAPI、LangGraph、SQLAlchemy 和 SQLite，前端基于 Vue 3 和 Vite。项目包含市场调研、招标文件生成、招标文件合规检测三个工作流。市场调研 Agent 可调用产品搜索、厂商搜索、历史成交搜索和网页取证工具。

## 环境要求

- Git
- Python 3.11（项目当前约束为 `>=3.11,<3.12`）
- Node.js `>=20.19.0`（推荐使用 Node.js 22 LTS）
- pnpm 11.25.0
- Windows PowerShell；其他系统可直接使用对应 Shell 执行 Python 命令

所有 Python 依赖统一声明在 `pyproject.toml`。不要提交个人虚拟环境、`.env`、数据库、上传文件或生成产物。

安装 pnpm：

```powershell
npm install --global pnpm@11.25.0
```

## 获取代码

```powershell
git clone https://github.com/zhongyiziqi/tender-agent.git
Set-Location tender-agent
```

## 创建开发环境

团队成员可选择 `venv` 或 Conda，二选一即可。

### 方式一：venv（推荐）

```powershell
py -3.11 -m venv .venv
Set-ExecutionPolicy -Scope Process Bypass
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

如果系统没有 `py` 命令，请确认当前 `python` 是 3.11 后执行：

```powershell
python -m venv .venv
```

### 方式二：Conda

```powershell
conda create -n tender-agent python=3.11 -y
conda activate tender-agent
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

验证环境：

```powershell
python --version
python -c "import fastapi, langgraph, sqlalchemy; print('dependencies ok')"
```

## 配置

首次运行时复制团队配置模板：

```powershell
Copy-Item .env.example .env
```

默认配置预设百炼 `qwen3.8-max`，但仍以 mock 模式启动，无需模型密钥。常用配置如下：

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./data/tender_agent.db` | 数据库连接地址 |
| `UPLOAD_DIR` | `./data/uploads` | 上传文件目录 |
| `ARTIFACT_DIR` | `./data/artifacts` | 生成产物目录 |
| `MAX_UPLOAD_MB` | `30` | 单文件大小上限 |
| `WEB_SEARCH_ENABLED` | `true` | 是否启用网络搜索 |
| `WEB_SEARCH_PROVIDER` | `duckduckgo` | `duckduckgo` 或 `bailian` |
| `WEB_SEARCH_REGION` | `cn-zh` | DuckDuckGo 搜索区域 |
| `KNOWLEDGE_BASE_ENABLED` | `true` | 是否启用院内知识库检索 |
| `KNOWLEDGE_TOP_K` | `12` | 单次任务默认检索片段数 |
| `KNOWLEDGE_MAX_CHUNKS` | `24` | 注入智能体上下文的片段上限 |
| `KNOWLEDGE_MIN_SCORE` | `0.8` | 相关度阈值，低于该值的片段不注入 |
| `KNOWLEDGE_CHUNKS_PER_DOCUMENT` | `4` | 单份资料最多贡献的片段数，避免一份资料占满上下文 |
| `LLM_MODE` | `mock` | `mock` 或 `openai_compatible` |
| `LLM_TIMEOUT_SECONDS` | `150` | 真实模型单次结构化抽取超时秒数 |
| `LOG_LEVEL` | `INFO` | 日志级别 |

用百炼 `qwen3.8-max` 进行真实测试时，在个人 `.env` 中配置：

```dotenv
LLM_MODE=openai_compatible
LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
LLM_API_KEY=replace-with-your-own-key
LLM_MODEL=qwen3.8-max
WEB_SEARCH_PROVIDER=bailian
MARKET_RESEARCH_MODEL=
TENDER_GENERATION_MODEL=
COMPLIANCE_REVIEW_MODEL=
```

三个专用模型为空时会回退到 `LLM_MODEL`。本轮只验证市场调研 Agent，另外两个 Agent 暂不进行真实调用。上面的百炼北京公共域名适合先测试；有业务空间专属 API Host 时，可将 `LLM_BASE_URL` 改为 `https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1`。`.env` 已被 Git 忽略，禁止把真实密钥写入 `.env.example`、源码、测试或提交记录。需要新增公共配置项时，应同步修改 `.env.example`、`app/core/config.py` 和本 README。

市场调研指定型号时，产品和成交公告按型号分别检索；未指定型号时使用开放式检索。百炼多模态流式接口发送 `enable_search=true`、`forced_search=true` 和 `enable_source=true`。该模式消耗模型与联网搜索额度，`WEB_SEARCH_TIMEOUT_SECONDS` 可按网络情况调大。网页摘要只是线索；仅读取并核对原文的参数和对应型号成交才可列入证据。历史单价与当前报价分列，缺少价格、性能或服务依据时保留候选和待补证原因，不生成无依据的综合排名。

指定型号的联网检索分别查询官方参数、PDF 说明书、历史成交、公开报价和医疗器械商城信息；每类允许读取多个相关网页。网页抓取支持可提取文本的公开 PDF，并保留完整来源正文供逐字证据校验。图片型 PDF、需要登录或反爬拦截的页面仍可能无法自动读取。查询次数和模型抽取量比此前增加，真实运行会消耗更多搜索与模型额度。

指定型号还会对注册证号、厂家设计使用年限、专机专用耗材、中小企业属性、质保和江浙沪成交进行缺项检索。缺项检索先用独立的 DuckDuckGo 索引；没有结果时回退百炼。注册证号增加医疗器械价格库的站内搜索，但只有网页正文同时匹配型号、厂商和唯一注册证号时才自动填入；取得注册人全称后再按该全称搜索企业规模。江浙沪成交按三个省市分别检索。字段检索的次数、命中数、可读正文数在 `web_research.field_search_coverage` 中。企业规模、设计年限和“无专用耗材”若没有制造商或可信公告的明确表述仍保持空白，不能把搜索结果摘要或无记载推断为事实。

Agent1 的 `report.xlsx` 使用案例《历史采购案例+市场调研结果.xlsx》的空白模板：单个 `2026年度报名` 工作表、17 列原始表头、A:H 跨产品行合并，I:Q 每个产品一行，保留原文件列宽、行高、字体和页面设置。价格调研栏优先列同型号历史成交案例；江浙沪栏仅展示近三年且可核实日期、地区和单价的最低记录。来源 URL 与原文放在单元格批注和 `result.json` 中；综合评分只保留在 JSON/DOCX/PDF，不改变这张参考对比表的版式。申请科室、序号、单位、数量及申报金额可通过需求中的同名字段提供；预算单价不能视为产品报价，参考案例的示例事实不会自动填入新报告。

## 院内知识库

网络检索拿不到的信息，可由人工先存入知识库，再由 Agent1 在每次调研时自动检索补充。知识库条目与普通上传文档共用同一套解析与证据校验流程，因此引用时会带上 `document_id`、`chunk_id` 和原文 `quote`，可逐字追溯。

- 支持格式：`DOCX`、`DOC`、`PDF`、`XLSX`、`XLS`、`TXT`、`MD`、`CSV`。旧版 `DOC`/`XLS` 需配置 `LIBREOFFICE_PATH` 自动转换。
- 手工录入：无需准备文件，直接把注册证号、成交单价、质保承诺等文本贴入即可入库。
- 条目属性：资料类型（产品彩页、注册证、成交公告、厂商资质、售后承诺、价格资料、政策法规）、厂商、型号、标签、备注和优先级，都会参与检索打分。
- 检索方式：按需求的标题、指定型号、指标名和制度字段关键词计算相关度，命中片段按型号限定后注入抽取上下文；同一型号的注册证号、使用年限等已在知识库中明确给出时，不再重复发起对应网络缺项检索。
- 缺口覆盖度：任务结果中的 `knowledge_base.coverage` 会标注注册证号、设计使用年限、专机专用耗材、中小企业属性、质保年限、价格、成交记录等字段是否已被知识库补齐。
- 内容去重：同一份文件或同一段文本重复入库时返回原条目（`duplicate=true`），不会重复建立索引。
- 单任务开关：`POST /api/v1/tasks/market-research` 支持 `use_knowledge_base=false` 关闭检索，`knowledge_entry_ids` 指定必须纳入的条目，`knowledge_top_k` 覆盖默认片段数。

接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/v1/knowledge/documents` | 上传文件入库（multipart，可附 `title`/`category`/`vendor`/`product_model`/`tags`/`note`/`priority`） |
| `POST` | `/api/v1/knowledge/text` | 手工文本入库 |
| `GET` | `/api/v1/knowledge/documents` | 列出条目，支持 `category`、`query`、`status_filter`、分页 |
| `GET` | `/api/v1/knowledge/documents/{id}/chunks` | 查看解析片段 |
| `PATCH` | `/api/v1/knowledge/documents/{id}` | 修改标题、类型、厂商、型号、标签、备注、优先级、启用状态 |
| `DELETE` | `/api/v1/knowledge/documents/{id}` | 删除条目及其片段（不影响历史任务快照） |
| `POST` | `/api/v1/knowledge/search` | 以关键词或完整需求试检索，返回命中片段、字段覆盖度与可提取事实 |
| `GET` | `/api/v1/knowledge/stats` | 条目数、片段数与分类统计 |

前端「知识库」页面提供批量上传、手工录入、条目编辑、片段预览和检索测试。

## 初始化数据库

应用启动时会自动创建开发所需的 SQLite 表和 FTS5 索引。也可以显式运行迁移：

```powershell
python -m alembic upgrade head
```

默认数据库和运行数据位于 `data/`，该目录不会提交到 Git。每位开发者使用自己的本地数据；如需共享测试数据，应先脱敏并通过单独的约定交付。

## 启动服务

确保虚拟环境已经激活，然后执行：

```powershell
.\run.ps1
```

脚本会优先使用项目 `.venv` 中的 Python，否则使用当前 Shell 环境中的 `python`，并在缺少 `.env` 时自动从 `.env.example` 创建。

也可以手动启动：

```powershell
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

启动后可访问：

- API 文档：<http://127.0.0.1:8000/docs>
- 健康检查：<http://127.0.0.1:8000/api/v1/health>

开发环境必须保持单个 Uvicorn worker，因为任务队列当前存放在进程内存中。

## 启动前端

先保持后端服务运行，再新开一个 PowerShell 窗口，在项目根目录执行：

```powershell
.\run-frontend.ps1
```

脚本会在首次运行时根据 `frontend/pnpm-lock.yaml` 安装锁定版本的依赖，然后启动 Vite 开发服务器。也可以手动执行：

```powershell
Set-Location frontend
pnpm install --frozen-lockfile
pnpm run dev
```

访问 <http://127.0.0.1:5173>。开发服务器会将 `/api` 请求代理到 <http://127.0.0.1:8000>。

## 测试与代码检查

提交代码前至少运行：

```powershell
python -m pytest
python -m ruff check app tests
pnpm --dir frontend run build
```

如果修改了依赖，请更新 `pyproject.toml` 并在干净环境中重新执行安装和测试。不要只在本机环境中手动安装而不更新依赖声明。

## 团队协作约定

1. 开始开发前先拉取最新的 `main`，并从最新代码创建功能分支。
2. 后端依赖通过 `pyproject.toml` 维护；前端依赖通过 `frontend/package.json` 和 `frontend/pnpm-lock.yaml` 维护；公共配置模板通过 `.env.example` 维护。
3. 真实密钥、`.env`、虚拟环境、缓存、数据库和 `data/` 目录不得提交。
4. 数据库结构变化需要新增 Alembic migration，并验证 `python -m alembic upgrade head`。
5. 提交前运行测试和 Ruff；涉及 API 变更时同步更新 README 和接口测试。

## 项目结构

```text
app/
  agents/          LangGraph 工作流与市场调研 Agent
  api/             FastAPI 路由
  core/            配置
  db/              数据库会话与基础模型
  llm/             模型工厂与调用封装
  models/          SQLAlchemy 实体
  repositories/    数据访问层
  schemas/         API 数据模型
  services/        文档、导出、规则、评分、任务和搜索服务
alembic/            数据库迁移
tests/              自动化测试
frontend/           Vue 3 前端、路由、页面和 API 客户端
.env.example        可提交的公共配置模板
pyproject.toml      Python 版本、依赖和工具配置
run.ps1             Windows 开发启动脚本
run-frontend.ps1    Windows 前端启动脚本
```

## 任务流程

1. 通过 `POST /api/v1/documents` 上传 DOCX、PDF 或 XLSX；旧版 DOC 可配置转换器处理。长期复用的资料建议存入知识库（`POST /api/v1/knowledge/documents`），由智能体自动检索。
2. 创建市场调研任务，支持自然语言需求、指定型号比较以及上传带引用的产品事实。
3. 轮询 `GET /api/v1/tasks/{task_id}`，完成后读取结果。
4. 招标生成可以承接调研，也可独立接收产品资料和院内模板；支持参数对比、采购需求或两者。
5. 对生成任务或人工上传文件发起合规检测。
6. 从结果中的 `artifacts` 下载 JSON、DOCX、PDF 和 XLSX。
7. 从复核接口提交补证、审核人和意见，生成保留父任务关联的新任务版本。

新增字段及请求示例见 [后端案例接口说明](docs/backend_case_v2.md)。

## 当前边界

- 登录鉴权尚未实现，复核人姓名为提交者自报。
- 扫描 PDF 可使用本地 Tesseract + Poppler OCR，需配置路径和中文语言包。未启用或执行失败时保留文件并标记 needs_ocr。
- DOC 自动转换需配置 LibreOffice；未配置时接口提示先另存为 DOCX。
- 模板导出保留 DOCX 样式/页面和 XLSX 列布局，并按新数据重建正文和表格，不复制旧项目参数、商务条件或预填分数。
- 前端尚未接入新增证据字段和复核接口；旧页面的合格勾选及人工总分不再直接决定排名。
- 网络调研可使用百炼内置搜索或无需 API Key 的 DuckDuckGo；政府采购公告源的专用连接器尚未实现。
- 当前使用 SQLite/FTS5；PostgreSQL、向量数据库和 reranker 只保留扩展位置。
- 任务队列为单进程内存队列；生产部署应替换为 Redis/Celery 等外部任务系统。
- 生成结果均为待复核材料，不替代采购、法务或监管部门的最终判断。
