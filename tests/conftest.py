import functools
import http.server
import os
import shutil
import socketserver
import threading
from pathlib import Path

import pytest

SITE = Path(__file__).parent / "site"


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Chaque test a sa propre base SQLite et aucun secret réel."""
    for var in ("SUPABASE_URL", "SUPABASE_SERVICE_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_API_KEY",
                "TELEGRAM_BOT_TOKEN", "EMAIL_SENDER", "EMAIL_APP_PASSWORD", "APPLY_MODE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("JOBHUNTER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("JOBHUNTER_NO_NETWORK", "1")
    from jobhunter import config, store

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "_store", None)
    config.settings.cache_clear()
    yield
    config.settings.cache_clear()


@pytest.fixture
def db(tmp_path):
    from jobhunter.store import SqliteStore

    return SqliteStore(tmp_path / "test.db")


@pytest.fixture(scope="session")
def site():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    handler.log_message = lambda *a: None
    with socketserver.TCPServer(("127.0.0.1", 0), handler) as httpd:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
        httpd.shutdown()


def browser_available() -> bool:
    if os.getenv("CHROME_PATH") or shutil.which("google-chrome"):
        return True
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            pw.chromium.launch().close()
        return True
    except Exception:
        return False


needs_browser = pytest.mark.skipif(not browser_available(), reason="navigateur Chromium absent")
