# video_downloader

## 概要
- FastAPIを使用して、URLを受け付けるAPIを作成
- URLをPOSTメソッドにリクエストボディで渡すことで、対象の動画をファイルとしてダウンロードする
- エンドポイントは`/yt_download`でリクエストボディにjson形式で動画のリンクを指定する

## 使用方法
- (docker環境構築済みでない場合)
    - docker-composeできる準備を行う(MacユーザーなのでMacだけ書きますmm)
        - brewでインストールします
        - https://formulae.brew.sh/formula/docker-compose
1. コンテナ起動
    ```
    docker-compose up --build -d
    ```
1. localhostに向けてcurlを実行する
    ```
    # リクエストボディにダウンロードしたい動画のリンクを指定してリクエスト
    curl -vX "POST" "http://localhost:8080/yt_download" -d "{\"url\": \"https://www.example.com\"}" -H 'Content-Type: application/json'
    ```
1. `downloads`ディレクトリ配下にリクエストした動画が保存される（gitの管理対象外）

## レスポンス
| ステータス | 意味 |
| --- | --- |
| 200 | ダウンロード成功。`{"status": "ok", "title": ..., "file": ...}` を返す |
| 400 | URLが `http://` か `https://` で始まっていない |
| 422 | リクエストボディに `url` がない |
| 502 | yt-dlpがダウンロードに失敗した（対応していないサイト、動画が見つからないなど）。`detail` に理由が入る |
| 500 | 想定外のエラー。`detail` に理由が入る |

## 公開範囲
- 既定では、APIはこのPCの中（`127.0.0.1:8080`）からだけ受け付ける
- 同じネットワークの他の端末（スマホなど）から使いたいときは、`BIND_ADDRESS`を指定して起動する。認証はないので、信頼できるネットワークでだけ使うこと
    ```
    BIND_ADDRESS=0.0.0.0 docker-compose up --build -d
    ```

## 開発
```
pip install -r requirements-dev.txt
ruff check . && ruff format --check .
pytest
```
- 同じチェックとDockerイメージのビルドは、GitHub Actionsでもpushとプルリクエストのたびに実行される
