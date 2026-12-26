import os
from pathlib import Path
from urllib.parse import urlparse

import uvicorn
from fastapi import FastAPI, HTTPException  # FastAPIを使うために必要
from pydantic import BaseModel  # リクエストbodyを定義するために必要
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadError

# 動画の保存先。ソースコード（app/）とは分けて、
# 既定では video_downloader/downloads に保存する
# （コンテナ内では compose.yml で DOWNLOAD_DIR=/downloads を指定している）
DOWNLOAD_DIR = Path(
    os.environ.get("DOWNLOAD_DIR", Path(__file__).resolve().parent.parent / "downloads")
)

app = FastAPI()


class get_yt(BaseModel):
    url: str


def build_ytdlp_opts() -> dict:
    return {
        "format": "mp4",
        "outtmpl": str(DOWNLOAD_DIR / "%(title)s [%(id)s].%(ext)s"),
    }


def is_valid_url(url: str) -> bool:
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


@app.get("/")
def read_root():
    return {"Hello": "World"}


@app.post("/yt_download")
def download_yt_video(jsonbody: get_yt):
    download_link = jsonbody.url
    if not is_valid_url(download_link):
        raise HTTPException(
            status_code=400,
            detail="url には http:// か https:// で始まるURLを指定してください",
        )

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    try:
        with YoutubeDL(build_ytdlp_opts()) as ydl:
            info = ydl.extract_info(download_link, download=True)
            filename = Path(ydl.prepare_filename(info)).name
    except DownloadError as e:
        # 動画が見つからない、対応していないサイト、ネットワークエラーなど
        raise HTTPException(
            status_code=502, detail=f"ダウンロードに失敗しました: {e}"
        ) from e
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"想定外のエラーが発生しました: {e}"
        ) from e

    return {"status": "ok", "title": info.get("title"), "file": filename}


if __name__ == "__main__":
    # 直接起動したときも、既定ではこのPCの中（127.0.0.1）からだけ受け付ける
    uvicorn.run(
        "main:app",
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8080")),
        reload=True,
    )
