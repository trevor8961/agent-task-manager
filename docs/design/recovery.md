# 腐化恢复流程(规范化)

> 2026-12-12 · R-09/R-10/R-12 的流程定稿(图 3/图 4 的文字版)· 本文档是 recovery 场景的唯一权威描述

## 1. 触发:腐化症状

任何一项命中即考虑换 session:
- 健忘:重复询问已确认过的信息、重新读已读过的文件
- 重复劳动:重做已完成的步骤、绕圈
- 自相矛盾:对同一事实前后说法不一致
- 认知漂移:简报里写的关键决策,它已说不清来龙去脉
- 停滞:长时间无事件产出且无 blocked 记录

**判断主体是人**(体感 + popover/详情页的信号);工具只提供信号(事件停滞、checkpoint 陈旧度),不下结论。

## 2. 总决策树

```
察觉腐化
  │
  ├─ A. current checkpoint 可信(只是 session 烂了)→ §3 六步流程
  │
  └─ B. current checkpoint 也有问题(带偏差/过时)→ §4 回退分支,再进 §3
```

## 3. 分支 A:六步换档流程

| 步 | 动作 | 执行者 | 系统支撑 |
|---|---|---|---|
| 1 | 读任务详情,确认 current checkpoint 可信 | human | 详情页 Checkpoints 区(§ui.md-3) |
| 2 | 点 **New Session** | human | 详情页按钮(R-12,唯一入口) |
| 3 | 终端在 work_dir 启动全新 pi;agent 调 `attach_session` | 系统+agent | attach 后**takeover 关卡生效**(R-09):任务置 takeover_pending |
| 4 | agent 第一动作 `get_task_context`,执行**三方对账**(§5) | agent | 返回体含 current checkpoint/子任务/近期 events/staleness |
| 5 | 核对结论写入**接管 checkpoint**(kind=takeover) | agent | 关卡解除;正常写作恢复 |
| 6 | 旧 session 标 replaced(保留时间线可查),新 session 接续 | 系统 | sessions 时间线(§ui.md-3) |

**第 4 步在关卡下是强制的**:takeover_pending 状态中,该 session 的一切写工具调用被服务端拒绝,错误信息引导走读档流程——agent 没有跳过校验的路径。

## 4. 分支 B:checkpoint 回退(A→B→C→D,D 坏了)

1. human 阅读历史 checkpoint(详情页展开 brief),判断 D 有问题、C 更可靠
2. UI 上两个动作:**Mark D as faulty** + **Use C as reference**(C 成为 current)
3. 系统不建 DAG、不做任何自动判断(R-08:选择权纯粹是人的主观判断)
4. 点 New Session 进入 §3;新 agent 以 C 为底核对
5. 新 agent 写 E 时在 key_decisions 里说明:"D 与实际不符,以 C 为基线"——链条自动重新线性化
6. A/B/C/D 全部保留:D 标 faulty、C 标 superseded,append-only,永不删除

## 5. 三方对账细则(步骤 4 的展开)

对账 = 比对三个信息源:

```
checkpoint(意图:本来想干什么、改了什么)
git 历史/diff(证据:实际变更、时间、锚点 HEAD)
工作区现状(当前状态)
```

判定规则:
1. **一致,或现实领先且可追溯**(工作区变更都能对应到子任务/事件/打卡)→ 以现实为准修正认知,写接管 checkpoint
2. **存在孤儿变更**(对不上任何记录的改动,典型为腐化 session 的遗留)→ agent **停手**,列出孤儿清单,交 human 裁决
3. 冲突本身是信息:意图与证据矛盾 = 腐化已从认知层渗入代码层 = 人必须介入的时刻

## 6. 孤儿变更处置

human 裁决,二选一:
- **回滚**:清理至最近可信 anchor(checkpoint.git_anchors 记录的 HEAD),写接管 checkpoint 标注"已回滚至 X"
- **人工确认保留**:变更纳入认知,写接管 checkpoint 时标注来源存疑

agent 在两种结果下都**无权自行吸收或回滚**(R-10 黄金法则:接管 checkpoint 不得静默吸收任何未解释的变更)。

## 7. 无 git 任务的特例

不涉及代码改动的任务(调研、写作、配置)无 git_anchors,对账退化为"简报 vs 产物现状";污染风险天然低。三方对账简化为双方,流程不变。

## 8. 全新任务不触发本流程

无任何 checkpoint 的任务,首次 attach 不进入 takeover_pending(无档可读,无校验对象)——正常开始即可。

## 9. 流程自检清单(恢复是否正确的判据)

- [ ] 新 session 的第一个写操作被拒绝过一次(证明关卡生效)
- [ ] 接管 checkpoint 的 key_decisions 明确回应了三方对账的结论
- [ ] 若存在孤儿变更:清单交给了人,且 human 的裁决(回滚/保留)被记录在案
- [ ] 旧 session 在时间线里是 replaced,不是消失
