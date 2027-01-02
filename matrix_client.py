import json
import mimetypes
import os
import re
import tempfile
import time
import urllib.parse
import uuid
from typing import Any, Dict, List, Optional, Tuple

import requests

try:
    from google.genai import types as genai_types
except ImportError:
    genai_types = None


class ProcessedStore:
    """処理済みMatrixイベントIDを永続化して二重応答を防止するストア"""

    def __init__(self, filepath: str, max_items: int = 2000):
        self.filepath = filepath
        self.max_items = max_items
        self.ids: List[str] = []
        self._id_set = set()
        self.load()

    def load(self):
        if os.path.exists(self.filepath):
            try:
                with open(self.filepath, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self.ids = [str(x) for x in data[-self.max_items :]]
                        self._id_set = set(self.ids)
            except Exception as e:
                print(f"[ProcessedStore] Error loading {self.filepath}: {e}")

    def save(self):
        dir_name = os.path.dirname(self.filepath)
        if dir_name and not os.path.exists(dir_name):
            os.makedirs(dir_name, exist_ok=True)
        try:
            items = self.ids[-self.max_items :]
            with tempfile.NamedTemporaryFile(
                "w", dir=dir_name or ".", delete=False, encoding="utf-8"
            ) as tf:
                json.dump(items, tf, ensure_ascii=False, indent=2)
                temp_name = tf.name
            os.replace(temp_name, self.filepath)
        except Exception as e:
            print(f"[ProcessedStore] Error saving {self.filepath}: {e}")

    def is_processed(self, item_id: str) -> bool:
        return str(item_id) in self._id_set

    def add(self, item_id: str):
        sid = str(item_id)
        if sid not in self._id_set:
            self.ids.append(sid)
            self._id_set.add(sid)
            if len(self.ids) > self.max_items:
                removed = self.ids.pop(0)
                self._id_set.discard(removed)
            self.save()


def enforce_max_length(text: str, max_chars: int = 150) -> str:
    """
    テキストを最大文字数（デフォルト150文字）以内に収める。
    超過した場合は句点・改行等で自然に丸めるか、末尾を省略記号で切る。
    """
    if not text:
        return ""
    cleaned = text.strip()
    if len(cleaned) <= max_chars:
        return cleaned

    # 句点・感嘆符・疑問符・改行で自然に切れる位置を探す（最大長の70%以上を保持できる場合）
    cut = cleaned[:max_chars]
    min_keep = int(max_chars * 0.7)
    for sep in ("。", "！", "？", "!", "?", "\n"):
        idx = cut.rfind(sep)
        if idx >= min_keep:
            return cut[: idx + 1].strip()

    return cut[: max_chars - 1].rstrip() + "…"


def strip_mentions_from_text(text: str) -> str:
    """Matrix ID (@user:server) や @username を本文から除去する"""
    if not text:
        return ""
    text = re.sub(r"@[\w\.\-\=]+:[\w\.\-]+(?::\d+)?", "", text)
    text = re.sub(r"@[\w\.\-]+", "", text)
    return text.strip()


def choose_topic_reaction(
    text: str,
    default_emoji: str = "🤔",
    has_image: bool = False,
) -> str:
    """
    発言内容（話題）や画像添付の有無に応じてリアクション絵文字を動的に選ぶ。
    """
    if has_image and (not text or len(text.strip()) < 4):
        return "🖼️"

    t = (text or "").lower()

    rules = [
        (("おはよう", "おっは", "朝"), "☀️"),
        (("おやすみ", "寝る", "眠い", "ねむ"), "🌙"),
        (("こんばんは", "こんにちは", "やあ", "ハロー", "hello", "hi"), "👋"),
        (("ありがとう", "感謝", "助かる", "サンキュー", "thx"), "✨"),
        (("すごい", "えらい", "最高", "天才", "好き", "かわいい", "神"), "❤️"),
        (("草", "www", "ｗｗｗ", "笑", "ワロタ", "面白", "ウケ"), "🤣"),
        (("水", "風呂", "濡れ", "ぶっ壊", "ざーこ", "雑魚", "ばか", "バカ", "むかつ", "許さん"), "💢"),
        (("陰謀", "秘密", "宇宙", "電波", "政府", "結社", "都市伝説", "監視", "黒幕", "洗脳", "ufo"), "🛸"),
        (("マイクラ", "minecraft", "ゲーム", "game", "プレイ"), "🎮"),
        (("曲", "歌", "音楽", "bgm", "メロディ", "リズム", "作曲"), "🎵"),
        (("飯", "ごはん", "ご飯", "ラーメン", "カレー", "肉", "寿司", "おやつ", "腹減", "食べ", "美味", "うまい"), "🍽️"),
        (("疲れ", "しんどい", "仕事", "社畜", "残業", "だるい", "つらい"), "☕"),
        (("天気", "雨", "晴れ", "雪", "台風", "気温", "湿度", "気圧", "暑", "寒"), "🌤️"),
        (("sudo", "rm -rf", "エラー", "バグ", "クラッシュ", "カーネル", "パニック"), "🔥"),
        (("cpu", "ram", "メモリ", "sbc", "linux", "ubuntu", "サーバー", "server", "nvme", "soc", "npu", "コード", "プログラム", "回線", "wi-fi", "wifi", "matrix"), "💻"),
        (("?", "？", "教えて", "どう思う", "なぜ", "なんで", "なに", "何"), "🤔"),
    ]

    for keywords, emoji in rules:
        if any(kw in t for kw in keywords):
            return emoji

    if has_image:
        return "👀"

    return default_emoji


class MatrixClient:
    """
    軽量な Matrix Client-Server API v3 クライアント（requests ベース）。
    低メモリなSBC（Rock Pi S / OrangePi 4 Pro等）でも依存トラブルなく動作する。
    """

    def __init__(
        self,
        homeserver: str,
        access_token: Optional[str] = None,
        user_id: Optional[str] = None,
        password: Optional[str] = None,
        sync_token_path: Optional[str] = None,
    ):
        if not homeserver:
            raise ValueError("MATRIX_HOMESERVER is required.")
        hs = homeserver.strip().strip("'\"")
        if not hs.startswith(("http://", "https://")):
            hs = "https://" + hs
        self.base_url = hs.rstrip("/")

        self.token = (access_token or "").strip().strip("'\"")
        if self.token.lower().startswith("bearer "):
            self.token = self.token[7:].strip()

        self.user_id = (user_id or "").strip().strip("'\"")
        self.password = (password or "").strip().strip("'\"")
        self.sync_token_path = sync_token_path
        self.next_batch: Optional[str] = self._load_sync_token()

        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": "SBCBot-Matrix/1.0",
                "Content-Type": "application/json",
            }
        )
        if self.token:
            self.session.headers["Authorization"] = f"Bearer {self.token}"

        self._display_name_cache: Dict[str, str] = {}
        self._joined_rooms_cache: List[str] = []

    def _load_sync_token(self) -> Optional[str]:
        if not self.sync_token_path or not os.path.exists(self.sync_token_path):
            return None
        try:
            with open(self.sync_token_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return data.get("next_batch")
        except Exception:
            return None

    def _save_sync_token(self, token: str):
        self.next_batch = token
        if not self.sync_token_path:
            return
        try:
            dir_name = os.path.dirname(self.sync_token_path)
            if dir_name:
                os.makedirs(dir_name, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                "w", dir=dir_name or ".", delete=False, encoding="utf-8"
            ) as tf:
                json.dump({"next_batch": token}, tf, ensure_ascii=False, indent=2)
                temp_name = tf.name
            os.replace(temp_name, self.sync_token_path)
        except Exception as e:
            print(f"[MatrixClient] Failed to save sync token: {e}")

    def login_if_needed(self) -> str:
        """
        アクセストークンが無い場合はユーザー名＋パスワードでログインし、
        whoami で自身の Matrix User ID を確定する。
        """
        if not self.token:
            if not (self.user_id and self.password):
                raise ValueError(
                    "MATRIX_ACCESS_TOKEN または MATRIX_USER_ID + MATRIX_PASSWORD を設定してください。"
                )
            url = f"{self.base_url}/_matrix/client/v3/login"
            payload = {
                "type": "m.login.password",
                "identifier": {
                    "type": "m.id.user",
                    "user": self.user_id,
                },
                "password": self.password,
                "initial_device_display_name": "SBCBot-Matrix",
            }
            res = self.session.post(url, json=payload, timeout=15)
            res.raise_for_status()
            data = res.json()
            self.token = data["access_token"]
            self.user_id = data["user_id"]
            self.session.headers["Authorization"] = f"Bearer {self.token}"
            print(f"[MatrixClient] Logged in as {self.user_id}")
            return self.user_id

        whoami = self.get_whoami()
        self.user_id = whoami.get("user_id", self.user_id)
        return self.user_id

    def get_whoami(self) -> Dict[str, Any]:
        url = f"{self.base_url}/_matrix/client/v3/account/whoami"
        res = self.session.get(url, timeout=10)
        res.raise_for_status()
        return res.json()

    @property
    def localpart(self) -> str:
        if self.user_id.startswith("@") and ":" in self.user_id:
            return self.user_id[1:].split(":", 1)[0]
        return self.user_id.lstrip("@")

    def get_display_name(self, user_id: str) -> str:
        if not user_id:
            return "ゲスト"
        if user_id in self._display_name_cache:
            return self._display_name_cache[user_id]
        try:
            encoded = urllib.parse.quote(user_id, safe="")
            url = f"{self.base_url}/_matrix/client/v3/profile/{encoded}/displayname"
            res = self.session.get(url, timeout=8)
            if res.status_code == 200:
                name = res.json().get("displayname")
                if name:
                    self._display_name_cache[user_id] = name
                    return name
        except Exception:
            pass
        fallback = user_id[1:].split(":", 1)[0] if user_id.startswith("@") else user_id
        self._display_name_cache[user_id] = fallback
        return fallback

    def get_joined_rooms(self) -> List[str]:
        try:
            url = f"{self.base_url}/_matrix/client/v3/joined_rooms"
            res = self.session.get(url, timeout=10)
            res.raise_for_status()
            rooms = res.json().get("joined_rooms", [])
            self._joined_rooms_cache = rooms
            return rooms
        except Exception as e:
            print(f"[MatrixClient] get_joined_rooms error: {e}")
            return self._joined_rooms_cache

    def join_room(self, room_id: str) -> bool:
        try:
            encoded = urllib.parse.quote(room_id, safe="")
            url = f"{self.base_url}/_matrix/client/v3/join/{encoded}"
            res = self.session.post(url, json={}, timeout=15)
            res.raise_for_status()
            print(f"[MatrixClient] Joined room: {room_id}")
            return True
        except Exception as e:
            print(f"[MatrixClient] Failed to join room {room_id}: {e}")
            return False

    def sync(self, timeout_ms: int = 25000, since: Optional[str] = None) -> Dict[str, Any]:
        params: Dict[str, Any] = {"timeout": timeout_ms}
        batch = since if since is not None else self.next_batch
        if batch:
            params["since"] = batch
        else:
            # 初回同期は軽量化のため直近メッセージ数を制限
            params["filter"] = json.dumps(
                {"room": {"timeline": {"limit": 1}}}
            )
        url = f"{self.base_url}/_matrix/client/v3/sync"
        res = self.session.get(url, params=params, timeout=(timeout_ms / 1000.0) + 20)
        res.raise_for_status()
        data = res.json()
        if "next_batch" in data:
            self._save_sync_token(data["next_batch"])
        return data

    def send_text(
        self,
        room_id: str,
        text: str,
        reply_to_event_id: Optional[str] = None,
        mention_user_ids: Optional[List[str]] = None,
    ) -> Optional[str]:
        """テキストメッセージを送信（返信・メンション対応）"""
        encoded_room = urllib.parse.quote(room_id, safe="")
        txn_id = f"sbc_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
        url = f"{self.base_url}/_matrix/client/v3/rooms/{encoded_room}/send/m.room.message/{txn_id}"

        payload: Dict[str, Any] = {
            "msgtype": "m.text",
            "body": text,
        }
        if reply_to_event_id:
            payload["m.relates_to"] = {
                "m.in_reply_to": {"event_id": reply_to_event_id}
            }
        if mention_user_ids:
            payload["m.mentions"] = {"user_ids": list(dict.fromkeys(mention_user_ids))}

        res = self.session.put(url, json=payload, timeout=15)
        res.raise_for_status()
        return res.json().get("event_id")

    def react(self, room_id: str, event_id: str, emoji: str) -> Optional[str]:
        """指定イベントに絵文字リアクションを付与"""
        try:
            encoded_room = urllib.parse.quote(room_id, safe="")
            txn_id = f"react_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
            url = f"{self.base_url}/_matrix/client/v3/rooms/{encoded_room}/send/m.reaction/{txn_id}"
            payload = {
                "m.relates_to": {
                    "rel_type": "m.annotation",
                    "event_id": event_id,
                    "key": emoji,
                }
            }
            res = self.session.put(url, json=payload, timeout=10)
            res.raise_for_status()
            return res.json().get("event_id")
        except Exception as e:
            print(f"[MatrixClient] react error: {e}")
            return None

    def set_typing(self, room_id: str, typing: bool = True, timeout_ms: int = 30000) -> bool:
        """ルームに入力中インジケーター（typing通知）を送信する"""
        if not self.user_id:
            return False
        try:
            encoded_room = urllib.parse.quote(room_id, safe="")
            encoded_user = urllib.parse.quote(self.user_id, safe="")
            url = f"{self.base_url}/_matrix/client/v3/rooms/{encoded_room}/typing/{encoded_user}"
            payload: Dict[str, Any] = {"typing": bool(typing)}
            if typing:
                payload["timeout"] = int(timeout_ms)
            res = self.session.put(url, json=payload, timeout=8)
            res.raise_for_status()
            return True
        except Exception as e:
            print(f"[MatrixClient] set_typing error: {e}")
            return False

    def upload_media(self, file_path: str, content_type: Optional[str] = None) -> Optional[str]:
        """メディアをホームサーバーにアップロードし、mxc:// URI を返す"""
        if not os.path.exists(file_path):
            return None
        filename = os.path.basename(file_path)
        if not content_type:
            guessed, _ = mimetypes.guess_type(file_path)
            content_type = guessed or "application/octet-stream"
        url = f"{self.base_url}/_matrix/media/v3/upload"
        params = {"filename": filename}
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Content-Type": content_type,
        }
        try:
            with open(file_path, "rb") as f:
                data = f.read()
            res = requests.post(url, params=params, headers=headers, data=data, timeout=60)
            res.raise_for_status()
            return res.json().get("content_uri")
        except Exception as e:
            print(f"[MatrixClient] upload_media error: {e}")
            return None

    def send_media_file(
        self,
        room_id: str,
        file_path: str,
        msgtype: str = "m.file",
        description: Optional[str] = None,
        content_type: Optional[str] = None,
        reply_to_event_id: Optional[str] = None,
    ) -> Optional[str]:
        """ファイルをアップロードしてルームに送信（m.audio / m.file 等）"""
        if not os.path.exists(file_path):
            return None
        if not content_type:
            guessed, _ = mimetypes.guess_type(file_path)
            content_type = guessed or "application/octet-stream"
        mxc_uri = self.upload_media(file_path, content_type=content_type)
        if not mxc_uri:
            return None

        encoded_room = urllib.parse.quote(room_id, safe="")
        txn_id = f"media_{int(time.time() * 1000)}_{uuid.uuid4().hex[:8]}"
        url = f"{self.base_url}/_matrix/client/v3/rooms/{encoded_room}/send/m.room.message/{txn_id}"

        file_size = os.path.getsize(file_path)
        body = description or os.path.basename(file_path)
        payload: Dict[str, Any] = {
            "msgtype": msgtype,
            "body": body,
            "filename": os.path.basename(file_path),
            "url": mxc_uri,
            "info": {
                "mimetype": content_type,
                "size": file_size,
            },
        }
        if reply_to_event_id:
            payload["m.relates_to"] = {
                "m.in_reply_to": {"event_id": reply_to_event_id}
            }
        try:
            res = self.session.put(url, json=payload, timeout=20)
            res.raise_for_status()
            return res.json().get("event_id")
        except Exception as e:
            print(f"[MatrixClient] send_media_file error: {e}")
            return None

    def download_mxc(self, mxc_uri: str) -> Optional[Tuple[bytes, str]]:
        """mxc:// URI からバイナリデータと MIME タイプを取得する"""
        if not mxc_uri or not mxc_uri.startswith("mxc://"):
            return None
        rest = mxc_uri[6:]
        if "/" not in rest:
            return None
        server_name, media_id = rest.split("/", 1)
        s_enc = urllib.parse.quote(server_name, safe="")
        m_enc = urllib.parse.quote(media_id, safe="")

        # Matrix v1.11+ 認証付きエンドポイントを優先し、旧サーバー向けに v3 へフォールバック
        urls = [
            f"{self.base_url}/_matrix/client/v1/media/download/{s_enc}/{m_enc}",
            f"{self.base_url}/_matrix/media/v3/download/{s_enc}/{m_enc}",
        ]
        for url in urls:
            try:
                res = self.session.get(url, timeout=20)
                if res.status_code == 200:
                    ctype = res.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
                    return res.content, ctype
            except Exception:
                continue
        return None

    def extract_image_parts(self, event: Dict[str, Any], room_id: Optional[str] = None) -> List[Any]:
        """
        イベント（または返信先イベント）に添付された画像を Gemini の Part に変換して返す。
        """
        if genai_types is None:
            return []
        parts = []
        content = event.get("content", {})
        targets = []

        if content.get("msgtype") == "m.image" and content.get("url"):
            targets.append(content)
        elif room_id:
            reply_id = (
                content.get("m.relates_to", {})
                .get("m.in_reply_to", {})
                .get("event_id")
            )
            if reply_id:
                parent_ev = self.get_event(room_id, reply_id)
                if parent_ev:
                    p_content = parent_ev.get("content", {})
                    if p_content.get("msgtype") == "m.image" and p_content.get("url"):
                        targets.append(p_content)

        for item in targets:
            downloaded = self.download_mxc(item.get("url", ""))
            if downloaded:
                raw_bytes, ctype = downloaded
                if not ctype.startswith("image/"):
                    ctype = item.get("info", {}).get("mimetype", "image/jpeg")
                try:
                    parts.append(genai_types.Part.from_bytes(data=raw_bytes, mime_type=ctype))
                except Exception as e:
                    print(f"[MatrixClient] Failed to wrap image part: {e}")
        return parts

    def get_event(self, room_id: str, event_id: str) -> Optional[Dict[str, Any]]:
        try:
            r_enc = urllib.parse.quote(room_id, safe="")
            e_enc = urllib.parse.quote(event_id, safe="")
            url = f"{self.base_url}/_matrix/client/v3/rooms/{r_enc}/event/{e_enc}"
            res = self.session.get(url, timeout=10)
            if res.status_code == 200:
                return res.json()
        except Exception:
            pass
        return None

    def get_recent_messages(
        self, room_id: str, limit: int = 12, exclude_event_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """ルームの直近テキストメッセージを古い順に返す"""
        try:
            r_enc = urllib.parse.quote(room_id, safe="")
            url = f"{self.base_url}/_matrix/client/v3/rooms/{r_enc}/messages"
            params = {"dir": "b", "limit": limit + 5}
            res = self.session.get(url, params=params, timeout=10)
            res.raise_for_status()
            chunk = res.json().get("chunk", [])
            msgs = []
            for ev in chunk:
                if ev.get("type") != "m.room.message":
                    continue
                if exclude_event_id and ev.get("event_id") == exclude_event_id:
                    continue
                body = ev.get("content", {}).get("body", "")
                if not body:
                    continue
                msgs.append(ev)
                if len(msgs) >= limit:
                    break
            msgs.reverse()
            return msgs
        except Exception as e:
            print(f"[MatrixClient] get_recent_messages error: {e}")
            return []

    def is_mentioned(
        self,
        event: Dict[str, Any],
        target_user_id: Optional[str] = None,
        extra_keywords: Optional[List[str]] = None,
        room_id: Optional[str] = None,
        allow_reply: bool = False,
    ) -> bool:
        """
        イベントが対象ボットへの明示的なメンションかを判定する。
        （allow_reply=True の場合のみ、ボット発言への直接返信も対象にする）
        """
        uid = target_user_id or self.user_id
        content = event.get("content", {})
        body = content.get("body", "") or ""
        formatted = content.get("formatted_body", "") or ""

        # 1. Matrix標準 m.mentions チェック（Element等で@メンションしたとき）
        mentioned_users = content.get("m.mentions", {}).get("user_ids", [])
        if uid and uid in mentioned_users:
            return True

        # 2. 本文・HTML内の Matrix ID / @localpart チェック
        if uid:
            local = uid[1:].split(":", 1)[0] if uid.startswith("@") else uid
            if uid.lower() in body.lower() or uid.lower() in formatted.lower():
                return True
            if re.search(rf"(?<![\w])@{re.escape(local)}(?![\w])", body, re.IGNORECASE):
                return True

        # 3. 追加キーワード（明示的に渡された場合のみ）
        if extra_keywords:
            for kw in extra_keywords:
                if kw and kw.lower() in body.lower():
                    return True

        # 4. 自分の発言への直接リプライ（allow_reply=True 時のみ）
        if allow_reply and room_id and uid:
            reply_id = (
                content.get("m.relates_to", {})
                .get("m.in_reply_to", {})
                .get("event_id")
            )
            if reply_id:
                parent_ev = self.get_event(room_id, reply_id)
                if parent_ev and parent_ev.get("sender") == uid:
                    return True

        return False

    @staticmethod
    def strip_reply_fallback(body: str) -> str:
        """Matrix旧クライアントが付与する `> <@user> ...` の引用フォールバック行を除去"""
        if not body:
            return ""
        lines = body.splitlines()
        idx = 0
        if lines and lines[0].startswith("> "):
            while idx < len(lines) and (lines[idx].startswith("> ") or lines[idx] == ">"):
                idx += 1
            if idx < len(lines) and lines[idx].strip() == "":
                idx += 1
            return "\n".join(lines[idx:]).strip()
        return body.strip()
