# Schema 设计(MySQL 8.4 / pitaskmanager 库)

> v1 · 2026-12-11 · 待用户审阅
> 约定:utf8mb4 / utf8mb4_0900_ai_ci;InnoDB;时间一律 UTC `DATETIME(6)`;
> 主键 `BIGINT UNSIGNED AUTO_INCREMENT`;外键 `ON DELETE CASCADE`(任务删除是人工动作,级联清除其子数据为明确语义);
> **events 表 append-only:代码中禁止 UPDATE/DELETE**(审计与统计的唯一来源)。

## 表总览

| 表 | 职责 | 关键约束 |
|---|---|---|
| tasks | 任务(目标) | 状态机 5 态;current checkpoint 指针 |
| subtasks | 计划(一层,不嵌套) | 5 态:todo/in_progress/blocked/done/cancelled |
| tags / task_tags | 标签多对多 | tag 名唯一 |
| sessions | pi session 关联(时间线) | (task_id, session_id) 唯一;status: active/replaced/retired |
| checkpoints | 认知快照(append-only 历史) | brief 结构化 JSON;status: current/superseded/faulty |
| events | 事件流水(append-only) | 谁在何时做了什么 |
| task_repos | 任务↔仓库/分支(可选) | (task_id, repo_path) 唯一 |
| settings | 服务配置(如终端偏好) | JSON 值 |
| schema_migrations | 迁移账本 | 简易 runner,按版本号执行 .sql |

## 001_init.sql

```sql
-- 迁移账本(由迁移 runner 维护)
CREATE TABLE schema_migrations (
  version    INT UNSIGNED PRIMARY KEY,
  name       VARCHAR(128) NOT NULL,
  applied_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB;

CREATE TABLE tasks (
  id                    BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  title                 VARCHAR(255) NOT NULL,
  description           TEXT,                                    -- 详细说明,任意语言
  status                VARCHAR(16) NOT NULL DEFAULT 'pending'
                        CHECK (status IN ('pending','in_progress','blocked','done','cancelled')),
  priority              TINYINT UNSIGNED NOT NULL DEFAULT 2
                        CHECK (priority IN (0,1,2)),            -- 0=P0(今天必须) 1=P1(本周) 2=P2(不急)
  due_at                DATETIME(6) NULL,
  work_dir              VARCHAR(512) NULL,                       -- 默认启动目录(Resume/New Session 用)
  current_checkpoint_id BIGINT UNSIGNED NULL,                    -- 权威指针;checkpoints.status 为同事务维护的缓存
  created_by            VARCHAR(8) NOT NULL CHECK (created_by IN ('human','agent')),
  created_at            DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  started_at            DATETIME(6) NULL,
  completed_at          DATETIME(6) NULL,
  cancelled_at          DATETIME(6) NULL,
  last_activity_at      DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), -- 每写 event 同事务刷新(列表排序/停滞提示)
  FULLTEXT KEY ft_tasks_search (title, description) WITH PARSER ngram,
  KEY idx_tasks_status_priority (status, priority),
  KEY idx_tasks_last_activity (last_activity_at)
) ENGINE=InnoDB;

CREATE TABLE subtasks (
  id           BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  task_id      BIGINT UNSIGNED NOT NULL,
  title        VARCHAR(255) NOT NULL,
  status       VARCHAR(16) NOT NULL DEFAULT 'todo'
               CHECK (status IN ('todo','in_progress','blocked','done','cancelled')),
  sort_order   INT NOT NULL DEFAULT 0,
  created_by   VARCHAR(8) NOT NULL CHECK (created_by IN ('human','agent')),
  created_at   DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  completed_at DATETIME(6) NULL,
  KEY idx_subtasks_task (task_id, sort_order),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE tags (
  id         BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  name       VARCHAR(64) NOT NULL UNIQUE,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB;

CREATE TABLE task_tags (
  task_id BIGINT UNSIGNED NOT NULL,
  tag_id  BIGINT UNSIGNED NOT NULL,
  PRIMARY KEY (task_id, tag_id),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
  FOREIGN KEY (tag_id)  REFERENCES tags(id)  ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE sessions (
  id          BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  task_id     BIGINT UNSIGNED NOT NULL,
  engine      VARCHAR(16) NOT NULL DEFAULT 'pi',
  session_id  VARCHAR(64) NOT NULL,          -- pi session uuid(work_dir + session_id 强绑定)
  work_dir    VARCHAR(512) NOT NULL,
  status      VARCHAR(16) NOT NULL DEFAULT 'active'
              CHECK (status IN ('active','replaced','retired')),
  started_at  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  ended_at    DATETIME(6) NULL,
  UNIQUE KEY uq_sessions_task_session (task_id, session_id),
  KEY idx_sessions_workdir (work_dir),       -- 目录重叠警告查询(祖先/后代前缀判断)
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE checkpoints (
  id                BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  task_id           BIGINT UNSIGNED NOT NULL,
  author_session_id VARCHAR(64) NULL,        -- agent 打卡时的 session uuid;人工触发则 NULL
  brief             JSON NOT NULL,           -- 结构化简报,见下方模型
  git_anchors       JSON NULL,               -- [{repo_path, head}] 打卡时各 repo 的 HEAD
  kind              VARCHAR(16) NOT NULL DEFAULT 'milestone'
                    CHECK (kind IN ('milestone','takeover')),   -- 里程碑 / 接管(新 session 重写)
  status            VARCHAR(16) NOT NULL DEFAULT 'current'
                    CHECK (status IN ('current','superseded','faulty')),
  created_at        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY idx_checkpoints_task_time (task_id, created_at),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB;

-- tasks ↔ checkpoints 循环引用,建表后补 FK(指针权威,防悬挂)
ALTER TABLE tasks ADD CONSTRAINT fk_tasks_current_checkpoint
  FOREIGN KEY (current_checkpoint_id) REFERENCES checkpoints(id);

CREATE TABLE events (
  id                BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
  task_id           BIGINT UNSIGNED NOT NULL,
  actor             VARCHAR(8) NOT NULL CHECK (actor IN ('human','agent')),
  actor_session_id  VARCHAR(64) NULL,
  event_type        VARCHAR(32) NOT NULL,    -- 枚举见下,不加 CHECK(可扩展)
  payload           JSON NULL,               -- 各事件自定义载荷
  created_at        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY idx_events_task_time (task_id, created_at),
  KEY idx_events_type (event_type),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE task_repos (
  task_id    BIGINT UNSIGNED NOT NULL,
  repo_path  VARCHAR(512) NOT NULL,
  branch     VARCHAR(128) NULL,
  PRIMARY KEY (task_id, repo_path),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB;

CREATE TABLE settings (
  k          VARCHAR(64) PRIMARY KEY,
  v          JSON NOT NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
              ON UPDATE CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB;
```

## events.event_type 枚举(v1)

`task_created` `task_updated` `task_deleted` `task_started` `task_blocked` `task_unblocked`
`task_completed` `task_cancelled` `priority_changed` `subtask_created` `subtask_status_changed`
`subtask_cancelled` `checkpoint_written` `checkpoint_flagged_faulty` `checkpoint_set_current`
`session_attached` `session_replaced` `session_retired` `repo_registered`
`progress_noted` `terminal_opened` `searched`(搜索不记)—— 最后一项不记录,仅占位说明:查询类动作不产生事件。

## 关键设计决策

1. **tasks.current_checkpoint_id 是权威指针**;checkpoints.status 列是同事务维护的展示缓存
   (「Use as reference」= 旧档置 superseded、新档置 current、改指针,一个事务完成)。
   append-only:checkpoint 记录永不 UPDATE(除 status 列)永不 DELETE。
2. **last_activity_at 冗余列**:每次写 event 同事务刷新,列表页排序/停滞提示不用聚合 events。
3. **目录重叠检测**在应用层:`active` 状态 sessions 取 work_dir 做相等/前缀判断,不做 SQL 特殊函数。
4. **删除语义**:只有 human 能删任务(UI 动作),级联清子数据,事件流水随任务消失——删除是人工明确决定,接受;
   agent 无删除权(权限矩阵见 docs/design/mcp.md)。
5. **搜索**:FULLTEXT(ngram, BOOLEAN MODE)为主,`LIKE '%kw%'` 为回退合并结果
   (ngram 对单字/短词有边界情况,中文双字词命中良好;诚实预期:召回≠精确子串,回退补齐)。
   检索范围 v1:tasks.title/description;checkpoint/子任务全文搜索留 v2。
6. **迁移**:migrations/NNN_*.sql + 轻量 runner(启动时比对 schema_migrations 顺序执行,无 alembic 依赖);
   测试夹具每轮对 pitaskmanager_test 重建全部 schema。

## 领域模型映射(pydantic)

```
entities:  Task, Subtask, Tag, Session, Checkpoint, TaskRepo, Event, Setting
           —— 1:1 映射表结构,含状态枚举(TaskStatus/SubtaskStatus/SessionStatus/CheckpointStatus/Kind)
brief 结构: {goal, current_state, key_decisions[], next_steps[], open_questions[]}
views:      TaskCard(列表:标题/状态/优先级/进度比/距上次打卡 —— post_* 派生)
            TaskDetail(嵌套:subtasks/tags/sessions 时间线/checkpoints/events/task_repos)
            loaders: 纯 SQL SELECT ... IN,经 pydantic-resolve Resolver 组装
```

## 服务连接

- aiomysql 连接池,host=localmysql(经 mysql-net)、库 pitaskmanager、账号 pitaskmanager
- 凭据从项目 .env 读取(DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME),.env 不入库,.env.example 入库
- 会话 time_zone 固定 UTC,应用层负责展示时区

## 测试库(待确认 ✱)

`pitaskmanager_test` + pitaskmanager 账号授权(与生产库同实例、同账号、不同库);
pytest 夹具:连接 → 依次执行 migrations/*.sql → 跑测试 → drop 重建下一轮。
