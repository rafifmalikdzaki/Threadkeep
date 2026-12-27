"""Uvicorn runner for threadkeep-api."""

from __future__ import annotations

import os

import uvicorn

from threadkeep_api.app import create_app


def run() -> None:
    host = os.environ.get("THREADKEEP_API_HOST", "0.0.0.0")
    port = int(os.environ.get("THREADKEEP_API_PORT", "8000"))
    uvicorn.run(create_app(), host=host, port=port, log_level="info")


if __name__ == "__main__":
    run()
