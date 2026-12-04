"""本地 token 用量。数据文件默认是脚本旁边的 data/usage.json。"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_PATH = ROOT / "data" / "usage.json"
MAX_TOKENS = 100_000_000
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_COLOR = re.compile(r"#[0-9a-f]{6}")

DEFAULT_PLATFORMS = [
    {"id": "chatgpt", "name": "ChatGPT", "short": "GPT", "color": "#2dcca0"},
    {"id": "claude", "name": "Claude", "short": "Claude", "color": "#f0a06a"},
    {"id": "gemini", "name": "Gemini", "short": "Gem", "color": "#5eb0ff"},
    {"id": "cursor", "name": "Cursor", "short": "Cursor", "color": "#c084fc"},
    {"id": "deepseek", "name": "DeepSeek", "short": "DS", "color": "#6d7ef7"},
    {"id": "tongyi", "name": "通义", "short": "通义", "color": "#ff6ad5"},
    {"id": "kimi", "name": "Kimi", "short": "Kimi", "color": "#3ddecb"},
    {"id": "doubao", "name": "豆包", "short": "豆包", "color": "#ff6a3d"},
]

# 旧版本曾把这组数字写进第一次启动那天。它不是用量，不能再画成某一天。
SAMPLE_TODAY = {
    "chatgpt": 42800,
    "claude": 24600,
    "gemini": 13200,
    "cursor": 18400,
    "deepseek": 8600,
    "tongyi": 5400,
    "kimi": 7200,
    "doubao": 3100,
}

PALETTE = [
    "#2dcca0",
    "#f0a06a",
    "#5eb0ff",
    "#c084fc",
    "#6d7ef7",
    "#ff6ad5",
    "#3ddecb",
    "#ff6a3d",
    "#ffd166",
    "#7bdff2",
    "#c0f562",
    "#fb7185",
    "#38bdf8",
    "#f97316",
    "#a3e635",
    "#e879f9",
    "#22d3ee",
    "#facc15",
    "#34d399",
    "#818cf8",
]

_PRESET_SHORT = {
    "chatgpt": "GPT",
    "claude": "Claude",
    "gemini": "Gem",
    "cursor": "Cursor",
    "deepseek": "DS",
}


def local_today() -> str:
    return date.today().isoformat()


def default_platforms() -> list[dict]:
    return [dict(item) for item in DEFAULT_PLATFORMS]


def fresh_sample() -> dict:
    return {
        "version": 1,
        "sample": True,
        "platforms": default_platforms(),
        "usage": {},
        "sources": {},
        "models": {},
    }


def make_short(name: str) -> str:
    preset = _PRESET_SHORT.get(name.casefold())
    if preset:
        return preset
    if re.search(r"[\u4e00-\u9fff]", name):
        return name[:2] if len(name) > 3 else name
    compact = re.sub(r"\s+", "", name)
    return compact if len(compact) <= 6 else compact[:4]


def make_id(name: str, existing: set[str]) -> str:
    base = re.sub(r"\s+", "-", name.strip().casefold())
    base = re.sub(r"[^0-9a-z\-\u4e00-\u9fff]", "", base).strip("-") or "platform"
    base = base[:24]
    candidate = base
    number = 2
    while candidate in existing:
        suffix = f"-{number}"
        candidate = f"{base[: 24 - len(suffix)]}{suffix}"
        number += 1
    return candidate


def pick_color(used: set[str]) -> str:
    taken = {item.lower() for item in used}
    for color in PALETTE:
        if color.lower() not in taken:
            return color
    # 调色板用完后按序号错开色相，避免自定义平台挤成同一种颜色。
    import colorsys

    hue = (len(taken) * 47) % 360
    red, green, blue = colorsys.hls_to_rgb(hue / 360, 0.62, 0.75)
    return "#{:02x}{:02x}{:02x}".format(int(red * 255), int(green * 255), int(blue * 255))


def _clean_model_name(name) -> str:
    if not isinstance(name, str):
        return ""
    text = " ".join(name.split())
    text = "".join(ch for ch in text if ord(ch) >= 32)
    return text[:64]


def _coerce_token(value) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    if number < 0:
        return 0
    return min(number, MAX_TOKENS)


def _clean_name(name) -> str:
    if not isinstance(name, str):
        raise ValueError("请填写平台名称")
    text = name.strip()
    if not text:
        raise ValueError("请填写平台名称")
    if len(text) > 16:
        raise ValueError("名称请控制在 16 个字以内")
    if any(ord(ch) < 32 for ch in text):
        raise ValueError("名称里不能有特殊控制符")
    return text


def parse_amount(amount, *, allow_zero: bool) -> int:
    if isinstance(amount, bool) or amount is None:
        raise ValueError("请输入整数")
    if isinstance(amount, str):
        text = amount.strip().replace(",", "").replace("，", "").replace(" ", "")
        if not re.fullmatch(r"\d+", text):
            raise ValueError("请输入整数")
        value = int(text)
    elif isinstance(amount, float):
        if not amount.is_integer():
            raise ValueError("请输入整数")
        value = int(amount)
    elif isinstance(amount, int):
        value = amount
    else:
        raise ValueError("请输入整数")
    if value < 0:
        raise ValueError("数量不能为负")
    if value == 0 and not allow_zero:
        raise ValueError("追加数量要大于 0")
    if value > MAX_TOKENS:
        raise ValueError("数量太大")
    return value


def normalize(data) -> dict:
    if not isinstance(data, dict):
        raise ValueError("数据格式不正确")

    raw_platforms = data.get("platforms")
    platforms: list[dict] = []
    if isinstance(raw_platforms, list):
        seen: set[str] = set()
        for item in raw_platforms:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name or any(ord(ch) < 32 for ch in name):
                continue
            name = name[:16]
            pid = str(item.get("id") or "").strip() or make_id(name, seen)
            if pid in seen:
                continue
            seen.add(pid)
            color = str(item.get("color") or "").strip().lower()
            if not _COLOR.fullmatch(color):
                color = pick_color({row["color"] for row in platforms})
            short = str(item.get("short") or "").strip()[:8] or make_short(name)
            platforms.append({"id": pid, "name": name, "short": short, "color": color})
    elif raw_platforms is None:
        platforms = default_platforms()
    else:
        raise ValueError("数据格式不正确")

    usage: dict[str, dict[str, int]] = {}
    raw_usage = data.get("usage", {})
    if raw_usage is None:
        raw_usage = {}
    if not isinstance(raw_usage, dict):
        raise ValueError("数据格式不正确")
    for day, bucket in raw_usage.items():
        if not _DAY.fullmatch(str(day)) or not isinstance(bucket, dict):
            continue
        clean: dict[str, int] = {}
        for key, value in bucket.items():
            number = _coerce_token(value)
            if number:
                clean[str(key)] = number
        if clean:
            usage[str(day)] = clean

    sources: dict[str, dict[str, str]] = {}
    raw_sources = data.get("sources") or {}
    if isinstance(raw_sources, dict):
        for day, bucket in raw_sources.items():
            if not _DAY.fullmatch(str(day)) or not isinstance(bucket, dict):
                continue
            kept: dict[str, str] = {}
            for key, value in bucket.items():
                if value in ("auto", "manual"):
                    kept[str(key)] = value
            if kept:
                sources[str(day)] = kept

    models: dict[str, dict[str, dict[str, int]]] = {}
    raw_models = data.get("models") or {}
    if isinstance(raw_models, dict):
        for day, by_platform in raw_models.items():
            if not _DAY.fullmatch(str(day)) or not isinstance(by_platform, dict):
                continue
            kept_platforms: dict[str, dict[str, int]] = {}
            for pid, bucket in by_platform.items():
                if not isinstance(bucket, dict):
                    continue
                kept_models: dict[str, int] = {}
                for name, value in bucket.items():
                    title = _clean_model_name(name)
                    number = _coerce_token(value)
                    if title and number:
                        kept_models[title] = kept_models.get(title, 0) + number
                if kept_models:
                    kept_platforms[str(pid)] = kept_models
            if kept_platforms:
                models[str(day)] = kept_platforms

    return {
        "version": 1,
        "sample": bool(data.get("sample", False)),
        "platforms": platforms,
        "usage": usage,
        "sources": sources,
        "models": models,
    }


def find_platform(platforms: list[dict], key) -> dict | None:
    if key is None:
        return None
    text = str(key).strip()
    if not text:
        return None
    folded = text.casefold()
    for item in platforms:
        if text in (item["id"], item["name"], item["short"]):
            return item
    for item in platforms:
        if folded in (item["id"].casefold(), item["name"].casefold(), item["short"].casefold()):
            return item
    return None


class Store:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DEFAULT_PATH
        self._lock = threading.RLock()
        self.data: dict = fresh_sample()
        self.load()

    def load(self) -> None:
        with self._lock:
            if not self.path.exists():
                self.data = fresh_sample()
                self._write_unlocked()
                return
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8-sig"))
                self.data = normalize(raw)
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
                self._quarantine_unlocked()
                self.data = fresh_sample()
                try:
                    self._write_unlocked()
                except OSError:
                    pass
            else:
                if self._strip_sample_usage():
                    try:
                        self._write_unlocked()
                    except OSError:
                        pass

    def get_today(self) -> dict:
        with self._lock:
            return {"ok": True, **self._today_payload()}

    def get_history(self, days: int = 7) -> dict:
        with self._lock:
            return {"ok": True, **self._history_payload(days)}

    def platform_days_known(self, pid: str, days: list[str]) -> bool:
        """这些日期是否都已经有该平台的用量或同步标记。"""
        with self._lock:
            usage = self._shown_usage()
            sources = self.data.get("sources") or {}
            sample = bool(self.data.get("sample"))
            for day in days:
                bucket = usage.get(day) or {}
                if int(bucket.get(pid) or 0) > 0:
                    continue
                origin = sources.get(day) if isinstance(sources.get(day), dict) else {}
                if not sample and origin.get(pid) in ("auto", "manual"):
                    continue
                return False
            return True

    def add_tokens(self, platform, amount) -> dict:
        with self._lock:
            try:
                target = self._require_platform(platform)
                value = parse_amount(amount, allow_zero=False)
            except ValueError as exc:
                return self._err(str(exc))
            self._consume_sample()
            today = local_today()
            bucket = dict(self.data["usage"].get(today, {}))
            bucket[target["id"]] = _coerce_token(bucket.get(target["id"], 0) + value)
            self._put_day(today, bucket)
            self._mark_source(target["id"], "manual")
            self._set_platform_models(today, target["id"], {})
            return self._commit()

    def set_tokens(self, platform, amount) -> dict:
        with self._lock:
            try:
                target = self._require_platform(platform)
                value = parse_amount(amount, allow_zero=True)
            except ValueError as exc:
                return self._err(str(exc))
            self._consume_sample()
            today = local_today()
            bucket = dict(self.data["usage"].get(today, {}))
            bucket[target["id"]] = value
            self._put_day(today, bucket)
            self._mark_source(target["id"], "manual")
            self._set_platform_models(today, target["id"], {})
            return self._commit()

    def add_platform(self, name) -> dict:
        with self._lock:
            try:
                title = _clean_name(name)
            except ValueError as exc:
                return self._err(str(exc))
            if find_platform(self.data["platforms"], title):
                return self._err("已有同名平台")
            existing = {item["id"] for item in self.data["platforms"]}
            created = {
                "id": make_id(title, existing),
                "name": title,
                "short": make_short(title),
                "color": pick_color({item["color"] for item in self.data["platforms"]}),
            }
            self.data["platforms"].append(created)
            saved = self._commit()
            if saved.get("ok"):
                saved["platform"] = dict(created)
            return saved

    def remove_platform(self, name) -> dict:
        with self._lock:
            target = find_platform(self.data["platforms"], name)
            if target is None:
                return self._err("平台不存在")
            self.data["platforms"] = [
                item for item in self.data["platforms"] if item["id"] != target["id"]
            ]
            for day, bucket in list(self.data["usage"].items()):
                bucket.pop(target["id"], None)
                if not bucket:
                    self.data["usage"].pop(day, None)
            for day, bucket in list(self.data.get("sources", {}).items()):
                if isinstance(bucket, dict):
                    bucket.pop(target["id"], None)
                if not bucket:
                    self.data["sources"].pop(day, None)
            models = self.data.get("models")
            if isinstance(models, dict):
                for day, bucket in list(models.items()):
                    if isinstance(bucket, dict):
                        bucket.pop(target["id"], None)
                    if not bucket:
                        models.pop(day, None)
            return self._commit()

    def _require_platform(self, key) -> dict:
        target = find_platform(self.data["platforms"], key)
        if target is None:
            raise ValueError("请选择平台" if not str(key or "").strip() else "平台不存在")
        return target

    def _consume_sample(self) -> None:
        if not self.data.get("sample"):
            return
        self._strip_sample_usage()
        self.data["sample"] = False

    def _strip_sample_usage(self) -> bool:
        """示例还在时，没有手记标记的日期都是假用量，不能留在某一天上。"""
        if not self.data.get("sample"):
            return False
        if self.data.get("models"):
            self.data["models"] = {}
            changed = True
        else:
            changed = False
        sources = self.data.get("sources") or {}
        for day in list(self.data.get("usage") or {}):
            bucket = dict(self.data["usage"].get(day) or {})
            origin = sources.get(day) if isinstance(sources.get(day), dict) else {}
            kept = {key: value for key, value in bucket.items() if origin.get(key) == "manual"}
            if kept == bucket and bucket:
                continue
            changed = True
            if kept:
                self.data["usage"][day] = kept
            else:
                self.data["usage"].pop(day, None)
            if isinstance(self.data.get("sources"), dict):
                day_sources = dict(self.data["sources"].get(day) or {})
                day_sources = {key: value for key, value in day_sources.items() if key in kept}
                if day_sources:
                    self.data["sources"][day] = day_sources
                else:
                    self.data["sources"].pop(day, None)
        return changed

    def _shown_usage(self) -> dict:
        usage = self.data.get("usage") or {}
        if not self.data.get("sample"):
            return usage
        sources = self.data.get("sources") or {}
        shown = {}
        for day, bucket in usage.items():
            origin = sources.get(day) if isinstance(sources.get(day), dict) else {}
            kept = {key: value for key, value in bucket.items() if origin.get(key) == "manual" and value}
            if kept:
                shown[day] = kept
        return shown

    def ensure_platform(self, pid: str, name: str, short: str, color: str) -> dict:
        with self._lock:
            created = self._ensure_unlocked(pid, name, short, color)
            if not created:
                return {
                    "ok": True,
                    "created": False,
                    "today": self._today_payload(),
                    "history": self._history_payload(7),
                }
            saved = self._commit()
            saved["created"] = True
            return saved

    def apply_auto_updates(self, updates, *, realized: bool, ensure=None) -> dict:
        """把自动同步的 token 写进去。失败的调用方不要传 updates。"""
        with self._lock:
            today_rows = []
            day_rows = []
            for item in updates or []:
                pid = str(item["platform"])
                days = item.get("days")
                model_days = item.get("models") if isinstance(item.get("models"), dict) else None
                if isinstance(days, dict):
                    for day, raw in days.items():
                        text = str(day)
                        if not _DAY.fullmatch(text):
                            raise ValueError("日期不正确")
                        raw_models = None
                        if model_days is not None:
                            bucket = model_days.get(text)
                            raw_models = bucket if isinstance(bucket, dict) else {}
                        day_rows.append((pid, text, parse_amount(raw, allow_zero=True), raw_models))
                else:
                    today_rows.append((pid, parse_amount(item["tokens"], allow_zero=True)))
            changed = False
            for spec in ensure or []:
                if self._ensure_unlocked(spec["id"], spec["name"], spec["short"], spec["color"]):
                    changed = True
            if realized and self.data.get("sample"):
                self._consume_sample()
                changed = True
            grouped: dict[str, list] = {}
            for pid, day, value, models in day_rows:
                grouped.setdefault(day, []).append((pid, value, models))
            if today_rows:
                grouped.setdefault(local_today(), []).extend(
                    (pid, value, None) for pid, value in today_rows
                )
            for day, rows in grouped.items():
                if self._apply_auto_day(day, rows):
                    changed = True
            if not changed:
                return {
                    "ok": True,
                    "today": self._today_payload(),
                    "history": self._history_payload(7),
                }
            return self._commit()

    def _apply_auto_day(self, day: str, rows) -> bool:
        bucket = dict(self.data["usage"].get(day, {}))
        day_sources = dict(self.data.setdefault("sources", {}).get(day, {}))
        known = {item["id"] for item in self.data["platforms"]}
        wrote = False
        model_writes = []
        for pid, value, models in rows:
            if pid not in known:
                continue
            if value:
                bucket[pid] = value
            else:
                bucket.pop(pid, None)
            day_sources[pid] = "auto"
            wrote = True
            if models is not None:
                model_writes.append((pid, models))
        if not wrote:
            return False
        self._put_day(day, bucket)
        if day_sources:
            self.data["sources"][day] = day_sources
        else:
            self.data.setdefault("sources", {}).pop(day, None)
        for pid, models in model_writes:
            self._set_platform_models(day, pid, models)
        return True

    def _set_platform_models(self, day: str, pid: str, models) -> None:
        tree = self.data.setdefault("models", {})
        if not isinstance(tree, dict):
            tree = {}
            self.data["models"] = tree
        bucket = dict(tree.get(day) or {}) if isinstance(tree.get(day), dict) else {}
        kept: dict[str, int] = {}
        if isinstance(models, dict):
            for name, value in models.items():
                title = _clean_model_name(name)
                number = _coerce_token(value)
                if title and number:
                    kept[title] = kept.get(title, 0) + number
        if kept:
            bucket[pid] = kept
        else:
            bucket.pop(pid, None)
        if bucket:
            tree[day] = bucket
        else:
            tree.pop(day, None)

    def _ensure_unlocked(self, pid: str, name: str, short: str, color: str) -> bool:
        if any(item["id"] == pid for item in self.data["platforms"]):
            return False
        picked = color if _COLOR.fullmatch(color or "") else pick_color(
            {item["color"] for item in self.data["platforms"]}
        )
        self.data["platforms"].append(
            {
                "id": pid,
                "name": name[:16],
                "short": (short or make_short(name))[:8],
                "color": picked,
            }
        )
        return True

    def _mark_source(self, pid: str, kind: str) -> None:
        today = local_today()
        sources = self.data.setdefault("sources", {})
        day = dict(sources.get(today, {}))
        day[pid] = kind
        sources[today] = day

    def _put_day(self, day: str, bucket: dict) -> None:
        clean = {key: _coerce_token(value) for key, value in bucket.items()}
        clean = {key: value for key, value in clean.items() if value}
        if clean:
            self.data["usage"][day] = clean
        else:
            self.data["usage"].pop(day, None)

    def _today_payload(self) -> dict:
        today = local_today()
        bucket = self._shown_usage().get(today, {})
        origins = self.data.get("sources", {}).get(today, {})
        platforms = []
        total = 0
        for item in self.data["platforms"]:
            tokens = int(bucket.get(item["id"], 0) or 0)
            total += tokens
            platforms.append({**item, "tokens": tokens, "source": origins.get(item["id"], "")})
        return {
            "date": today,
            "sample": bool(self.data.get("sample")),
            "total": total,
            "platforms": platforms,
        }

    def _history_payload(self, days) -> dict:
        try:
            count = int(days)
        except (TypeError, ValueError):
            count = 7
        count = max(1, min(30, count))
        today = date.today()
        ids = [item["id"] for item in self.data["platforms"]]
        rows = []
        start = today - timedelta(days=count - 1)
        for offset in range(count):
            day = (start + timedelta(days=offset)).isoformat()
            bucket = self._shown_usage().get(day, {})
            tokens = {pid: int(bucket.get(pid, 0) or 0) for pid in ids}
            origins = self.data.get("sources", {}).get(day, {})
            if not isinstance(origins, dict):
                origins = {}
            sample = bool(self.data.get("sample"))
            known = [
                pid
                for pid in ids
                if int(bucket.get(pid, 0) or 0) > 0
                or (not sample and origins.get(pid) in ("auto", "manual"))
            ]
            row = {"date": day, "total": sum(tokens.values()), "tokens": tokens, "known": known}
            if not self.data.get("sample"):
                day_models = (self.data.get("models") or {}).get(day) if isinstance(self.data.get("models"), dict) else None
                models_out = {}
                if isinstance(day_models, dict):
                    for pid in ids:
                        raw = day_models.get(pid)
                        if not isinstance(raw, dict):
                            continue
                        kept = {
                            name: int(value)
                            for name, value in raw.items()
                            if _coerce_token(value)
                        }
                        if kept:
                            models_out[pid] = kept
                if models_out:
                    row["models"] = models_out
            rows.append(row)
        return {"today": today.isoformat(), "days": rows}

    def _ordered_bucket(self, bucket: dict) -> dict:
        ordered: dict[str, int] = {}
        for item in self.data["platforms"]:
            value = _coerce_token(bucket.get(item["id"], 0))
            if value:
                ordered[item["id"]] = value
        for key, value in bucket.items():
            number = _coerce_token(value)
            if number and key not in ordered:
                ordered[str(key)] = number
        return ordered

    def _commit(self) -> dict:
        try:
            self._write_unlocked()
        except OSError as exc:
            try:
                self.load()
            except OSError:
                pass
            return self._err(f"保存失败：{exc}")
        return {
            "ok": True,
            "today": self._today_payload(),
            "history": self._history_payload(7),
        }

    def _err(self, message: str) -> dict:
        return {"ok": False, "error": message}

    def _write_unlocked(self) -> None:
        self.data["usage"] = {
            day: self._ordered_bucket(self.data["usage"][day])
            for day in sorted(self.data["usage"])
        }
        raw_sources = self.data.get("sources") or {}
        clean_sources: dict[str, dict[str, str]] = {}
        if isinstance(raw_sources, dict):
            for day in sorted(raw_sources):
                bucket = raw_sources[day]
                if not _DAY.fullmatch(str(day)) or not isinstance(bucket, dict):
                    continue
                kept = {str(key): value for key, value in bucket.items() if value in ("auto", "manual")}
                if kept:
                    clean_sources[str(day)] = kept
        self.data["sources"] = clean_sources
        self._clean_models_unlocked()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.data, ensure_ascii=False, indent=2) + "\n"
        tmp = self.path.with_suffix(".json.tmp")
        try:
            tmp.write_text(payload, encoding="utf-8")
            os.replace(tmp, self.path)
        except Exception:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
            raise

    def _clean_models_unlocked(self) -> None:
        raw = self.data.get("models") or {}
        clean: dict[str, dict[str, dict[str, int]]] = {}
        if isinstance(raw, dict):
            for day in sorted(raw):
                by_platform = raw[day]
                if not _DAY.fullmatch(str(day)) or not isinstance(by_platform, dict):
                    continue
                platforms: dict[str, dict[str, int]] = {}
                for pid, bucket in by_platform.items():
                    if not isinstance(bucket, dict):
                        continue
                    kept: dict[str, int] = {}
                    for name, value in bucket.items():
                        title = _clean_model_name(name)
                        number = _coerce_token(value)
                        if title and number:
                            kept[title] = kept.get(title, 0) + number
                    if kept:
                        platforms[str(pid)] = dict(sorted(kept.items(), key=lambda item: (-item[1], item[0])))
                if platforms:
                    clean[str(day)] = platforms
        self.data["models"] = clean

    def _quarantine_unlocked(self) -> None:
        if not self.path.exists():
            return
        dest = self.path.with_name("usage.corrupt.json")
        try:
            os.replace(self.path, dest)
        except OSError:
            pass
