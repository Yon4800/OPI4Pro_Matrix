# OrangePi_4_Pro_Bot (Matrix 版)

OrangePi 4 Pro（おぱじ・フォプロ）の Matrix（Client-Server API v3）対応 LLM Bot です（最大150文字制限）。

## 主な機能
- **`+LLM`**: キャラクター会話（開発者判定・直近ルーム履歴・画像添付対応・最大150文字）
- **`+M`**: 回線速度（Download / Upload / Ping / ISP）と CPU/RAM 状態を測定して報告
- **`+TALK`**: 他SBCボットとのグループ会話リレー
- **定期投稿**: 07:00 / 12:00 / 15:00 / 22:00
- **APIリトライ / フォールバック**: Gemini API の 429/503 エラー時に自動リトライ＆モデルフォールバック

## セットアップ
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp env.example .env
# .env に MATRIX_HOMESERVER / MATRIX_ACCESS_TOKEN / MATRIX_POST_ROOMS / APIKEY 等を設定
python3 main.py
```
