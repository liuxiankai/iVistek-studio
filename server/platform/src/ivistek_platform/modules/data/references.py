"""Read-only dependency links and authoritative image retention predicates."""

import sqlite3
from uuid import UUID

from fastapi import APIRouter, Query

from ...infrastructure.database import Database
from ..projects.models import BusinessError
from ..projects.repository import require_project

# Aliased image row i; a current annotation does not prevent explicit trash purging.
UNREFERENCED = """
NOT EXISTS (SELECT 1 FROM dataset_images d WHERE d.image_id=i.id)
AND NOT EXISTS (SELECT 1 FROM image_references r WHERE r.image_id=i.id AND r.owner_type<>'annotation')
AND NOT EXISTS (SELECT 1 FROM validation_results v WHERE v.image_id=i.id)
AND NOT EXISTS (SELECT 1 FROM ai_items a WHERE a.image_id=i.id)
"""


def link(kind: str, project: str, identifier: str) -> str:
    if kind in {"dataset_version", "derived_version"}:
        return f"/projects/{project}/datasets?version={identifier}"
    if kind == "training":
        return f"/projects/{project}/training?task={identifier}"
    if kind == "model":
        return f"/projects/{project}/training?task={identifier}"
    if kind == "validation":
        return f"/projects/{project}/validation?task={identifier}"
    if kind in {"ai", "ai_assistance"}:
        return f"/projects/{project}/ai-tasks?job={identifier}"
    return ""


def describe(row: sqlite3.Row) -> dict[str, str]:
    item = dict(row)
    labels = {
        "dataset_version": "数据集版本",
        "derived_version": "后续版本",
        "training": "训练记录",
        "model": "模型来源",
        "validation": "验证记录",
        "ai": "AI 候选记录",
        "ai_assistance": "AI 辅助标注任务",
        "dataset-export": "数据集正在打包",
        "project-transfer": "项目正在导出",
        "assistance": "模型辅助标注正在执行",
    }
    item["label"] = labels.get(item["kind"], "其他任务占用")
    item["href"] = link(item["kind"], item["project_id"], item["id"])
    return item


IMAGE_QUERY = """
WITH versions AS (
 SELECT d.* FROM dataset_versions d JOIN dataset_images i ON i.version_id=d.id WHERE i.image_id=:image
), refs AS (
 SELECT 'dataset_version' AS kind,id,name,project_id,'' AS state,'' AS via_id,'' AS via_name FROM versions
 UNION ALL
 SELECT 'training',t.id,t.name,t.project_id,t.state,d.id,d.name FROM training_tasks t JOIN versions d ON d.id=t.dataset_id
 UNION ALL
 SELECT 'model',m.id,m.name,m.project_id,'',d.id,d.name FROM model_versions m JOIN versions d ON d.id=m.dataset_id
 UNION ALL
 SELECT 'validation',v.id,v.name,v.project_id,v.state,d.id,d.name FROM validation_runs v JOIN versions d ON d.id=v.dataset_id
 UNION ALL
 SELECT 'validation',v.id,v.name,v.project_id,v.state,'','' FROM validation_runs v
 WHERE EXISTS(SELECT 1 FROM validation_results r WHERE r.run_id=v.id AND r.image_id=:image)
 AND NOT EXISTS(SELECT 1 FROM versions d WHERE d.id=v.dataset_id)
 UNION ALL
 SELECT 'ai',j.id,'AI 候选记录',j.project_id,j.state,'','' FROM ai_jobs j
 WHERE EXISTS(SELECT 1 FROM ai_items a WHERE a.job_id=j.id AND a.image_id=:image)
 UNION ALL
 SELECT r.owner_type,r.owner_id,'任务占用',i.project_id,'','','' FROM image_references r JOIN images i ON i.id=r.image_id
 WHERE r.image_id=:image AND r.owner_type NOT IN ('annotation','dataset_version')
 UNION ALL
 SELECT r.owner_type,r.owner_id,'版本引用登记',i.project_id,'','','' FROM image_references r JOIN images i ON i.id=r.image_id
 WHERE r.image_id=:image AND r.owner_type='dataset_version' AND NOT EXISTS(SELECT 1 FROM versions d WHERE d.id=r.owner_id)
)
"""

VERSION_QUERY = """
WITH refs AS (
 SELECT 'training' AS kind,id,name,project_id,state,'' AS via_id,'' AS via_name FROM training_tasks WHERE dataset_id=:version
 UNION ALL
 SELECT 'model',id,name,project_id,'','','' FROM model_versions WHERE dataset_id=:version
 UNION ALL
 SELECT 'validation',id,name,project_id,state,'','' FROM validation_runs WHERE dataset_id=:version
 UNION ALL
 SELECT 'derived_version',id,name,project_id,'','','' FROM dataset_versions WHERE base_version_id=:version
 UNION ALL
 SELECT DISTINCT r.owner_type,r.owner_id,'任务占用',d.project_id,'','',''
 FROM image_references r JOIN dataset_images i ON i.image_id=r.image_id JOIN dataset_versions d ON d.id=i.version_id
 WHERE d.id=:version AND r.owner_type IN ('dataset-export','project-transfer')
 UNION ALL
 SELECT 'project-transfer',t.id,t.name,t.project_id,t.state,'','' FROM project_transfers t JOIN dataset_versions d ON d.project_id=t.project_id
 WHERE d.id=:version AND t.direction='export' AND t.state IN ('queued','running')
 AND NOT EXISTS(SELECT 1 FROM image_references r JOIN dataset_images i ON i.image_id=r.image_id
 WHERE i.version_id=:version AND r.owner_type='project-transfer' AND r.owner_id=t.id)
)
"""


def reference_page(
    connection: sqlite3.Connection,
    query: str,
    parameters: dict[str, object],
    page: int = 1,
    size: int = 50,
) -> dict[str, object]:
    total = connection.execute(query + "SELECT count(*) FROM refs", parameters).fetchone()[0]
    rows = connection.execute(
        query + "SELECT * FROM refs ORDER BY kind,id LIMIT :limit OFFSET :offset",
        parameters | {"limit": size, "offset": (page - 1) * size},
    )
    return {
        "items": [describe(row) for row in rows],
        "total": total,
        "page": page,
        "page_size": size,
    }


def image_reference_routes(db: Database) -> APIRouter:
    router = APIRouter(prefix="/api/projects/{project_id}/images")

    @router.get("/{image_id}/references")
    def references(
        project_id: UUID, image_id: UUID, page: int = Query(1, ge=1)
    ) -> dict[str, object]:
        with db.connect() as connection:
            project = require_project(connection, project_id.hex)
            image = connection.execute(
                "SELECT id,filename,deleted_at FROM images WHERE id=? AND project_id=?",
                (image_id.hex, project_id.hex),
            ).fetchone()
            if image is None:
                raise BusinessError(404, "图片不存在或已永久删除")
            result = reference_page(connection, IMAGE_QUERY, {"image": image_id.hex}, page)
            importing = bool(
                connection.execute(
                    "SELECT 1 FROM imports WHERE project_id=? AND state IN ('uploading','queued','running')",
                    (project_id.hex,),
                ).fetchone()
            )
            eligible = bool(
                connection.execute(
                    f"SELECT 1 FROM images i WHERE i.id=? AND {UNREFERENCED}", (image_id.hex,)
                ).fetchone()
            )
            return result | {
                "image": dict(image),
                "can_purge": bool(
                    image["deleted_at"] and eligible and not importing and not project["archived"]
                ),
                "importing": importing,
                "archived": bool(project["archived"]),
            }

    return router
