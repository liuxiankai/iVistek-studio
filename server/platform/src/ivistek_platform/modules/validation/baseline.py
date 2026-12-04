"""Project comparison baseline points to a completed immutable evaluation."""

from uuid import UUID

from ...infrastructure.database import Database
from ..projects.models import BusinessError, Input, now
from ..projects.repository import require_project
from .service import Validations, summary


class BaselineUpdate(Input):
    run_id: UUID
    expected_run_id: UUID | None = None


class Baselines:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, project_id: str) -> dict[str, object]:
        with self.db.connect() as connection:
            require_project(connection, project_id)
            row = connection.execute(
                "SELECT r.* FROM validation_baselines b JOIN validation_runs r ON r.id=b.run_id WHERE b.project_id=?",
                (project_id,),
            ).fetchone()
            return {"run": summary(row) if row else None}

    def set(self, project_id: str, values: BaselineUpdate) -> dict[str, object]:
        with self.db.connect(write=True) as connection:
            require_project(connection, project_id, editable=True)
            run = Validations.require(connection, project_id, values.run_id.hex)
            count = connection.execute(
                "SELECT count(*) FROM validation_results WHERE run_id=?", (run["id"],)
            ).fetchone()[0]
            if (
                run["state"] != "succeeded"
                or run["completed"] != run["total"]
                or count != run["total"]
            ):
                raise BusinessError(409, "只有结果完整的成功验证可以设为基准")
            old = connection.execute(
                "SELECT run_id FROM validation_baselines WHERE project_id=?", (project_id,)
            ).fetchone()
            actual = old[0] if old else None
            expected = values.expected_run_id.hex if values.expected_run_id else None
            if actual != expected and actual != values.run_id.hex:
                raise BusinessError(409, "项目基准已被其他页面修改，请刷新后重试")
            connection.execute(
                "INSERT INTO validation_baselines(project_id,run_id,updated_at) VALUES (?,?,?) ON CONFLICT(project_id) DO UPDATE SET run_id=excluded.run_id,updated_at=excluded.updated_at",
                (project_id, values.run_id.hex, now()),
            )
            return {"run": summary(run)}
