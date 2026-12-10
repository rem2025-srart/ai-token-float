"""AI Token 桌面浮窗。无边框、置顶，界面在 web/ 里。"""

from __future__ import annotations

import ctypes
import json
import msvcrt
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB_INDEX = ROOT / "web" / "index.html"
LOG_PATH = ROOT / "data" / "startup.log"
ICON_PATH = ROOT / "assets" / "app.ico"
APP_ID = "Srart.AITokenFloat"

EXPANDED_W = 312
COLLAPSED_W = 116
COLLAPSED_H = 390
MIN_W = 220
MIN_H = 320
WINDOW_FILE = ROOT / "data" / "window.json"
_RESIZE_EDGES = {"n", "s", "e", "w", "ne", "nw", "se", "sw"}

try:
    import webview
    from webview.window import FixPoint
except ImportError:
    sys.stderr.write("缺少 pywebview。请先运行：python -m pip install -r requirements.txt\n")
    raise SystemExit(1)

from storage import Store
from sync import SyncService


def alert(text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, "AI Token 浮窗", 0x00040040)
    except Exception:
        print(text, file=sys.stderr)


def acquire_instance_lock():
    folder = ROOT / "data"
    folder.mkdir(parents=True, exist_ok=True)
    handle = open(folder / "instance.lock", "a+b")
    handle.seek(0, os.SEEK_END)
    if handle.tell() < 1:
        handle.write(b"0")
        handle.flush()
    handle.seek(0)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        handle.close()
        return None
    return handle


def _rect(frame):
    if isinstance(frame, dict) and frame.get("width") and frame.get("height"):
        return int(frame.get("x", 0)), int(frame.get("y", 0)), int(frame["width"]), int(frame["height"])
    width = getattr(frame, "Width", None)
    height = getattr(frame, "Height", None)
    if width and height:
        return int(getattr(frame, "X", 0)), int(getattr(frame, "Y", 0)), int(width), int(height)
    return None


def work_area():
    screens = []
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
    try:
        screens = list(webview.screens or [])
    except Exception:
        screens = []
    if screens:
        def span(item):
            rect = _rect(getattr(item, "frame", None))
            if rect:
                return rect[2] * rect[3]
            return int(item.width) * int(item.height)

        screen = max(screens, key=span)
        rect = _rect(getattr(screen, "frame", None))
        if rect:
            return rect
        return int(screen.x), int(screen.y), int(screen.width), int(screen.height)
    user32 = ctypes.windll.user32
    return 0, 0, int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def expanded_geometry():
    origin_x, origin_y, width, height = work_area()
    limit = max(240, height - 16)
    bar_h = int(height * 0.70)
    bar_h = min(max(bar_h, min(480, limit)), limit)
    pos_x = origin_x + width - EXPANDED_W - 16
    pos_y = origin_y + max(8, (height - bar_h) // 2)
    return {"x": pos_x, "y": pos_y, "w": EXPANDED_W, "h": bar_h}


def _load_window_size():
    try:
        raw = json.loads(WINDOW_FILE.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError, ValueError):
        return None
    if not isinstance(raw, dict):
        return None
    try:
        width = int(raw.get("w"))
        height = int(raw.get("h"))
    except (TypeError, ValueError):
        return None
    if width < MIN_W or height < MIN_H or width > 16000 or height > 16000:
        return None
    return width, height


def _save_window_size(width: int, height: int) -> None:
    WINDOW_FILE.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"w": int(width), "h": int(height)}, ensure_ascii=False) + "\n"
    temporary = WINDOW_FILE.with_suffix(".json.tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(WINDOW_FILE)


def _contains(rect, px, py) -> bool:
    rx, ry, rw, rh = rect
    return rw > 0 and rh > 0 and rx <= px < rx + rw and ry <= py < ry + rh


def _screen_work_areas():
    found = []
    try:
        screens = list(webview.screens or [])
    except Exception:
        screens = []
    for screen in screens:
        bounds = (int(screen.x), int(screen.y), int(screen.width), int(screen.height))
        work = _rect(getattr(screen, "frame", None)) or bounds
        found.append((bounds, work))
    return found


def _work_area_containing(x, y, w, h):
    cx = int(x) + max(int(w), 1) // 2
    cy = int(y) + max(int(h), 1) // 2
    screens = _screen_work_areas()
    for bounds, work in screens:
        if _contains(work, cx, cy) or _contains(bounds, cx, cy):
            return work
    if screens:
        return max((work for _, work in screens), key=lambda item: item[2] * item[3])
    return work_area()


def clamp_resize(edge, origin, dx, dy, area, min_w, min_h):
    """按拖动的边计算新位置。左/上边缘拖动时，右/下边缘保持不动。"""
    ox, oy, ow, oh = (int(origin[0]), int(origin[1]), int(origin[2]), int(origin[3]))
    area_x, area_y, area_w, area_h = (int(area[0]), int(area[1]), int(area[2]), int(area[3]))
    dx = int(round(float(dx)))
    dy = int(round(float(dy)))
    floor_w = max(1, int(min_w))
    floor_h = max(1, int(min_h))
    if area_w > 0:
        floor_w = min(floor_w, area_w)
    if area_h > 0:
        floor_h = min(floor_h, area_h)
    cap_w = max(floor_w, area_w) if area_w > 0 else max(floor_w, ow)
    cap_h = max(floor_h, area_h) if area_h > 0 else max(floor_h, oh)

    def along(current, delta, floor, cap, active):
        if not active:
            return current
        requested = current + delta
        if requested > current:
            if current >= cap:
                return current
            return max(floor, min(cap, requested))
        return max(floor, min(current, requested))

    horizontal = "e" in edge or "w" in edge
    vertical = "n" in edge or "s" in edge
    width_delta = dx if "e" in edge else (-dx if "w" in edge else 0)
    height_delta = dy if "s" in edge else (-dy if "n" in edge else 0)
    new_w = along(ow, width_delta, floor_w, cap_w, horizontal)
    new_h = along(oh, height_delta, floor_h, cap_h, vertical)

    if "w" in edge:
        right = ox + ow
        new_x = right - new_w
        if area_w > 0 and new_x < area_x and new_w > ow:
            fitted = right - area_x
            new_w = ow if fitted <= ow else min(new_w, fitted)
            new_x = right - new_w
    else:
        new_x = ox
        if area_w > 0 and "e" in edge and new_w > ow:
            fitted = area_x + area_w - new_x
            if new_x + new_w > area_x + area_w:
                new_w = ow if fitted <= ow else min(new_w, fitted)

    if "n" in edge:
        bottom = oy + oh
        new_y = bottom - new_h
        if area_h > 0 and new_y < area_y and new_h > oh:
            fitted = bottom - area_y
            new_h = oh if fitted <= oh else min(new_h, fitted)
            new_y = bottom - new_h
    else:
        new_y = oy
        if area_h > 0 and "s" in edge and new_h > oh:
            fitted = area_y + area_h - new_y
            if new_y + new_h > area_y + area_h:
                new_h = oh if fitted <= oh else min(new_h, fitted)

    return int(new_x), int(new_y), int(new_w), int(new_h)


def _fix_point(edge: str):
    if "w" in edge and "n" in edge:
        return FixPoint.EAST | FixPoint.SOUTH
    if "w" in edge:
        return FixPoint.EAST
    if "n" in edge:
        return FixPoint.SOUTH
    return FixPoint.NORTH | FixPoint.WEST


def initial_bounds():
    origin_x, origin_y, area_w, area_h = work_area()
    bounds = expanded_geometry()
    saved = _load_window_size()
    if not saved:
        return bounds
    width = min(max(saved[0], MIN_W), max(MIN_W, area_w))
    height = min(max(saved[1], MIN_H), max(MIN_H, area_h))
    bounds["w"] = width
    bounds["h"] = height
    bounds["x"] = origin_x + max(0, area_w - width - 16)
    bounds["y"] = origin_y + max(0, (area_h - height) // 2)
    return bounds


_GWL_EXSTYLE = -20
_WS_EX_APPWINDOW = 0x00040000
_WS_EX_TOOLWINDOW = 0x00000080
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SW_MINIMIZE = 6


def _user32(name, restype, *argtypes):
    """单独绑定 user32，避免改掉 pywebview 共用的函数签名。"""
    return ctypes.WINFUNCTYPE(restype, *argtypes)((name, ctypes.windll.user32))


def _set_app_id() -> None:
    """让任务栏把这个窗口当成独立程序，而不是 pythonw。"""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _apply_window_icon() -> None:
    if not ICON_PATH.exists():
        return
    find = _user32("FindWindowW", ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p)
    hwnd = find(None, "AI Token 浮窗")
    if not hwnd:
        return
    load = _user32(
        "LoadImageW",
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_uint,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    )
    big = load(None, str(ICON_PATH), 1, 32, 32, 0x00000010)
    small = load(None, str(ICON_PATH), 1, 16, 16, 0x00000010)
    if not big and not small:
        return
    send = _user32(
        "SendMessageW",
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_size_t,
        ctypes.c_void_p,
    )
    if big:
        send(hwnd, 0x0080, 1, big)
    if small:
        send(hwnd, 0x0080, 0, small)


def _set_window_pos(hwnd, insert_after, flags):
    set_pos = _user32(
        "SetWindowPos",
        ctypes.c_bool,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    )
    after = ctypes.c_void_p(int(insert_after) & 0xFFFFFFFFFFFFFFFF)
    set_pos(hwnd, after, 0, 0, 0, 0, flags)


class Api:
    """暴露给页面的方法。内部对象用下划线开头，避免被 pywebview 扫进去。"""

    def __init__(self, store: Store, service: SyncService):
        self._store = store
        self._service = service
        self._win = None
        self._panel = None
        self._collapsed = False
        self._placing = False
        self._anchor = (0, 0)
        self._bounds = {"x": 0, "y": 0, "w": EXPANDED_W, "h": 720}
        self._lock_handle = None
        self._minimized = False
        self._resize_origin = None
        self._resize_area = None
        self._resizing = False

    def prepare_today(self):
        """先等今天的 Cursor 用量落盘，再让界面显示数字。"""
        return self._guard(self._service.prepare_today)

    def get_today(self):
        def run():
            payload = self._store.get_today()
            if payload.get("ok"):
                self._service.attach(payload)
            return payload

        return self._guard(run)

    def get_accounts(self):
        return self._guard(lambda: {"ok": True, "items": self._service.public_items()})

    def save_account(self, provider, payload=None):
        return self._guard(lambda: self._service.save(provider, payload))

    def clear_account(self, provider):
        return self._guard(lambda: self._service.clear(provider))

    def sync_now(self, provider=""):
        return self._guard(lambda: self._service.sync_now(provider))

    def get_history(self, days=7):
        return self._guard(lambda: self._store.get_history(days))

    def get_month(self):
        """向 Cursor 补齐近 30 天，交给面板上的折线。"""
        return self._guard(self._service.pull_month)

    def open_panel(self):
        """打开电脑上的宽窗口。已经开着就把它带到前面。"""
        def run():
            existing = self._panel
            if existing is not None:
                try:
                    existing.show()
                    return {"ok": True}
                except Exception:
                    self._panel = None
            page = ROOT / "web" / "panel.html"
            panel = webview.create_window(
                "AI Token",
                page.resolve().as_uri(),
                js_api=self,
                width=880,
                height=520,
                resizable=True,
                min_size=(720, 420),
                background_color="#10131c",
            )

            def forget():
                if self._panel is panel:
                    self._panel = None

            panel.events.closed += forget
            self._panel = panel
            return {"ok": True}

        return self._guard(run)

    def add_tokens(self, platform, amount):
        return self._guard(lambda: self._finish(self._store.add_tokens(platform, amount)))

    def set_tokens(self, platform, amount):
        return self._guard(lambda: self._finish(self._store.set_tokens(platform, amount)))

    def add_platform(self, name):
        return self._guard(lambda: self._finish(self._store.add_platform(name)))

    def remove_platform(self, name):
        return self._guard(lambda: self._finish(self._store.remove_platform(name)))

    def _finish(self, payload):
        if isinstance(payload, dict) and isinstance(payload.get("today"), dict):
            self._service.attach(payload["today"])
        return payload

    def set_collapsed(self, collapsed=False):
        flag = collapsed is True or collapsed == 1 or str(collapsed).lower() in {"1", "true", "yes"}
        if self._win is None:
            return {"ok": False, "error": "窗口还没准备好"}
        if flag == self._collapsed:
            return {"ok": True, "collapsed": self._collapsed}
        try:
            if flag:
                x, y, width, height = self._current_box()
                if width < 180:
                    x, y = self._bounds["x"], self._bounds["y"]
                    width, height = self._bounds["w"], self._bounds["h"]
                else:
                    self._bounds = {"x": x, "y": y, "w": width, "h": height}
                next_x = x + width - COLLAPSED_W
                next_y = y + max(0, (height - COLLAPSED_H) // 2)
                self._collapsed = True
                self._placing = True
                self._win.resize(COLLAPSED_W, COLLAPSED_H)
                self._win.move(next_x, next_y)
                self._anchor = (next_x, next_y)
            else:
                cx, cy, _, _ = self._current_box()
                dx = cx - self._anchor[0]
                dy = cy - self._anchor[1]
                if abs(dx) > 6000 or abs(dy) > 6000:
                    dx = dy = 0
                self._bounds["x"] += dx
                self._bounds["y"] += dy
                self._collapsed = False
                self._placing = True
                self._win.resize(self._bounds["w"], self._bounds["h"])
                self._win.move(self._bounds["x"], self._bounds["y"])
        except Exception as exc:
            self._collapsed = not flag
            return {"ok": False, "error": f"无法调整窗口：{exc}"}
        finally:
            self._placing = False
        return {"ok": True, "collapsed": self._collapsed}

    def begin_resize(self):
        if self._win is None:
            return {"ok": False, "error": "窗口还没准备好"}
        if self._minimized or self._is_iconic():
            return {"ok": False, "error": "窗口已最小化"}
        try:
            x, y, width, height = self._current_box()
        except Exception as exc:
            return {"ok": False, "error": f"读不到窗口：{exc}"}
        area = _work_area_containing(x, y, width, height)
        self._resize_origin = (x, y, width, height)
        self._resize_area = area
        self._resizing = True
        return {
            "ok": True,
            "x": x,
            "y": y,
            "w": width,
            "h": height,
            "min_w": COLLAPSED_W if self._collapsed else MIN_W,
            "min_h": MIN_H,
            "max_w": area[2],
            "max_h": area[3],
        }

    def apply_resize(self, edge, dx=0, dy=0):
        if self._win is None or self._resize_origin is None:
            return {"ok": False, "error": "还没开始缩放"}
        edge = str(edge or "").strip().lower()
        if edge not in _RESIZE_EDGES:
            return {"ok": False, "error": "不能这样缩放"}
        try:
            dx = float(dx)
            dy = float(dy)
        except (TypeError, ValueError):
            return {"ok": False, "error": "缩放距离无效"}
        if self._minimized or self._is_iconic():
            return {"ok": False, "error": "窗口已最小化"}
        area = self._resize_area or _work_area_containing(*self._resize_origin)
        min_w = COLLAPSED_W if self._collapsed else MIN_W
        new_x, new_y, new_w, new_h = clamp_resize(edge, self._resize_origin, dx, dy, area, min_w, MIN_H)
        try:
            before_x, before_y, before_w, before_h = self._current_box()
        except Exception as exc:
            return {"ok": False, "error": f"读不到窗口：{exc}"}
        if (
            abs(before_x - new_x) <= 1
            and abs(before_y - new_y) <= 1
            and abs(before_w - new_w) <= 1
            and abs(before_h - new_h) <= 1
        ):
            return {"ok": True, "x": before_x, "y": before_y, "w": before_w, "h": before_h}
        self._placing = True
        try:
            self._win.resize(new_w, new_h, _fix_point(edge))
            left, top, width, height = self._current_box()
            size_off = abs(width - new_w) > 1 or abs(height - new_h) > 1
            pos_off = abs(left - new_x) > 1 or abs(top - new_y) > 1
            if size_off:
                self._win.resize(new_w, new_h, FixPoint.NORTH | FixPoint.WEST)
                self._win.move(new_x, new_y)
            elif pos_off:
                self._win.move(new_x, new_y)
            left, top, width, height = self._current_box()
        except Exception as exc:
            return {"ok": False, "error": f"无法缩放：{exc}"}
        finally:
            self._placing = False
        if self._collapsed:
            # 收起时拉左边或上边会挪窗口。锚点跟着挪，展开仍回到原来的展开位置。
            self._anchor = (
                self._anchor[0] + (left - before_x),
                self._anchor[1] + (top - before_y),
            )
        else:
            self._bounds["x"] = left
            self._bounds["y"] = top
            self._bounds["w"] = width
            self._bounds["h"] = height
        return {"ok": True, "x": left, "y": top, "w": width, "h": height}

    def end_resize(self):
        self._resizing = False
        had_drag = self._resize_origin is not None
        self._resize_origin = None
        self._resize_area = None
        if self._win is None:
            return {"ok": False, "error": "窗口还没准备好"}
        if not had_drag or self._collapsed or self._minimized:
            return {"ok": True, "saved": False}
        try:
            x, y, width, height = self._current_box()
        except Exception as exc:
            return {"ok": False, "error": f"读不到窗口：{exc}"}
        if x <= -8000 or y <= -8000 or width < MIN_W or height < MIN_H:
            return {"ok": True, "saved": False}
        self._bounds["x"] = x
        self._bounds["y"] = y
        self._bounds["w"] = width
        self._bounds["h"] = height
        try:
            _save_window_size(width, height)
        except OSError as exc:
            return {"ok": False, "error": f"无法记住尺寸：{exc}"}
        return {"ok": True, "saved": True, "w": width, "h": height}

    def close_window(self):
        try:
            if self._win is not None:
                self._win.destroy()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def minimize_window(self):
        """缩到任务栏。不销毁窗口，单实例锁继续占着。"""
        if self._win is None:
            return {"ok": False, "error": "窗口还没准备好"}
        try:
            self._minimized = True
            self._ensure_taskbar_button()
            self._win.minimize()
            if not self._is_iconic():
                self._show_minimized()
            if not self._is_iconic():
                self._minimized = False
                return {"ok": False, "error": "窗口没有缩到任务栏"}
        except Exception as exc:
            self._minimized = False
            return {"ok": False, "error": f"无法最小化：{exc}"}
        return {"ok": True}

    def _hwnd(self):
        find = _user32("FindWindowW", ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p)
        hwnd = find(None, "AI Token 浮窗")
        if hwnd:
            return int(hwnd)
        native = getattr(self._win, "native", None) if self._win is not None else None
        if native is None:
            return None
        handle = native.Handle
        value = int(handle.ToInt64()) if hasattr(handle, "ToInt64") else int(handle.ToInt32())
        if value < 0:
            value &= (1 << (ctypes.sizeof(ctypes.c_void_p) * 8)) - 1
        return value or None

    def _ensure_taskbar_button(self):
        hwnd = self._hwnd()
        if not hwnd:
            return
        get_long = _user32("GetWindowLongPtrW", ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_int)
        exstyle = get_long(hwnd, _GWL_EXSTYLE)
        updated = (exstyle | _WS_EX_APPWINDOW) & ~_WS_EX_TOOLWINDOW
        if updated == exstyle:
            return
        set_long = _user32(
            "SetWindowLongPtrW", ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t
        )
        set_long(hwnd, _GWL_EXSTYLE, updated)
        _set_window_pos(
            hwnd,
            0,
            _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
        )

    def _show_minimized(self):
        hwnd = self._hwnd()
        if not hwnd:
            raise RuntimeError("找不到窗口句柄")
        show = _user32("ShowWindow", ctypes.c_bool, ctypes.c_void_p, ctypes.c_int)
        show(hwnd, _SW_MINIMIZE)

    def _is_iconic(self):
        hwnd = self._hwnd()
        if not hwnd:
            return False
        is_iconic = _user32("IsIconic", ctypes.c_bool, ctypes.c_void_p)
        return bool(is_iconic(hwnd))

    def _pin_top(self):
        hwnd = self._hwnd()
        if not hwnd:
            return
        _set_window_pos(hwnd, -1, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

    def _current_box(self):
        win = self._win
        gui = getattr(win, "gui", None)
        if gui is None:
            raise RuntimeError("窗口还没准备好")
        pos = gui.get_position(win.uid)
        size = gui.get_size(win.uid)
        if not pos or not size:
            raise RuntimeError("读不到窗口位置")
        return int(pos[0]), int(pos[1]), int(size[0]), int(size[1])

    def _guard(self, fn):
        try:
            return fn()
        except Exception as exc:
            return {"ok": False, "error": f"操作失败：{exc}"}


def _write_log(text: str) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        LOG_PATH.write_text(text, encoding="utf-8")
    except OSError:
        pass


def run() -> None:
    _set_app_id()
    if not WEB_INDEX.exists():
        raise FileNotFoundError(f"找不到界面文件：{WEB_INDEX}")
    lock = acquire_instance_lock()
    if lock is None:
        alert("浮窗已经在运行。")
        return

    store = Store()
    service = SyncService(store)
    api = Api(store, service)
    api._lock_handle = lock
    api._bounds = initial_bounds()

    window = webview.create_window(
        "AI Token 浮窗",
        WEB_INDEX.resolve().as_uri(),
        js_api=api,
        width=api._bounds["w"],
        height=api._bounds["h"],
        x=api._bounds["x"],
        y=api._bounds["y"],
        frameless=True,
        easy_drag=False,
        on_top=True,
        transparent=True,
        shadow=False,
        resizable=False,
        min_size=(COLLAPSED_W, MIN_H),
        background_color="#10131c",
    )
    api._win = window

    def remember_move(x, y):
        if api._placing or api._resizing or api._collapsed or api._minimized:
            return
        x, y = int(x), int(y)
        # 最小化时系统会把窗口挪到大约 -32000，不能记成用户位置。
        if x <= -8000 or y <= -8000:
            return
        api._bounds["x"] = x
        api._bounds["y"] = y

    def remember_size(width, height):
        if api._placing or api._resizing or api._collapsed or api._minimized:
            return
        width, height = int(width), int(height)
        # 最小化后的图标尺寸大约 160×28，不能记成展开大小。
        if width < 80 or height < 80:
            return
        api._bounds["w"] = width
        api._bounds["h"] = height

    def keep_state_on_restore():
        api._minimized = False
        api._pin_top()
        _apply_window_icon()

    window.events.shown += _apply_window_icon
    window.events.moved += remember_move
    window.events.resized += remember_size
    window.events.restored += keep_state_on_restore
    service.start()
    try:
        webview.start(debug=False)
    finally:
        service.stop()


def sync_once() -> int:
    """不打开窗口，同步近 7 天。窗口已经开着时跳过，避免两处同时写用量。"""
    lock = acquire_instance_lock()
    if lock is None:
        _append_sync_log("窗口开着，跳过")
        return 0
    try:
        store = Store()
        service = SyncService(store)
        result = service.sync_all()
        if result.get("ok") is False:
            _append_sync_log(result.get("error") or "同步失败")
            return 1
        _append_sync_log("已同步")
        return 0
    finally:
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        lock.close()


def _append_sync_log(text: str) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        note = ROOT / "data" / "daily-sync.log"
        with note.open("a", encoding="utf-8") as handle:
            handle.write(f"{datetime.now().astimezone().isoformat(timespec='minutes')} {text}\n")
    except OSError:
        pass


def main() -> None:
    if "--sync" in sys.argv:
        try:
            raise SystemExit(sync_once())
        except SystemExit:
            raise
        except Exception:
            detail = traceback.format_exc()
            _append_sync_log("同步失败")
            _write_log(detail)
            raise SystemExit(1)
    try:
        if LOG_PATH.exists():
            LOG_PATH.unlink()
    except OSError:
        pass
    try:
        run()
    except Exception:
        detail = traceback.format_exc()
        _write_log(detail)
        print("启动失败，详情见 data/startup.log", file=sys.stderr)
        print(detail, file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
