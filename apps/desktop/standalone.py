"""Loopback-only launcher for a built Threadkeep sandbox. No API or upload handler."""

from __future__ import annotations

import argparse
import shutil
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().with_name("sandbox-dist")
TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".wasm": "application/wasm",
    ".txt": "text/plain; charset=utf-8",
}
README = """Threadkeep Sandbox

Extract this whole folder. Run python3 run.py or py run.py on Windows.
Open the address printed in the terminal. Press Ctrl+C to stop the server.
Choose another port with --port 0 if needed.

The archive includes the editor, fonts and both interpreters. No additional
packages or accounts are required. Keep the local server open while you work.
Use Save > Project to keep your script and data before closing or reloading.
Scripts and history exist only in this window. No providers are contacted.
Python uses Monty and supports a subset of the standard library. JavaScript
uses synchronous QuickJS. Open the guide in the sandbox for examples and limits.

Licenses are in sandbox-dist/licenses.
"""


def assets() -> dict[str, Path]:
    files = [ROOT / "sandbox.html", ROOT / "mark.svg"]
    files.extend((ROOT / "assets").glob("*"))
    files.extend((ROOT / "licenses").glob("*.txt"))
    return {
        "/" + p.relative_to(ROOT).as_posix(): p
        for p in files
        if p.suffix in TYPES and p.is_file() and p.resolve() == p
    }


class StaticFiles(BaseHTTPRequestHandler):
    paths: dict[str, Path]

    def do_GET(self) -> None:
        self.send_asset(body=True)

    def do_HEAD(self) -> None:
        self.send_asset(body=False)

    def send_asset(self, *, body: bool) -> None:
        # Look up only known build outputs. Never turn a URL into a filesystem path.
        key = self.path.partition("?")[0]
        item = self.paths.get("/sandbox.html" if key == "/" else key)
        if item is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", TYPES[item.suffix])
        self.send_header("Content-Length", str(item.stat().st_size))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header(
            "Cache-Control", "private, max-age=86400" if key.startswith("/assets/") else "no-store"
        )
        self.end_headers()
        if body:
            with item.open("rb") as stream:
                shutil.copyfileobj(stream, self.wfile)

    def log_message(self, format: str, *args: object) -> None:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=1421, help="Use 0 for an available port.")
    parser.add_argument("--package", type=Path, help="Write a portable ZIP instead of serving.")
    args = parser.parse_args()
    files = assets()
    if "/sandbox.html" not in files or not any(p.suffix == ".wasm" for p in files.values()):
        parser.error("Build with ./scripts/sandbox or extract the entire portable ZIP.")
    if args.package:
        if args.package.exists():
            parser.error("That file already exists. Choose a new ZIP name.")
        with zipfile.ZipFile(args.package, "x", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.write(__file__, "Threadkeep-Sandbox/run.py")
            bundle.writestr("Threadkeep-Sandbox/README.txt", README)
            for key, item in sorted(files.items()):
                bundle.write(item, "Threadkeep-Sandbox/sandbox-dist" + key)
        print(args.package.resolve())
        return
    if not 0 <= args.port <= 65535:
        parser.error("Use a port between 0 and 65535.")
    StaticFiles.paths = files
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), StaticFiles) as server:
            print(f"Threadkeep Sandbox   http://127.0.0.1:{server.server_port}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        parser.error(f"Could not start the sandbox ({exc}). Try --port 0.")


if __name__ == "__main__":
    main()
