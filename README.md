# AgentTaskManager

> macOS 单机任务跟踪工具 —— agent 执行、人类调度。
> Agent-agnostic task tracking over MCP — any coding agent can execute; humans supervise.
> Built on the principle: **agents maintain the data, humans supervise the quality.**

## 架构

```
┌─ 宿主机 ───────────────────────────────────────────────┐
│  pi agent(nvm)── docker exec -i (MCP stdio) ──┐        │
│  浏览器 Dashboard ←── HTTP :7847 ──────────────┤        │
│  Swift 菜单栏壳(瘦客户端)←── HTTP ────────────┤        │
└────────────────────────────────────────────────┼───────┘
                                                 ▼
                                  ┌─ 容器 agenttaskmanager ─────┐
                                  │ FastAPI + FastMCP        │
                                  │ pydantic-resolve(视图组装) │
                                  └──────────┬───────────────┘
                                             ▼ aiomysql
                                  ┌─ localmysql(本机唯一实例)─┐
                                  │ MySQL 8.4 · utf8mb4/ngram │
                                  │ database: agenttaskmanager   │
                                  └───────────────────────────┘
```

## 技术栈

| 层 | 选型 |
|---|---|
| 服务核心 | Python / FastAPI(容器化,Dockerfile 为唯一构建依据) |
| 视图组装 | pydantic-resolve Core API(`resolve_*` / `post_*`) |
| MCP | FastMCP(flat tools,守则写入工具 description) |
| 持久层 | MySQL 8.4(`~/Tools/localmysql` 实例,专用 database `agenttaskmanager`) |
| Web UI | Vue 3 + Vuetify 3 + Vite(界面英文,数据任意语言;构建期打进镜像) |
| 菜单栏 | Swift / SwiftUI MenuBarExtra(SPM + 自有 make-app.sh) |
| 测试 | pytest(真库集成,不 mock)+ FastMCP 客户端一致性 + Playwright E2E |

## 目录(随开发阶段填充)

```
server/    # FastAPI 服务 + MCP server(设计文档先行,见 docs/)
web/       # Vue 3 dashboard
app/       # Swift 菜单栏壳
docs/      # 设计文档与需求流程图(flows.html)
scripts/   # 开发编排
```

## 开发纪律

- **计划先行**:实施前思路落 `docs/` 文档,确认后严格遵循文档实施
- **TDD**:领域规则层测试先行(红→绿→重构),真库集成测试,阶段门禁跑全量回归
- 文档与代码同仓,文档漂移 = bug

## 状态

设计阶段 —— 需求已冻结(见 `docs/flows.html` 六场景),schema 与 MCP 工具定义文档产出中。
