"""按官方用量接口或本机日志同步。密钥只进 accounts.json。"""

from __future__ import annotations

import base64
import ctypes
import hashlib
import hmac
import io
import json
import os
import re
import shutil
import socket
import sqlite3
import tempfile
import threading
import time as unix_time
import urllib.error
import urllib.request
from ctypes import wintypes
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, unquote, urlparse
from storage import Store, local_today

TIMEOUT = 15
INTERVAL_SECONDS = 600
# 桌面端写在安装包里的公开 OAuth client id，不是用户凭证。
CURSOR_AUTH_CLIENT_ID = "KbZUR41cY7W6zRSdpSUJ7I7mLYBKOCmB"
CURSOR_SAFE_PREFIX = "cursor-safe-storage:v1:"
BEIJING = timezone(timedelta(hours=8))

EXTRA_PLATFORMS = {
    "openai": {"id": "openai", "name": "OpenAI", "short": "AI", "color": "#74aa9c"},
    "openrouter": {"id": "openrouter", "name": "OpenRouter", "short": "OR", "color": "#8b8cff"},
    "dsh": {"id": "dsh", "name": "DS Harness", "short": "DSH", "color": "#38bdf8"},
}

_SESSION_FILE = re.compile(r"^session(?:\.v(\d+))?\.jsonl(?:\.zstd)?$", re.IGNORECASE)

CATALOG = [
    {
        "id": "openai",
        "name": "OpenAI API",
        "mode": "token",
        "platform": "openai",
        "key": "text",
        "key_label": "组织 Admin Key",
        "hint": "填组织 Admin Key（platform.openai.com 的 Admin keys），普通 sk- 密钥不能查用量。按本机今天合计 completions 与 embeddings 的 input_tokens + output_tokens，写入 OpenAI 列，不改 ChatGPT 网页那一列。",
    },
    {
        "id": "anthropic",
        "name": "Claude API",
        "mode": "token",
        "platform": "claude",
        "key": "text",
        "key_label": "Admin Key（sk-ant-admin…）",
        "hint": "填组织 Admin Key，不是普通 API Key，也不是 Claude 网页会话。按本机今天合计未缓存输入、缓存读写和输出 token。和下面的本机日志同时开启时会相加；其中一份失败就不改 Claude 列。",
    },
    {
        "id": "claude_code",
        "name": "Claude Code",
        "mode": "local",
        "platform": "claude",
        "key": "none",
        "key_label": "",
        "hint": "读取本机 .claude/projects 里的 jsonl（和 ccusage 一样，只读不上传）。按本机今天去重后合计 input、output、cache 读写。",
    },
    {
        "id": "openrouter",
        "name": "OpenRouter",
        "mode": "token",
        "platform": "openrouter",
        "key": "text",
        "key_label": "Management Key",
        "hint": "填 Management Key，普通调用 Key 会 403。活动按 UTC 日给出 prompt、completion、reasoning token，只有日期等于本机今天才写入；另外显示剩余额度，额度不是 token。",
    },
    {
        "id": "cursor",
        "name": "Cursor 团队",
        "mode": "token",
        "platform": "cursor",
        "key": "text",
        "key_label": "团队 Admin API Key",
        "hint": "只填团队 Enterprise 的 Admin API Key。在 cursor.com/dashboard 的 API Keys 新建，范围 admin:*，请求用 Basic 认证。同步近 7 天 tokenUsage 里的 input、output、cache，并读 /teams/spend 的按需花费和每人上限。个人账号用下面的本机登录，不要把登录凭证贴到这里。",
    },
    {
        "id": "cursor_login",
        "name": "Cursor 本机登录",
        "mode": "local",
        "platform": "cursor",
        "key": "none",
        "key_label": "",
        "check_label": "使用本机已登录的 Cursor",
        "hint": "默认不勾选。勾选后读取本机 Cursor 已经登录的状态，只向官方用量接口查询，不用粘贴 cookie，也不会把登录凭证写进 accounts.json。有按天 token 才写入 Cursor 近 7 天，并按事件里的 model 分开保存；只有本账期合计时，合计显示在 Cursor 专区，不记成今天。和团队 Key 同时开启时，柱子以团队按天 token 为准。",
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "mode": "balance",
        "platform": "deepseek",
        "key": "text",
        "key_label": "API Key",
        "hint": "填 platform.deepseek.com 的 API Key。官方查询接口只有余额，没有按天 token，也不返回已用上限。余额只显示成文案，不写入柱子。按天 token 看下面的 DeepSeek Harness。",
    },
    {
        "id": "deepseek_harness",
        "name": "DeepSeek Harness",
        "mode": "local",
        "platform": "dsh",
        "key": "none",
        "key_label": "",
        "hint": "DeepSeek 官方开源的 dsh。勾选后只读本机会话日志：没设 DSH_HOME 时是用户目录\\.dsh\\sessions，设了就读该目录下的 sessions。合计 assistant 事件里的 inputTokens、outputTokens、cacheReadTokens、cacheWriteTokens，按本机日期写入近 7 天。这是本机调用，不是账户账单，也没有额度上限。默认日志是 zstd，Python 3.14 能直接解；解不开就报错，不改已有数字。",
    },
    {
        "id": "kimi",
        "name": "Kimi",
        "mode": "balance",
        "platform": "kimi",
        "key": "text",
        "key_label": "国内站 API Key",
        "hint": "填 platform.kimi.com 的 API Key，请求 api.moonshot.cn。只有余额，没有按天 token。国际站 Key 不能混用。",
    },
    {
        "id": "doubao",
        "name": "火山方舟",
        "mode": "token",
        "platform": "doubao",
        "key": "aksk",
        "key_label": "Access Key",
        "hint": "填火山引擎 Access Key ID 和 Secret Access Key，不是方舟推理 API Key。查询北京时间今天的推理 TotalTokens，写入豆包列。",
    },
    {
        "id": "chatgpt",
        "name": "ChatGPT 网页",
        "mode": "manual",
        "platform": "chatgpt",
        "key": "none",
        "key_label": "",
        "hint": "网页对话没有用量接口，只能手记。上面的 OpenAI 列才是 API 组织用量。",
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "mode": "manual",
        "platform": "gemini",
        "key": "none",
        "key_label": "",
        "hint": "AI Studio 和 Gemini API 都没有按天用量接口，单次响应里的 usageMetadata 不能当今天的合计，只能手记。",
    },
    {
        "id": "tongyi",
        "name": "通义",
        "mode": "manual",
        "platform": "tongyi",
        "key": "none",
        "key_label": "",
        "hint": "百炼用量在控制台里看，没有用 API Key 查询按天 token 的公开接口，只能手记。",
    },
    {
        "id": "doubao_web",
        "name": "豆包网页",
        "mode": "manual",
        "platform": "doubao",
        "key": "none",
        "key_label": "",
        "hint": "豆包网页没有用量接口，只能手记。火山方舟同步的是推理 API，成功后会覆盖豆包这一列今天的数字。",
    },
]


class SyncError(Exception):
    pass


def scrub(text, secrets) -> str:
    out = str(text or "")
    for secret in secrets:
        if isinstance(secret, str) and len(secret) >= 6:
            out = out.replace(secret, "****")
    return out


def _int(value) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        try:
            number = int(float(value))
        except (TypeError, ValueError):
            return 0
    return max(0, number)


def local_bounds(day: date | None = None):
    day = day or date.today()
    start = datetime.combine(day, time.min).astimezone()
    end = start + timedelta(days=1)
    return start, end


def _parse_time(value: str) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def event_epoch_ms(value) -> int | None:
    """事件时间统一成 Unix 毫秒。13 位左右是毫秒，10 位左右是秒。"""
    if isinstance(value, bool) or value is None:
        return None
    number = None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            parsed = _parse_time(text)
            if parsed is None:
                return None
            return int(parsed.timestamp() * 1000)
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
    if number != number or number <= 0:
        return None
    if number < 1_000_000_000_000:
        number *= 1000.0
    try:
        return int(number)
    except (OverflowError, ValueError):
        return None


def local_day_from_ms(stamp_ms: int) -> str | None:
    try:
        return datetime.fromtimestamp(stamp_ms / 1000).astimezone().date().isoformat()
    except (OSError, OverflowError, ValueError):
        return None


def openai_page_tokens(payload) -> tuple[int, str]:
    total = 0
    for bucket in payload.get("data") or []:
        if not isinstance(bucket, dict):
            continue
        results = bucket.get("results")
        if results is None:
            results = bucket.get("result") or []
        if isinstance(results, dict):
            results = [results]
        for result in results:
            if not isinstance(result, dict):
                continue
            total += _int(result.get("input_tokens"))
            total += _int(result.get("output_tokens"))
    page = payload.get("next_page") if payload.get("has_more") else ""
    return total, str(page or "")


def anthropic_result_tokens(result: dict) -> int:
    cache = result.get("cache_creation") if isinstance(result.get("cache_creation"), dict) else {}
    return (
        _int(result.get("uncached_input_tokens"))
        + _int(result.get("cache_read_input_tokens"))
        + _int(cache.get("ephemeral_5m_input_tokens"))
        + _int(cache.get("ephemeral_1h_input_tokens"))
        + _int(result.get("output_tokens"))
    )


def anthropic_page_tokens(payload, start: datetime, end: datetime) -> tuple[int, str]:
    total = 0
    for bucket in payload.get("data") or []:
        if not isinstance(bucket, dict):
            continue
        bucket_start = _parse_time(str(bucket.get("starting_at") or ""))
        bucket_end = _parse_time(str(bucket.get("ending_at") or ""))
        if bucket_start is not None:
            bucket_end = bucket_end or (bucket_start + timedelta(hours=1))
            if bucket_start >= end or bucket_end <= start:
                continue
        for result in bucket.get("results") or []:
            if isinstance(result, dict):
                total += anthropic_result_tokens(result)
    page = payload.get("next_page") if payload.get("has_more") else ""
    return total, str(page or "")


def openrouter_today_tokens(payload, day: str):
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise SyncError("返回里没有活动数据")
    matched = [row for row in rows if isinstance(row, dict) and str(row.get("date") or "") == day]
    if not matched:
        return None
    total = 0
    for row in matched:
        total += _int(row.get("prompt_tokens"))
        total += _int(row.get("completion_tokens"))
        total += _int(row.get("reasoning_tokens"))
    return total


def openrouter_credit_text(payload) -> tuple[str, str]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else None
    if not data or "total_credits" not in data or "total_usage" not in data:
        raise SyncError("返回里没有额度")
    try:
        remain = float(data["total_credits"]) - float(data["total_usage"])
    except (TypeError, ValueError) as exc:
        raise SyncError("额度格式无法识别") from exc
    text = f"剩余额度 {remain:.2f}"
    short = f"剩{remain:.0f}" if abs(remain) >= 100 else f"剩{remain:.1f}"
    return text, short


def _usage_int(usage: dict, *names: str) -> int:
    for name in names:
        if name in usage and usage[name] is not None:
            return _int(usage.get(name))
    return 0


def cursor_token_usage(usage) -> int:
    """只加 token 字段。requestsCosts 是请求次数，不能算进 token。"""
    if not isinstance(usage, dict):
        return 0
    return (
        _usage_int(usage, "inputTokens", "input_tokens")
        + _usage_int(usage, "outputTokens", "output_tokens")
        + _usage_int(usage, "cacheWriteTokens", "cache_write_tokens")
        + _usage_int(usage, "cacheReadTokens", "cache_read_tokens")
    )


def _short_label(value, limit: int = 16) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.replace("\x00", " ").split())
    text = "".join(ch for ch in text if ord(ch) >= 32)
    folded = text.casefold()
    if not text or folded in {"new chat", "new agent", "untitled", "new side chat"}:
        return ""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    space = cut.rfind(" ")
    if space >= max(6, limit // 2):
        cut = cut[:space]
    return cut.rstrip(" -·")


def _folder_name(uri) -> str:
    if not isinstance(uri, str):
        return ""
    raw = uri.strip()
    if raw.lower().startswith("file:"):
        path = unquote(urlparse(raw).path)
        if len(path) > 3 and path[0] == "/" and path[2] == ":":
            path = path[1:]
    else:
        path = raw.replace("\\", "/")
    name = Path(path).name
    if name.endswith(".code-workspace"):
        name = name[: -len(".code-workspace")]
    return _short_label(name, 22)


def cursor_workspace_names(root: Path | None = None) -> dict[str, str]:
    """workspaceStorage 的目录 id 对应工程文件夹名。读不到就当没有。"""
    if root is None:
        appdata = os.environ.get("APPDATA") or ""
        root = Path(appdata) / "Cursor" / "User" / "workspaceStorage"
    found: dict[str, str] = {}
    if not root.is_dir():
        return found
    try:
        folders = list(root.iterdir())
    except OSError:
        return found
    for folder in folders:
        meta = folder / "workspace.json"
        if not meta.is_file():
            continue
        try:
            data = json.loads(meta.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        target = data.get("folder") or data.get("workspace") or ""
        name = _folder_name(target if isinstance(target, str) else "")
        if name:
            found[folder.name] = name
    return found


def _header_project(obj: dict, workspace_names: dict[str, str], workspace_id: str) -> tuple[str, str]:
    direction = ""
    for key in ("name", "title", "subtitle"):
        direction = _short_label(obj.get(key), 20)
        if direction:
            break
    project = workspace_names.get(str(workspace_id or "")) or ""
    if not project:
        ident = obj.get("workspaceIdentifier") or obj.get("workspace") or {}
        if isinstance(ident, dict):
            project = _folder_name(
                ident.get("uri") or ident.get("folderUri") or ident.get("fsPath") or ""
            )
        elif isinstance(ident, str):
            project = _folder_name(ident)
    if not project and direction:
        return direction, ""
    if direction == project:
        direction = ""
    return project, direction


def cursor_conversation_index(db_path: Path | None = None) -> dict[str, dict]:
    """会话 id 到工程名。只留短名称，不保留对话正文。"""
    path = Path(db_path) if db_path is not None else cursor_state_path()
    if not path.exists():
        return {}
    names = cursor_workspace_names()
    tmp = Path(tempfile.mkdtemp(prefix="cursor-projects-"))
    index: dict[str, dict] = {}
    try:
        try:
            shutil.copy2(path, tmp / "state.vscdb")
        except OSError:
            return {}
        try:
            con = sqlite3.connect(str(tmp / "state.vscdb"))
        except sqlite3.Error:
            return {}
        try:
            try:
                rows = con.execute(
                    "SELECT composerId, workspaceId, value FROM composerHeaders"
                ).fetchall()
            except sqlite3.Error:
                rows = []
            for composer_id, workspace_id, value in rows:
                obj = {}
                if isinstance(value, str) and value:
                    try:
                        parsed = json.loads(value)
                    except json.JSONDecodeError:
                        parsed = None
                    if isinstance(parsed, dict):
                        obj = parsed
                project, direction = _header_project(obj, names, str(workspace_id or ""))
                if not project:
                    continue
                key = str(composer_id or "").strip()
                if key:
                    index[key] = {"project": project, "direction": direction}
            try:
                raw = con.execute(
                    "SELECT value FROM ItemTable WHERE key = ?",
                    ("glass.cloudAgentProjects.v1",),
                ).fetchone()
            except sqlite3.Error:
                raw = None
        finally:
            con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if raw and raw[0]:
        text = raw[0].decode("utf-8", "replace") if isinstance(raw[0], bytes) else str(raw[0])
        try:
            projects = json.loads(text)
        except json.JSONDecodeError:
            projects = None
        if isinstance(projects, list):
            for item in projects:
                if not isinstance(item, dict):
                    continue
                title = _short_label(item.get("name"), 22)
                workspace = item.get("workspace")
                folder = ""
                if isinstance(workspace, str):
                    folder = _folder_name(workspace)
                elif isinstance(workspace, dict):
                    folder = _folder_name(
                        workspace.get("uri") or workspace.get("folderUri") or workspace.get("fsPath") or ""
                    )
                project = folder or title
                if not project:
                    continue
                pid = str(item.get("id") or "").strip()
                if pid:
                    index.setdefault(pid, {"project": project, "direction": "" if folder == title else title})
    return index


def cursor_project_usage(events, index: dict, start_ms: int, end_ms: int) -> list[dict]:
    """近 7 天 token 按工程归类。对不上本机会话的记为未识别。"""
    buckets: dict[str, dict] = {}
    unknown = 0
    for event in events or []:
        if not isinstance(event, dict):
            continue
        usage = event.get("tokenUsage")
        if not isinstance(usage, dict):
            usage = event.get("token_usage")
        tokens = cursor_token_usage(usage if isinstance(usage, dict) else None)
        stamp = event_epoch_ms(event.get("timestamp"))
        if not tokens or stamp is None or stamp < start_ms or stamp > end_ms:
            continue
        info = None
        for key in (event.get("conversationId"), event.get("cloudAgentId")):
            if isinstance(key, str) and key.strip() in index:
                info = index[key.strip()]
                break
        if not info:
            unknown += tokens
            continue
        row = buckets.setdefault(info["project"], {"tokens": 0, "directions": {}})
        row["tokens"] += tokens
        direction = info.get("direction") or ""
        if direction:
            row["directions"][direction] = row["directions"].get(direction, 0) + tokens
    rows = []
    for name, row in buckets.items():
        direction = ""
        if row["directions"]:
            direction = max(row["directions"], key=row["directions"].get)
        rows.append({"name": name, "direction": direction, "tokens": int(row["tokens"])})
    rows.sort(key=lambda item: (-item["tokens"], item["name"]))
    if unknown:
        rows.append({"name": "未识别工程", "direction": "", "tokens": int(unknown)})
    if len(rows) > 6:
        rest = sum(item["tokens"] for item in rows[5:])
        rows = rows[:5] + [{"name": "其他工程", "direction": "", "tokens": int(rest)}]
    return rows


def cursor_event_model(event: dict) -> str:
    """只用事件上的 model。没有这个字段就不编模型名。"""
    if not isinstance(event, dict):
        return ""
    raw = event.get("model")
    if not isinstance(raw, str):
        return ""
    text = " ".join(raw.split())
    text = "".join(ch for ch in text if ord(ch) >= 32)
    return text[:64]


def _add_model_tokens(models: dict[str, dict[str, int]], day: str, event: dict, tokens: int) -> None:
    if tokens <= 0:
        return
    name = cursor_event_model(event) or "未标明模型"
    bucket = models.setdefault(day, {})
    bucket[name] = bucket.get(name, 0) + tokens


def cursor_events_by_day(events, start_ms: int, end_ms: int):
    """按本机日期合计 tokenUsage，并按 model 拆开。requestsCosts 不当成 token。"""
    days: dict[str, int] = {}
    models: dict[str, dict[str, int]] = {}
    included = 0.0
    on_demand = 0.0
    for event in events or []:
        if not isinstance(event, dict):
            continue
        stamp = event_epoch_ms(event.get("timestamp"))
        if stamp is None or stamp < start_ms or stamp > end_ms:
            continue
        kind = str(event.get("kind") or "")
        try:
            requests = float(event.get("requestsCosts") or 0)
        except (TypeError, ValueError):
            requests = 0.0
        if requests > 0:
            if "Included" in kind:
                included += requests
            elif "Usage-based" in kind:
                on_demand += requests
        tokens = cursor_token_usage(event.get("tokenUsage"))
        if not tokens:
            continue
        day = local_day_from_ms(stamp)
        if day is None:
            continue
        days[day] = days.get(day, 0) + tokens
        _add_model_tokens(models, day, event, tokens)
    return days, included, on_demand, models


def cursor_spend_quota(members) -> dict:
    if not isinstance(members, list):
        raise SyncError("返回里没有花费")
    on_demand_cents = 0.0
    limit = 0.0
    capped = True
    seen = False
    for member in members:
        if not isinstance(member, dict):
            continue
        seen = True
        on_demand_cents += _money(member.get("spendCents"))
        raw_limit = member.get("effectivePerUserLimitDollars")
        if raw_limit is None:
            capped = False
            continue
        try:
            cap = float(raw_limit)
        except (TypeError, ValueError):
            capped = False
            continue
        if cap <= 0:
            capped = False
        else:
            limit += cap
    used = on_demand_cents / 100
    if not seen or not capped or limit <= 0:
        text = "按需 0 / 上限" if used <= 0 else f"按需 {_usd_label(used)} 美元"
        return {
            "used": round(used, 4),
            "limit": None,
            "unit": "usd",
            "pool": "on_demand",
            "text": text,
        }
    return {
        "used": round(used, 4),
        "limit": round(limit, 2),
        "unit": "usd",
        "pool": "on_demand",
        "text": f"按需 {_usd_label(used)} / {_usd_label(limit)} 美元",
    }


def _usd_label(value: float) -> str:
    number = round(float(value), 2)
    if abs(number - round(number)) < 0.001:
        return str(int(round(number)))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def _money(value) -> float:
    try:
        number = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return number if number > 0 else 0.0


def _first_number(obj, names: tuple[str, ...]):
    if not isinstance(obj, dict):
        return None
    for name in names:
        if name not in obj or obj[name] is None or obj[name] == "":
            continue
        try:
            return float(obj[name])
        except (TypeError, ValueError):
            continue
    return None


def _nested(obj, *names):
    if not isinstance(obj, dict):
        return None
    for name in names:
        if isinstance(obj.get(name), dict):
            return obj[name]
    return None


def cursor_state_path() -> Path:
    appdata = os.environ.get("APPDATA") or ""
    return Path(appdata) / "Cursor" / "User" / "globalStorage" / "state.vscdb"


def cursor_storage_path() -> Path:
    return cursor_state_path().parent / "storage.json"


def cursor_local_state_path() -> Path:
    appdata = os.environ.get("APPDATA") or ""
    return Path(appdata) / "Cursor" / "Local State"


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi_decrypt(blob: bytes) -> bytes:
    buffer = ctypes.create_string_buffer(blob)
    incoming = _DataBlob(len(blob), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    outgoing = _DataBlob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(incoming), None, None, None, None, 0, ctypes.byref(outgoing)
    ):
        raise OSError(ctypes.get_last_error() or 0)
    try:
        return ctypes.string_at(outgoing.pbData, outgoing.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(outgoing.pbData)


def _aes_gcm_decrypt(key: bytes, nonce: bytes, rest: bytes) -> bytes:
    """Windows BCrypt。rest 是密文加 16 字节 tag。明文只留在内存里。"""
    if len(rest) < 16:
        raise SyncError("Cursor 登录态密文太短，解不开")
    bcrypt = ctypes.windll.bcrypt
    alg = ctypes.c_void_p()
    status = bcrypt.BCryptOpenAlgorithmProvider(ctypes.byref(alg), "AES", None, 0)
    if status != 0:
        raise OSError(status)
    try:
        chain = "ChainingModeGCM".encode("utf-16le")
        status = bcrypt.BCryptSetProperty(alg, "ChainingMode", chain, len(chain) + 2, 0)
        if status != 0:
            raise OSError(status)
        handle = ctypes.c_void_p()
        status = bcrypt.BCryptGenerateSymmetricKey(
            alg, ctypes.byref(handle), None, 0, ctypes.create_string_buffer(key), len(key), 0
        )
        if status != 0:
            raise OSError(status)
        try:
            class _Auth(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.ULONG),
                    ("dwInfoVersion", wintypes.ULONG),
                    ("pbNonce", ctypes.POINTER(ctypes.c_char)),
                    ("cbNonce", wintypes.ULONG),
                    ("pbAuthData", ctypes.c_void_p),
                    ("cbAuthData", wintypes.ULONG),
                    ("pbTag", ctypes.POINTER(ctypes.c_char)),
                    ("cbTag", wintypes.ULONG),
                    ("pbMacContext", ctypes.c_void_p),
                    ("cbMacContext", wintypes.ULONG),
                    ("cbAAD", wintypes.ULONG),
                    ("cbData", ctypes.c_ulonglong),
                    ("dwFlags", wintypes.ULONG),
                ]

            tag = rest[-16:]
            cipher = rest[:-16]
            nonce_buf = ctypes.create_string_buffer(nonce)
            tag_buf = ctypes.create_string_buffer(tag)
            auth = _Auth()
            auth.cbSize = ctypes.sizeof(_Auth)
            auth.dwInfoVersion = 1
            auth.pbNonce = ctypes.cast(nonce_buf, ctypes.POINTER(ctypes.c_char))
            auth.cbNonce = len(nonce)
            auth.pbTag = ctypes.cast(tag_buf, ctypes.POINTER(ctypes.c_char))
            auth.cbTag = 16
            output = ctypes.create_string_buffer(len(cipher))
            written = wintypes.ULONG()
            status = bcrypt.BCryptDecrypt(
                handle,
                ctypes.create_string_buffer(cipher),
                len(cipher),
                ctypes.byref(auth),
                None,
                0,
                output,
                len(cipher),
                ctypes.byref(written),
                0,
            )
            if status != 0:
                raise OSError(status)
            return output.raw[: written.value]
        finally:
            bcrypt.BCryptDestroyKey(handle)
    finally:
        bcrypt.BCryptCloseAlgorithmProvider(alg, 0)


def _cursor_aes_key() -> bytes:
    path = cursor_local_state_path()
    if not path.exists():
        raise SyncError("本机没有 Cursor 的 Local State，解不开 safe-storage 里的登录态")
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        encoded = state["os_crypt"]["encrypted_key"]
    except (OSError, UnicodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        raise SyncError("读不到 Cursor Local State 里的加密密钥，解不开登录态") from exc
    try:
        wrapped = base64.b64decode(encoded)
    except (ValueError, TypeError) as exc:
        raise SyncError("Cursor Local State 里的加密密钥格式不对，解不开登录态") from exc
    if wrapped.startswith(b"DPAPI"):
        wrapped = wrapped[5:]
    try:
        return _dpapi_decrypt(wrapped)
    except OSError as exc:
        raise SyncError("本机 DPAPI 解不开 Cursor 的加密密钥，登录态留在 safe-storage 里") from exc


def decrypt_cursor_secret(text: str) -> str:
    """把 state.vscdb 里的 safe-storage 密文解成明文。明文不落盘。"""
    if not text.startswith(CURSOR_SAFE_PREFIX):
        return text
    try:
        blob = base64.b64decode(text[len(CURSOR_SAFE_PREFIX) :])
    except (ValueError, TypeError) as exc:
        raise SyncError("本机 Cursor 登录态是 safe-storage 密文，内容解不开") from exc
    if blob.startswith(b"v10") or blob.startswith(b"v11"):
        if len(blob) < 3 + 12 + 16:
            raise SyncError("本机 Cursor 登录态密文太短，解不开")
        try:
            plain = _aes_gcm_decrypt(_cursor_aes_key(), blob[3:15], blob[15:])
        except OSError as exc:
            raise SyncError("本机 Cursor 登录态是 safe-storage v10 密文，AES 解不开") from exc
        return plain.decode("utf-8", "replace")
    try:
        return _dpapi_decrypt(blob).decode("utf-8", "replace")
    except OSError as exc:
        raise SyncError("本机 Cursor 登录态是 safe-storage 密文，DPAPI 解不开") from exc


def cursor_machine_ids() -> tuple[str, str]:
    path = cursor_storage_path()
    if not path.exists():
        return "", ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        return "", ""
    machine = data.get("telemetry.machineId") if isinstance(data, dict) else ""
    mac = data.get("telemetry.macMachineId") if isinstance(data, dict) else ""
    return (machine if isinstance(machine, str) else "", mac if isinstance(mac, str) else "")


def cursor_client_stamp() -> tuple[str, str]:
    local = os.environ.get("LOCALAPPDATA") or ""
    path = Path(local) / "Programs" / "cursor" / "resources" / "app" / "product.json"
    version, commit = "0.0.0", ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        data = None
    if isinstance(data, dict):
        if isinstance(data.get("version"), str) and data["version"]:
            version = data["version"]
        if isinstance(data.get("commit"), str):
            commit = data["commit"]
    return version, commit


def cursor_checksum(machine_id: str, mac_id: str = "") -> str:
    """和当前 Cursor 的 x-cursor-checksum 一样：时间 6 字节异或后再接本机机器号。"""
    stamp = int(unix_time.time() * 1000 // 1_000_000)
    raw = bytearray(
        [
            (stamp >> 40) & 255,
            (stamp >> 32) & 255,
            (stamp >> 24) & 255,
            (stamp >> 16) & 255,
            (stamp >> 8) & 255,
            stamp & 255,
        ]
    )
    mixer = 165
    for index in range(len(raw)):
        raw[index] = ((raw[index] ^ mixer) + (index % 256)) & 255
        mixer = raw[index]
    prefix = base64.b64encode(bytes(raw)).decode("ascii")
    if mac_id:
        return prefix + machine_id + "/" + mac_id
    return prefix + machine_id


def cursor_access_meta(token: str) -> dict:
    """只看过期时间，不返回身份字段。"""
    parts = str(token or "").split(".")
    if len(parts) < 2 or not str(token).startswith("eyJ"):
        return {"jwt": False}
    try:
        pad = parts[1] + "=" * (-len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(pad))
    except (ValueError, json.JSONDecodeError):
        return {"jwt": False}
    if not isinstance(payload, dict):
        return {"jwt": False}
    exp = payload.get("exp")
    expired = isinstance(exp, (int, float)) and not isinstance(exp, bool) and exp < unix_time.time()
    return {"jwt": True, "expired": expired}


def _clean_token(raw) -> str:
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    text = str(raw or "").replace("\x00", "").strip()
    if text.startswith('"') or text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, str):
            text = parsed.strip()
        elif isinstance(parsed, dict):
            text = str(parsed.get("accessToken") or parsed.get("access_token") or "").strip()
    return text.strip()


def read_cursor_session(db_path: Path | None = None) -> tuple[str, str]:
    """复制状态库后只读 access / refresh。调用方不得把它们写入项目或日志。"""
    path = Path(db_path) if db_path is not None else cursor_state_path()
    if not path.exists():
        raise SyncError("本机 Cursor 没有登录，请先在 Cursor 里登录后再同步")
    tmp = Path(tempfile.mkdtemp(prefix="cursor-state-"))
    try:
        try:
            shutil.copy2(path, tmp / "state.vscdb")
            for suffix in ("-wal", "-shm"):
                side = Path(str(path) + suffix)
                if side.exists():
                    shutil.copy2(side, tmp / ("state.vscdb" + suffix))
        except OSError as exc:
            raise SyncError("读不到本机 Cursor 登录状态，已保留原来的数字") from exc
        try:
            con = sqlite3.connect(str(tmp / "state.vscdb"))
            try:
                rows = dict(
                    con.execute(
                        "SELECT key, value FROM ItemTable WHERE key IN (?, ?)",
                        ("cursorAuth/accessToken", "cursorAuth/refreshToken"),
                    ).fetchall()
                )
            finally:
                con.close()
        except sqlite3.Error as exc:
            raise SyncError("读不到本机 Cursor 登录状态，已保留原来的数字") from exc
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        access = decrypt_cursor_secret(_clean_token(rows.get("cursorAuth/accessToken")))
        refresh = decrypt_cursor_secret(_clean_token(rows.get("cursorAuth/refreshToken")))
    except SyncError:
        raise
    except OSError as exc:
        raise SyncError("本机 Cursor 登录态是 safe-storage 密文，解不开，没有改数字") from exc
    return access, refresh


def cursor_model_pool_quotas(period: dict) -> list[dict]:
    """Cursor 设置页两条用量：Cursor Models 与 Other Models。

    数值来自 planUsage.autoPercentUsed / apiPercentUsed，已经是 0–100 的百分点，
    不是 includedSpend / limit 的美元比例。缺一边时按 proto3 视为 0。
    """
    plan = _nested(period, "planUsage", "plan_usage") or {}
    if not isinstance(plan, dict):
        return []
    has_auto = any(name in plan for name in ("autoPercentUsed", "auto_percent_used"))
    has_api = any(name in plan for name in ("apiPercentUsed", "api_percent_used"))
    if not has_auto and not has_api:
        return []
    auto = _first_number(plan, ("autoPercentUsed", "auto_percent_used"))
    api = _first_number(plan, ("apiPercentUsed", "api_percent_used"))
    if auto is None:
        auto = 0.0
    if api is None:
        api = 0.0

    def row(percent: float, pool: str, label: str) -> dict:
        return {
            "used": round(max(0.0, float(percent)), 2),
            "limit": 100,
            "unit": "pct",
            "pool": pool,
            "text": label,
        }

    return [
        row(auto, "cursor_models", "Cursor Models"),
        row(api, "other_models", "Other Models"),
    ]


def cursor_plan_quota(period: dict, plan_info: dict | None = None) -> dict | None:
    plan = _nested(period, "planUsage", "plan_usage") or {}
    limit_cents = _first_number(plan, ("limit",))
    if (limit_cents is None or limit_cents <= 0) and isinstance(plan_info, dict):
        info = _nested(plan_info, "planInfo", "plan_info") or plan_info
        limit_cents = _first_number(info, ("includedAmountCents", "included_amount_cents"))
    included = _first_number(plan, ("includedSpend", "included_spend"))
    total = _first_number(plan, ("totalSpend", "total_spend"))
    remaining = _first_number(plan, ("remaining",))
    used_cents = included
    if used_cents is None and limit_cents is not None and remaining is not None and limit_cents > 0:
        used_cents = max(0.0, limit_cents - remaining)
    if used_cents is None:
        used_cents = total
    if limit_cents is not None and limit_cents > 0 and used_cents is not None:
        used = used_cents / 100.0
        limit = limit_cents / 100.0
        return {
            "used": round(used, 4),
            "limit": round(limit, 2),
            "unit": "usd",
            "pool": "plan",
            "text": f"套餐 {_usd_label(used)} / {_usd_label(limit)} 美元",
        }
    percent = _first_number(plan, ("totalPercentUsed", "total_percent_used"))
    if percent is None:
        return None
    if 0 < percent <= 1:
        percent *= 100.0
    percent = max(0.0, percent)
    return {
        "used": round(percent, 2),
        "limit": 100,
        "unit": "pct",
        "pool": "plan",
        "text": f"套餐已用 {percent:.0f}%",
    }


def cursor_ondemand_quota(period: dict, hard: dict | None = None) -> dict | None:
    spend = _nested(period, "spendLimitUsage", "spend_limit_usage")
    if not isinstance(spend, dict):
        spend = {}
        have_spend = False
    else:
        have_spend = True
    used_cents = _first_number(
        spend,
        ("individualUsed", "individual_used", "pooledUsed", "pooled_used", "used"),
    )
    # proto3 把 0 省掉。对象在、数字不在，就是按需已用 0，不能画成消耗。
    if used_cents is None and have_spend:
        used_cents = 0.0
    limit_cents = _first_number(
        spend,
        ("individualLimit", "individual_limit", "pooledLimit", "pooled_limit", "limit"),
    )
    used = None if used_cents is None else used_cents / 100.0
    limit = None
    if limit_cents is not None and limit_cents > 0:
        limit = limit_cents / 100.0
    elif isinstance(hard, dict):
        hard_dollars = _first_number(hard, ("hardLimit", "hard_limit"))
        if hard_dollars is not None and hard_dollars > 0:
            limit = hard_dollars
    if used is None:
        return None
    if limit is not None and limit > 0:
        return {
            "used": round(used, 4),
            "limit": round(limit, 2),
            "unit": "usd",
            "pool": "on_demand",
            "text": f"按需 {_usd_label(used)} / {_usd_label(limit)} 美元",
        }
    text = "按需 0 / 上限" if used <= 0 else f"按需 {_usd_label(used)} 美元"
    return {
        "used": round(used, 4),
        "limit": None,
        "unit": "usd",
        "pool": "on_demand",
        "text": text,
    }


def cursor_aggregated_tokens(payload: dict) -> int | None:
    if not isinstance(payload, dict):
        return None
    rows = payload.get("aggregations")
    if rows is None:
        rows = payload.get("usageAggregations")
    if rows is None:
        return 0 if payload == {} or "aggregations" in payload else None
    if not isinstance(rows, list):
        return None
    total = 0
    for row in rows:
        if isinstance(row, dict):
            total += cursor_token_usage(row)
    if total:
        return total
    headline = (
        _usage_int(payload, "totalInputTokens", "total_input_tokens")
        + _usage_int(payload, "totalOutputTokens", "total_output_tokens")
        + _usage_int(payload, "totalCacheWriteTokens", "total_cache_write_tokens")
        + _usage_int(payload, "totalCacheReadTokens", "total_cache_read_tokens")
    )
    return headline


def cursor_login_days(events, start_ms: int, end_ms: int):
    """按本机日期合计事件 token，并按 model 拆开。

    返回 (按天合计, 按天按模型, 时间是否都能读)。
    零 token 的事件不加进任何一天，也不占模型段。
    有用量但时间读不出时，第三个值是 False，调用方不要改已有柱子。
    """
    days: dict[str, int] = {}
    models: dict[str, dict[str, int]] = {}
    readable = True
    for event in events or []:
        if not isinstance(event, dict):
            continue
        usage = event.get("tokenUsage")
        if not isinstance(usage, dict):
            usage = event.get("token_usage")
        tokens = cursor_token_usage(usage if isinstance(usage, dict) else None)
        stamp = event_epoch_ms(event.get("timestamp"))
        if stamp is None:
            if tokens or isinstance(usage, dict):
                readable = False
            continue
        if stamp < start_ms or stamp > end_ms:
            continue
        if not tokens:
            continue
        day = local_day_from_ms(stamp)
        if day is None:
            readable = False
            continue
        days[day] = days.get(day, 0) + tokens
        _add_model_tokens(models, day, event, tokens)
    return days, models, readable


def cursor_usage_split(events, aggregations, start_ms: int, end_ms: int) -> dict:
    """按天只认事件时间戳。aggregations 是本账期合计，billingCycleStart 不会变成某一天。"""
    days, models, readable = cursor_login_days(events, start_ms, end_ms)
    period_tokens = cursor_aggregated_tokens(aggregations) if isinstance(aggregations, dict) else None
    return {"days": days, "models": models, "readable": readable, "period_tokens": period_tokens}


def fill_model_days(found, days: list[str]) -> dict[str, dict[str, int]]:
    filled: dict[str, dict[str, int]] = {}
    for day in days:
        raw = found.get(day) if isinstance(found, dict) else None
        clean: dict[str, int] = {}
        if isinstance(raw, dict):
            for name, value in raw.items():
                number = _int(value)
                title = cursor_event_model({"model": name})
                if title and number:
                    clean[title] = clean.get(title, 0) + number
        filled[day] = clean
    return filled


def cursor_event_batch(payload: dict):
    if not isinstance(payload, dict):
        return None
    for name in ("usageEventsDisplay", "usageEvents", "usage_events_display"):
        batch = payload.get(name)
        if isinstance(batch, list):
            return batch
    return None


def decode_cursor_user(status: int, raw: bytes) -> dict:
    """个人用量接口的错误只用中文状态，不把响应正文带出去。"""
    text = raw.decode("utf-8", "replace") if raw else ""
    body = None
    if text:
        try:
            body = json.loads(text)
        except json.JSONDecodeError:
            body = None
    if status in (401, 403):
        raise SyncError(f"官方用量接口拒绝了这份登录态（HTTP {status}）")
    if status == 429:
        raise SyncError("请求太频繁，请稍后再试")
    if status >= 400:
        raise SyncError(f"Cursor 用量接口返回 {status}，已保留原来的数字")
    if not isinstance(body, dict):
        raise SyncError("Cursor 用量接口返回无法识别，已保留原来的数字")
    code = body.get("code")
    if isinstance(code, str) and code.lower() in {"unauthenticated", "unauthorized", "permission_denied"}:
        raise SyncError("官方用量接口返回未授权，没有改数字")
    error = body.get("error")
    if isinstance(error, dict) and error.get("code"):
        raise SyncError("Cursor 用量接口返回无法识别，已保留原来的数字")
    return body


def recent_days(end: date | None = None, count: int = 7) -> list[str]:
    end = end or date.today()
    start = end - timedelta(days=count - 1)
    return [(start + timedelta(days=offset)).isoformat() for offset in range(count)]


MONTH_DAYS = 30


def day_chunks(count: int = MONTH_DAYS, size: int = 7, end: date | None = None) -> list[list[str]]:
    """近 count 天按 size 天切开。每段单独请求，避免一个月一次分页被截断后整段都不写。"""
    days = recent_days(end, count)
    return [days[index:index + size] for index in range(0, len(days), size)]


def chunk_bounds_ms(days: list[str]) -> tuple[int, int]:
    start, _ = local_bounds(date.fromisoformat(days[0]))
    _, end = local_bounds(date.fromisoformat(days[-1]))
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000) - 1


def fill_days(found: dict[str, int], days: list[str]) -> dict[str, int]:
    return {day: _int(found.get(day)) for day in days}


def harness_sessions_root(home: Path | None = None) -> Path:
    if home is not None:
        return Path(home)
    raw = os.environ.get("DSH_HOME", "")
    if raw.strip():
        return Path(raw.strip()) / "sessions"
    return Path.home() / ".dsh" / "sessions"


def pick_session_file(names) -> str | None:
    best = None
    for name in names:
        match = _SESSION_FILE.match(str(name))
        if not match:
            continue
        version = int(match.group(1) or 0)
        compressed = str(name).lower().endswith(".zstd")
        rank = (version, 0 if compressed else 1)
        if best is None or rank > best[0]:
            best = (rank, str(name))
    return None if best is None else best[1]


def harness_usage_of(event: dict):
    kind = event.get("type")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if kind == "assistant/message" and isinstance(data.get("usage"), dict):
        return data["usage"]
    if kind not in ("assistant/message", "assistant/attempt"):
        return None
    found = None
    stream = data.get("stream")
    if isinstance(stream, list):
        for chunk in stream:
            if isinstance(chunk, dict) and chunk.get("type") == "usage" and isinstance(chunk.get("usage"), dict):
                found = chunk["usage"]
    return found


def harness_usage_total(usage: dict) -> int:
    return (
        _int(usage.get("inputTokens"))
        + _int(usage.get("outputTokens"))
        + _int(usage.get("cacheReadTokens"))
        + _int(usage.get("cacheWriteTokens"))
    )


def fold_harness_events(events, start_ms: int, end_ms: int) -> dict[str, int]:
    """按 token-meter 的规则折叠：同一步后一次用量替换前一次，重试另计。"""
    days: dict[str, int] = {}
    last = None
    for event in events:
        if not isinstance(event, dict):
            continue
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if event.get("type") == "llm/retry-started":
            if last is not None and last[0] == data.get("turn") and last[1] == data.get("step"):
                last = None
            continue
        usage = harness_usage_of(event)
        if not isinstance(usage, dict):
            continue
        stamp = event_epoch_ms(event.get("time"))
        if stamp is None:
            continue
        total = harness_usage_total(usage)
        turn = data.get("turn")
        step = data.get("step")
        day = local_day_from_ms(stamp)
        if day is None:
            continue
        same = last is not None and last[0] == turn and last[1] == step
        if same and last[3] == total:
            continue
        if same and start_ms <= last[4] < end_ms:
            days[last[2]] = days.get(last[2], 0) - last[3]
        if start_ms <= stamp < end_ms:
            days[day] = days.get(day, 0) + total
        last = (turn, step, day, total, stamp)
    return {day: max(0, value) for day, value in days.items()}


def decompress_zstd(data: bytes) -> bytes:
    try:
        from compression import zstd as zstdmod
    except ImportError:
        zstdmod = None
    if zstdmod is not None:
        try:
            return _decompress_zstd_module(zstdmod, data)
        except SyncError:
            raise
        except Exception as exc:
            raise SyncError("zstd 日志解不开，已保留原来的数字") from exc
    try:
        import zstandard
    except ImportError:
        zstandard = None
    if zstandard is not None:
        try:
            reader = zstandard.ZstdDecompressor().stream_reader(io.BytesIO(data))
            return reader.read()
        except Exception as exc:
            raise SyncError("zstd 日志解不开，已保留原来的数字") from exc
    raise SyncError("日志是 zstd 压缩，当前 Python 解不开，已保留原来的数字。请用 Python 3.14，或把 Harness 的 compression 设为 none")


def _decompress_zstd_module(zstdmod, data: bytes) -> bytes:
    parts = []
    rest = data
    for _ in range(10000):
        if not rest:
            break
        decoder = zstdmod.ZstdDecompressor()
        parts.append(decoder.decompress(rest))
        unused = getattr(decoder, "unused_data", b"") or b""
        if not unused or unused == rest:
            break
        rest = unused
    else:
        raise SyncError("zstd 日志太长，没有写回")
    return b"".join(parts)


def read_session_text(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise SyncError(f"读不到 Harness 日志：{exc}") from exc
    if path.name.lower().endswith(".zstd"):
        raw = decompress_zstd(raw)
    return raw.decode("utf-8", "replace")


def read_harness_days(root: Path, end: date | None = None, count: int = 7) -> dict[str, int]:
    root = Path(root)
    days = recent_days(end, count)
    if not root.exists():
        raise SyncError(f"找不到 DeepSeek Harness 日志：{root}")
    if not root.is_dir():
        raise SyncError(f"Harness 日志路径不是文件夹：{root}")
    start, _ = local_bounds(date.fromisoformat(days[0]))
    _, window_end = local_bounds(date.fromisoformat(days[-1]))
    start_ms = int(start.timestamp() * 1000)
    end_ms = int(window_end.timestamp() * 1000)
    found: dict[str, int] = {}
    try:
        walker = os.walk(root)
    except OSError as exc:
        raise SyncError(f"读不到 Harness 日志：{exc}") from exc
    for folder, _dirs, names in walker:
        chosen = pick_session_file(names)
        if not chosen:
            continue
        path = Path(folder) / chosen
        try:
            if path.stat().st_mtime < start.timestamp():
                continue
        except OSError:
            continue
        text = read_session_text(path)
        events = []
        for line in text.splitlines():
            line = line.strip()
            if not line or '"usage"' not in line and "retry-started" not in line:
                continue
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        for day, value in fold_harness_events(events, start_ms, end_ms).items():
            if day in found or day in days:
                found[day] = found.get(day, 0) + value
    return fill_days(found, days)


def deepseek_balance(payload) -> tuple[str, str]:
    infos = payload.get("balance_infos")
    if not isinstance(infos, list) or not infos:
        raise SyncError("返回里没有余额")
    shorts = []
    for info in infos:
        if not isinstance(info, dict):
            continue
        amount = str(info.get("total_balance") or "").strip()
        if not amount:
            continue
        currency = str(info.get("currency") or "")
        if currency == "CNY":
            shorts.append(f"¥{amount}")
        elif currency == "USD":
            shorts.append(f"${amount}")
        else:
            shorts.append(f"{amount} {currency}".strip())
    if not shorts:
        raise SyncError("返回里没有余额")
    return "余额 " + " / ".join(shorts), shorts[0]


def kimi_balance(payload) -> tuple[str, str]:
    if payload.get("status") is False or payload.get("code") not in (0, "0", None):
        err = payload.get("error") if isinstance(payload.get("error"), dict) else {}
        raise SyncError(str(err.get("message") or "余额查询失败"))
    data = payload.get("data") if isinstance(payload.get("data"), dict) else None
    if not data or "available_balance" not in data:
        raise SyncError("返回里没有余额")
    try:
        amount = float(data["available_balance"])
    except (TypeError, ValueError) as exc:
        raise SyncError("余额格式无法识别") from exc
    text = f"可用余额 ¥{amount:.2f}"
    return text, f"¥{amount:.2f}"


def doubao_tokens(payload, day: str) -> int:
    meta = payload.get("ResponseMetadata") if isinstance(payload.get("ResponseMetadata"), dict) else {}
    error = meta.get("Error") if isinstance(meta.get("Error"), dict) else None
    if error:
        raise SyncError(str(error.get("Message") or error.get("Code") or "用量查询失败"))
    result = payload.get("Result") if isinstance(payload.get("Result"), dict) else payload
    fields = result.get("Fields") or []
    names = []
    for field in fields:
        if isinstance(field, dict):
            names.append(str(field.get("Name") or ""))
        else:
            names.append(str(field))
    if "TotalTokens" not in names and "InputTokens" not in names:
        raise SyncError("返回里没有 token 字段")
    total = 0
    seen = False
    for row in result.get("Data") or []:
        if not isinstance(row, (list, tuple)):
            continue
        record = {names[index]: row[index] for index in range(min(len(names), len(row)))}
        if str(record.get("Day") or "") != day:
            continue
        seen = True
        if "TotalTokens" in record:
            total += _int(record.get("TotalTokens"))
        else:
            total += _int(record.get("InputTokens")) + _int(record.get("OutputTokens"))
    if not seen and not (result.get("Data") == [] or result.get("Data") is None):
        return total
    return total


def volc_authorization(ak: str, sk: str, host: str, region: str, service: str, query: str, body: bytes, amzdate: str) -> str:
    payload_hash = hashlib.sha256(body).hexdigest()
    canonical = (
        f"POST\n/\n{query}\n"
        f"host:{host}\n"
        f"x-date:{amzdate}\n"
        f"\nhost;x-date\n{payload_hash}"
    )
    date = amzdate[:8]
    scope = f"{date}/{region}/{service}/request"
    string_to_sign = "HMAC-SHA256\n" + amzdate + "\n" + scope + "\n" + hashlib.sha256(canonical.encode()).hexdigest()

    def _hmac(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()

    signing = _hmac(_hmac(_hmac(_hmac(sk.encode("utf-8"), date), region), service), "request")
    signature = hmac.new(signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    return (
        f"HMAC-SHA256 Credential={ak}/{scope}, "
        f"SignedHeaders=host;x-date, Signature={signature}"
    )


def read_claude_code(root: Path, day: date) -> int:
    if not root.exists():
        return 0
    start, end = local_bounds(day)
    best: dict[str, tuple[int, int]] = {}
    files = []
    try:
        projects = [item for item in root.iterdir() if item.is_dir()]
    except OSError as exc:
        raise SyncError(f"读不到 Claude Code 日志：{exc}") from exc
    for project in projects:
        files.extend(project.glob("*.jsonl"))
        files.extend(project.glob("*/subagents/*.jsonl"))
    midnight = start.timestamp()
    for path in files:
        try:
            if path.stat().st_mtime < midnight:
                continue
        except OSError:
            continue
        try:
            handle = path.open("r", encoding="utf-8", errors="replace")
        except OSError:
            continue
        with handle:
            for line in handle:
                line = line.strip()
                if not line or '"usage"' not in line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("type") != "assistant":
                    continue
                stamp = _parse_time(str(obj.get("timestamp") or ""))
                if stamp is None or stamp < start or stamp >= end:
                    continue
                message = obj.get("message") if isinstance(obj.get("message"), dict) else {}
                usage = message.get("usage") if isinstance(message.get("usage"), dict) else None
                if not usage:
                    continue
                output = _int(usage.get("output_tokens"))
                total = (
                    output
                    + _int(usage.get("input_tokens"))
                    + _int(usage.get("cache_creation_input_tokens"))
                    + _int(usage.get("cache_read_input_tokens"))
                )
                key = str(message.get("id") or obj.get("requestId") or obj.get("uuid") or "")
                if not key:
                    continue
                previous = best.get(key)
                if previous is None or output >= previous[0]:
                    best[key] = (output, total)
    return sum(item[1] for item in best.values())


def _error_message(body) -> str:
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, dict):
            return str(error.get("message") or error.get("code") or "")
        if isinstance(error, str):
            return error
        meta = body.get("ResponseMetadata")
        if isinstance(meta, dict) and isinstance(meta.get("Error"), dict):
            err = meta["Error"]
            return str(err.get("Message") or err.get("Code") or "")
        if body.get("message"):
            return str(body.get("message"))
    return ""


def urllib_exchange(method: str, url: str, headers: dict, body: bytes | None, timeout: int = TIMEOUT):
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read()
        except Exception:
            raw = b""
        return exc.code, raw
    except TimeoutError as exc:
        raise SyncError("请求超时") from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, (TimeoutError, socket.timeout)):
            raise SyncError("请求超时") from exc
        raise SyncError("网络连接失败") from exc
    except socket.timeout as exc:
        raise SyncError("请求超时") from exc


def decode_json(status: int, raw: bytes, secrets) -> dict:
    text = raw.decode("utf-8", "replace") if raw else ""
    body = None
    if text:
        try:
            body = json.loads(text)
        except json.JSONDecodeError:
            body = None
    if status >= 400:
        defaults = {
            401: "密钥无效或权限不足",
            403: "密钥权限不够，请确认是不是要求的那种密钥",
            429: "请求太频繁，请稍后再试",
        }
        base = defaults.get(status, f"接口返回 {status}")
        extra = scrub(_error_message(body), secrets)
        if extra:
            raise SyncError(f"{base}：{extra[:120]}")
        raise SyncError(base)
    if not isinstance(body, dict):
        raise SyncError("接口返回不是 JSON")
    return body


class Accounts:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self.data = {"version": 1, "secrets": {}, "status": {}}
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self.data = {"version": 1, "secrets": {}, "status": {}}
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                secrets = raw.get("secrets") if isinstance(raw, dict) else None
                status = raw.get("status") if isinstance(raw, dict) else None
                if not isinstance(secrets, dict) or not isinstance(status, dict):
                    raise ValueError("bad")
                self.data = {"version": 1, "secrets": secrets, "status": status}
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
                self._quarantine()
                self.data = {"version": 1, "secrets": {}, "status": {}}

    def _quarantine(self) -> None:
        if not self.path.exists():
            return
        dest = self.path.with_name("accounts.corrupt.json")
        try:
            self.path.replace(dest)
        except OSError:
            pass

    def secret(self, pid: str):
        with self._lock:
            value = self.data["secrets"].get(pid)
            if isinstance(value, dict):
                return dict(value)
            return value

    def set_secret(self, pid: str, value) -> None:
        with self._lock:
            if value is None:
                self.data["secrets"].pop(pid, None)
                self.data["status"].pop(pid, None)
            else:
                self.data["secrets"][pid] = value
            self._write()

    def status_of(self, pid: str) -> dict:
        with self._lock:
            row = self.data["status"].get(pid)
            return dict(row) if isinstance(row, dict) else {}

    def update_status(self, pid: str, *, ok: bool, error: str = "", detail: str = "", balance: str | None = None, balance_text: str = "", quota=None, quotas=None, projects=None) -> None:
        with self._lock:
            prev = self.data["status"].get(pid)
            prev = dict(prev) if isinstance(prev, dict) else {}
            if balance is None:
                balance = str(prev.get("balance") or "")
                balance_text = balance_text or str(prev.get("balance_text") or "")
            if isinstance(quotas, list):
                quotas = [item for item in quotas if isinstance(item, dict)]
                if not isinstance(quota, dict):
                    quota = next((item for item in quotas if item.get("limit")), None)
                    if quota is None and quotas:
                        quota = quotas[0]
            else:
                quotas = prev.get("quotas") if isinstance(prev.get("quotas"), list) else None
                if not isinstance(quota, dict):
                    quota = prev.get("quota") if isinstance(prev.get("quota"), dict) else None
            if not isinstance(projects, list):
                projects = prev.get("projects") if isinstance(prev.get("projects"), list) else None
            self.data["status"][pid] = {
                "ok": bool(ok),
                "at": datetime.now().astimezone().replace(microsecond=0).isoformat(timespec="minutes"),
                "error": "" if ok else error,
                "detail": detail if ok else str(prev.get("detail") or ""),
                "balance": balance,
                "balance_text": balance_text,
                "quota": quota,
                "quotas": quotas,
                "projects": _public_projects(projects),
            }
            self._write()

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.data, ensure_ascii=False, indent=2) + "\n"
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(payload, encoding="utf-8")
        tmp.replace(self.path)


class SyncService:
    def __init__(self, store: Store, accounts_path: Path | None = None, exchange=None, claude_root: Path | None = None, harness_root: Path | None = None, cursor_state: Path | None = None):
        self.store = store
        root = store.path.parent
        self.accounts = Accounts(accounts_path or (root / "accounts.json"))
        self.exchange = exchange or urllib_exchange
        self.claude_root = claude_root or (Path.home() / ".claude" / "projects")
        self.harness_root = Path(harness_root) if harness_root is not None else None
        self.cursor_state = Path(cursor_state) if cursor_state is not None else None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._today_ready = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="token-sync", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2)

    def _loop(self) -> None:
        first = True
        while not self._stop.is_set():
            try:
                self.sync_all()
            except Exception:
                pass
            finally:
                if first:
                    self._today_ready.set()
                    first = False
            if self._stop.wait(INTERVAL_SECONDS):
                break

    def prepare_today(self) -> dict:
        """等今天的 Cursor 用量写进本机。近 7 天可以稍后再补。"""
        if self._today_ready.is_set():
            return self._result(ok=True)
        if not self._enabled("cursor_login") and not self._enabled("cursor"):
            self._today_ready.set()
            return self._result(ok=True)
        ready = self._today_ready.wait(120)
        payload = self._result(ok=True)
        if not ready:
            payload["pending"] = True
        return payload

    def public_items(self) -> list[dict]:
        items = []
        for spec in CATALOG:
            secret = self.accounts.secret(spec["id"])
            status = self.accounts.status_of(spec["id"])
            enabled = False
            if spec["mode"] == "local":
                enabled = bool(isinstance(secret, dict) and secret.get("enabled"))
            elif spec["mode"] != "manual":
                enabled = bool(secret)
            items.append(
                {
                    "id": spec["id"],
                    "name": spec["name"],
                    "mode": spec["mode"],
                    "platform": spec["platform"],
                    "key": spec["key"],
                    "key_label": spec["key_label"],
                    "hint": spec["hint"],
                    "check_label": spec.get("check_label") or "",
                    "has_secret": enabled,
                    "enabled": enabled,
                    "ok": status.get("ok") if status else None,
                    "error": str(status.get("error") or ""),
                    "detail": str(status.get("detail") or ""),
                    "at": str(status.get("at") or ""),
                    "balance": str(status.get("balance") or ""),
                    "balance_text": str(status.get("balance_text") or ""),
                    "quota": _public_quota(status.get("quota")),
                    "quotas": _public_quotas(status.get("quotas")),
                    "projects": _public_projects(status.get("projects")),
                }
            )
        return items

    def attach(self, payload: dict) -> dict:
        items = self.public_items()
        payload["accounts"] = items
        shorts = {}
        for item in items:
            if item.get("balance") and item["platform"] not in shorts:
                shorts[item["platform"]] = item["balance"]
        for platform in payload.get("platforms") or []:
            if platform["id"] in shorts:
                platform["balance"] = shorts[platform["id"]]
        return payload

    def save(self, provider, payload) -> dict:
        try:
            spec = self._spec(provider)
        except SyncError as exc:
            return {"ok": False, "error": str(exc)}
        if spec["mode"] == "manual":
            return {"ok": False, "error": "这个平台不能自动同步"}
        if spec["mode"] == "local":
            enabled = _as_bool(payload if not isinstance(payload, dict) else payload.get("enabled"))
            self.accounts.set_secret(spec["id"], {"enabled": enabled})
        elif spec["key"] == "aksk":
            incoming = payload if isinstance(payload, dict) else {}
            ak = str(incoming.get("ak") or "").strip()
            sk = str(incoming.get("sk") or "").strip()
            current = self.accounts.secret(spec["id"])
            if not ak and not sk and isinstance(current, dict) and current.get("ak"):
                pass
            else:
                if not ak or not sk:
                    return {"ok": False, "error": "请同时填写 Access Key ID 和 Secret Access Key"}
                if len(ak) > 200 or len(sk) > 200:
                    return {"ok": False, "error": "密钥太长"}
                self.accounts.set_secret(spec["id"], {"ak": ak, "sk": sk})
        else:
            text = payload
            if isinstance(payload, dict):
                text = payload.get("secret") or payload.get("key") or ""
            text = str(text or "").strip()
            if not text:
                if not self.accounts.secret(spec["id"]):
                    return {"ok": False, "error": "请填写密钥"}
            else:
                if len(text) > 400:
                    return {"ok": False, "error": "密钥太长"}
                self.accounts.set_secret(spec["id"], text)
        saved = {"ok": True}
        if spec["platform"] in EXTRA_PLATFORMS and self.accounts.secret(spec["id"]):
            extra = EXTRA_PLATFORMS[spec["platform"]]
            saved = self.store.ensure_platform(extra["id"], extra["name"], extra["short"], extra["color"])
            if not saved.get("ok"):
                return saved
        saved["ok"] = True
        saved["accounts"] = self.public_items()
        if "today" not in saved:
            today = self.store.get_today()
            saved["today"] = today
            saved["history"] = self.store.get_history(7)
        self.attach(saved["today"])
        return saved

    def clear(self, provider) -> dict:
        try:
            spec = self._spec(provider)
        except SyncError as exc:
            return {"ok": False, "error": str(exc)}
        if spec["mode"] == "manual":
            return {"ok": False, "error": "这个平台没有密钥"}
        self.accounts.set_secret(spec["id"], None)
        today = self.attach(self.store.get_today())
        return {"ok": True, "today": today, "history": self.store.get_history(7), "accounts": self.public_items()}

    def sync_now(self, provider=None) -> dict:
        try:
            only = str(provider or "").strip() or None
            if only:
                self._spec(only)
            return self.sync_all(only=only)
        except SyncError as exc:
            return {"ok": False, "error": str(exc)}

    def sync_all(self, only: str | None = None) -> dict:
        if not self._lock.acquire(blocking=False):
            return self._result(ok=False, error="正在同步，请稍等")
        try:
            return self._sync_locked(only)
        finally:
            self._lock.release()

    def _sync_locked(self, only: str | None) -> dict:
        if only:
            spec = self._spec(only)
            if spec["mode"] == "manual":
                return self._result(ok=False, error="这个平台不能自动同步")
            if not self._enabled(only):
                message = "请先打开并保存" if spec["mode"] == "local" else "请先保存密钥"
                return self._result(ok=False, error=message)
        wanted = [spec for spec in CATALOG if spec["mode"] != "manual" and (only is None or spec["id"] == only)]
        outcomes = []
        failures: dict[str, str] = {}

        claude_ids = [
            spec["id"]
            for spec in wanted
            if spec["id"] in {"anthropic", "claude_code"} and self._enabled(spec["id"])
        ]
        claude_parts = []
        claude_errors = []
        for pid in claude_ids:
            try:
                claude_parts.append(self._fetch(pid))
            except SyncError as exc:
                claude_errors.append((pid, str(exc)))
        if claude_ids:
            if claude_errors:
                joined = "；".join(text for _, text in claude_errors)
                if claude_parts:
                    joined += "。另一来源已拿到数据，但为避免互相覆盖，Claude 列未改"
                failed_ids = {pid for pid, _ in claude_errors}
                for pid in claude_ids:
                    own = next((text for item, text in claude_errors if item == pid), "")
                    failures[pid] = own or joined
                if claude_parts and not all(pid in failed_ids for pid in claude_ids):
                    for pid in claude_ids:
                        if pid not in failed_ids:
                            failures[pid] = joined
            elif claude_parts:
                total = sum(part["tokens"] for part in claude_parts)
                bits = [part["detail"] for part in claude_parts]
                outcomes.append(
                    {
                        "ids": claude_ids,
                        "platform": "claude",
                        "tokens": total,
                        "write": True,
                        "detail": f"今日 {total} token（{' + '.join(bits)}）",
                        "balance": None,
                        "balance_text": "",
                    }
                )

        for spec in wanted:
            if spec["platform"] == "claude":
                continue
            if not self._enabled(spec["id"]):
                continue
            try:
                fetched = self._fetch(spec["id"])
            except SyncError as exc:
                failures[spec["id"]] = str(exc)
                continue
            if spec["id"] == "cursor_login" and self._enabled("cursor"):
                fetched = dict(fetched)
                fetched["write"] = False
                fetched.pop("days", None)
                fetched.pop("models", None)
                note = str(fetched.get("period_note") or "")
                fetched["balance_text"] = "柱子以团队按天 token 为准。" + note
                quota_text = " · ".join(
                    str(item.get("text") or "")
                    for item in (fetched.get("quotas") or [])
                    if isinstance(item, dict) and item.get("text")
                )
                fetched["detail"] = "柱子以团队按天 token 为准。" + note
                if quota_text:
                    fetched["detail"] += " · " + quota_text
            outcomes.append(
                {
                    "ids": [spec["id"]],
                    "platform": spec["platform"],
                    "tokens": fetched["tokens"],
                    "days": fetched.get("days"),
                    "write": fetched["write"],
                    "detail": fetched["detail"],
                    "balance": fetched.get("balance"),
                    "balance_text": fetched.get("balance_text") or "",
                    "quota": fetched.get("quota"),
                    "quotas": fetched.get("quotas"),
                    "projects": fetched.get("projects"),
                    "ensure": fetched.get("ensure"),
                    "models": fetched.get("models"),
                }
            )

        updates = []
        ensure = []
        realized = False
        for outcome in outcomes:
            realized = True
            if outcome.get("ensure"):
                ensure.append(outcome["ensure"])
            if outcome["write"]:
                if isinstance(outcome.get("days"), dict):
                    row = {"platform": outcome["platform"], "days": outcome["days"]}
                    if isinstance(outcome.get("models"), dict):
                        row["models"] = outcome["models"]
                    updates.append(row)
                else:
                    updates.append({"platform": outcome["platform"], "tokens": outcome["tokens"]})
        if realized or updates or ensure:
            saved = self.store.apply_auto_updates(updates, realized=realized, ensure=ensure)
        else:
            saved = {"ok": True, "today": self.store.get_today(), "history": self.store.get_history(7)}

        if saved.get("ok") is False:
            message = saved.get("error") or "保存失败"
            for outcome in outcomes:
                for pid in outcome["ids"]:
                    failures.setdefault(pid, message)
        else:
            for outcome in outcomes:
                for pid in outcome["ids"]:
                    self.accounts.update_status(
                        pid,
                        ok=True,
                        detail=outcome["detail"],
                        balance=outcome.get("balance"),
                        balance_text=outcome.get("balance_text") or "",
                        quota=outcome.get("quota"),
                        quotas=outcome.get("quotas"),
                        projects=outcome.get("projects"),
                    )
        for pid, message in failures.items():
            self.accounts.update_status(pid, ok=False, error=message)

        result = self._result(ok=True)
        if only and only in failures and not any(only in outcome["ids"] for outcome in outcomes):
            result["ok"] = False
            result["error"] = failures[only]
        elif saved.get("ok") is False:
            result["ok"] = False
            result["error"] = saved.get("error") or "保存失败"
        if saved.get("today"):
            result["today"] = self.attach(saved["today"])
            result["accounts"] = result["today"].get("accounts") or []
            if saved.get("history"):
                result["history"] = saved["history"]
        self._today_ready.set()
        return result

    def _result(self, *, ok: bool, error: str = "") -> dict:
        today = self.store.get_today()
        self.attach(today)
        payload = {"ok": ok, "today": today, "history": self.store.get_history(7), "accounts": today.get("accounts") or []}
        if error:
            payload["error"] = error
        return payload

    def _enabled(self, pid: str) -> bool:
        secret = self.accounts.secret(pid)
        spec = self._spec(pid)
        if spec["mode"] == "local":
            return bool(isinstance(secret, dict) and secret.get("enabled"))
        return bool(secret)

    def _spec(self, provider) -> dict:
        text = str(provider or "").strip()
        for spec in CATALOG:
            if spec["id"] == text:
                return spec
        raise SyncError("没有这个账号")

    def _fetch(self, pid: str) -> dict:
        secret = self.accounts.secret(pid)
        if pid == "openai":
            tokens = self._openai_tokens(str(secret))
            return {"tokens": tokens, "write": True, "detail": f"API {tokens}", "ensure": EXTRA_PLATFORMS["openai"]}
        if pid == "anthropic":
            tokens = self._anthropic_tokens(str(secret))
            return {"tokens": tokens, "write": True, "detail": f"API {tokens}"}
        if pid == "claude_code":
            tokens = read_claude_code(self.claude_root, date.today())
            return {"tokens": tokens, "write": True, "detail": f"本机日志 {tokens}"}
        if pid == "openrouter":
            return self._openrouter(str(secret))
        if pid == "cursor":
            return self._cursor(str(secret))
        if pid == "cursor_login":
            return self._cursor_login()
        if pid == "deepseek_harness":
            root = self.harness_root or harness_sessions_root()
            days = read_harness_days(root)
            today = days.get(local_today(), 0)
            return {
                "tokens": today,
                "days": days,
                "write": True,
                "detail": f"本机日志 今日 {today}",
                "ensure": EXTRA_PLATFORMS["dsh"],
            }
        if pid == "deepseek":
            text, short = self._get_balance("https://api.deepseek.com/user/balance", str(secret), deepseek_balance)
            return {"tokens": 0, "write": False, "detail": text, "balance": short, "balance_text": text}
        if pid == "kimi":
            text, short = self._get_balance("https://api.moonshot.cn/v1/users/me/balance", str(secret), kimi_balance)
            return {"tokens": 0, "write": False, "detail": text, "balance": short, "balance_text": text}
        if pid == "doubao":
            tokens = self._doubao_tokens(secret if isinstance(secret, dict) else {})
            return {"tokens": tokens, "write": True, "detail": f"方舟 {tokens}"}
        raise SyncError("这个平台不能自动同步")

    def _request(self, method: str, url: str, headers: dict, body: bytes | None, secrets) -> dict:
        status, raw = self.exchange(method, url, headers, body, TIMEOUT)
        return decode_json(status, raw, secrets)

    def _paged(self, url: str, headers: dict, secrets, parse) -> int:
        total = 0
        page = ""
        for _ in range(6):
            joiner = "&" if "?" in url else "?"
            target = url if not page else f"{url}{joiner}page={quote(page, safe='')}"
            payload = self._request("GET", target, headers, None, secrets)
            count, page = parse(payload)
            total += count
            if not page:
                break
        else:
            raise SyncError("用量分页太多，没有写回，避免只记到一部分")
        return total

    def _openai_tokens(self, secret: str) -> int:
        start, end = local_bounds()
        headers = {"Authorization": f"Bearer {secret}", "User-Agent": "AITokenFloat/1.0"}
        total = 0
        for path in ("completions", "embeddings"):
            url = (
                f"https://api.openai.com/v1/organization/usage/{path}"
                f"?start_time={int(start.timestamp())}&end_time={int(end.timestamp())}&bucket_width=1h&limit=24"
            )
            total += self._paged(url, headers, [secret], openai_page_tokens)
        return total

    def _anthropic_tokens(self, secret: str) -> int:
        start, end = local_bounds()
        headers = {
            "x-api-key": secret,
            "anthropic-version": "2023-06-01",
            "User-Agent": "AITokenFloat/1.0",
        }
        start_text = quote(start.isoformat(timespec="seconds"), safe="")
        end_text = quote(end.isoformat(timespec="seconds"), safe="")
        url = (
            "https://api.anthropic.com/v1/organizations/usage_report/messages"
            f"?starting_at={start_text}&ending_at={end_text}&bucket_width=1h&limit=24"
        )
        return self._paged(url, headers, [secret], lambda payload: anthropic_page_tokens(payload, start, end))

    def _openrouter(self, secret: str) -> dict:
        headers = {"Authorization": f"Bearer {secret}", "User-Agent": "AITokenFloat/1.0"}
        today = local_today()
        utc_day = datetime.now(timezone.utc).date().isoformat()
        activity_error = ""
        tokens = None
        if utc_day != today:
            activity_error = "OpenRouter 按 UTC 日统计，和本机今天不是同一天，未改 token"
        else:
            try:
                payload = self._request(
                    "GET",
                    f"https://openrouter.ai/api/v1/activity?date={today}",
                    headers,
                    None,
                    [secret],
                )
                tokens = openrouter_today_tokens(payload, today)
            except SyncError as exc:
                activity_error = str(exc)
        balance = None
        balance_text = ""
        credit_error = ""
        try:
            payload = self._request("GET", "https://openrouter.ai/api/v1/credits", headers, None, [secret])
            balance_text, balance = openrouter_credit_text(payload)
        except SyncError as exc:
            credit_error = str(exc)
        if tokens is None and not balance_text:
            raise SyncError(activity_error or credit_error or "没有拿到用量")
        if tokens is None:
            detail = activity_error or "今天没有活动记录，未改 token"
            if balance_text:
                detail = f"{detail}。{balance_text}"
            return {
                "tokens": 0,
                "write": False,
                "detail": detail,
                "balance": balance,
                "balance_text": balance_text,
                "ensure": EXTRA_PLATFORMS["openrouter"],
            }
        detail = f"活动 {tokens}"
        if balance_text:
            detail = f"{detail} · {balance_text}"
        if credit_error:
            detail = f"{detail}。额度未更新：{credit_error}"
        return {
            "tokens": tokens,
            "write": True,
            "detail": detail,
            "balance": balance,
            "balance_text": balance_text,
            "ensure": EXTRA_PLATFORMS["openrouter"],
        }

    def _cursor_headers(self, secret: str) -> dict:
        token = base64.b64encode(f"{secret}:".encode("utf-8")).decode("ascii")
        return {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "User-Agent": "AITokenFloat/1.0",
        }

    def _cursor(self, secret: str) -> dict:
        days = recent_days()
        start, _ = local_bounds(date.fromisoformat(days[0]))
        _, end = local_bounds(date.fromisoformat(days[-1]))
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000) - 1
        headers = self._cursor_headers(secret)
        events = []
        page = 1
        while page <= 12:
            body = json.dumps(
                {"startDate": start_ms, "endDate": end_ms, "page": page, "pageSize": 1000},
                separators=(",", ":"),
            ).encode("utf-8")
            payload = self._request(
                "POST",
                "https://api.cursor.com/teams/filtered-usage-events",
                headers,
                body,
                [secret],
            )
            batch = payload.get("usageEvents")
            if not isinstance(batch, list):
                raise SyncError("返回里没有用量事件")
            events.extend(batch)
            pagination = payload.get("pagination") if isinstance(payload.get("pagination"), dict) else {}
            has_next = pagination.get("hasNextPage")
            if has_next and batch:
                page += 1
                continue
            if has_next is None and len(batch) >= 1000:
                raise SyncError("用量没有分页信息，没有写回，避免只记到一部分")
            break
        else:
            raise SyncError("这几天的事件太多，没有写回，避免只记到一部分")
        found, included, on_demand, model_found = cursor_events_by_day(events, start_ms, end_ms)
        filled = fill_days(found, days)
        models = fill_model_days(model_found, days)
        today = filled.get(local_today(), 0)
        quota = None
        spend_error = ""
        try:
            quota = cursor_spend_quota(self._cursor_spend_members(secret, headers))
        except SyncError as exc:
            spend_error = str(exc)
        detail = f"今日 {today} token"
        if included or on_demand:
            detail += f" · 近7天套餐内请求 {included:.1f} · 按需请求 {on_demand:.1f}"
        if quota:
            detail += f" · {quota['text']}"
        if spend_error:
            detail += f"。花费未更新：{spend_error}"
        balance = None
        balance_text = ""
        if quota:
            balance = _quota_short(quota)
            balance_text = quota["text"]
        return {
            "tokens": today,
            "days": filled,
            "models": models,
            "write": True,
            "detail": detail,
            "balance": balance,
            "balance_text": balance_text,
            "quota": quota,
        }

    def _cursor_spend_members(self, secret: str, headers: dict) -> list:
        members = []
        page = 1
        total_pages = 1
        while page <= total_pages:
            if page > 20:
                raise SyncError("花费分页太多，额度未更新")
            body = json.dumps({"page": page, "pageSize": 100}, separators=(",", ":")).encode("utf-8")
            payload = self._request(
                "POST",
                "https://api.cursor.com/teams/spend",
                headers,
                body,
                [secret],
            )
            batch = payload.get("teamMemberSpend")
            if not isinstance(batch, list):
                raise SyncError("返回里没有花费")
            members.extend(batch)
            reported = payload.get("totalPages")
            if reported is None and len(batch) >= 100:
                raise SyncError("花费没有分页信息，额度未更新")
            try:
                total_pages = int(reported or 1)
            except (TypeError, ValueError):
                raise SyncError("花费分页无法识别，额度未更新")
            total_pages = max(1, total_pages)
            page += 1
        return members

    def _cursor_state_path(self) -> Path:
        if self.cursor_state is not None:
            return self.cursor_state
        return cursor_state_path()

    def _cursor_user_headers(self, token: str) -> dict:
        version, commit = cursor_client_stamp()
        headers = {
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-cursor-client-type": "ide",
            "x-cursor-client-version": version,
            "User-Agent": f"Cursor/{version}",
        }
        if commit:
            headers["x-cursor-client-commit"] = commit
        machine, mac = cursor_machine_ids()
        if machine:
            headers["x-cursor-checksum"] = cursor_checksum(machine, mac)
        return headers

    def _cursor_user_call(self, token: str, method: str, payload: dict) -> dict:
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        status, raw = self.exchange(
            "POST",
            "https://api2.cursor.sh/aiserver.v1.DashboardService/" + method,
            self._cursor_user_headers(token),
            body,
            TIMEOUT,
        )
        return decode_cursor_user(status, raw)

    def _cursor_user_events(self, token: str, start_ms: int, end_ms: int, page_limit: int = 12):
        events = []
        page = 1
        total = None
        while page <= page_limit:
            payload = self._cursor_user_call(
                token,
                "GetFilteredUsageEvents",
                {
                    "startDate": str(start_ms),
                    "endDate": str(end_ms),
                    "page": page,
                    "pageSize": 100,
                },
            )
            batch = cursor_event_batch(payload)
            if batch is None:
                raise SyncError("返回里没有按天明细，没有改柱子")
            events.extend(batch)
            reported = payload.get("totalUsageEventsCount", payload.get("total_usage_events_count"))
            if reported is not None:
                try:
                    total = int(reported)
                except (TypeError, ValueError):
                    total = None
            if not batch:
                break
            if total is not None and len(events) >= total:
                break
            if total is None and len(batch) < 100:
                break
            page += 1
        else:
            return events, False
        if total is not None and len(events) < total:
            return events, False
        return events, True

    def _refresh_cursor_access(self, refresh: str) -> str:
        body = json.dumps(
            {
                "grant_type": "refresh_token",
                "client_id": CURSOR_AUTH_CLIENT_ID,
                "refresh_token": refresh,
            },
            separators=(",", ":"),
        ).encode("utf-8")
        status, raw = self.exchange(
            "POST",
            "https://api2.cursor.sh/oauth/token",
            {
                "Content-Type": "application/json",
                "x-cursor-client-type": "ide",
                "User-Agent": "AITokenFloat/1.0",
            },
            body,
            TIMEOUT,
        )
        if status >= 400:
            raise SyncError(f"用 refresh token 调 /oauth/token 被拒绝（HTTP {status}），没有把新 token 写入磁盘")
        try:
            payload = json.loads((raw or b"").decode("utf-8", "replace") or "{}")
        except json.JSONDecodeError as exc:
            raise SyncError("刷新登录态的返回不是 JSON，没有把新 token 写入磁盘") from exc
        if not isinstance(payload, dict) or payload.get("shouldLogout") is True:
            raise SyncError("刷新登录态被要求退出，没有把新 token 写入磁盘")
        access = _clean_token(payload.get("access_token") or payload.get("accessToken") or "")
        if len(access) < 20:
            raise SyncError("刷新登录态没有返回可用的 access token，没有落盘")
        return access

    def _cursor_session_period(self) -> tuple[str, dict]:
        """拿到可用的 access token，以及 GetCurrentPeriodUsage 的正文。"""
        token, refresh = read_cursor_session(self._cursor_state_path())
        refreshed = False
        meta = cursor_access_meta(token)
        if len(token) < 20:
            if len(refresh) < 20:
                raise SyncError("state.vscdb 里没有能用的 access token，也没有 refresh token")
            token = self._refresh_cursor_access(refresh)
            refreshed = True
            meta = cursor_access_meta(token)
        try:
            period = self._cursor_user_call(token, "GetCurrentPeriodUsage", {})
        except SyncError as exc:
            rejected = "拒绝" in str(exc) or "未授权" in str(exc)
            if refreshed or not rejected or len(refresh) < 20:
                if rejected and meta.get("jwt") and not meta.get("expired"):
                    raise SyncError(
                        "state.vscdb 的 access token 已解密且未过期，但 GetCurrentPeriodUsage 仍拒绝这份登录态。"
                        "请求已带上和 Cursor 相同的 x-cursor-checksum"
                    ) from exc
                raise
            token = self._refresh_cursor_access(refresh)
            period = self._cursor_user_call(token, "GetCurrentPeriodUsage", {})
        if not isinstance(period, dict):
            period = {}
        return token, period

    def _publish_cursor_today(self, token: str) -> bool:
        """只拉今天的事件并立刻落盘，不等近 7 天和工程归类。"""
        if self._enabled("cursor"):
            return False
        today = local_today()
        start, end = local_bounds(date.fromisoformat(today))
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000) - 1
        events, complete = self._cursor_user_events(token, start_ms, end_ms, page_limit=20)
        if not complete:
            return False
        split = cursor_usage_split(events, {}, start_ms, end_ms)
        if not split["readable"]:
            return False
        models = (split.get("models") or {}).get(today) or {}
        saved = self.store.apply_auto_updates(
            [{"platform": "cursor", "days": {today: int(split["days"].get(today, 0))}, "models": {today: models}}],
            realized=True,
        )
        if saved.get("ok") is False:
            return False
        self._today_ready.set()
        return True

    def _cursor_login(self) -> dict:
        token, period = self._cursor_session_period()
        published_today = False
        if not self._today_ready.is_set():
            try:
                published_today = bool(self._publish_cursor_today(token))
            except SyncError:
                published_today = False
        quotas = cursor_model_pool_quotas(period)
        primary = quotas[0] if quotas else None

        days_list = recent_days()
        start, _ = local_bounds(date.fromisoformat(days_list[0]))
        _, end = local_bounds(date.fromisoformat(days_list[-1]))
        start_ms = int(start.timestamp() * 1000)
        end_ms = int(end.timestamp() * 1000) - 1
        write = False
        filled = None
        model_days = None
        projects = None
        today_tokens = 0
        day_error = ""
        try:
            events, complete = self._cursor_user_events(token, start_ms, end_ms)
            if not complete:
                day_error = "近 7 天事件太多，没有改柱子"
            else:
                split = cursor_usage_split(events, {}, start_ms, end_ms)
                if not split["readable"]:
                    day_error = "用量事件的时间无法对应到本地日期，没有改柱子"
                else:
                    filled = fill_days(split["days"], days_list)
                    model_days = fill_model_days(split.get("models") or {}, days_list)
                    today_tokens = filled.get(local_today(), 0)
                    write = True
                    projects = cursor_project_usage(
                        events,
                        cursor_conversation_index(self._cursor_state_path()),
                        start_ms,
                        end_ms,
                    )
        except SyncError as exc:
            day_error = str(exc)

        period_tokens = None
        period_error = ""
        try:
            period_tokens = cursor_aggregated_tokens(self._cursor_user_call(token, "GetAggregatedUsageEvents", {}))
        except SyncError as exc:
            period_error = str(exc)

        if not write and period_tokens is None and not quotas:
            raise SyncError(day_error or period_error or "没有拿到用量，已保留原来的数字")

        period_note = f"本账期 {period_tokens} token，不是今天" if period_tokens is not None else ""
        if write:
            balance_text = f"今日 {today_tokens} token（近 7 天）"
            if period_note:
                balance_text = f"{balance_text} · {period_note}"
        else:
            balance_text = period_note
        bits = []
        if write:
            bits.append(f"今日 {today_tokens} token（近 7 天）")
        if period_note:
            bits.append(period_note)
        bits.extend(item["text"] for item in quotas)
        if day_error and not write:
            bits.append("近 7 天没能整段写回，今天的用量已经记下" if published_today else day_error)
        if period_error:
            bits.append("本账期合计未更新")
        return {
            "tokens": today_tokens if write else 0,
            "days": filled if write else None,
            "models": model_days if write else None,
            "write": write,
            "detail": " · ".join(bit for bit in bits if bit) or "已同步",
            "balance": _quota_short(primary) if primary else "",
            "balance_text": balance_text,
            "quota": primary,
            "quotas": quotas,
            "projects": projects,
            "period_note": period_note,
        }

    def _cursor_team_window(self, secret: str, headers: dict, days: list[str]):
        start_ms, end_ms = chunk_bounds_ms(days)
        events = []
        page = 1
        while page <= 12:
            body = json.dumps(
                {"startDate": start_ms, "endDate": end_ms, "page": page, "pageSize": 1000},
                separators=(",", ":"),
            ).encode("utf-8")
            payload = self._request(
                "POST",
                "https://api.cursor.com/teams/filtered-usage-events",
                headers,
                body,
                [secret],
            )
            batch = payload.get("usageEvents")
            if not isinstance(batch, list):
                return None, None, "有一段返回里没有用量事件，这一段没有写入"
            events.extend(batch)
            pagination = payload.get("pagination") if isinstance(payload.get("pagination"), dict) else {}
            has_next = pagination.get("hasNextPage")
            if has_next and batch:
                page += 1
                continue
            if has_next is None and len(batch) >= 1000:
                return None, None, "有一段用量没有分页信息，这一段没有写入"
            break
        else:
            return None, None, "有一段事件太多，这一段没有写入"
        found, _included, _on_demand, model_found = cursor_events_by_day(events, start_ms, end_ms)
        return fill_days(found, days), fill_model_days(model_found, days), ""

    def _cursor_login_window(self, token: str, days: list[str]):
        start_ms, end_ms = chunk_bounds_ms(days)
        events, complete = self._cursor_user_events(token, start_ms, end_ms, page_limit=40)
        if not complete:
            return None, None, "有一段事件太多，这一段没有写入"
        split = cursor_usage_split(events, {}, start_ms, end_ms)
        if not split["readable"]:
            return None, None, "有一段用量时间对不上本地日期，这一段没有写入"
        return fill_days(split["days"], days), fill_model_days(split.get("models") or {}, days), ""

    def _month_view(self, note: str) -> dict:
        payload = self.store.get_history(MONTH_DAYS)
        payload["note"] = note
        payload["week"] = self.store.get_history(7)
        return payload

    def pull_month(self) -> dict:
        """补齐 Cursor 近 30 天。近 7 天总会重读；更早且已经记全的周不再请求。"""
        if not self._lock.acquire(blocking=False):
            return self._month_view("正在同步，先显示已经保存的记录")
        try:
            return self._pull_month_locked()
        finally:
            self._lock.release()

    def _pull_month_locked(self) -> dict:
        team = self._enabled("cursor")
        login = self._enabled("cursor_login")
        if not team and not login:
            return self._month_view("没有打开 Cursor 同步，显示的是本机已有记录")
        recent_cut = (date.today() - timedelta(days=6)).isoformat()
        notes: list[str] = []
        days_out: dict[str, int] = {}
        models_out: dict[str, dict[str, int]] = {}
        fetched_any = False
        try:
            if team:
                secret = str(self.accounts.secret("cursor"))
                headers = self._cursor_headers(secret)

                def fetch(days):
                    return self._cursor_team_window(secret, headers, days)
            else:
                token, _period = self._cursor_session_period()

                def fetch(days):
                    return self._cursor_login_window(token, days)

            for chunk in day_chunks(MONTH_DAYS, 7):
                if chunk[-1] < recent_cut and self.store.platform_days_known("cursor", chunk):
                    continue
                fetched_any = True
                filled, models, note = fetch(chunk)
                if note:
                    notes.append(note)
                    continue
                if filled:
                    days_out.update(filled)
                if models:
                    models_out.update(models)
        except SyncError as exc:
            notes.append(str(exc))
        except Exception:
            notes.append("读取近一个月时中断，已保留这次拿到的天数")
        if days_out:
            saved = self.store.apply_auto_updates(
                [{"platform": "cursor", "days": days_out, "models": models_out}],
                realized=True,
            )
            if saved.get("ok") is False:
                notes.append(saved.get("error") or "保存失败")
        elif fetched_any and not notes:
            notes.append("没有从 Cursor 拿到新的按天记录")
        unique = []
        for note in notes:
            if note and note not in unique:
                unique.append(note)
        return self._month_view("；".join(unique))

    def _get_balance(self, url: str, secret: str, parser):
        payload = self._request(
            "GET",
            url,
            {"Authorization": f"Bearer {secret}", "User-Agent": "AITokenFloat/1.0"},
            None,
            [secret],
        )
        return parser(payload)

    def _doubao_tokens(self, secret: dict) -> int:
        ak = str(secret.get("ak") or "")
        sk = str(secret.get("sk") or "")
        if not ak or not sk:
            raise SyncError("请先保存 Access Key")
        day = datetime.now(BEIJING).date()
        if day.isoformat() != local_today():
            raise SyncError("方舟按北京时间统计，和本机今天不是同一天，未改 token")
        body_obj = {"StartTime": day.isoformat(), "EndTime": day.isoformat(), "QueryInterval": "Day"}
        body = json.dumps(body_obj, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        host = "ark.cn-beijing.volcengineapi.com"
        query = "Action=GetInferenceUsage&Version=2024-01-01"
        amzdate = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        authorization = volc_authorization(ak, sk, host, "cn-beijing", "ark", query, body, amzdate)
        payload = self._request(
            "POST",
            f"https://{host}/?{query}",
            {
                "Authorization": authorization,
                "Host": host,
                "Content-Type": "application/json",
                "X-Date": amzdate,
                "User-Agent": "AITokenFloat/1.0",
            },
            body,
            [ak, sk],
        )
        return doubao_tokens(payload, day.isoformat())


def _as_bool(value) -> bool:
    return value is True or value == 1 or str(value).lower() in {"1", "true", "yes", "on"}


def _quota_short(quota: dict) -> str:
    if quota.get("unit") == "pct":
        return f"{float(quota.get('used') or 0):.0f}%"
    used = float(quota.get("used") or 0)
    limit = quota.get("limit")
    if isinstance(limit, (int, float)) and not isinstance(limit, bool) and limit > 0:
        return f"${used:.0f}/${float(limit):.0f}"
    if used >= 100:
        return f"按需${used:.0f}"
    return f"按需${used:.2f}"


def _public_quota(raw):
    if not isinstance(raw, dict):
        return None
    try:
        used = float(raw.get("used"))
    except (TypeError, ValueError):
        return None
    if used < 0:
        used = 0.0
    limit = raw.get("limit")
    if limit is not None:
        try:
            limit = float(limit)
        except (TypeError, ValueError):
            limit = None
        if limit is not None and limit <= 0:
            limit = None
    pub = {"used": used, "limit": limit, "text": str(raw.get("text") or "")[:120]}
    if raw.get("unit") in ("usd", "pct"):
        pub["unit"] = raw["unit"]
    if raw.get("pool") in ("plan", "on_demand", "cursor_models", "other_models"):
        pub["pool"] = raw["pool"]
    return pub


def _public_projects(raw):
    if not isinstance(raw, list):
        return []
    found = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        name = _short_label(str(item.get("name") or ""), 22)
        if not name:
            continue
        try:
            tokens = int(item.get("tokens") or 0)
        except (TypeError, ValueError):
            tokens = 0
        if tokens < 0:
            tokens = 0
        direction = _short_label(str(item.get("direction") or ""), 20)
        found.append({"name": name, "direction": direction, "tokens": tokens})
    return found[:6]


def _public_quotas(raw):
    if not isinstance(raw, list):
        return []
    found = []
    for item in raw:
        pub = _public_quota(item)
        if pub:
            found.append(pub)
    return found
