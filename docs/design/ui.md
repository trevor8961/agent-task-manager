# UI 结构设计(v1)

> 2026-12-12 · 依据 R-17/R-18/R-01/R-04/R-08/R-13/R-15 · Web=Vue3+Vuetify(亮色);Swift=MenuBarExtra
> 界面文案**全英文**;数据任意语言。结构草图用 ASCII 表示,实现时按此信息架构。

## 0. 通用约定

**双时间语义(必须区分,不许混用)**:
- **Checkpoint staleness**(距上次打卡)= now − current_checkpoint.created_at → popover 行、详情页头部、停滞警告
- **Last activity** = now − last_activity_at → 列表排序辅助、"2h ago" 显示

**停滞警告规则**:task = in_progress 且最近 2h 内有事件、但 checkpoint 超过 24h 未更新 → "stale checkpoint" 警告(该补档了)。

**状态色**:P0 红 / P1 黄 / P2 蓝;task 状态徽标:in_progress=绿、blocked=橙、pending=灰、done/cancelled=暗灰。

## 1. 菜单栏 popover(Swift 壳,R-17)

```
┌──────────────────────────────────────┐
│ ● AgentTaskManager · connected      [⚡] │  ← 服务状态点;⚠ 时显示提示行
├──────────────────────────────────────┤
│ ACTIVE (3)                            │
│ ● Fix login race      3/5 · 2h ck │▸│  ← 状态点·标题·进度·打卡时长·Resume
│ ● Refactor auth       1/4 · 26m  │▸│
│ ◐ Add metrics API     2/3 · 6h ck │▸│
├──────────────────────────────────────┤
│ ⚠ WARNINGS                            │
│ ⛔ blocked: Update deps — waiting …  │
│ ⏰ stale checkpoint: Add metrics API  │
│ ⚠ dir overlap: ~/ubisoft (2 active)  │
├──────────────────────────────────────┤
│ [ Open Dashboard ]                    │
└──────────────────────────────────────┘
```

- 数据:HTTP 轮询( popover 打开时 2s,关闭即停);壳不存任何本地数据
- Resume 按钮:直接拉起配置终端执行 `cd work_dir && pi --session-id <id>`(经 Swift 原生)
- 服务不可达:popover 只显示 "Service unreachable — run: docker compose up -d"(R-18,**仅提示不拉起**)
- `2h ck` = 距上次打卡;blocked/重叠警告点击 → 打开 Dashboard 对应详情

## 2. Dashboard · 任务列表(R-01/R-18)

```
┌───────────────────────────────────────────────────────────────┐
│ AgentTaskManager        [search…] [status▾][tag▾]      [+ New Task]│
├───────────────────────────────────────────────────────────────┤
│ Tabs: Active(3) · Blocked(1) · Completed(12) · All            │
├───────────────────────────────────────────────────────────────┤
│ ⚠ dir overlap: sessions in ~/ubisoft and ~/ubisoft/backend     │
├───────────────────────────────────────────────────────────────┤
│ 🔴 Fix login race          in_progress  3/5 · ⛔1   [debug][api]│
│    #agent-new  due today  · active 2h ago            [Resume ▸]│
│ 🔴 Update deps             blocked (waiting for review)        │
│ 🟡 Refactor auth           in_progress  1/4          [refactor]│
│ 🔵 Add metrics API         in_progress  2/3 · 6h ck  [api]     │
└───────────────────────────────────────────────────────────────┘
```

- **排序**:priority → due_at → created_at(R-01);列表行显示 last activity ago
- 行元素:优先级点·标题·状态·进度(比+blocked 徽标)·tags·`#agent-new` 标识(agent 建的任务,待你调度,R-15)
- **搜索**:ngram FULLTEXT + LIKE 回退,中英文标题/描述;命中行高亮
- Completed 标签页:completed_at 降序 + 耗时(自动从 events 推导)+ 顶部基础统计("This week: 8 done · avg 3.2h",R-06)
- 警告横幅:目录重叠(R-13,黄)、stale checkpoint(橙)

## 3. 任务详情(R-08/R-12/R-17)

```
┌───────────────────────────────────────────────────────────────┐
│ ← Fix login race   in_progress  🔴 P0  due 12-13  [debug][api] │
│ work_dir: ~/ubisoft/portal   🤖 created by agent · 2d ago      │
│ [Resume ▸] [New Session] [Edit] [Delete]                       │
├── Subtasks (3/5) ─────────────────────────────────────────────┤
│ ☑ Reproduce race          done · 12-11                         │
│ ☑ Add regression test     done · 12-11                         │
│ ▶ Fix mutex scope         in_progress                          │
│ ⛔ Document lock policy   blocked (needs team decision)         │
│ ☒ Rewrite retry loop     cancelled — superseded by mutex fix   │
│ [+ Add subtask]                                                │
├── Sessions ────────────────────────────────────────────────────┤
│ ● 01a041d4…  ~/ubisoft/portal   active · 2h   [Resume ▸]       │
│ ◌ 77c3f2b1…  ~/ubisoft/portal   replaced · 12-10               │
│ [New Session]  ← 仅人类可点(R-12);takeover_pending 时显示      │
│   "⏳ takeover in progress — agent must verify before working" │
├── Checkpoints ─────────────────────────────────────────────────┤
│ ▸ ◂ current · 6h ago · milestone        [Mark faulty]          │
│ ▸ 12-11 · milestone (superseded)        [Use as reference]     │
│ ▸ 12-10 · takeover (superseded)         [Use as reference]     │
│   展开显示 brief 五段 + git_anchors                            │
├── Repos ───────────────────────────────────────────────────────┤
│ ~/ubisoft/portal · branch fix/login-race                       │
├── Activity ────────────────────────────────────────────────────┤
│ 14:02 agent · subtask completed "Fix mutex scope"              │
│ 13:40 agent · checkpoint written (milestone)                   │
│ 11:15 agent · task blocked "waiting for review"                │
└───────────────────────────────────────────────────────────────┘
```

- **Use as reference / Mark faulty** 仅此处出现(R-08,人操作;点 Use as reference → 旧 current 置 superseded)
- New Session:拉起终端在 work_dir 启动全新 pi(session_id 由 pi 生成后 agent attach,触发关卡)
- Delete:确认对话框(可选填 reason)→ 墓碑快照 → 级联删除(ADR-03);墓碑查看/恢复 UI 留 v2

## 4. Settings(R-18/ADR-06)

```
┌─ Settings ─────────────────────────────────────┐
│ Terminal (per-device)                          │
│ ( ) iTerm  (•) Terminal  ( ) Ghostty  ( ) Custom│
│ custom command: ______________________          │
│ 支持 {work_dir} {resume_cmd} 模板变量           │
│ [Save]                                         │
└────────────────────────────────────────────────┘
```

- v1 仅此一项;标注 **per-device**(ADR-06:团队化时迁出中心库)
- Swift 壳经 HTTP 读取该值再拉终端

## 5. 交互细节(待审补充项)

- **tag 删除警告**(ADR-03 遗留项):删除 tag 前 confirm"3 tasks use this tag"→ 确认后级联
- **新建任务**(human):title/description/priority(P0-P2)/due/tags(可就地新建 tag,人的权限)/work_dir;子任务在详情页添加
- **编辑任务**:priority/due/description/tags——human 权限项(R-15)

## 6. R 追溯

| 界面元素 | R |
|---|---|
| popover 服务状态/仅提示 | R-17/R-18 |
| popover Resume 直拉终端 | R-14/R-17 |
| 列表排序/筛选 | R-01 |
| "3/5 · ⛔1" 进度显示 | R-04 |
| `#agent-new` 标识 | R-15 |
| 目录重叠警告 | R-13 |
| checkpoint 回退/faulty 操作 | R-08 |
| New Session 按钮(仅人) | R-12 |
| takeover_pending 提示 | R-09 |
| Activity 事件流 | R-06 |
| 终端选择配置 | R-18 |
