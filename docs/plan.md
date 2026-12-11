# AgentTaskManager 开发计划(v1)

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
11. **自审纪律**:每份交付物提交前,以读者视角重读 + 原则自我适用检查(我立的规矩有没有打自己的脸);发现的问题按严重度分级呈现,新决策标 ✱ 待用户确认

✱ 待确认:①上述方法论整体拍板;②在 localmysql 上建 `agenttaskmanager_test` 测试库(同账号授权)

## 阶段与 WBS

### P0 基建(已完成)
- [x] ~/Tools/AgentTaskManager 目录、git 仓库、GitHub remote(trevor8961/agent-task-manager,HTTPS+token)
- [x] localmysql 实例(本机唯一 MySQL,库 agenttaskmanager,mysql-net 网络)
- [x] 需求流程图 docs/flows.html(六场景,已对齐)
- [x] 推送修复:http.version=HTTP/1.1(VPN 下偶发 empty reply)
- [x] .gitignore(.env 等不入库)

### P1 设计文档(纸面产出,逐份送审)
- [x] 本计划文档
- [x] docs/design/schema.md —— MySQL 建表语句 + 领域模型映射(含用户审查后的 4 ADR + 团队保险修订)
- [x] docs/design/mcp.md —— MCP 工具签名 + 迁移矩阵 + takeover 关卡 + 守则全文 + 红线清单
- [x] docs/design/ui.md —— popover/Dashboard/详情/Settings 四界面 + 双时间语义 + 交互细节
- [x] docs/design/recovery.md —— 恢复流程规范化(决策树/六步/对账/孤儿/回退)
- [x] docs/design/requirements.md —— R-xx 需求基线(含 4 轮用户审查修订)
- [ ] .env.example(随 P2 产出)

### P2 服务核心(FastAPI + MySQL)
- [x] 测试库准备:agenttaskmanager_test + 授权;pytest 夹具(每测试重建 schema,实测 4s/60 例)
- [x] server/ Python 包骨架(agtm)+ 迁移框架(schema_migrations + 001_init.sql);钉 pymysql<1.2(aiomysql escape 陷阱)
- [x] 领域层:状态机(任务/子任务迁移矩阵 + actor 权限门控,TDD 矩阵全覆盖)+ uuid7 生成器
- [x] MCP server:FastMCP 13 工具 + 守则 + 一致性测试(FastMCP 客户端驱动,8 例全绿)
- [x] HTTP API:任务 CRUD/列表排序筛选/详情组装/设置(checkpoint 回退/标坏/中文搜索)(10 例全绿)
- [x] v0.1 最小 Dashboard(web_static/index.html,单文件原生 JS)
- [ ] **重构(2026-12-12 用户暂停触发,AGENTS.md 已立)**:技术分层 → 领域包(core/task/http/mcp)、
      补上声明过的 pydantic-resolve 视图层、统一异常处理、连接池、日志;结构债详见 AGENTS.md 事件记录
- [ ] 视图层:pydantic 实体 + 视图模型(pydantic-resolve Core API)→ 并入重构项
- [ ] 阶段门禁:全量回归通过 + 冷眼审查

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

## 愿景与 v2 路线(依据 R-A4/R-A5,现在不做,仅记录演进方向)

**产品假设链**:v1 验证「agent 简报质量可支撑冷启动」→ v2 单队友试点 → v3 团队推广。
打卡时机已协议化(状态迁移必填简报,见 R-05),不依赖 agent 自觉;v1 真正待验证的假设是
简报质量(LLM 行为,只能实测),这也是团队愿景的核心风险——reviewer 消费的是质量。

**v2 团队化改造清单(均为加法,不动现有结构)**:
- 中心部署:服务容器搬团队服务器;成员浏览器/Swift 壳/MCP 都指向中心
- 账号认证:简版 token 起步;users.role 生效(member/manager/admin)
- MCP 传输:docker exec stdio → streamable-http(每个成员的 pi 直连中心)
- 团队看板:按成员的活跃/阻塞/停滞视图;manager 只读角色
- review 视图:任务详情里的 checkpoint 叙述即「可消费的方案源」
- settings 归属拆分:per-device 类配置(terminal)迁出中心库(ADR-06)
- 采纳路径分岔记录:若成员各自先跑 v1 再合并,UUIDv7 保证无重编号;若直接中心部署,
  v1 数据导入时保留原 ID 即可(见 ADR-01)
