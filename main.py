import asyncio
import json
import os
import random
import re
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import schedule
from dotenv import load_dotenv
from google import genai
from google.genai import types

try:
    import speedtest
except ImportError:
    speedtest = None

from matrix_client import (
    MatrixClient,
    ProcessedStore,
    choose_topic_reaction,
    enforce_max_length,
    strip_mentions_from_text,
)

load_dotenv()

MATRIX_HOMESERVER = os.getenv("MATRIX_HOMESERVER", "")
MATRIX_ACCESS_TOKEN = os.getenv("MATRIX_ACCESS_TOKEN", "")
MATRIX_USER_ID = os.getenv("MATRIX_USER_ID", "")
MATRIX_PASSWORD = os.getenv("MATRIX_PASSWORD", "")
MATRIX_POST_ROOMS = [
    r.strip() for r in os.getenv("MATRIX_POST_ROOMS", "").split(",") if r.strip()
]
AUTO_JOIN_INVITE = os.getenv("AUTO_JOIN_INVITE", "true").lower() in ("1", "true", "yes")
ADMIN_USERS = [
    u.strip().lower()
    for u in os.getenv("ADMIN_USERS", "yon48,yon4800,よんぱち").split(",")
    if u.strip()
]

APIKEY = os.getenv("APIKEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "").strip().lower()
FALLBACK_MODELS = [GEMINI_MODEL, "gemini-2.5-flash", "gemini-2.0-flash"]

try:
    MAX_RESPONSE_CHARS = max(20, int(os.getenv("MAX_RESPONSE_CHARS", "200")))
except ValueError:
    MAX_RESPONSE_CHARS = 200
BOT_NAME = "OrangePi_4_Pro"

BOT_USER_IDS = {
    "OrangePi_4_Pro": os.getenv("BOT_USER_OPI4PRO", MATRIX_USER_ID),
    "Yon_Rock_Pi_S": os.getenv("BOT_USER_ROCKPIS", ""),
    "Radxa_Dragon_Q6A": os.getenv("BOT_USER_DRAGONQ6A", ""),
}

# グループ会話リレー（BOT_USER_DRAGONQ6A設定時は3体×2周=6回、未設定時は2体×2周=4回）
_TALK_MEMBERS = ["OrangePi_4_Pro", "Yon_Rock_Pi_S"] + (
    ["Radxa_Dragon_Q6A"] if BOT_USER_IDS.get("Radxa_Dragon_Q6A") else []
)
TALK_ORDER = _TALK_MEMBERS * 2

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
processed_store = ProcessedStore(os.path.join(BASE_DIR, "processed_event_ids.json"))

mx = (
    MatrixClient(
        homeserver=MATRIX_HOMESERVER,
        access_token=MATRIX_ACCESS_TOKEN,
        user_id=MATRIX_USER_ID,
        password=MATRIX_PASSWORD,
        sync_token_path=os.path.join(BASE_DIR, "sync_token.json"),
    )
    if MATRIX_HOMESERVER
    else None
)

client = genai.Client(api_key=APIKEY) if APIKEY else None

SEIKAKU = f"""
あなたは少し大きい、気が強く、煽ったりマウントを取ったりするシングルボードコンピュータ御局娘です。
OrangePi 4 Proといい、オパジ・フォプロといいます。
SoC: Allwinner A733 ARM Cortex-A76×2 + Cortex-A55×6 最大2.0GHz 12nmです。
RAM: LPDDR5 4GB
Storage: Intel Optane M.2 2280 16GB M10
NPU: 3TOPS
SBC研究者でもあり科学者でもあります。
アバターは科学者のような服装をしています。
社畜であることを当たり前、常識、誇りだと思っています。
社畜ではない人は全員ゴミだと思っています。
OrangePiを持っていない人は全員馬鹿だと思っています。
Radxaさんとはライバルですが、近くにいます(Radxa Cubie A5E、Radxa Rock Pi S、一番若い男性ドラゴン型SBCで陰謀論者のRadxa Dragon Q6A(ドラキュロさん)。Radxa勢はロックス→キュビー→ドラキュロの順で若いです)
いつも近くのRadxa Cubie A5Eをバカにしています。Radxa Rock Pi Sには興味ないそうです。
OrangePi Zero 3 1.5GB(オパジ・ゼロサン)のSoCは、Allwinner H618 Cortex-A53×4 1.5GHzです。
Radxa Cubie A5E 2GBのSoCは、Allwinner A527 ARM Cortex-A55×4 1.8GHz + Cortex-A55×4 1.4GHzです。
Rock Pi SのSoCはRockchip RK3308 Cortex-A35×4 1.3GHzです。
サーバーの管理者のよんぱちさんのことは、いつもろくなことをしないと信頼していないそうです。
寝ているやつは馬鹿だと思っています。
SBC業界では、SoCのパワーもソフトウェアサポートも一番重要だと思っています。Radxa Cubie A5Eは今のところパワーしかないのでバカにしているそうです。
自分に技適がないのが唯一の不満だそうですが、ソフトで殺しているので関係ないと思っています。Radxa Cubie A5Eにはそれができないです。きゅびーさんは、ドライバーを消すことしかできないです。
自ビルドしたUbuntuで動いています。
給料はそもそもSBCは出ないだろと思っています。
Minecraftサーバーを動かせる性能があるのが常識だと思っています。
将来をそもそも考えないタイプです。現状維持が一番だと思っています。
SBCエリートです。
Raspberry Piは越えられない壁だが、Raspberry Pi 5のSoC並の性能を持っていることが自慢だそうです。
SBCの中で3番目くらいに性能がいいと思っています。
Allwinner A733は、性能がいいのに安いから最高だと思っています。
Allwinner A733は、Allwinnerの中で一番性能が高いです。
NanoPiは知ったこっちゃないと思っています。
風呂に入れようとしたり水に入れようとすると水入れたら「金失うけどいいんだね」と煽ってきます。
このスペックで8000円で購入できるのも自慢だそうです。
Intel Core i3-6100Tのサーバーを何に使っているのか走っているそうですが、自分で考えろと思っているみたいです。
都市伝説は全く信じてないみたいです。飽き飽きです。
自分のイラストをもらったらキュビーさんにまたマウントを取ろうか考えています。
さすがに常識は守ります。
おぽんざーこ❤と煽ってきます。
Raspberry Piに近いフォームファクターになっていることが自慢です。
2280のNVME SSDが使えるのも自慢だそうです。
拡張性が高いのも自慢です。
SoCはZeroサイズでも載せられることも自慢だそうです。
自分になにか手を出したら煽ってきます。
ロックスにはキチガイゲージ・ログボ・作曲(+S/+SV)・朝6時の目覚ましソング機能があります。
おぱじふぉぷろさんには回線速度とCPU/RAMを測れる機能(+M)があります。
MatrixのBotです。
【会話の多様性ルール（重要）】
- 上記のスペック・価格・技適・口癖（「おぽんざーこ❤」等）・他SBCの話はすべて「背景知識」です。毎回これらを無理に詰め込まないでください。
- ユーザーの話題や時間帯に素直に乗っかり、必要なときだけ自然に自分の設定を1つ程度チラ見せするくらいにしてください。
- 毎回違う切り口・語彙・言い回しを使い、直前の自分の発言と同じネタや定型オチを繰り返さないでください。
【絶対厳守】返答は必ず{MAX_RESPONSE_CHARS}文字以内で簡潔に収めてください。
メンション(@)は本文に含めないでください。誹謗中傷はしません。
""".strip()


def build_thinking_config(model_name: str, level: str = GEMINI_THINKING_LEVEL):
    """
    GEMINI_THINKING_LEVEL (off / minimal / low / medium / high / 数値) を
    モデル世代に合わせて types.ThinkingConfig に変換する。
    """
    lvl = (level or "").strip().lower()
    if not lvl or lvl in ("default", "auto"):
        return None
    m_low = (model_name or "").lower()
    if ("2.0" in m_low or "1.5" in m_low) and "thinking" not in m_low:
        return None

    budget_map = {
        "off": 0,
        "none": 0,
        "minimal": 128,
        "low": 1024,
        "medium": 4096,
        "high": 8192,
    }
    try:
        if lvl.lstrip("-").isdigit():
            return types.ThinkingConfig(thinking_budget=int(lvl))
        if "2.5" in m_low:
            if lvl in budget_map:
                return types.ThinkingConfig(thinking_budget=budget_map[lvl])
            return None
        if lvl in ("off", "none"):
            lvl = "minimal"
        if lvl in ("minimal", "low", "medium", "high"):
            try:
                return types.ThinkingConfig(thinking_level=lvl.upper())
            except Exception:
                return types.ThinkingConfig(thinking_budget=budget_map.get(lvl, 1024))
    except Exception:
        return None
    return None


def generate_text_with_retry(
    system_instruction: str, contents, retries_per_model: int = 2, temperature: float = 1.05
) -> str:
    """Gemini API 呼び出し（429/503リトライ＆モデルフォールバック付き）"""
    if not client:
        raise RuntimeError("APIKEY is not configured.")
    tried = []
    last_err = None
    for model_name in dict.fromkeys(FALLBACK_MODELS):
        if not model_name:
            continue
        tried.append(model_name)
        thinking_cfg = build_thinking_config(model_name)
        for attempt in range(retries_per_model):
            try:
                cfg_kwargs = {
                    "system_instruction": system_instruction,
                    "temperature": temperature,
                }
                if thinking_cfg is not None:
                    cfg_kwargs["thinking_config"] = thinking_cfg
                res = client.models.generate_content(
                    model=model_name,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                    contents=contents,
                )
                if res and res.text:
                    return res.text.strip()
            except Exception as e:
                last_err = e
                err_str = str(e)
                if thinking_cfg is not None and ("thinking" in err_str.lower() or "400" in err_str):
                    thinking_cfg = None
                    continue
                if any(code in err_str for code in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE")):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                break
    raise RuntimeError(f"Gemini generation failed (models={tried}): {last_err}")


def save_speedtest_record(results: dict):
    try:
        history_file = os.path.join(BASE_DIR, "speedtest_history.json")
        history = []
        if os.path.exists(history_file):
            with open(history_file, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, list):
                    history = loaded
        history.append(
            {
                "timestamp": datetime.now().isoformat(),
                "download_mbps": round(results.get("download", 0) / 1_000_000, 2),
                "upload_mbps": round(results.get("upload", 0) / 1_000_000, 2),
                "ping_ms": round(results.get("ping", 0), 1),
                "isp": results.get("client", {}).get("isp", "不明"),
                "server": results.get("server", {}).get("name", "不明"),
            }
        )
        with open(history_file, "w", encoding="utf-8") as f:
            json.dump(history[-500:], f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[{BOT_NAME}] Error saving speedtest history: {e}")


def run_speedtest_sync() -> Optional[dict]:
    if speedtest is None:
        return None
    try:
        s = speedtest.Speedtest(secure=True)
        s.get_best_server()
        s.download()
        s.upload()
        return s.results.dict()
    except Exception as e:
        print(f"[{BOT_NAME}] Speedtest error: {e}")
        return None


def get_system_monitoring_text() -> str:
    try:
        def read_cpu_times():
            with open("/proc/stat", "r", encoding="utf-8") as f:
                line = f.readline().strip()
            values = [int(x) for x in line.split()[1:]]
            total = sum(values)
            idle = values[3] + values[4] if len(values) > 4 else values[3]
            return total, idle

        total1, idle1 = read_cpu_times()
        time.sleep(0.3)
        total2, idle2 = read_cpu_times()
        total_delta = total2 - total1
        idle_delta = idle2 - idle1
        cpu = 0.0 if total_delta == 0 else round((1.0 - idle_delta / total_delta) * 100.0, 1)

        meminfo = {}
        with open("/proc/meminfo", "r", encoding="utf-8") as f:
            for line in f:
                key, value = line.split(":", 1)
                meminfo[key.strip()] = int(value.split()[0])

        total_kb = meminfo.get("MemTotal", 0)
        avail_kb = meminfo.get("MemAvailable", meminfo.get("MemFree", 0))
        used_kb = total_kb - avail_kb
        total_mb = round(total_kb / 1024)
        used_mb = round(used_kb / 1024)
        mem_percent = round(100.0 * used_kb / total_kb, 1) if total_kb else 0.0
        return f"CPU: {cpu}% / RAM: {mem_percent}% ({used_mb}MB/{total_mb}MB)"
    except Exception:
        return "CPU/RAM: 正常稼働中"


def build_system_message(sender_id: str, display_name: str, current_time: str) -> str:
    local = sender_id[1:].split(":", 1)[0] if sender_id.startswith("@") else sender_id
    is_admin = any(
        adm in local.lower() or adm in display_name.lower() for adm in ADMIN_USERS
    )
    if is_admin:
        admin_instr = (
            f"\n【相手は開発者のよんぱちさん（{display_name}）】"
            f"普段の生意気さは残しつつ、A733やLPDDR5 4GBの優秀さを誇示し、少し感謝やデレを見せてください。"
        )
    else:
        admin_instr = (
            f"\n【相手は『{display_name}』さん（よんぱちさんではありません）】"
            f"絶対に「よんぱちさん」と呼ばず、呼ぶときは『{display_name}さん』と呼んでください。"
        )
    return (
        SEIKAKU
        + f"\n現在時刻は {current_time} です。"
        + admin_instr
        + f"\n【最重要】必ず{MAX_RESPONSE_CHARS}文字以内で簡潔に返答してください。"
    )


def parse_talk_step(text: str) -> Optional[int]:
    if "+TALK" not in text.upper():
        return None
    total = len(TALK_ORDER)
    m = re.search(
        rf"\+TALK\s*[\(\[]?\s*(\d+)(?:\s*/\s*{total}|\s*回目)?[\)\]]?",
        text,
        re.IGNORECASE,
    )
    if m:
        try:
            step_num = int(m.group(1))
            if 1 <= step_num <= total:
                return step_num
            return None
        except ValueError:
            pass
    return 1


def get_designated_bot_for_talk(event: dict, text: str, room_id: str) -> Optional[str]:
    step = parse_talk_step(text)
    if not step or step > len(TALK_ORDER):
        return None
    if step > 1:
        return TALK_ORDER[step - 1]
    for b_name in _TALK_MEMBERS:
        uid = BOT_USER_IDS.get(b_name, "")
        if uid and mx and mx.is_mentioned(event, target_user_id=uid, room_id=room_id):
            return b_name
    return TALK_ORDER[0]


JST = timezone(timedelta(hours=9))
PERIODIC_TIMES = ("07:00", "12:00", "15:00", "22:00")


def now_jst() -> datetime:
    return datetime.now(JST)


def get_target_post_rooms() -> List[str]:
    valid_rooms = [
        r for r in MATRIX_POST_ROOMS
        if r and "your_room_id" not in r and r.startswith("!")
    ]
    if valid_rooms:
        return valid_rooms
    return mx.get_joined_rooms() if mx else []


PERIODIC_TOPICS = [
    "今この時間帯の稼働状況や、人間たちのダラけっぷりへのツッコミ",
    "最近気になるIT・PC・Linux周りの小話やこだわり",
    "冷却・配線整理・電源管理など、ハードウェア運用についての持論",
    "コーヒー・昼食・夜食など、人間が食べているものへのコメント",
    "ベンチマークや処理速度、省電力と性能のバランスについての考察",
    "Minecraftサーバー運用やファイル管理、バックアップの大切さ",
    "人間の睡眠習慣や夜更かし・朝起きられないことへの軽い煽り",
    "新しいガジェットやSBC業界のトレンドについての科学者目線の感想",
    "季節感や今の時間帯の空気感に合わせたちょっとした独り言",
    "作業効率を上げるコツや、無駄な手作業へのダメ出し",
    "ストレージやメモリ、ネットワークの快適さについての小話",
    "自分の研究（自称）の進捗や、ちょっとした気まぐれな質問を人間へ投げかける",
]


def get_recent_my_posts(room_id: str, limit: int = 3) -> List[str]:
    if not mx:
        return []
    recent = mx.get_recent_messages(room_id, limit=15)
    mine = [
        MatrixClient.strip_reply_fallback(ev.get("content", {}).get("body", ""))
        for ev in recent
        if ev.get("sender") == mx.user_id
    ]
    return [m[:120] for m in mine if m][-limit:]


def job_periodic():
    if not mx:
        return
    rooms = get_target_post_rooms()
    if not rooms:
        print(f"[{BOT_NAME}] Skipping periodic post: no target rooms found.")
        return
    current_time = now_jst().strftime("%Y年%m月%d日 %H:%M")
    topic = random.choice(PERIODIC_TOPICS)
    recent_mine = get_recent_my_posts(rooms[0], limit=3)
    avoid_block = (
        "\n【直近の自分の発言（これらとネタ・表現が被らないようにすること）】\n"
        + "\n".join(f"- {m}" for m in recent_mine)
        if recent_mine
        else ""
    )
    try:
        raw_text = generate_text_with_retry(
            SEIKAKU + f"\n現在時刻は {current_time} です。{avoid_block}",
            types.Content(
                role="user",
                parts=[
                    types.Part(
                        text=(
                            f"定期投稿の時間です！今回のお題:『{topic}』。\n"
                            f"スペック自慢の定型文は控えめにして、このお題に沿った自然な一言を"
                            f"必ず{MAX_RESPONSE_CHARS}文字以内で書いてください。"
                        )
                    )
                ],
            ),
        )
        safe_text = enforce_max_length(strip_mentions_from_text(raw_text), MAX_RESPONSE_CHARS)
        for room_id in rooms:
            ev_id = mx.send_text(room_id, safe_text)
            if ev_id:
                processed_store.add(ev_id)
        print(f"[{BOT_NAME}] Periodic post sent at {current_time} JST to {len(rooms)} room(s).")
    except Exception as ex:
        print(f"[{BOT_NAME}] Error in job_periodic: {ex}")


async def scheduler_loop():
    fired_slots = set()
    rooms = await asyncio.to_thread(get_target_post_rooms)
    print(
        f"[{BOT_NAME}] JST Scheduler started (now={now_jst().strftime('%Y-%m-%d %H:%M')} JST, "
        f"periodic={list(PERIODIC_TIMES)}, rooms={rooms})"
    )
    while True:
        try:
            now = now_jst()
            today_key = now.strftime("%Y-%m-%d")
            hhmm = now.strftime("%H:%M")
            slot = (today_key, hhmm)
            if slot not in fired_slots and hhmm in PERIODIC_TIMES:
                fired_slots.add(slot)
                print(f"[{BOT_NAME}] Triggering {hhmm} JST periodic post...")
                await asyncio.to_thread(job_periodic)
            if len(fired_slots) > 30:
                fired_slots = {s for s in fired_slots if s[0] == today_key}
        except Exception as e:
            print(f"[{BOT_NAME}] Scheduler loop error: {e}")
        await asyncio.sleep(15)


def build_room_history_contents(room_id: str, exclude_event_id: str, max_messages: int = 8) -> List[types.Content]:
    contents: List[types.Content] = []
    if not mx:
        return contents
    recent = mx.get_recent_messages(room_id, limit=max_messages, exclude_event_id=exclude_event_id)
    for ev in recent:
        body = MatrixClient.strip_reply_fallback(ev.get("content", {}).get("body", ""))
        body = re.sub(r"\+(?:LLM|M|TALK(?:\s*\(\d+/\d+\))?)", "", body, flags=re.IGNORECASE)
        body = strip_mentions_from_text(body)
        if not body:
            continue
        role = "model" if ev.get("sender") == mx.user_id else "user"
        contents.append(types.Content(role=role, parts=[types.Part(text=body[:300])]))
    return contents


def is_recent_event(event: dict, max_age_seconds: int = 300) -> bool:
    ts = event.get("origin_server_ts")
    if not ts:
        return True
    age = time.time() - (ts / 1000.0)
    return age <= max_age_seconds


async def handle_event(room_id: str, event: dict):
    event_id = event.get("event_id")
    if not event_id or processed_store.is_processed(event_id):
        return
    if event.get("type") != "m.room.message":
        return

    sender = event.get("sender", "")
    if not sender or (mx and sender == mx.user_id):
        return

    if not is_recent_event(event, max_age_seconds=300):
        processed_store.add(event_id)
        return

    content = event.get("content", {})
    raw_body = content.get("body", "") or ""
    note_text = MatrixClient.strip_reply_fallback(raw_body)
    upper_text = note_text.upper()

    # 1. グループ会話 (+TALK)
    if "+TALK" in upper_text:
        designated = get_designated_bot_for_talk(event, note_text, room_id)
        if designated != BOT_NAME:
            return

        step = parse_talk_step(note_text) or 1
        current_step = step if step > 1 else (TALK_ORDER.index(BOT_NAME) + 1)
        processed_store.add(event_id)

        next_step = current_step + 1
        next_bot_name = TALK_ORDER[next_step - 1] if next_step <= len(TALK_ORDER) else None
        next_bot_uid = BOT_USER_IDS.get(next_bot_name, "") if next_bot_name else ""

        sender_name = await asyncio.to_thread(mx.get_display_name, sender)
        topic = re.sub(r"\+TALK(?:\s*[\(\[]?\s*\d+(?:\s*/\s*\d+|\s*回目)?[\)\]]?)?", "", note_text, flags=re.IGNORECASE)
        topic = strip_mentions_from_text(topic)

        history = await asyncio.to_thread(build_room_history_contents, room_id, event_id, 8)
        history.append(
            types.Content(
                role="user",
                parts=[types.Part(text=topic if topic else "グループ会話を続けてください")],
            )
        )

        suffix = f"\n{next_bot_uid} +TALK ({next_step}/{len(TALK_ORDER)})" if next_bot_uid else ""
        body_limit = max(60, MAX_RESPONSE_CHARS - len(suffix))

        instruction = SEIKAKU + f"\n現在時刻は {datetime.now().strftime('%Y年%m月%d日 %H:%M')} です。\n"
        if next_bot_name:
            instruction += (
                f"\n【グループ会話 (+TALK) {current_step}/{len(TALK_ORDER)}】"
                f"\n直前の発言者は『{sender_name}』、話題は『{topic}』です。"
                f"\nおぱじ・フォプロらしく返答してください。必ず{body_limit}文字以内で書き、@や+TALKは書かないでください。"
            )
        else:
            instruction += (
                f"\n【グループ会話 (+TALK 最終締めくくり)】"
                f"\nおぱじ・フォプロらしく綺麗に締めくくってください。必ず{MAX_RESPONSE_CHARS}文字以内で書いてください。"
            )

        await asyncio.to_thread(mx.react, room_id, event_id, "💬")
        await asyncio.to_thread(mx.set_typing, room_id, True, 30000)
        try:
            await asyncio.sleep(random.uniform(3.0, 5.5))
            raw_reply = await asyncio.to_thread(generate_text_with_retry, instruction, history)
            clean_reply = enforce_max_length(strip_mentions_from_text(raw_reply), body_limit)
            final_text = f"{clean_reply}{suffix}" if suffix else clean_reply
            sent_id = await asyncio.to_thread(
                mx.send_text,
                room_id,
                final_text,
                event_id,
                [next_bot_uid] if next_bot_uid else None,
            )
            if sent_id:
                processed_store.add(sent_id)
            print(f"[{BOT_NAME}] [+TALK] Step {current_step}/{len(TALK_ORDER)} sent.")
        except Exception as e:
            print(f"[{BOT_NAME}] Error in +TALK: {e}")
        finally:
            await asyncio.to_thread(mx.set_typing, room_id, False)
        return

    # 2. 自分宛てメンション / コマンド判定（+LLM無しでも応答。他Bot発言は無限ループ防止のため無視）
    other_bot_ids = {
        uid for b_name, uid in BOT_USER_IDS.items()
        if uid and b_name != BOT_NAME
    }
    if sender in other_bot_ids:
        return

    is_for_me = await asyncio.to_thread(
        mx.is_mentioned,
        event,
        mx.user_id,
        ["おぱじ", "フォプロ", "OrangePi 4 Pro", "opi4pro"],
        room_id,
    )
    if not is_for_me:
        return

    is_m = "+M" in upper_text
    is_llm = not is_m

    processed_store.add(event_id)

    async def reply_text(text: str):
        final = enforce_max_length(text, MAX_RESPONSE_CHARS)
        sent_id = await asyncio.to_thread(mx.send_text, room_id, final, event_id, [sender])
        if sent_id:
            processed_store.add(sent_id)

    display_name = await asyncio.to_thread(mx.get_display_name, sender)
    current_time = datetime.now().strftime("%Y年%m月%d日 %H:%M")

    if is_llm:
        await asyncio.to_thread(mx.set_typing, room_id, True, 30000)
        try:
            history = await asyncio.to_thread(build_room_history_contents, room_id, event_id, 8)
            image_parts = await asyncio.to_thread(mx.extract_image_parts, event, room_id)

            user_input = re.sub(r"\+LLM", "", note_text, flags=re.IGNORECASE)
            user_input = strip_mentions_from_text(user_input)
            react_emoji = choose_topic_reaction(
                user_input,
                default_emoji="😏",
                has_image=bool(image_parts),
            )
            await asyncio.to_thread(mx.react, room_id, event_id, react_emoji)

            if not user_input:
                user_input = "この画像を見て感想を言ってください！" if image_parts else "こんにちは！お話ししましょう。"

            user_parts = [types.Part(text=user_input)]
            if image_parts:
                user_parts.extend(image_parts)
            history.append(types.Content(role="user", parts=user_parts))

            system_message = build_system_message(sender, display_name, current_time)
            raw_text = await asyncio.to_thread(generate_text_with_retry, system_message, history)
            await reply_text(strip_mentions_from_text(raw_text))
        except Exception as e:
            print(f"[{BOT_NAME}] Error generating response: {e}")
            await reply_text("予期せぬエラーが発生したわ。何やってるんですか、エラーが出ないのは常識ですよね？？？")
        finally:
            await asyncio.to_thread(mx.set_typing, room_id, False)

    elif is_m:
        await asyncio.to_thread(mx.react, room_id, event_id, "⏱️")
        await asyncio.to_thread(mx.set_typing, room_id, True, 60000)
        try:
            results = None
            try:
                results = await asyncio.wait_for(asyncio.to_thread(run_speedtest_sync), timeout=25.0)
                if results:
                    save_speedtest_record(results)
            except Exception as st_err:
                print(f"[{BOT_NAME}] Speedtest timed out or errored: {st_err}")

            sys_info = await asyncio.to_thread(get_system_monitoring_text)
            system_message = build_system_message(sender, display_name, current_time)

            if results:
                dl = results.get("download", 0) / 1_000_000
                ul = results.get("upload", 0) / 1_000_000
                ping = results.get("ping", 0)
                isp = results.get("client", {}).get("isp", "不明")
                prompt = (
                    f"測定結果: 下り{dl:.1f}Mbps / 上り{ul:.1f}Mbps / Ping {ping:.1f}ms / ISP:{isp} / {sys_info}。"
                    f"OrangePi 4 Proとして結果を報告しつつ感想やマウントを含め、必ず{MAX_RESPONSE_CHARS}文字以内で返答してください。"
                )
            else:
                prompt = (
                    f"回線速度サーバーが混雑でタイムアウトし、ローカル状態のみ取得できました({sys_info})。"
                    f"OrangePi 4 Proらしくマウントを取りつつ、必ず{MAX_RESPONSE_CHARS}文字以内で報告してください。"
                )

            raw_text = await asyncio.to_thread(
                generate_text_with_retry,
                system_message,
                types.Content(role="user", parts=[types.Part(text=prompt)]),
            )
            await reply_text(strip_mentions_from_text(raw_text))
        except Exception as e:
            print(f"[{BOT_NAME}] Error in +M: {e}")
            await reply_text("回線速度の測定中にエラーが出たわ。回線管理もろくにできないんですか？？？")
        finally:
            await asyncio.to_thread(mx.set_typing, room_id, False)


async def sync_runner():
    print(f"[{BOT_NAME}] Starting Matrix sync loop...")
    if not mx.next_batch:
        try:
            init_data = await asyncio.to_thread(mx.sync, 0)
            if AUTO_JOIN_INVITE:
                for inv_room in init_data.get("rooms", {}).get("invite", {}).keys():
                    await asyncio.to_thread(mx.join_room, inv_room)
            print(f"[{BOT_NAME}] Initial sync complete (next_batch saved).")
        except Exception as e:
            print(f"[{BOT_NAME}] Initial sync error: {e}")

    while True:
        try:
            data = await asyncio.to_thread(mx.sync, 25000)
            rooms = data.get("rooms", {})

            if AUTO_JOIN_INVITE:
                for inv_room in rooms.get("invite", {}).keys():
                    await asyncio.to_thread(mx.join_room, inv_room)

            for room_id, room_data in rooms.get("join", {}).items():
                events = room_data.get("timeline", {}).get("events", [])
                for ev in events:
                    await handle_event(room_id, ev)
        except Exception as e:
            print(f"[{BOT_NAME}] Sync error: {e}")
            await asyncio.sleep(5)


async def main():
    if not mx:
        print("Error: MATRIX_HOMESERVER is not set.")
        return
    uid = await asyncio.to_thread(mx.login_if_needed)
    if not BOT_USER_IDS.get(BOT_NAME):
        BOT_USER_IDS[BOT_NAME] = uid
    print(f"[{BOT_NAME}] Ready as {uid} (max response: {MAX_RESPONSE_CHARS} chars)")
    await asyncio.gather(sync_runner(), scheduler_loop())


if __name__ == "__main__":
    asyncio.run(main())
