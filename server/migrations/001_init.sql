-- 001_init.sql — initial schema
-- Source of truth: docs/design/schema.md v1.1 (ADR-01/03/05/07).
-- schema_migrations is owned by the migration runner, not this file.
-- Discipline: comments on their own lines only (naive statement splitter).

CREATE TABLE users (
  id         BINARY(16) PRIMARY KEY,
  name       VARCHAR(64) NOT NULL,
  email      VARCHAR(255) NULL,
  role       VARCHAR(16) NOT NULL DEFAULT 'member' CHECK (role IN ('member','manager','admin')),
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE tasks (
  id                    BINARY(16) PRIMARY KEY,
  owner_user_id         BINARY(16) NOT NULL,
  title                 VARCHAR(255) NOT NULL,
  description           TEXT,
  status                VARCHAR(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','in_progress','blocked','done','cancelled')),
  priority              TINYINT UNSIGNED NOT NULL DEFAULT 2 CHECK (priority IN (0,1,2)),
  due_at                DATETIME(6) NULL,
  work_dir              VARCHAR(512) NULL,
  current_checkpoint_id BINARY(16) NULL,
  created_at            DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  started_at            DATETIME(6) NULL,
  completed_at          DATETIME(6) NULL,
  cancelled_at          DATETIME(6) NULL,
  last_activity_at      DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  FULLTEXT KEY ft_tasks_search (title, description) WITH PARSER ngram,
  KEY idx_tasks_status_priority (status, priority),
  KEY idx_tasks_last_activity (last_activity_at),
  KEY idx_tasks_owner (owner_user_id),
  FOREIGN KEY (owner_user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE subtasks (
  id                 BINARY(16) PRIMARY KEY,
  task_id            BINARY(16) NOT NULL,
  title              VARCHAR(255) NOT NULL,
  status             VARCHAR(16) NOT NULL DEFAULT 'todo' CHECK (status IN ('todo','in_progress','blocked','done','cancelled')),
  sort_order         INT NOT NULL DEFAULT 0,
  created_by_user_id BINARY(16) NOT NULL,
  created_by_type    VARCHAR(8) NOT NULL CHECK (created_by_type IN ('human','agent')),
  created_at         DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  completed_at       DATETIME(6) NULL,
  KEY idx_subtasks_task (task_id, sort_order),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
  FOREIGN KEY (created_by_user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE tags (
  id         BINARY(16) PRIMARY KEY,
  name       VARCHAR(64) NOT NULL UNIQUE,
  created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE task_tags (
  task_id BINARY(16) NOT NULL,
  tag_id  BINARY(16) NOT NULL,
  PRIMARY KEY (task_id, tag_id),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
  FOREIGN KEY (tag_id)  REFERENCES tags(id)  ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE sessions (
  id          BINARY(16) PRIMARY KEY,
  task_id     BINARY(16) NOT NULL,
  user_id     BINARY(16) NOT NULL,
  session_id  VARCHAR(64) NOT NULL,
  work_dir    VARCHAR(512) NOT NULL,
  status      VARCHAR(16) NOT NULL DEFAULT 'active' CHECK (status IN ('active','replaced','retired')),
  started_at  DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  ended_at    DATETIME(6) NULL,
  UNIQUE KEY uq_sessions_task_session (task_id, session_id),
  KEY idx_sessions_workdir (work_dir),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id)  REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE checkpoints (
  id                BINARY(16) PRIMARY KEY,
  task_id           BINARY(16) NOT NULL,
  author_user_id    BINARY(16) NOT NULL,
  author_session_id VARCHAR(64) NULL,
  brief             JSON NOT NULL,
  git_anchors       JSON NULL,
  kind              VARCHAR(16) NOT NULL DEFAULT 'milestone' CHECK (kind IN ('milestone','takeover')),
  status            VARCHAR(16) NOT NULL DEFAULT 'current' CHECK (status IN ('current','superseded','faulty')),
  created_at        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY idx_checkpoints_task_time (task_id, created_at),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
  FOREIGN KEY (author_user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

ALTER TABLE tasks ADD CONSTRAINT fk_tasks_current_checkpoint
  FOREIGN KEY (current_checkpoint_id) REFERENCES checkpoints(id);

CREATE TABLE events (
  id               BINARY(16) PRIMARY KEY,
  task_id          BINARY(16) NOT NULL,
  actor_user_id    BINARY(16) NOT NULL,
  actor_type       VARCHAR(8) NOT NULL CHECK (actor_type IN ('human','agent')),
  actor_session_id VARCHAR(64) NULL,
  event_type       VARCHAR(32) NOT NULL,
  payload          JSON NULL,
  created_at       DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6),
  KEY idx_events_task_time (task_id, created_at),
  KEY idx_events_type (event_type),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE,
  FOREIGN KEY (actor_user_id) REFERENCES users(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE task_repos (
  task_id    BINARY(16) NOT NULL,
  repo_path  VARCHAR(512) NOT NULL,
  branch     VARCHAR(128) NULL,
  PRIMARY KEY (task_id, repo_path),
  FOREIGN KEY (task_id) REFERENCES tasks(id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE settings (
  k          VARCHAR(64) PRIMARY KEY,
  v          JSON NOT NULL,
  updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE task_deletions (
  id                BINARY(16) PRIMARY KEY,
  task_id           BINARY(16) NOT NULL,
  title             VARCHAR(255) NOT NULL,
  snapshot          JSON NOT NULL,
  reason            VARCHAR(512) NULL,
  deleted_by_user_id BINARY(16) NOT NULL,
  deleted_at        DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
