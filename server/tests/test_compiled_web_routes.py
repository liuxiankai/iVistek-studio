"""Exercise history routes against the packaged platform, not Vite's fallback."""

import re
from uuid import uuid4

import httpx
from conftest import free_port
from ivistek_runtime.config import Deployment, Endpoint, Node, Remote, Web
from ivistek_runtime.installation.releases import write_config
from test_compiled_smoke import executable, running, wait_for


def test_compiled_history_pages_refresh_and_records_api(tmp_path, root):
    binary = executable("platform")
    config = Deployment(
        nodes={
            "platform": Node(
                service_id="records-route-test",
                data_dir=tmp_path / "data",
                endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"),
            )
        },
        remotes={
            role: Remote(service_id=role, endpoint=Endpoint(address=f"127.0.0.1:{free_port()}"))
            for role in ("trainer", "inference")
        },
        web=Web(port=free_port()),
    )
    path = tmp_path / "server.toml"
    write_config(path, config)
    with (
        running(binary, path, tmp_path, uuid4().hex) as process,
        httpx.Client(base_url=f"http://127.0.0.1:{config.web.port}", trust_env=False) as client,
    ):
        wait_for(lambda: client.get("/api/detection/records").status_code == 200, process)
        router = (root / "server/web/src/router.ts").read_text(encoding="utf-8")
        routes = re.findall(r"path:\s*'(/[^/:'?()]+)'", router)
        index = client.get("/")
        assert '<div id="app">' in index.text
        for route in [
            *routes,
            "/detection-records?page=2",
            "/projects/example/annotate",
            "/projects/example/ai-tasks?job=example",
            "/projects/example/assistant?conversation=example",
            "/assistant?conversation=example",
            "/system/settings",
        ]:
            response = client.get(route)
            assert response.status_code == 200, f"{route}: {response.status_code} {response.text}"
            assert response.text == index.text
            assert response.headers["cache-control"] == "no-store"
        refreshed = client.get("/detection-records", headers={"Cache-Control": "no-cache"})
        assert refreshed.status_code == 200 and refreshed.text == index.text
        for asset in re.findall(r'(?:src|href)="(/assets/[^" ]+)"', index.text):
            assert client.get(asset).status_code == 200
        records = client.get("/api/detection/records")
        assert records.json()["items"] == []
        for missing in ("/api/unknown", "/assets/missing.js", "/private.txt"):
            assert client.get(missing).status_code == 404
        assert client.post("/detection-records").status_code == 405
