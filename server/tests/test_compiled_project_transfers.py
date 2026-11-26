"""Portable data round trip through the compiled platform and its own runtime."""

import io
import json
import zipfile
from uuid import uuid4

import httpx
from conftest import free_port
from ivistek_runtime.config import Deployment, Endpoint, Node, Remote, Web
from ivistek_runtime.installation.releases import write_config
from test_compiled_smoke import executable, running, wait_for
from test_project_transfers import exported
from test_project_transfers import portable as portable_fixture
from test_projects_data import services as services_fixture

services, portable = services_fixture, portable_fixture


def test_compiled_project_import_export_and_restart(portable, tmp_path):
    binary = executable("platform")
    payload = exported(portable).read_bytes()
    node = Node(
        service_id="compiled-transfer",
        data_dir=tmp_path / "compiled-data",
        endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
    )
    config = Deployment(
        nodes={"platform": node},
        web=Web(port=free_port()),
        remotes={
            role: Remote(service_id=role, endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"))
            for role in ("trainer", "inference")
        },
    )
    path = tmp_path / "transfer.toml"
    write_config(path, config)
    token = uuid4().hex
    with httpx.Client(
        base_url=f"http://127.0.0.1:{config.web.port}", trust_env=False, timeout=15
    ) as client:
        with running(binary, path, tmp_path, token) as process:
            wait_for(lambda: client.get("/api/project-transfers").status_code == 200, process)
            values = {
                "request_id": uuid4().hex,
                "direction": "import",
                "name": "Compiled data transfer",
            }
            response = client.post("/api/project-transfers", json=values)
            assert response.status_code == 201, response.text
            job = response.json()
            assert (
                client.put(f"/api/project-transfers/{job['id']}/file", content=payload).status_code
                == 200
            )

            def complete(identifier):
                row = client.get(f"/api/project-transfers/{identifier}").json()
                assert row["state"] not in ("failed", "cancelled"), row
                return row if row["state"] == "succeeded" else None

            imported = wait_for(lambda: complete(job["id"]), process)
            project_id = imported["project_id"]
            assert (
                client.post("/api/project-transfers", json=values).json()["project_id"]
                == project_id
            )
            base = f"/api/projects/{project_id}"
            assert client.get(base).json()["image_count"] == 3
            category = client.get(base + "/categories").json()[0]
            assert category["name"] == "A01"
            images = client.get(base + "/images").json()["items"]
            assert [image["annotation_state"] for image in images] == [
                "completed",
                "empty",
                "unannotated",
            ]
            assert [image["timestamp_seconds"] for image in images] == [0, 2, 4]
            annotation = client.get(base + f"/images/{images[0]['id']}/annotation").json()
            assert annotation["objects"][0]["category_id"] == category["id"]
            assert annotation["objects"][0]["width"] == 0.3
            job = client.post(
                "/api/project-transfers",
                json={"request_id": uuid4().hex, "direction": "export", "project_id": project_id},
            ).json()
            wait_for(lambda: complete(job["id"]), process)
            download = f"/api/project-transfers/{job['id']}/download"
            archive_bytes = client.get(download).content
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                manifest = json.loads(archive.read("project.json"))
                assert len(manifest["images"]) == 3
                assert manifest["categories"][0]["description"] == category["description"]
                for image, original in zip(images, portable[4], strict=True):
                    assert (
                        archive.read(f"images/{image['id']}")
                        == portable[2].files.original(original).read_bytes()
                    )
            bad = client.post(
                "/api/project-transfers",
                json={"request_id": uuid4().hex, "direction": "import", "name": "Invalid archive"},
            ).json()
            assert (
                client.put(
                    f"/api/project-transfers/{bad['id']}/file", content=b"broken"
                ).status_code
                == 200
            )
            wait_for(
                lambda: client.get(f"/api/project-transfers/{bad['id']}").json()["state"]
                == "failed",
                process,
            )
            assert client.get("/api/projects").json()["total"] == 1
        assert process.returncode == 0
        with running(binary, path, tmp_path, token) as restarted:
            wait_for(lambda: client.get("/api/project-transfers").status_code == 200, restarted)
            assert client.get(base).json()["image_count"] == 3
            assert client.get(download).content == archive_bytes
        assert restarted.returncode == 0
