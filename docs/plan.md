# PiTaskManager 开发计划(v1)

> 本文件是开发的**活文档**:防止长流程中上下文丢失,每完成一步勾选并记录偏差。
> 意图:agent 执行、人类调度的任务跟踪系统;架构与技术栈已冻结(见 README)。

## 方法论纪律(待用户确认 ✱)

1. **计划先行**:实施前思路落文档 → 用户确认 → 严格按文档实施
2. **拆任务**:WBS 编号任务,每个任务有明确验收标准
3. **TDD**:领域规则层严格测试先行(红→绿→重构);真库集成测试不 mock;HTTP/MCP 层 test-first;Web 用 Playwright 场景 E2E;Swift 壳冒烟级
4. **阶段门禁**:每阶段收尾跑全量回归(不只新增测试),通过才进下一阶段
5. **文档=事实**:设计文档与代码同仓,文档漂移即 bug
6. **配置走 .env 不推仓库**(用户已确认);.env.example 推送作为模板
7. **需求追溯**:docs/design/requirements.md 为需求基线(R-01~R-18),设计/测试/代码标注 R-xx;缺口分析机械化(有 R 无测试=漏,有测试无 R=多余)
8. **红线测试**:权限矩阵不变量独立成目录 tests/redline/(agent 不可删/不可换 session/events 只增不减/checkpoint 不可 UPDATE 除 status)
9. **冷眼审查**:P2/P3 门禁时新开无上下文会话,对照 requirements.md 审实现找偏差
10. **验收勾选权归用户**:阶段验收清单由用户亲手执行打勾,agent 不代勾

✱ 待确认:①上述方法论整体拍板;②在 localmysql 上建 `pitaskmanager_test` 测试库(同账号授权)

## 阶段与 WBS

### P0 基建(已完成)
- [x] ~/Tools/PiTaskManager 目录、git 仓库、GitHub remote(trevor8961/pi-task-manager,HTTPS+token)
- [x] localmysql 实例(本机唯一 MySQL,库 pitaskmanager,mysql-net 网络)
- [x] 需求流程图 docs/flows.html(六场景,已对齐)
- [x] 推送修复:http.version=HTTP/1.1(VPN 下偶发 empty reply)
- [x] .gitignore(.env 等不入库)

### P1 设计文档(纸面产出,逐份送审)
- [x] 本计划文档
- [x] docs/design/schema.md —— MySQL 建表语句 + 领域模型映射
- [ ] docs/design/mcp.md —— MCP 工具签名 + 守则全文 + 权限矩阵
- [ ] docs/design/ui.md —— 菜单栏 popover + Dashboard + 任务详情结构草图
- [ ] docs/design/recovery.md —— 腐化恢复流程规范化(三方对账/孤儿变更/回退)
- [ ] .env.example(随 P2 产出)

### P2 服务核心(FastAPI + MySQL)
- [ ] 测试库准备:pitaskmanager_test + 授权;pytest 夹具(每轮重建 schema)
- [ ] server/ Python 包骨架 + 迁移框架(schema_migrations + 001_init.sql)
- [ ] 领域层:状态机/权限矩阵/checkpoint 规则/事件记录(TDD,覆盖率目标 ~100%)
- [ ] 视图层:pydantic 实体 + 视图模型(pydantic-resolve Core API)
- [ ] HTTP API:任务 CRUD/列表排序筛选/详情组装/设置
- [ ] MCP server:FastMCP 工具 + 守则 + 一致性测试(FastMCP 客户端驱动)
- [ ] 中文搜索:ngram FULLTEXT + LIKE 回退
- [ ] 阶段门禁:全量回归通过

### P3 Web(Vue 3 + Vuetify)
- [ ] 脚手架 + 与 OpenAPI 的类型对接
- [ ] 任务列表(排序/标签筛选/优先级/状态)
- [ ] 任务详情(子任务/session 时间线/checkpoint 历史与回退/活动流)
- [ ] Settings(终端选择等)
- [ ] Playwright E2E(核心用户故事)
- [ ] 阶段门禁

### P4 Swift 菜单栏壳
- [ ] SPM 工程 + MenuBarExtra popover(概要,HTTP 轮询)
- [ ] 服务未运行提示(不拉起,仅提示)
- [ ] taskctl:// URL scheme + 按配置拉起终端
- [ ] make-app.sh 打包;冒烟验证
- [ ] 阶段门禁

### P5 Docker 整合
- [ ] Dockerfile(多阶段:node 构建前端 → python 运行时)
- [ ] docker-compose.yml(mysql-net 外部网络 + .env)
- [ ] pi 接入文档(pi mcp 配置指向 docker exec)
- [ ] 端到端联调 + 全量回归

## 注意事项(执行期累积)

- VPN 不稳:git push 偶发 empty reply → 已配 HTTP/1.1 + 重试;curl 大响应可能截断 → 分页拉取
- localmysql 凭据在 ~/Tools/localmysql/.env(600,永不入库);服务侧用项目自己的 .env 引用 DB 值
- MySQL 8.4:ngram_token_size=2、utf8mb4、UTC(DATETIME(6))
- pi 精确恢复:cd work_dir && pi --session-id <id>;--resume 是交互式,不用
- 文档更新纪律:每完成 WBS 项,勾选并写偏差
