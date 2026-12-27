"""Verify the portable launcher without Bun, a real build or an application server."""

import sys
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from zipfile import ZipFile

import pytest
from apps.desktop import standalone


@pytest.fixture
def static_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    site = tmp_path / "sandbox-dist"
    (site / "assets").mkdir(parents=True)
    (site / "licenses").mkdir()
    (site / "sandbox.html").write_bytes(b"<title>Sandbox</title>")
    (site / "assets/engine.wasm").write_bytes(b"\0asm")
    (site / "licenses/dependencies.txt").write_text("Public notices")
    (site / "assets/session.json").write_text("private")
    (tmp_path / "draft.py").write_text("private")
    (site / "assets/link.js").symlink_to(tmp_path / "draft.py")
    monkeypatch.setattr(standalone, "ROOT", site)
    return tmp_path


def test_portable_archive_contains_only_built_assets_and_refuses_overwrites(
    static_files: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dest = static_files / "sandbox.zip"
    monkeypatch.setattr(sys, "argv", ["run.py", "--package", str(dest)])
    standalone.main()
    with ZipFile(dest) as bundle:
        assert set(bundle.namelist()) == {
            "Threadkeep-Sandbox/run.py",
            "Threadkeep-Sandbox/README.txt",
            "Threadkeep-Sandbox/sandbox-dist/sandbox.html",
            "Threadkeep-Sandbox/sandbox-dist/assets/engine.wasm",
            "Threadkeep-Sandbox/sandbox-dist/licenses/dependencies.txt",
        }
        assert bundle.read("Threadkeep-Sandbox/run.py") == Path(standalone.__file__).read_bytes()
    saved = dest.read_bytes()
    with pytest.raises(SystemExit, match="2"):
        standalone.main()
    assert dest.read_bytes() == saved


@pytest.mark.usefixtures("static_files")
def test_loopback_server_only_serves_known_assets(monkeypatch: pytest.MonkeyPatch) -> None:
    handler = standalone.StaticFiles
    monkeypatch.setattr(handler, "paths", standalone.assets(), raising=False)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
        thread.start()
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            client.request("GET", "/")
            assert client.getresponse().read() == b"<title>Sandbox</title>"
            client.request("GET", "/assets/engine.wasm?v=1")
            response = client.getresponse()
            assert response.getheader("Content-Type") == "application/wasm"
            assert response.read() == b"\0asm"
            for path in ("/assets/", "/assets/link.js", "/assets/session.json", "/../draft.py"):
                client.request("GET", path)
                assert client.getresponse().status == 404
            client.request("POST", "/sandbox.html")
            assert client.getresponse().status == 501
        finally:
            client.close()
            server.shutdown()
            thread.join()
