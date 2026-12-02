"""Windows native utilities: High-DPI, Dynamic Light/Dark Titlebar, Atomic Redraw, and Crash-Free Drag & Drop."""

from __future__ import annotations

import ctypes
import queue
import sys
from ctypes import wintypes
from typing import Callable

IS_WINDOWS = sys.platform == "win32"

WM_DROPFILES = 0x0233
WM_COPYDATA = 0x004A
WM_COPYGLOBALDATA = 0x0049
WM_SETREDRAW = 0x000B
MSGFLT_ALLOW = 1
GWL_WNDPROC = -4
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020
RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
RDW_ALLCHILDREN = 0x0080
RDW_UPDATENOW = 0x0100
RDW_FRAME = 0x0400


def enable_high_dpi() -> None:
    """Enable sharp DPI scaling on Windows before creating Tk root."""
    if not IS_WINDOWS:
        return
    try:
        shcore = ctypes.windll.shcore
        shcore.SetProcessDpiAwareness(1)  # PROCESS_SYSTEM_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def get_top_hwnd(tk_root) -> int:
    """Return the native top-level HWND for a Tk/CTk window."""
    tk_root.update_idletasks()
    hwnd = tk_root.winfo_id()
    parent = ctypes.windll.user32.GetParent(hwnd)
    return parent if parent else hwnd


def freeze_window_redraw(tk_root) -> None:
    """Pause OS painting on the window so bulk widget updates happen offscreen without flicker."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = get_top_hwnd(tk_root)
        ctypes.windll.user32.SendMessageW(wintypes.HWND(hwnd), WM_SETREDRAW, 0, 0)
    except Exception:
        pass


def thaw_window_redraw(tk_root) -> None:
    """Resume OS painting and flush the entire updated window in one single atomic frame."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = get_top_hwnd(tk_root)
        user32 = ctypes.windll.user32
        user32.SendMessageW(wintypes.HWND(hwnd), WM_SETREDRAW, 1, 0)
        flags = RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN | RDW_UPDATENOW
        user32.RedrawWindow(wintypes.HWND(hwnd), None, None, flags)
    except Exception:
        pass


def set_titlebar_theme(tk_root, dark: bool = True, repaint: bool = True) -> None:
    """Dynamically toggle Windows 10/11 native titlebar between Light and Dark mode."""
    if not IS_WINDOWS:
        return
    try:
        hwnd = get_top_hwnd(tk_root)
        dwmapi = ctypes.windll.dwmapi
        value = ctypes.c_int(1 if dark else 0)
        res = dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(DWMWA_USE_IMMERSIVE_DARK_MODE),
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
        if res != 0:
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd),
                ctypes.c_uint(DWMWA_USE_IMMERSIVE_DARK_MODE_OLD),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
        if repaint:
            ctypes.windll.user32.SetWindowPos(
                wintypes.HWND(hwnd),
                None,
                0, 0, 0, 0,
                SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED,
            )
    except Exception:
        pass


def enable_dark_titlebar(tk_root) -> None:
    """Convenience wrapper for dark titlebar."""
    set_titlebar_theme(tk_root, dark=True)


class WinDropTarget:
    """Attaches crash-free native Windows WM_DROPFILES drag-and-drop to a Tkinter/CTk window.

    IMPORTANT: Never invokes any Tkinter/Tcl method inside WNDPROC (which runs while
    _tkinter holds the Tcl event loop with the Python GIL released). Instead, dropped
    paths are pushed into a pure-Python SimpleQueue and drained safely by Tk's timer.
    """

    def __init__(self, tk_root, on_drop: Callable[[list[str]], None]):
        self._root = tk_root
        self._on_drop = on_drop
        self._queue: queue.SimpleQueue[list[str]] = queue.SimpleQueue()
        self._wndproc_ref = None
        self._old_wndproc = None
        self._hwnd = None
        self._poll_job = None
        self.enabled = False

        if IS_WINDOWS:
            self._install()
            if self.enabled:
                self._schedule_poll()

    def _schedule_poll(self) -> None:
        try:
            self._poll_job = self._root.after(80, self._drain_queue)
        except Exception:
            self._poll_job = None

    def _drain_queue(self) -> None:
        batches: list[list[str]] = []
        while True:
            try:
                batches.append(self._queue.get_nowait())
            except queue.Empty:
                break
        if batches:
            merged: list[str] = []
            for batch in batches:
                merged.extend(batch)
            if merged:
                try:
                    self._on_drop(merged)
                except Exception:
                    pass
        try:
            if self._root.winfo_exists():
                self._poll_job = self._root.after(80, self._drain_queue)
        except Exception:
            self._poll_job = None

    def _install(self) -> None:
        try:
            user32 = ctypes.windll.user32
            shell32 = ctypes.windll.shell32

            LRESULT = ctypes.c_ssize_t
            WPARAM = ctypes.c_size_t
            LPARAM = ctypes.c_ssize_t
            WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

            if hasattr(user32, "SetWindowLongPtrW"):
                set_wnd_long = user32.SetWindowLongPtrW
                set_wnd_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                set_wnd_long.restype = ctypes.c_void_p
            else:
                set_wnd_long = user32.SetWindowLongW
                set_wnd_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
                set_wnd_long.restype = ctypes.c_long

            call_wnd_proc = user32.CallWindowProcW
            call_wnd_proc.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
            call_wnd_proc.restype = LRESULT

            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragQueryFileW.argtypes = [wintypes.HANDLE, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
            shell32.DragQueryFileW.restype = wintypes.UINT
            shell32.DragFinish.argtypes = [wintypes.HANDLE]

            hwnd = get_top_hwnd(self._root)
            self._hwnd = hwnd

            # Allow WM_DROPFILES even across elevation boundaries (UIPI)
            try:
                user32.ChangeWindowMessageFilterEx.argtypes = [
                    wintypes.HWND, wintypes.UINT, wintypes.DWORD, ctypes.c_void_p
                ]
                for msg_id in (WM_DROPFILES, WM_COPYDATA, WM_COPYGLOBALDATA):
                    user32.ChangeWindowMessageFilterEx(hwnd, msg_id, MSGFLT_ALLOW, None)
            except Exception:
                pass

            shell32.DragAcceptFiles(hwnd, True)
            drop_queue = self._queue

            def _wnd_proc(h_wnd, msg, w_param, l_param):
                if msg == WM_DROPFILES:
                    hdrop = wintypes.HANDLE(w_param)
                    paths: list[str] = []
                    try:
                        count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                        for idx in range(count):
                            length = shell32.DragQueryFileW(hdrop, idx, None, 0)
                            buf = ctypes.create_unicode_buffer(length + 1)
                            shell32.DragQueryFileW(hdrop, idx, buf, length + 1)
                            if buf.value:
                                paths.append(buf.value)
                    except Exception:
                        pass
                    finally:
                        try:
                            shell32.DragFinish(hdrop)
                        except Exception:
                            pass
                    if paths:
                        drop_queue.put(paths)
                    return 0
                return call_wnd_proc(self._old_wndproc, h_wnd, msg, w_param, l_param)

            self._wndproc_ref = WNDPROC(_wnd_proc)
            ptr = ctypes.cast(self._wndproc_ref, ctypes.c_void_p).value
            self._old_wndproc = set_wnd_long(hwnd, GWL_WNDPROC, ptr)
            self.enabled = True
        except Exception:
            self.enabled = False
