-- Atoms-Demo schema（PostgreSQL 16，幂等：每次启动执行）
-- 状态机：queued → planning → waiting_approval → approved → running → verifying → fixing → succeeded
--         旁路终态：declined / failed / cancelled

CREATE TABLE IF NOT EXISTS projects (
  id UUID PRIMARY KEY,
  name TEXT NOT NULL,
  active_version_id UUID,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS messages (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  role TEXT NOT NULL,                 -- user | assistant | card
  content TEXT NOT NULL DEFAULT '',
  meta JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_messages_project ON messages(project_id, created_at);

CREATE TABLE IF NOT EXISTS runs (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  status TEXT NOT NULL,
  intent TEXT,                        -- create | modify
  trigger_message_id UUID,
  model TEXT,
  tokens_in INT NOT NULL DEFAULT 0,
  tokens_out INT NOT NULL DEFAULT 0,
  duration_ms INT,
  plan JSONB,
  repair_rounds INT NOT NULL DEFAULT 0,  -- 已执行的自动修复轮数（上限见 REPAIR_MAX_ROUNDS，默认 1）
  error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ended_at TIMESTAMPTZ
);
ALTER TABLE runs ADD COLUMN IF NOT EXISTS repair_rounds INT NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_runs_project ON runs(project_id, created_at DESC);
-- 同一项目同一时刻只允许一个活跃 run（数据库层兜底；declined 视为本轮结束）
DROP INDEX IF EXISTS uq_active_run_per_project;
CREATE UNIQUE INDEX IF NOT EXISTS uq_active_run_per_project ON runs(project_id)
  WHERE status IN ('queued', 'planning', 'waiting_approval', 'approved', 'running', 'verifying', 'fixing');

CREATE TABLE IF NOT EXISTS steps (
  id UUID PRIMARY KEY,
  run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
  seq INT NOT NULL,
  agent TEXT NOT NULL,                -- mike | alex | verifier
  title TEXT NOT NULL,
  status TEXT NOT NULL,               -- running | done | failed
  detail JSONB NOT NULL DEFAULT '[]'::jsonb,
  started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  ended_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_steps_run ON steps(run_id, seq);

CREATE TABLE IF NOT EXISTS events (
  id BIGSERIAL PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  run_id UUID,
  type TEXT NOT NULL,
  payload JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_events_project ON events(project_id, id);

CREATE TABLE IF NOT EXISTS versions (
  id UUID PRIMARY KEY,
  project_id UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  number INT NOT NULL,
  label TEXT NOT NULL,
  files JSONB NOT NULL DEFAULT '{}'::jsonb,
  summary TEXT NOT NULL DEFAULT '',
  run_id UUID,                            -- 产出该版本的 run（运行时错误上报按它定位）
  parent_version_id UUID,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (project_id, number)
);
ALTER TABLE versions ADD COLUMN IF NOT EXISTS run_id UUID;
ALTER TABLE versions ADD COLUMN IF NOT EXISTS suggestion TEXT NOT NULL DEFAULT '';  -- 模型生成的下一步修改建议（≤30 字）
-- 构建产物（Vite 构建 dist）：{"index.html": "...", "assets/index-xxx.js": "...", "assets/index-xxx.css": "..."}
-- 预览路由优先服务这里的产物；旧版单文件 HTML 版本该列为空，回退到 files。
ALTER TABLE versions ADD COLUMN IF NOT EXISTS bundle JSONB NOT NULL DEFAULT '{}'::jsonb;
CREATE INDEX IF NOT EXISTS idx_versions_run ON versions(run_id);

-- 生成应用的持久化状态（预览内置 localStorage 兼容层 → 主站回写这里）：按项目保存，换版本 / 刷新工作台后恢复
CREATE TABLE IF NOT EXISTS project_storage (
  project_id UUID PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  data JSONB NOT NULL DEFAULT '{}'::jsonb,   -- {"local": {"key": "value", ...}}
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
