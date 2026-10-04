import importlib.util
from pathlib import Path
from threading import Thread

import httpx


def test_preview_session_origin_scope_index_and_search(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "preview", Path(__file__).parents[1] / "apps/workspace/preview.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_bytes(b"def needle():\r\n    return 42\r\n")
    (root / ".env").write_text("password=private", encoding="utf-8")
    server = module.serve(root, tmp_path / "state", port=0)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{server.server_port}") as client:
            assert client.get("/").status_code == 200
            assert client.get("/api/project").status_code == 401
            client.headers["X-AIAD-Token"] = server.preview_token
            assert (
                client.get(
                    "/api/project", headers={"Origin": "https://hostile.example"}
                ).status_code
                == 403
            )
            assert (
                client.get(
                    "/api/project", headers={"Host": "hostile.example"}
                ).status_code
                == 403
            )
            assert (
                client.post("/api/index", json={"root": str(tmp_path)}).status_code
                == 400
            )
            assert client.post("/api/index").json()["updated"] == 1
            data = client.get("/api/project").json()
            assert [f["path"] for f in data["files"]] == ["source.py"]
            assert data["skipped"][0]["path"] == ".env"
            result = client.get("/api/search", params={"q": "needle"}).json()[
                "results"
            ][0]
            assert result["content"] == "def needle():\r\n    return 42\r\n"
            assert (
                client.get("/api/source", params={"path": "../outside"}).status_code
                == 400
            )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
