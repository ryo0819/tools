from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from yt_dlp.utils import DownloadError

import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DOWNLOAD_DIR", tmp_path / "downloads")
    return TestClient(main.app)


class FakeYDL:
    """YoutubeDL の代わり。実際の通信はしない"""

    error = None
    opts = None

    def __init__(self, opts):
        FakeYDL.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def extract_info(self, url, download=True):
        if FakeYDL.error:
            raise FakeYDL.error
        return {"title": "sample", "id": "abc", "ext": "mp4"}

    def prepare_filename(self, info):
        return str(Path(self.opts["outtmpl"]).parent / "sample [abc].mp4")


@pytest.fixture
def fake_ydl(monkeypatch):
    FakeYDL.error = None
    FakeYDL.opts = None
    monkeypatch.setattr(main, "YoutubeDL", FakeYDL)
    return FakeYDL


def test_root(client):
    assert client.get("/").status_code == 200


def test_success_returns_file_and_saves_to_download_dir(client, fake_ydl, tmp_path):
    res = client.post(
        "/yt_download", json={"url": "https://www.example.com/watch?v=abc"}
    )
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "title": "sample", "file": "sample [abc].mp4"}
    # 保存先がソースのフォルダではなく DOWNLOAD_DIR になっている
    assert fake_ydl.opts["outtmpl"].startswith(str(tmp_path / "downloads"))
    assert (tmp_path / "downloads").is_dir()


@pytest.mark.parametrize(
    "url", ["", "example.com", "ftp://example.com/a", "httpfoo", "http://"]
)
def test_invalid_url_returns_400(client, fake_ydl, url):
    res = client.post("/yt_download", json={"url": url})
    assert res.status_code == 400
    assert "url" in res.json()["detail"]


def test_missing_body_returns_422(client):
    assert client.post("/yt_download", json={}).status_code == 422


def test_download_error_returns_502(client, fake_ydl):
    fake_ydl.error = DownloadError("Unsupported URL")
    res = client.post("/yt_download", json={"url": "https://www.example.com/x"})
    assert res.status_code == 502
    assert "Unsupported URL" in res.json()["detail"]


def test_unexpected_error_returns_500(client, fake_ydl):
    fake_ydl.error = RuntimeError("boom")
    res = client.post("/yt_download", json={"url": "https://www.example.com/x"})
    assert res.status_code == 500
    assert "boom" in res.json()["detail"]


def test_default_download_dir_is_outside_app():
    app_dir = Path(main.__file__).resolve().parent
    assert app_dir not in main.DOWNLOAD_DIR.resolve().parents
    assert main.DOWNLOAD_DIR.resolve() != app_dir
