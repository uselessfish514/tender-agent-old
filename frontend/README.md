# 招采智审前端

医院采购人侧招标智能体的 Vue 3 前端，覆盖自动网络市场调研、招标文件编制和合法合规检测三段流程。市场调研页可展示产品、厂商、历史成交三类搜索记录，公开来源链接、候选产品和历史成交数据。

## 本地运行

环境要求：Node.js `>=20.19.0`（推荐 Node.js 22 LTS）和 pnpm 11.25.0。首次使用时可执行：

```powershell
npm install --global pnpm@11.25.0
pnpm --dir frontend install --frozen-lockfile
```

先在项目根目录启动 FastAPI：

```powershell
.\run.ps1
```

再新开一个 PowerShell 窗口启动前端：

```powershell
.\run-frontend.ps1
```

访问 `http://127.0.0.1:5173`。开发服务器会将 `/api` 代理到 `http://127.0.0.1:8000`。

也可以进入 `frontend` 目录运行：

```powershell
pnpm install --frozen-lockfile
pnpm run dev
```

## 生产构建

```powershell
pnpm --dir frontend run build
```

构建产物位于 `frontend/dist/`，该目录不会提交到 Git。

## 当前数据边界

- 文件上传、三类智能体任务、任务轮询、结果读取和产物下载使用真实后端接口。
- 当前后端没有项目、用户、权限和列表接口，因此项目元数据、文档索引和任务索引暂存于浏览器 `localStorage`。
- 知识库、规则、模板和权限页面作为产品化信息架构预留，没有模拟写入后端。
