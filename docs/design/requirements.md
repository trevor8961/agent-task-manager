# 需求基线(R-01~R-18 + R-A1~R-A5)

> v1 · 2026-12-11 · 从需求对话冻结提炼,每条注明来源场景。
> 这是「满足需求」的客观基准物:设计文档、测试、代码均以 R-xx 编号追溯。
> 变更流程:先改本文件(需用户确认),再改下游。

## 任务与进度

- **R-01 任务模型** 任务含标题/描述/优先级(P0-P2)/到期日/状态(pending/in_progress/blocked/done/cancelled)/标签(多对多)；排序=优先级→到期日→创建时间。〔图2〕
- **R-02 子任务** 一层不嵌套；五态 todo/in_progress/blocked/done/cancelled;取消的保留置灰并说明原因；每个子任务须可客观判定 done。〔场景3〕
- **R-03 计划的生成** 子任务由 agent 在执行中拆分并更新状态(evolutionary),human 也可创建(如写验收要求);子任务状态变更自动写 event。〔场景3〕
- **R-04 进度量化** 无手动百分比;进度=子任务完成比,无子任务则看状态机;显示如 "3/5" 配状态徽标
  (如 "· 1 blocked");**不做子任务权重**——拆分守则要求子任务量级相近(过重继续拆),粒度均匀即隐式等权;
  v2 触发条件:若实际使用中 done/total 持续误导决策,加 weight 列(纯增量,零返工)。〔场景3〕
- **R-05 打卡规则** checkpoint 在两类时刻写入:①子任务完成 ②计划变更(增/删/改/取消子任务);
  **时机由协议强制**:状态迁移工具(complete_subtask/plan_task/block_task/complete_task)必填简报参数,
  服务端同事务原子写入,不打卡则状态无法迁移;独立 checkpoint_task 仅供非边界时刻(踩坑/重大决策)。
  不写过程流水。质量(非时机)由守则约束:简报须支撑冷启动。get_task_context 返回
  checkpoint_staleness 信号,agent 自见补档需求,不经人转达。〔图2〕
- **R-06 任务完成** complete_task 附一句成果摘要;统计(耗时/计数)从 events 自动推导,人不维护字段。〔图2〕

## Checkpoint(认知快照)

- **R-07 结构** append-only 历史;brief 结构化(goal/current_state/key_decisions/next_steps/open_questions);可选 git_anchors(打卡时各 repo HEAD);kind=milestone|takeover。〔场景4〕
- **R-08 选择权归人** Use as reference / Mark faulty 仅 human;不建 DAG、无 parent 指针、无合并逻辑;回退=两次点击;坏档保留不删;tasks.current_checkpoint_id 为权威指针。〔场景4〕
- **R-09 接管流程** 新 session 第一动作 get_task_context;必须**三方对账**(checkpoint 意图↔git 证据↔工作区现状);发现**孤儿变更**(对不上任何记录的改动)必须停手,列出清单交人裁决(回滚到 anchor/人工确认保留);接管 checkpoint 写入前必须完成核对。**协议化关卡(已确认 2026-12-12)**:任务已有 checkpoint 时,新 session attach 后服务端置 takeover_pending,在该 session 写出接管 checkpoint(kind=takeover)之前,任何写工具调用一律拒绝(错误信息引导走读档校验流程)——校验从守则升级为结构关卡,强制 R-10 的前置条件。全新任务无档可读,不触发关卡。〔场景4·图3〕
- **R-10 黄金法则** 接管 checkpoint 不得静默吸收任何未解释的变更。〔图3〕

## Session

- **R-11 关联模型** (task_id, session_id) 唯一;work_dir+session_id 强绑定;status=active/replaced/retired;替换后旧 session 保留可查。〔场景4〕
- **R-12 替换权** New Session 仅 human 触发;agent 只能 attach 自己,无权替换/顶替。〔场景4〕
- **R-13 并发警告** 两个 active session 的 work_dir 相等或互为祖先/后代 → UI 警告(不禁止);分支不同不豁免。〔图6〕
- **R-14 终端续接** Resume/New Session 在配置的终端中执行 `cd <work_dir> && pi --session-id <id>`(精确恢复,不用交互式 --resume)。v1 唯一实现引擎=pi;架构上 sessions.engine 是数据字段,其他 agent 引擎(claude code 等)的 resume 命令模板接入=v2 配置工作。〔场景5〕

## 权限矩阵

- **R-15 人机分工**(2026-12-11 用户需求变更:create_task 保留)human:删任务、优先级/到期、取消任务、
  标签增删改、换 session、checkpoint 选择、建子任务;agent:建任务(见下)、启动/计划/状态/打卡/block/
  complete/attach 自己;**agent 无删任务权、无替换 session 权、不改优先级、不能新建 tag、不能设置任务优先级**。
  agent 建任务护栏:默认 P2、仅引用既有 tag、事件记录 actor=agent、UI 可见"agent 新建"标识待人工调度。〔场景1〕
- **R-16 写面封闭**(已确认 2026-12-12) agent 写库动作仅限 MCP 工具封闭集合,无自由写入;守则写入工具 description;守则含:子任务粒度标准、计划变更即打卡、恢复核对清单。v1 封闭集合:
  写:create_task(默认P2/仅引用既有 tag/不接受优先级) / start_task / plan_task(brief 必填) / update_subtask_status /
  complete_subtask(brief 必填) / checkpoint_task(brief 必填) / block_task(reason 必填) / unblock_task(note 必填) /
  complete_task(summary 必填) / attach_session
  读:get_task_context(含 staleness 信号) / list_tasks / list_active_sessions
  **明确不在集合**:update_progress(进度由子任务比承载,冗余砍除)、delete/replace(权限红线)。
  状态迁移合法矩阵(任务/子任务)在 mcp.md 定义,为红线测试依据。〔场景1·图2〕

## UI 与交互

- **R-17 菜单栏递进** popover 概要(活跃任务/警告区/Resume 行内按钮/距上次打卡时间)→ 直拉终端 → Open Dashboard(默认浏览器);Swift 壳只读 HTTP、不碰 DB、不膨胀。〔图5〕
- **R-18 Dashboard** 网页全功能客户端;**界面全英文,数据任意语言**;中文搜索可用(ngram+LIKE 回退);设置含终端选择(iterm/terminal/ghostty/custom);服务未运行时 Swift 壳仅提示不拉起。〔场景5〕

## 架构(已冻结)

- **R-A1 架构形态** Docker 容器服务(FastAPI+FastMCP+pydantic-resolve Core API);MySQL 走 localmysql(本机唯一实例)专用库;web 构建期打进镜像;pi 经 `docker exec -i` 接 MCP;端口 7847;配置走 .env 不入库;服务由人/agent 拉起。
- **R-A2 备份** v1 不做(数据快照能力留 v2)。
- **R-A3 开发纪律** 计划先行落文档、TDD、阶段门禁全量回归、需求追溯(R-xx)。
- **R-A4 愿景:团队任务管理** 终态是团队工具——管理者需看见成员当前任务进度;review 需可消费的开发过程与实现方案源(checkpoint 简报+事件流水即为此资产)。采纳路径:v1 自用验证 → v2 单队友试点 → v3 团队推广。
- **R-A5 v1 范围=单用户,带团队保险** v1 不做账号/权限/中心部署/团队视图(纯增量,不验证新假设);
但不可逆决策预付保险:主键 UUIDv7、users 表与 owner/actor 语义(ADR-01/05)。

## 追溯规则

1. 设计文档(schema/mcp/ui/recovery)每个决策段标注「依据:R-xx」
2. 测试命名/注释标注覆盖的 R;红线测试类别单独成目录(tests/redline/)
3. P2 门禁含**冷眼审查**:新会话(无设计上下文)对照本文件与实现找偏差
4. 用户抽查权:任选 R-xx,须能在 10 秒内指出其测试与代码位置
5. 本文件变更 = 需求变更,须用户确认后才能动下游
