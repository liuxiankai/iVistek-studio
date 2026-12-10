"""Versioned SQLite storage. Connections and transactions have explicit lifetimes."""

import re
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

INSPECTION_EVIDENCE_TRIGGER = """CREATE TRIGGER inspection_recent_evidence AFTER UPDATE OF state ON inspection_cycles
    WHEN NEW.state<>'open' AND OLD.state='open' AND NEW.version>0 BEGIN
    DELETE FROM inspection_evidence WHERE scope=NEW.scope AND id IN (
        SELECT id FROM inspection_cycles WHERE scope=NEW.scope AND state<>'open' ORDER BY updated DESC LIMIT 1 OFFSET 20
    ); END"""

MIGRATIONS = (
    (
        1,
        (
            "CREATE TABLE projects (id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE, description TEXT NOT NULL, task TEXT NOT NULL CHECK(task='detect'), archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE categories (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, name_key TEXT NOT NULL, color TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id,name_key))",
            "CREATE TABLE imports (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE import_items (id TEXT PRIMARY KEY, batch_id TEXT NOT NULL REFERENCES imports(id), filename TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, state TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', image_id TEXT, created_at TEXT NOT NULL)",
            "CREATE TABLE images (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), batch_id TEXT NOT NULL REFERENCES imports(id), filename TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL, media_type TEXT NOT NULL, created_at TEXT NOT NULL, deleted_at TEXT, UNIQUE(project_id,sha256))",
            "CREATE TABLE image_references (image_id TEXT NOT NULL REFERENCES images(id), owner_type TEXT NOT NULL, owner_id TEXT NOT NULL, PRIMARY KEY(image_id,owner_type,owner_id))",
            "CREATE INDEX images_project_page ON images(project_id,deleted_at,created_at,id)",
            "CREATE INDEX imports_project ON imports(project_id,created_at)",
            "CREATE INDEX import_items_batch ON import_items(batch_id,state)",
        ),
    ),
    (
        2,
        (
            "CREATE TABLE video_imports (batch_id TEXT PRIMARY KEY REFERENCES imports(id), interval_seconds REAL NOT NULL, start_seconds REAL NOT NULL, end_seconds REAL, filename TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '', size_bytes INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'pending', duration_seconds REAL, position_seconds REAL NOT NULL DEFAULT 0, extracted INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '')",
            "CREATE TABLE video_frames (item_id TEXT PRIMARY KEY REFERENCES import_items(id), timestamp_seconds REAL NOT NULL)",
        ),
    ),
    (
        3,
        (
            "CREATE TABLE annotations (image_id TEXT PRIMARY KEY REFERENCES images(id) ON DELETE CASCADE, task TEXT NOT NULL CHECK(task='detect'), state TEXT NOT NULL CHECK(state IN ('unannotated','draft','completed','empty')), revision INTEGER NOT NULL, mutation_id TEXT NOT NULL, payload_hash TEXT NOT NULL, updated_at TEXT NOT NULL)",
            "CREATE TABLE annotation_boxes (image_id TEXT NOT NULL REFERENCES annotations(image_id) ON DELETE CASCADE, id TEXT NOT NULL, category_id TEXT NOT NULL REFERENCES categories(id), x REAL NOT NULL, y REAL NOT NULL, width REAL NOT NULL, height REAL NOT NULL, ordinal INTEGER NOT NULL, PRIMARY KEY(image_id,id))",
            "CREATE INDEX annotation_boxes_category ON annotation_boxes(category_id,image_id)",
        ),
    ),
    (4, ("ALTER TABLE categories ADD COLUMN description TEXT NOT NULL DEFAULT ''",)),
    (
        5,
        (
            "CREATE TABLE dataset_versions (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), name TEXT NOT NULL, name_key TEXT NOT NULL, description TEXT NOT NULL, base_version_id TEXT REFERENCES dataset_versions(id), request_id TEXT NOT NULL, request_hash TEXT NOT NULL, fingerprint TEXT NOT NULL, options_json TEXT NOT NULL, report_json TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id,name_key), UNIQUE(project_id,request_id))",
            "CREATE TABLE dataset_categories (version_id TEXT NOT NULL REFERENCES dataset_versions(id) ON DELETE CASCADE, category_id TEXT NOT NULL REFERENCES categories(id), class_index INTEGER NOT NULL, snapshot_json TEXT NOT NULL, PRIMARY KEY(version_id,category_id), UNIQUE(version_id,class_index))",
            "CREATE TABLE dataset_images (version_id TEXT NOT NULL REFERENCES dataset_versions(id) ON DELETE CASCADE, image_id TEXT NOT NULL REFERENCES images(id), split TEXT NOT NULL CHECK(split IN ('train','val','test')), source_group TEXT NOT NULL, snapshot_json TEXT NOT NULL, PRIMARY KEY(version_id,image_id))",
            "CREATE INDEX dataset_versions_project ON dataset_versions(project_id,created_at)",
            "CREATE INDEX dataset_images_page ON dataset_images(version_id,split,image_id)",
        ),
    ),
    (
        6,
        (
            "CREATE TABLE training_tasks (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), dataset_id TEXT NOT NULL REFERENCES dataset_versions(id), base_model_id TEXT REFERENCES model_versions(id), name TEXT NOT NULL, request_id TEXT NOT NULL, request_hash TEXT NOT NULL, options_json TEXT NOT NULL, state TEXT NOT NULL, cancel_requested INTEGER NOT NULL DEFAULT 0, remote_accepted INTEGER NOT NULL DEFAULT 0, dataset_sha256 TEXT NOT NULL DEFAULT '', epoch INTEGER NOT NULL DEFAULT 0, metrics_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '', log_tail TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(project_id,request_id))",
            "CREATE TABLE model_versions (id TEXT PRIMARY KEY REFERENCES training_tasks(id), project_id TEXT NOT NULL REFERENCES projects(id), dataset_id TEXT NOT NULL REFERENCES dataset_versions(id), name TEXT NOT NULL, sha256 TEXT NOT NULL, size_bytes INTEGER NOT NULL, metrics_json TEXT NOT NULL, created_at TEXT NOT NULL)",
            "CREATE INDEX training_tasks_project ON training_tasks(project_id,created_at)",
            "CREATE INDEX model_versions_project ON model_versions(project_id,created_at)",
        ),
    ),
    (
        7,
        (
            "CREATE TABLE validation_runs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), model_id TEXT NOT NULL REFERENCES model_versions(id), dataset_id TEXT NOT NULL REFERENCES dataset_versions(id), name TEXT NOT NULL, request_id TEXT NOT NULL, request_hash TEXT NOT NULL, options_json TEXT NOT NULL, context_json TEXT NOT NULL, state TEXT NOT NULL, cancel_requested INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL, completed INTEGER NOT NULL DEFAULT 0, counts_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(project_id,request_id))",
            "CREATE TABLE validation_results (run_id TEXT NOT NULL REFERENCES validation_runs(id), image_id TEXT NOT NULL REFERENCES images(id), tp INTEGER NOT NULL, fp INTEGER NOT NULL, fn INTEGER NOT NULL, result_json TEXT NOT NULL, PRIMARY KEY(run_id,image_id))",
            "CREATE INDEX validation_runs_project ON validation_runs(project_id,created_at)",
        ),
    ),
    (
        8,
        (
            "CREATE TABLE validation_reviews (run_id TEXT NOT NULL, image_id TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('pending','confirmed','corrected')), annotation_revision INTEGER, note TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, PRIMARY KEY(run_id,image_id), FOREIGN KEY(run_id,image_id) REFERENCES validation_results(run_id,image_id))",
            "CREATE INDEX validation_reviews_page ON validation_reviews(created_at,run_id,image_id)",
        ),
    ),
    (
        17,
        (
            "UPDATE annotations SET state=CASE WHEN EXISTS (SELECT 1 FROM annotation_boxes b WHERE b.image_id=annotations.image_id) THEN 'completed' ELSE 'unannotated' END WHERE state='draft'",
            "DELETE FROM image_references WHERE owner_type='annotation' AND image_id IN (SELECT image_id FROM annotations WHERE state='unannotated')",
        ),
    ),
    (
        18,
        (
            "CREATE TABLE model_exports (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id), model_id TEXT NOT NULL REFERENCES model_versions(id), request_id TEXT NOT NULL, options_json TEXT NOT NULL, state TEXT NOT NULL, cancel_requested INTEGER NOT NULL DEFAULT 0, remote_accepted INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', log_tail TEXT NOT NULL DEFAULT '', sha256 TEXT NOT NULL DEFAULT '', size_bytes INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, UNIQUE(project_id,request_id))",
            "CREATE INDEX model_exports_model ON model_exports(project_id,model_id,created_at DESC)",
        ),
    ),
    (
        22,
        (
            "CREATE TABLE project_transfers (id TEXT PRIMARY KEY, input_json TEXT NOT NULL, direction TEXT NOT NULL, project_id TEXT NOT NULL DEFAULT '', name TEXT NOT NULL, state TEXT NOT NULL, total INTEGER NOT NULL DEFAULT 0, completed INTEGER NOT NULL DEFAULT 0, cancel_requested INTEGER NOT NULL DEFAULT 0, sha256 TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
        ),
    ),
    (
        23,
        (
            "CREATE TABLE project_deletions (project_id TEXT PRIMARY KEY, name TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', files_json TEXT NOT NULL, error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL)",
        ),
    ),
    (
        24,
        (
            "CREATE TABLE ai_settings (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, config_json TEXT NOT NULL)",
            "CREATE TABLE ai_project_policy (project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, allowed INTEGER NOT NULL DEFAULT 0)",
            "CREATE TABLE ai_category_profiles (category_id TEXT PRIMARY KEY REFERENCES categories(id) ON DELETE CASCADE, revision INTEGER NOT NULL, instructions TEXT NOT NULL DEFAULT '')",
            "CREATE TABLE ai_references (id TEXT PRIMARY KEY, category_id TEXT NOT NULL REFERENCES categories(id) ON DELETE CASCADE, kind TEXT NOT NULL, note TEXT NOT NULL, jpeg BLOB NOT NULL)",
            "CREATE TABLE ai_jobs (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, request_id TEXT NOT NULL, request_hash TEXT NOT NULL, snapshot_json TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(project_id,request_id))",
            "CREATE TABLE ai_items (id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES ai_jobs(id) ON DELETE CASCADE, image_id TEXT NOT NULL REFERENCES images(id) ON DELETE CASCADE, revision INTEGER NOT NULL, state TEXT NOT NULL, result_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0, attempted_at TEXT NOT NULL DEFAULT '', review_json TEXT NOT NULL DEFAULT '', UNIQUE(job_id,image_id))",
            "CREATE INDEX ai_items_queue ON ai_items(state,job_id)",
            "CREATE INDEX ai_jobs_project ON ai_jobs(project_id,created_at)",
            "CREATE TABLE ai_requests (id TEXT PRIMARY KEY, created_at TEXT NOT NULL)",
            "CREATE INDEX ai_requests_day ON ai_requests(created_at)",
        ),
    ),
    (
        25,
        (
            "CREATE TABLE assistant_settings (id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, config_json TEXT NOT NULL)",
            "CREATE TABLE assistant_threads (id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, title TEXT NOT NULL, created_at TEXT NOT NULL)",
            "CREATE INDEX assistant_threads_project ON assistant_threads(project_id,created_at)",
            "CREATE TABLE assistant_turns (id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES assistant_threads(id) ON DELETE CASCADE, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, input_json TEXT NOT NULL, state TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', trace_json TEXT NOT NULL DEFAULT '[]', usage_json TEXT NOT NULL DEFAULT '{}', settings_revision INTEGER NOT NULL, created_at TEXT NOT NULL)",
            "CREATE INDEX assistant_turns_queue ON assistant_turns(state,created_at)",
            "CREATE TABLE assistant_actions (id TEXT PRIMARY KEY, turn_id TEXT NOT NULL REFERENCES assistant_turns(id) ON DELETE CASCADE, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE, tool TEXT NOT NULL, arguments_json TEXT NOT NULL, preview_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', result_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)",
            "CREATE TABLE assistant_requests (id TEXT PRIMARY KEY, created_at TEXT NOT NULL)",
            "CREATE INDEX assistant_requests_day ON assistant_requests(created_at)",
        ),
    ),
    (
        26,
        (
            "CREATE TABLE assistant_threads_global (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL)",
            "INSERT INTO assistant_threads_global SELECT id,title,created_at FROM assistant_threads",
            "CREATE TABLE assistant_turns_global (id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES assistant_threads_global(id) ON DELETE CASCADE, context_project_id TEXT REFERENCES projects(id) ON DELETE SET NULL, input_json TEXT NOT NULL, state TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', trace_json TEXT NOT NULL DEFAULT '[]', usage_json TEXT NOT NULL DEFAULT '{}', settings_revision INTEGER NOT NULL, created_at TEXT NOT NULL)",
            "INSERT INTO assistant_turns_global SELECT id,thread_id,project_id,json_set(input_json,'$.context_project_id',project_id),CASE WHEN state IN ('queued','running') THEN 'interrupted' ELSE state END,answer,error,trace_json,usage_json,settings_revision,created_at FROM assistant_turns",
            "CREATE TABLE assistant_actions_global (id TEXT PRIMARY KEY, turn_id TEXT NOT NULL REFERENCES assistant_turns_global(id) ON DELETE CASCADE, project_id TEXT REFERENCES projects(id) ON DELETE SET NULL, tool TEXT NOT NULL, arguments_json TEXT NOT NULL, preview_json TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', result_json TEXT NOT NULL DEFAULT '{}', error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)",
            "INSERT INTO assistant_actions_global SELECT * FROM assistant_actions",
            "DROP TABLE assistant_actions",
            "DROP TABLE assistant_turns",
            "DROP TABLE assistant_threads",
            "ALTER TABLE assistant_threads_global RENAME TO assistant_threads",
            "ALTER TABLE assistant_turns_global RENAME TO assistant_turns",
            "ALTER TABLE assistant_actions_global RENAME TO assistant_actions",
            "CREATE INDEX assistant_turns_queue ON assistant_turns(state,created_at)",
            "CREATE INDEX assistant_turns_thread ON assistant_turns(thread_id,created_at)",
            "CREATE INDEX assistant_actions_project ON assistant_actions(project_id,state)",
            "INSERT OR IGNORE INTO ai_requests SELECT * FROM assistant_requests",
            "DROP TABLE assistant_requests",
        ),
    ),
    (
        27,
        (
            "CREATE TABLE image_purges (image_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, filename TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', released_bytes INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL)",
        ),
    ),
    (
        28,
        (
            "CREATE TABLE dataset_deletions (version_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, fingerprint TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL)",
            "CREATE INDEX dataset_images_image ON dataset_images(image_id)",
            "CREATE INDEX training_tasks_dataset ON training_tasks(dataset_id)",
            "CREATE INDEX validation_runs_dataset ON validation_runs(dataset_id)",
        ),
    ),
    (
        29,
        (
            "ALTER TABLE training_tasks ADD COLUMN evidence_json TEXT NOT NULL DEFAULT '{}'",
            "CREATE TABLE validation_baselines (project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, run_id TEXT NOT NULL REFERENCES validation_runs(id), updated_at TEXT NOT NULL)",
        ),
    ),
    (
        30,
        (
            "CREATE INDEX validation_threshold_source ON validation_runs(project_id,json_extract(options_json,'$.threshold_source_id'))",
        ),
    ),
    (
        31,
        (
            "ALTER TABLE dataset_versions ADD COLUMN source_validation_id TEXT REFERENCES validation_runs(id) ON DELETE SET NULL",
        ),
    ),
    (
        32,
        (
            "CREATE TABLE workspaces(id TEXT PRIMARY KEY,name TEXT NOT NULL)",
            "INSERT INTO workspaces VALUES('default','默认工作空间')",
            "CREATE TABLE workspace_projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL, description TEXT NOT NULL, task TEXT NOT NULL CHECK(task='detect'), archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, workspace_id TEXT NOT NULL DEFAULT 'default' REFERENCES workspaces(id), UNIQUE(workspace_id,name_key))",
            "INSERT INTO workspace_projects SELECT projects.*,'default' FROM projects",
            "DROP TABLE projects",
            "ALTER TABLE workspace_projects RENAME TO projects",
            "CREATE TABLE users(id TEXT PRIMARY KEY,email TEXT NOT NULL UNIQUE,password_hash TEXT NOT NULL)",
            "ALTER TABLE training_tasks ADD COLUMN requested_by TEXT REFERENCES users(id)",
            "ALTER TABLE project_transfers ADD COLUMN workspace_id TEXT NOT NULL DEFAULT 'default'",
            "CREATE TABLE workspace_members(workspace_id TEXT NOT NULL REFERENCES workspaces(id), user_id TEXT NOT NULL REFERENCES users(id), role TEXT NOT NULL CHECK(role IN ('owner','admin','member')), PRIMARY KEY(workspace_id,user_id))",
            "CREATE UNIQUE INDEX workspace_owner ON workspace_members(workspace_id) WHERE role='owner'",
            "CREATE TABLE project_members(project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,user_id TEXT NOT NULL REFERENCES users(id),role TEXT NOT NULL CHECK(role IN ('lead','engineer','annotator','viewer')),PRIMARY KEY(project_id,user_id))",
            "CREATE TABLE web_sessions(token TEXT PRIMARY KEY,user_id TEXT NOT NULL REFERENCES users(id),workspace_id TEXT REFERENCES workspaces(id),expires INTEGER NOT NULL)",
            "CREATE TABLE invitations(token TEXT PRIMARY KEY,workspace_id TEXT NOT NULL REFERENCES workspaces(id),email TEXT NOT NULL,project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,project_role TEXT NOT NULL,issuer TEXT NOT NULL REFERENCES users(id),expires INTEGER NOT NULL)",
            "CREATE TABLE access_events(id INTEGER PRIMARY KEY,workspace_id TEXT NOT NULL,user_id TEXT NOT NULL,operation TEXT NOT NULL,resource TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)",
            "CREATE TABLE login_failures(email TEXT PRIMARY KEY, attempts INTEGER NOT NULL, until INTEGER NOT NULL)",
        ),
    ),
    (
        40,
        (
            "DROP TABLE IF EXISTS workflow_samples",
            "DROP TABLE IF EXISTS workflow_signals",
            "DROP TABLE IF EXISTS device_workflow_frames",
            "DROP TABLE IF EXISTS previous_workflow_frames",
            "DROP TABLE IF EXISTS device_workflow_runs",
            "DROP TABLE IF EXISTS device_workflow_configs",
            "DROP TABLE IF EXISTS device_workflow_tasks",
            "DROP TABLE IF EXISTS workflow_versions",
            "DROP TABLE IF EXISTS workflows",
            "DROP TABLE IF EXISTS station_events",
            "DROP TABLE IF EXISTS station_enrollments",
            "DROP TABLE IF EXISTS detection_evidence",
            "DROP TABLE IF EXISTS detection_record_policy",
            "DROP TABLE IF EXISTS station_diagnostics",
            "DROP TABLE IF EXISTS field_config_versions",
            "DROP TABLE IF EXISTS detection_sessions",
            "DROP TABLE IF EXISTS detection_app_versions",
            "DROP TABLE IF EXISTS detection_apps",
            "DROP TABLE IF EXISTS station_config_versions",
            "DROP TABLE IF EXISTS stations",
            "CREATE INDEX IF NOT EXISTS import_items_by_image ON import_items(image_id)",
        ),
    ),
    (
        41,
        (
            """CREATE TABLE inspection_templates(id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
               revision INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL)""",
            "CREATE INDEX inspection_template_project ON inspection_templates(project_id,updated_at)",
            """CREATE TABLE inspection_devices(id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
               name TEXT NOT NULL, credential TEXT NOT NULL, seen REAL NOT NULL DEFAULT 0, report TEXT NOT NULL DEFAULT '{}')""",
            "CREATE INDEX inspection_device_project ON inspection_devices(project_id)",
            """CREATE TABLE inspection_cameras(id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES inspection_devices(id) ON DELETE CASCADE,
               name TEXT NOT NULL, source TEXT NOT NULL, UNIQUE(device_id,source))""",
            """CREATE TABLE inspection_apps(id TEXT PRIMARY KEY, device_id TEXT NOT NULL REFERENCES inspection_devices(id) ON DELETE CASCADE,
               revision INTEGER NOT NULL, draft TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0)""",
            """CREATE TABLE inspection_releases(app_id TEXT NOT NULL REFERENCES inspection_apps(id) ON DELETE CASCADE,
               version INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(app_id,version))""",
            """CREATE TABLE inspection_cycles(scope TEXT NOT NULL, id TEXT NOT NULL, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
               version INTEGER NOT NULL, setup TEXT NOT NULL, device TEXT NOT NULL, sequence INTEGER NOT NULL DEFAULT 0,
               state TEXT NOT NULL DEFAULT 'open', last_hash TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '{}',
               updated REAL NOT NULL, PRIMARY KEY(scope,id))""",
            "CREATE INDEX inspection_cycle_updated ON inspection_cycles(updated)",
            "CREATE INDEX inspection_cycle_app ON inspection_cycles(scope,updated DESC)",
            """CREATE TABLE inspection_evidence(scope TEXT NOT NULL,id TEXT NOT NULL,sequence INTEGER NOT NULL,image BLOB NOT NULL,
               PRIMARY KEY(scope,id,sequence), FOREIGN KEY(scope,id) REFERENCES inspection_cycles(scope,id) ON DELETE CASCADE)""",
            INSPECTION_EVIDENCE_TRIGGER,
        ),
    ),
    (
        42,
        (
            """CREATE TABLE workspace_templates(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
               revision INTEGER NOT NULL, body TEXT NOT NULL, updated_at TEXT NOT NULL)""",
            """INSERT INTO workspace_templates SELECT id,(SELECT workspace_id FROM projects WHERE id=t.project_id),
               revision,body,updated_at FROM inspection_templates t""",
            "DROP TABLE inspection_templates",
            "ALTER TABLE workspace_templates RENAME TO inspection_templates",
            "CREATE INDEX inspection_template_workspace ON inspection_templates(workspace_id,updated_at)",
            """CREATE TABLE workspace_devices(id TEXT PRIMARY KEY, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
               name TEXT NOT NULL, credential TEXT NOT NULL, seen REAL NOT NULL DEFAULT 0, report TEXT NOT NULL DEFAULT '{}')""",
            """INSERT INTO workspace_devices SELECT id,(SELECT workspace_id FROM projects WHERE id=d.project_id),
               name,credential,seen,report FROM inspection_devices d""",
            "DROP TABLE inspection_devices",
            "ALTER TABLE workspace_devices RENAME TO inspection_devices",
            "CREATE INDEX inspection_device_workspace ON inspection_devices(workspace_id)",
            """CREATE TABLE workspace_cycles(scope TEXT NOT NULL, id TEXT NOT NULL, workspace_id TEXT NOT NULL REFERENCES workspaces(id),
               version INTEGER NOT NULL, setup TEXT NOT NULL, device TEXT NOT NULL, sequence INTEGER NOT NULL DEFAULT 0,
               state TEXT NOT NULL DEFAULT 'open', last_hash TEXT NOT NULL DEFAULT '', result TEXT NOT NULL DEFAULT '{}',
               updated REAL NOT NULL, PRIMARY KEY(scope,id))""",
            """INSERT INTO workspace_cycles SELECT
               CASE WHEN scope='preview/'||project_id THEN 'preview/'||(SELECT workspace_id FROM projects WHERE id=c.project_id) ELSE scope END,
               id,(SELECT workspace_id FROM projects WHERE id=c.project_id),version,setup,device,sequence,state,last_hash,result,updated
               FROM inspection_cycles c""",
            """UPDATE inspection_evidence SET scope='preview/'||(SELECT workspace_id FROM projects WHERE id=substr(scope,9))
               WHERE scope LIKE 'preview/%'""",
            "DROP TABLE inspection_cycles",
            "ALTER TABLE workspace_cycles RENAME TO inspection_cycles",
            "CREATE INDEX inspection_cycle_updated ON inspection_cycles(updated)",
            "CREATE INDEX inspection_cycle_app ON inspection_cycles(scope,updated DESC)",
            INSPECTION_EVIDENCE_TRIGGER,
        ),
    ),
)


def migrate_category_identifiers(connection: sqlite3.Connection) -> None:
    """Preserve category IDs and original labels when introducing ASCII identifiers."""
    rows = connection.execute(
        "SELECT id,project_id,name FROM categories ORDER BY project_id,id"
    ).fetchall()
    used = {(row["project_id"], row["name"].casefold()) for row in rows}
    for row in rows:
        if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,59}", row["name"]):
            continue
        base = f"class_{row['id']}"
        name, suffix = base, 1
        while (row["project_id"], name.casefold()) in used:
            name = f"{base}_{suffix}"
            suffix += 1
        used.add((row["project_id"], name.casefold()))
        connection.execute(
            "UPDATE categories SET name=?,name_key=?,description=? WHERE id=?",
            (name, name.casefold(), row["name"], row["id"]),
        )


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path

    @contextmanager
    def connect(self, *, write: bool = False) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA busy_timeout=10000")
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    def migrate(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
        finally:
            connection.close()
        with self.connect(write=True) as connection:
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
            )
            versions = {
                row[0] for row in connection.execute("SELECT version FROM schema_migrations")
            }
            # Retired migration numbers are still valid in existing installations.
            known = set(range(1, MIGRATIONS[-1][0] + 1))
            if not versions <= known:
                raise RuntimeError("数据库版本高于当前程序，请使用匹配的程序版本")
            for version, statements in MIGRATIONS:
                if connection.execute(
                    "SELECT 1 FROM schema_migrations WHERE version=?", (version,)
                ).fetchone():
                    continue
                rebuild_parents = version in {32, 42}
                if rebuild_parents:
                    # Rebuild parent tables without cascading deletes to their children.
                    # Keep every referencing row and verify all foreign keys before commit.
                    connection.commit()
                    connection.execute("PRAGMA foreign_keys=OFF")
                    connection.execute("BEGIN IMMEDIATE")
                    if connection.execute(
                        "SELECT 1 FROM schema_migrations WHERE version=?", (version,)
                    ).fetchone():
                        connection.commit()
                        connection.execute("PRAGMA foreign_keys=ON")
                        connection.execute("BEGIN IMMEDIATE")
                        continue
                for statement in statements:
                    connection.execute(statement)
                if version == 4:
                    migrate_category_identifiers(connection)
                if rebuild_parents and connection.execute("PRAGMA foreign_key_check").fetchone():
                    raise RuntimeError("工作空间迁移未通过历史引用检查")
                connection.execute("INSERT INTO schema_migrations(version) VALUES (?)", (version,))
                if rebuild_parents:
                    connection.commit()
                    connection.execute("PRAGMA foreign_keys=ON")
                    connection.execute("BEGIN IMMEDIATE")
