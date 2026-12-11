# MCP 工具定义(v1 定稿)

> 2026-12-12 · 依据 R-16 封闭集合(已确认)· 实现:FastMCP(stdio,经 `docker exec -i`)
> 追溯:每个工具标注依据 R-xx;工具 description 实现语言=英文(接口英文,内容数据任意语言)。

## 0. 总架构

- MCP server 与 HTTP 服务**共享服务层**(同一 Python 包内),工具 handler 调用与 FastAPI 路由相同的领域函数——一处定义,双协议暴露(nexusx 原则的轻量实现)
- 每个**写工具 = 单个 MySQL 事务**:状态变更 + 事件写入 + checkpoint 写入 + last_activity_at 刷新,原子完成
- actor 识别:MCP 工具调用携带 session_id(attach 后绑定),事件记 actor_type='agent'
- 通用拒绝模式:非法迁移、takeover_pending、权限越界 → 结构化错误,错误信息含**下一步引导**(不只说"不行",说"该怎么做")

## 1. 状态迁移矩阵(R-16,红线测试依据)

**任务(pending / in_progress / blocked / done / cancelled)**

```
pending → in_progress     仅 start_task
in_progress → blocked      仅 block_task(agent)/HTTP(human)
blocked → in_progress      仅 unblock_task/HTTP
in_progress → done         仅 complete_task(前置:子任务全部 done 或 cancelled)
pending|in_progress|blocked → cancelled   仅 HTTP(human,agent 无弃坑权)
done / cancelled           终态(返工=新任务)
```

**子任务(todo / in_progress / blocked / done / cancelled)**

```
todo → in_progress         update_subtask_status
todo → done                complete_subtask(琐碎直达,允许)
in_progress → done         complete_subtask
in_progress ↔ blocked      update_subtask_status(blocked 时 reason 必填)
todo|in_progress|blocked → cancelled   update_subtask_status(brief 必填,保留置灰)
done / cancelled           终态
```

## 2. takeover 关卡(R-09,已确认)

```
attach_session(task 已有 checkpoint 的任务)
  → 服务端置 task.takeover_pending = 该 session
  → 该 session 的一切写工具调用被拒绝,错误信息:
    "Takeover pending: call get_task_context, verify the brief against the
     working tree and git history, then write a takeover checkpoint
     (checkpoint_task with kind=takeover)."
  → checkpoint_task(kind=takeover, brief=核对结论) 写入 → 关卡解除
全新任务(无任何 checkpoint)首次 attach 不触发关卡(无档可读,无需校验)。
```

## 3. 工具签名(13 个:10 写 + 3 读)

### create_task —— R-15(护栏)/R-16
```python
create_task(title: str, description: str = "",
            work_dir: str | None = None, tags: list[str] = []) -> TaskRef
```
- 护栏:优先级固定 P2(参数不存在);tags 必须全部已存在,否则整单拒绝并列出未知名(不自动创建,R-15 tag 权)
- 事务:tasks 插入 + event(task_created, actor=agent)
- work_dir 建议取当前 session 的 cwd
- 守则文案:"Only create tasks you are about to work on. Humans assign priority."

### start_task —— R-11/R-01
```python
start_task(task_id: UUID, session_id: str, work_dir: str) -> TaskState
```
- 前置:task.status == pending;session 与 work_dir 强绑定记录(首个 session 同事务 attach)
- 事务:status→in_progress、started_at、sessions 插入(active)、events(task_started + session_attached)
- 幂等:task 已 in_progress 且同 session → 返回当前状态(不报错);不同 session → 错误引导走 attach_session

### plan_task —— R-03/R-05(brief 必填)
```python
plan_task(task_id: UUID, items: list[PlanItem], brief: Brief) -> SubtaskList
# PlanItem: {op: add|remove|update, subtask_id?: UUID, title?: str, sort_order?: int}
```
- 增量式增删改,非整体替换(计划是活的)
- brief 必填:计划变更的因果(为什么加/删/改)——同事务写 checkpoint(kind=milestone)
- 守则文案:"3-7 subtasks. Each objectively verifiable. Comparable in size —
  split anything disproportionately large. Removing/cancelling requires a reason in brief."

### update_subtask_status —— R-02
```python
update_subtask_status(task_id: UUID, subtask_id: UUID, status: SubtaskStatus,
                      note: str = "") -> SubtaskState
# status ∈ {todo→in_progress, in_progress→blocked, blocked→in_progress, ...→cancelled}
# blocked / cancelled 时 note 必填
```
- 事务:子任务状态 + event(subtask_status_changed, payload 含 from/to/note)
- 不产生 checkpoint(非边界时刻;完成/取消走下面两个专用工具)

### complete_subtask —— R-05(brief 必填,协议打卡)
```python
complete_subtask(task_id: UUID, subtask_id: UUID, brief: Brief) -> SubtaskState
```
- 前置:todo 或 in_progress(直达允许)
- 事务:子任务→done、completed_at、event、**checkpoint(kind=milestone)**、last_activity_at——五合一原子
- brief 是子任务成果的认知快照(改了什么、踩了什么坑),不是"完成了"三个字

### checkpoint_task —— R-05/R-07/R-09
```python
checkpoint_task(task_id: UUID, brief: Brief, kind: str = "milestone",
                git_anchors: list[{repo_path, head}] | None = None) -> CheckpointRef
# kind ∈ milestone | takeover
```
- 非边界时刻留档:踩坑、重大决策、方向调整;takeover 用于关卡解除
- 事务:checkpoint 插入 + 旧 current→superseded + 指针更新 + event(checkpoint_written)
- git_anchors:agent 顺手执行只读 git 命令记录各 repo HEAD(R-09 对账锚点)

### block_task —— R-05(reason 必填)
```python
block_task(task_id: UUID, reason: str) -> TaskState
```
- 任务级阻塞;reason 是 agent 向人类说话的通道(UI 警告区直接显示)
- 事务:status→blocked + event(task_blocked, payload=reason)

### unblock_task —— R-06(附注)
```python
unblock_task(task_id: UUID, note: str) -> TaskState
```
- note 必填:怎么解开的(谁处理了/agent 自行解决)——审计链闭合
- 事务:status→in_progress + event(task_unblocked)

### complete_task —— R-06(summary 必填)
```python
complete_task(task_id: UUID, summary: str) -> TaskState
```
- 前置:**子任务全部 done 或 cancelled**(半途完成被结构拒绝,错误信息引导清理计划)
- 事务:status→done、completed_at、event(task_completed, payload=summary)

### attach_session —— R-11/R-12/R-09
```python
attach_session(task_id: UUID, session_id: str, work_dir: str) -> SessionRef
```
- agent 只能 attach 自己(session_id = 当前 pi session);无替换权(R-12)
- 目录重叠:同事务内检查 active sessions 的 work_dir 相等/嵌套 → 返回体带 warning(R-13)
- 任务已有 checkpoint → 触发 takeover 关卡(见 §2)

### get_task_context —— R-05/R-09(读,agent 第一动作)
```python
get_task_context(task_id: UUID) -> TaskContext
# 返回:current checkpoint(brief+git_anchors+status)
#       subtasks(全部,含 cancelled 置灰)
#       sessions(active,含 work_dir;重叠警告)
#       events(最近 20 条)
#       takeover_pending: bool
#       checkpoint_staleness: {hours_since, last_event_hours}  ← agent 自见补档需求
```

### list_tasks —— R-16(读)
```python
list_tasks(status: str | None = None, tag: str | None = None,
           limit: int = 20) -> list[TaskSummary]
# TaskSummary: id, title, status, priority, done/total, last_activity_at
```

### list_active_sessions —— R-13(读,开工前自检)
```python
list_active_sessions(work_dir: str) -> list[{task_id, session_id, work_dir}]
# 返回 work_dir 相等或嵌套的 active sessions,开工前自查污染风险
```

## 4. 事件映射(工具 → event_type)

| 工具 | 事件 |
|---|---|
| create_task | task_created |
| start_task | task_started + session_attached |
| plan_task | subtask_created / subtask_cancelled + checkpoint_written |
| update_subtask_status | subtask_status_changed |
| complete_subtask | subtask_status_changed + checkpoint_written |
| checkpoint_task | checkpoint_written |
| block_task / unblock_task | task_blocked / task_unblocked |
| complete_task | task_completed |
| attach_session | session_attached |

## 5. Server Instructions(守则全文,写入 initialize 响应)

以下为设计定稿(实现时译为英文,写入 FastMCP server instructions):

```
你是 AgentTaskManager 的执行 agent。本守则是工作纪律,违反会被系统结构性拒绝。

进度与打卡
- 进度 = 已完成子任务 / 总数。不要汇报抽象百分比,拆好子任务,做完一个算一个。
- 完成子任务必须附简报(brief):改了什么、踩了什么坑、下一步依赖什么。写给"没看过这个
  任务的新 agent",目标是它能凭此冷启动。
- 计划变更(增/删/改/取消子任务)必须说明原因。
- 计划拆分标准:3~7 个子任务,每个可客观判定 done,量级相近;明显过大的继续拆。

恢复流程(接管新任务时)
- 你的第一个动作永远是 get_task_context。
- 核对:简报说的状态 vs git 历史 vs 工作区现状。三者一致,以现实为准修正认知;
  存在"不属于任何子任务/事件"的孤儿变更 → 停手,列清单交人类裁决,不自行吸收。
- 核对结论写入 takeover checkpoint 后,关卡才解除。
- 黄金法则:接管 checkpoint 不得静默吸收任何未解释的变更。

阻塞与求助
- 卡住就用 block_task + 原因,这是你向人类说话的通道,不要静默重试。
- 解除阻塞时说明怎么解开的。

边界
- 你可以建任务(默认优先级,标签只能用已有的)。
- 你不能:删任务、换 session、设优先级、建标签。这些是人类的调度权。
```

## 6. 红线清单(tests/redline/ 的测试依据)

1. agent 调用不存在的工具(如 delete_task / update_progress)→ 协议层 404/unknown tool
2. 非法迁移:pending→done、done→in_progress、todo→cancelled 无 brief → 拒绝
3. complete_task 时存在未清理子任务 → 拒绝
4. takeover_pending 状态下任何写工具 → 拒绝且错误含引导
5. create_task 带 priority 参数 / 新 tag → 拒绝
6. attach 非当前 session_id → 拒绝(R-12)
7. events 表行数在任何操作序列后只增不减;checkpoint 除 status 外不可 UPDATE
8. current_checkpoint_id 永不指向 faulty 档;唯一 current 语义(旧档必 superseded)
