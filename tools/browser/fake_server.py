"""Deterministic browser-test server. Never used by the production entry point."""
import sys
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT), str(ROOT/'tests')]
import uvicorn
from fake_llm import FakeClient
from web.server import create_app

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='zinro-browser-') as logs:
        uvicorn.run(create_app(logs, FakeClient),host='127.0.0.1',port=7863)
