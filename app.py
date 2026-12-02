"""PithPress — Modern macOS-Inspired Video & Photo Compressor + Converter (CustomTkinter + FFmpeg + Pillow)."""

from __future__ import annotations

import json
import math
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Optional

import customtkinter as ctk

from compressor import (
    VIDEO_EXTENSIONS,
    CompressionResult,
    CompressionSettings,
    EncoderOption,
    ProgressUpdate,
    VideoCompressor,
    VideoConvertSettings,
    VideoInfo,
    compute_convert_output_path,
    compute_output_path,
    detect_available_encoders,
    find_binary,
    format_duration,
    format_size,
    get_quality_value,
    probe_video,
    sanitize_filename_stem,
    select_encoder,
)
from image_engine import (
    HEIF_AVAILABLE,
    IMAGE_EXTENSIONS,
    ImageCompressSettings,
    ImageConvertSettings,
    ImageInfo,
    compress_image,
    compute_image_output_path,
    convert_image,
    create_thumbnail_pil,
    probe_image,
    resolve_compress_ext,
)
from win_utils import WinDropTarget, freeze_window_redraw, set_titlebar_theme, thaw_window_redraw

# --- Apple macOS Sonoma / Sequoia Dual-Mode Semantic Color Tokens (Light, Dark) ---
BG_WINDOW = ("#F5F5F7", "#161618")
BG_CARD = ("#FFFFFF", "#232326")
BG_SUBTLE = ("#EFEFF4", "#2C2C30")
BG_HOVER = ("#E5E5EA", "#3A3A3F")
BG_INPUT = ("#F7F7FA", "#1C1C1F")
SEG_TRACK = ("#E5E5EA", "#1A1A1D")
SEG_SELECTED = ("#FFFFFF", "#3D3D43")
BORDER = ("#E2E2E7", "#36363A")

TEXT_PRIMARY = ("#1D1D1F", "#F5F5F7")
TEXT_SECONDARY = ("#6E6E73", "#98989D")
TEXT_MUTED = ("#8E8E93", "#6E6E73")

ACCENT = ("#007AFF", "#0A84FF")
ACCENT_HOVER = ("#0062CC", "#409CFF")
ACCENT_SOFT = ("#E8F2FF", "#162A44")

CONVERT_ACCENT = ("#5856D6", "#6E6CEB")
CONVERT_HOVER = ("#4644B8", "#8381F2")
CONVERT_SOFT = ("#EFEEFF", "#232244")

SUCCESS = ("#1E9E46", "#30D158")
SUCCESS_SOFT = ("#E6F7EC", "#143521")

WARNING = ("#D97706", "#FF9F0A")
WARNING_SOFT = ("#FEF3C7", "#3A2B12")

DANGER = ("#E53935", "#FF453A")
DANGER_HOVER = ("#C62828", "#FF6961")
DANGER_SOFT = ("#FDECEC", "#3A1818")

FONT_UI = "Segoe UI" if sys.platform == "win32" else "SF Pro Text"
FONT_MONO = "Consolas" if sys.platform == "win32" else "Menlo"

MODE_META = {
    "video_compress": {
        "media": "video",
        "task": "compress",
        "title": "Kompres Video",
        "desc": "Kecilkan ukuran file video (H.265 / H.264) tanpa mengurangi resolusi & rasio aspek asli.",
        "drop_icon": "🎬",
        "drop_title": "Tarik & Lepas Video untuk Dikompres",
        "drop_sub": "MP4, MOV, MKV, AVI, WEBM, MTS & banyak file sekaligus\nResolusi, rasio aspek & ketajaman visual tetap terjaga",
        "add_btn": "+ Video",
        "add_hero": "+ Pilih Video",
        "run_btn": "▶  Mulai Kompres Video",
        "accent": ACCENT,
        "accent_hover": ACCENT_HOVER,
        "accent_soft": ACCENT_SOFT,
    },
    "video_convert": {
        "media": "video",
        "task": "convert",
        "title": "Convert Video",
        "desc": "Ubah format video antar MP4, MKV, MOV, WEBM, atau ekstrak audionya ke MP3.",
        "drop_icon": "⇄",
        "drop_title": "Tarik & Lepas Video untuk Di-Convert",
        "drop_sub": "Ubah MOV, MKV, WEBM, AVI, FLV ke MP4 / MKV / MOV / WEBM / MP3\nMode Cepat menyalin stream instan tanpa re-encode jika kompatibel",
        "add_btn": "+ Video",
        "add_hero": "+ Pilih Video",
        "run_btn": "⇄  Mulai Convert Video",
        "accent": CONVERT_ACCENT,
        "accent_hover": CONVERT_HOVER,
        "accent_soft": CONVERT_SOFT,
    },
    "photo_compress": {
        "media": "photo",
        "task": "compress",
        "title": "Kompres Foto",
        "desc": "Kecilkan ukuran file foto JPG, PNG, WEBP, HEIC tanpa mengubah dimensi & rasio aslinya.",
        "drop_icon": "🖼",
        "drop_title": "Tarik & Lepas Foto untuk Dikompres",
        "drop_sub": "Mendukung JPG, PNG, WEBP, HEIC (iPhone), BMP, TIFF & folder sekaligus\nUkuran jauh lebih ringan tanpa bikin foto pecah",
        "add_btn": "+ Foto",
        "add_hero": "+ Pilih Foto",
        "run_btn": "▶  Mulai Kompres Foto",
        "accent": ACCENT,
        "accent_hover": ACCENT_HOVER,
        "accent_soft": ACCENT_SOFT,
    },
    "photo_convert": {
        "media": "photo",
        "task": "convert",
        "title": "Convert Foto",
        "desc": "Ubah foto HEIC (iPhone), WEBP, PNG, AVIF, BMP, TIFF menjadi JPG, PNG, WEBP, BMP, atau PDF.",
        "drop_icon": "⇄",
        "drop_title": "Tarik & Lepas Foto untuk Di-Convert",
        "drop_sub": "Solusi cepat untuk foto HEIC & WEBP agar mudah dibuka di Windows & semua HP\nOtomatis memperbaiki rotasi EXIF iPhone & transparansi PNG → JPG",
        "add_btn": "+ Foto",
        "add_hero": "+ Pilih Foto",
        "run_btn": "⇄  Mulai Convert Foto",
        "accent": CONVERT_ACCENT,
        "accent_hover": CONVERT_HOVER,
        "accent_soft": CONVERT_SOFT,
    },
}


def _prefs_path() -> Path:
    appdata = os.environ.get("APPDATA")
    folder = (Path(appdata) / "PithPress") if appdata else (Path.home() / ".pithpress")
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "prefs.json"


def _load_theme_pref() -> str:
    try:
        data = json.loads(_prefs_path().read_text(encoding="utf-8"))
        theme = data.get("theme", "dark")
        if theme in ("light", "dark"):
            return theme
    except Exception:
        pass
    return "dark"


def _save_theme_pref(theme: str) -> None:
    try:
        _prefs_path().write_text(json.dumps({"theme": theme}), encoding="utf-8")
    except Exception:
        pass


def _lerp_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(round(r1 + (r2 - r1) * t))
    g = int(round(g1 + (g2 - g1) * t))
    b = int(round(b1 + (b2 - b1) * t))
    return f"#{r:02x}{g:02x}{b:02x}"


@dataclass
class QueueItem:
    item_id: str
    mode_key: str        # "video_compress", "video_convert", "photo_compress", "photo_convert"
    path: str
    video_info: Optional[VideoInfo] = None
    image_info: Optional[ImageInfo] = None
    status: str = "Menunggu"
    output_path: str = ""
    custom_name: str = ""
    selected: bool = False
    result: Optional[CompressionResult] = None
    card: Optional["MediaCard"] = None


class ThemeToggleSwitch(ctk.CTkFrame):
    """Animated macOS-style pill toggle switch: Left = Light (Sun), Right = Dark (Moon)."""

    def __init__(self, master, initial_dark: bool, on_change, width: int = 64, height: int = 32):
        super().__init__(master, fg_color="transparent")
        self._is_dark = bool(initial_dark)
        self._bg_dark = bool(initial_dark)
        self._on_change = on_change
        self._pos = 1.0 if self._is_dark else 0.0
        self._anim_job = None
        self._hovered = False

        scale = ctk.ScalingTracker.get_widget_scaling(self)
        self._pw = int(round(width * scale))
        self._ph = int(round(height * scale))
        self._scale = scale

        bg = BG_WINDOW[1] if self._bg_dark else BG_WINDOW[0]
        self._canvas = tk.Canvas(
            self,
            width=self._pw,
            height=self._ph,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._canvas.pack()
        self._canvas.bind("<Button-1>", self._on_click)
        self._canvas.bind("<Enter>", self._on_enter)
        self._canvas.bind("<Leave>", self._on_leave)
        self._render()

    def _on_enter(self, _e) -> None:
        self._hovered = True
        self._render()

    def _on_leave(self, _e) -> None:
        self._hovered = False
        self._render()

    def _on_click(self, _e) -> None:
        self._is_dark = not self._is_dark
        target = 1.0 if self._is_dark else 0.0
        target_mode = "dark" if self._is_dark else "light"
        self._animate_to(target, on_done=lambda m=target_mode: self._on_change(m) if self._on_change else None)

    def sync_theme_bg(self, is_dark: bool) -> None:
        self._bg_dark = is_dark
        self._canvas.configure(bg=BG_WINDOW[1] if is_dark else BG_WINDOW[0])
        self._render()

    def _animate_to(self, target: float, on_done=None) -> None:
        if self._anim_job is not None:
            try:
                self.after_cancel(self._anim_job)
            except Exception:
                pass
            self._anim_job = None

        start = self._pos
        steps = 10

        def _step(idx: int) -> None:
            p = idx / steps
            eased = 4 * p * p * p if p < 0.5 else 1 - ((-2 * p + 2) ** 3) / 2
            self._pos = start + (target - start) * eased
            self._render()
            if idx < steps:
                self._anim_job = self.after(12, lambda: _step(idx + 1))
            else:
                self._pos = target
                self._anim_job = None
                self._render()
                if on_done:
                    on_done()

        _step(1)

    def _draw_capsule(self, x1: float, y1: float, x2: float, y2: float, fill: str, outline: str) -> None:
        c = self._canvas
        d = y2 - y1
        c.create_oval(x1, y1, x1 + d, y2, fill=fill, outline="")
        c.create_oval(x2 - d, y1, x2, y2, fill=fill, outline="")
        c.create_rectangle(x1 + d / 2, y1, x2 - d / 2, y2, fill=fill, outline="")
        lw = max(1.0, self._scale)
        c.create_arc(x1, y1, x1 + d, y2, start=90, extent=180, style="arc", outline=outline, width=lw)
        c.create_arc(x2 - d, y1, x2, y2, start=270, extent=180, style="arc", outline=outline, width=lw)
        c.create_line(x1 + d / 2, y1, x2 - d / 2, y1, fill=outline, width=lw)
        c.create_line(x1 + d / 2, y2, x2 - d / 2, y2, fill=outline, width=lw)

    def _render(self) -> None:
        c = self._canvas
        c.delete("all")
        w, h, s = self._pw, self._ph, self._scale
        t = self._pos

        light_track = "#C0DDFF" if self._hovered else "#CFE5FF"
        dark_track = "#34394F" if self._hovered else "#2C3042"
        track_fill = _lerp_hex(light_track, dark_track, t)
        track_border = _lerp_hex("#A8CEF8", "#434861", t)

        pad = max(1.5, 1.5 * s)
        self._draw_capsule(pad, pad, w - pad, h - pad, fill=track_fill, outline=track_border)

        if t > 0.55:
            star_col = _lerp_hex(track_fill, "#CBD5E1", (t - 0.55) / 0.45)
            for sx, sy, sr in ((0.24, 0.34, 1.4), (0.37, 0.64, 1.1), (0.18, 0.62, 0.9)):
                cx, cy, rr = w * sx, h * sy, sr * s
                c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill=star_col, outline="")
        elif t < 0.45:
            cloud_col = _lerp_hex("#FFFFFF", track_fill, t / 0.45)
            cx, cy = w * 0.72, h * 0.56
            c.create_oval(cx - 5 * s, cy - 3 * s, cx + 1 * s, cy + 3 * s, fill=cloud_col, outline="")
            c.create_oval(cx - 1 * s, cy - 4.5 * s, cx + 6 * s, cy + 3 * s, fill=cloud_col, outline="")
            c.create_oval(cx + 3 * s, cy - 2.5 * s, cx + 8.5 * s, cy + 3 * s, fill=cloud_col, outline="")

        margin = 3.5 * s
        knob_r = (h - 2 * margin) / 2.0
        left_cx = margin + knob_r
        right_cx = w - margin - knob_r
        knob_cx = left_cx + (right_cx - left_cx) * t
        knob_cy = h / 2.0

        knob_fill = _lerp_hex("#FFFFFF", "#181A24", t)
        knob_ring = _lerp_hex("#D4E4F7", "#474D66", t)

        c.create_oval(
            knob_cx - knob_r, knob_cy - knob_r,
            knob_cx + knob_r, knob_cy + knob_r,
            fill=knob_fill, outline=knob_ring, width=max(1.0, s),
        )

        if t < 0.5:
            icon_scale = max(0.25, 1.0 - (t / 0.5) * 0.55)
            sun_color = "#F59E0B"
            core_r = knob_r * 0.34 * icon_scale
            ray_in = knob_r * 0.50 * icon_scale
            ray_out = knob_r * 0.74 * icon_scale
            c.create_oval(
                knob_cx - core_r, knob_cy - core_r,
                knob_cx + core_r, knob_cy + core_r,
                fill=sun_color, outline="",
            )
            ray_w = max(1.3, 1.5 * s)
            rot_offset = t * 0.9
            for i in range(8):
                ang = i * (math.pi / 4.0) + rot_offset
                c.create_line(
                    knob_cx + math.cos(ang) * ray_in,
                    knob_cy + math.sin(ang) * ray_in,
                    knob_cx + math.cos(ang) * ray_out,
                    knob_cy + math.sin(ang) * ray_out,
                    fill=sun_color, width=ray_w, capstyle=tk.ROUND,
                )
        else:
            icon_scale = max(0.25, 0.45 + ((t - 0.5) / 0.5) * 0.55)
            moon_r = knob_r * 0.54 * icon_scale
            c.create_oval(
                knob_cx - moon_r, knob_cy - moon_r,
                knob_cx + moon_r, knob_cy + moon_r,
                fill="#FDE68A", outline="",
            )
            cut_dx = moon_r * 0.44
            cut_dy = -moon_r * 0.24
            cut_r = moon_r * 0.84
            c.create_oval(
                knob_cx + cut_dx - cut_r, knob_cy + cut_dy - cut_r,
                knob_cx + cut_dx + cut_r, knob_cy + cut_dy + cut_r,
                fill=knob_fill, outline="",
            )


class MediaCard(ctk.CTkFrame):
    """Permute / CompressO-inspired rounded media queue card (supports Video & Photo + live thumbnails)."""

    def __init__(
        self,
        master,
        item: QueueItem,
        is_convert: bool,
        on_toggle_select,
        on_rename,
        on_rerun,
        on_open_folder,
        on_remove,
    ):
        super().__init__(
            master,
            fg_color=BG_SUBTLE,
            border_color=BORDER,
            border_width=1,
            corner_radius=12,
        )
        self.item = item
        self._is_convert = is_convert
        self._on_toggle_select = on_toggle_select
        self._on_rename = on_rename
        self._on_rerun = on_rerun
        self._on_open_folder = on_open_folder
        self._on_remove = on_remove
        self._thumb_ctk: Optional[ctk.CTkImage] = None

        accent = CONVERT_ACCENT if is_convert else ACCENT
        accent_hover = CONVERT_HOVER if is_convert else ACCENT_HOVER
        accent_soft = CONVERT_SOFT if is_convert else ACCENT_SOFT
        self._accent = accent
        self._accent_soft = accent_soft

        outer = ctk.CTkFrame(self, fg_color="transparent")
        outer.pack(fill="x", padx=12, pady=10)

        # Per-item Selection Checkbox on far left
        self.var_selected = tk.BooleanVar(value=item.selected)
        self.chk_select = ctk.CTkCheckBox(
            outer,
            text="",
            width=22,
            height=22,
            checkbox_width=20,
            checkbox_height=20,
            corner_radius=6,
            border_width=2,
            border_color=TEXT_MUTED,
            fg_color=accent,
            hover_color=accent_hover,
            checkmark_color="#FFFFFF",
            variable=self.var_selected,
            command=self._handle_checkbox_click,
        )
        self.chk_select.pack(side="left", padx=(0, 10), anchor="center")

        # Optional Photo Thumbnail on left
        is_photo = item.mode_key.startswith("photo_")
        if is_photo:
            self.lbl_thumb = ctk.CTkLabel(
                outer,
                text="🖼",
                width=44,
                height=44,
                corner_radius=9,
                fg_color=BG_CARD,
                text_color=TEXT_MUTED,
                font=ctk.CTkFont(family=FONT_UI, size=18),
            )
            self.lbl_thumb.pack(side="left", padx=(0, 10), anchor="n")
        else:
            self.lbl_thumb = None

        content = ctk.CTkFrame(outer, fg_color="transparent")
        content.pack(side="left", fill="x", expand=True)

        # Row 1: Title + Custom Name Badge + Quick Action Buttons
        row1 = ctk.CTkFrame(content, fg_color="transparent")
        row1.pack(fill="x")

        title_wrap = ctk.CTkFrame(row1, fg_color="transparent")
        title_wrap.pack(side="left", fill="x", expand=True)

        self.lbl_name = ctk.CTkLabel(
            title_wrap,
            text=self._truncate(Path(item.path).name, 38 if is_photo else 42),
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=13, weight="bold"),
            anchor="w",
        )
        self.lbl_name.pack(side="left")

        self.lbl_custom_badge = ctk.CTkLabel(
            title_wrap,
            text="",
            fg_color=accent_soft,
            text_color=accent,
            corner_radius=6,
            padx=7,
            pady=1,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )

        actions = ctk.CTkFrame(row1, fg_color="transparent")
        actions.pack(side="right", padx=(8, 0))

        self.btn_open = ctk.CTkButton(
            actions,
            text="📂",
            width=28,
            height=26,
            corner_radius=7,
            fg_color=BG_CARD,
            hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(family=FONT_UI, size=12),
            command=lambda: self._on_open_folder(self.item.mode_key, self.item.item_id),
        )

        self.btn_rerun = ctk.CTkButton(
            actions,
            text="↻ Ulang",
            width=60,
            height=26,
            corner_radius=7,
            fg_color=accent_soft,
            hover_color=BG_HOVER,
            text_color=accent,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            command=lambda: self._on_rerun(self.item.mode_key, self.item.item_id),
        )

        self.btn_rename = ctk.CTkButton(
            actions,
            text="✎ Nama",
            width=60,
            height=26,
            corner_radius=7,
            fg_color=BG_CARD,
            hover_color=BG_HOVER,
            text_color=TEXT_SECONDARY,
            border_width=1,
            border_color=BORDER,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            command=lambda: self._on_rename(self.item.mode_key, self.item.item_id),
        )
        self.btn_rename.pack(side="left", padx=(0, 5))

        self.btn_remove = ctk.CTkButton(
            actions,
            text="✕",
            width=26,
            height=26,
            corner_radius=7,
            fg_color="transparent",
            hover_color=DANGER_SOFT,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=lambda: self._on_remove(self.item.mode_key, self.item.item_id),
        )
        self.btn_remove.pack(side="left")

        # Row 2: Metadata + Status Pill
        row2 = ctk.CTkFrame(content, fg_color="transparent")
        row2.pack(fill="x", pady=(5, 0))

        file_sz = os.path.getsize(item.path) if os.path.exists(item.path) else 0
        self.lbl_meta = ctk.CTkLabel(
            row2,
            text=f"Memeriksa info...  ·  {format_size(file_sz)}",
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11),
            anchor="w",
        )
        self.lbl_meta.pack(side="left")

        self.lbl_status = ctk.CTkLabel(
            row2,
            text="Menunggu",
            fg_color=BG_CARD,
            text_color=TEXT_SECONDARY,
            corner_radius=6,
            padx=8,
            pady=2,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.lbl_status.pack(side="right")

        # Row 3: Output summary
        self.lbl_result = ctk.CTkLabel(
            content,
            text="",
            text_color=SUCCESS,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            anchor="w",
        )

        # Micro progress bar
        self.progress = ctk.CTkProgressBar(
            content,
            height=5,
            corner_radius=3,
            fg_color=BG_CARD,
            progress_color=accent,
        )
        self.progress.set(0)

    @staticmethod
    def _truncate(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[: limit - 1] + "…"

    def _handle_checkbox_click(self) -> None:
        self.item.selected = bool(self.var_selected.get())
        self._apply_selection_border()
        if self._on_toggle_select:
            self._on_toggle_select(self.item.mode_key)

    def set_selected(self, value: bool) -> None:
        self.item.selected = bool(value)
        self.var_selected.set(bool(value))
        self._apply_selection_border()

    def _apply_selection_border(self) -> None:
        # Preserve green/amber/red status border if already finished; otherwise accent border when selected
        if self.item.result is not None:
            return
        self.configure(border_color=self._accent if self.item.selected else BORDER)

    def set_locked(self, locked: bool) -> None:
        state = "disabled" if locked else "normal"
        self.chk_select.configure(state=state)
        self.btn_rename.configure(state=state)
        self.btn_remove.configure(state=state)
        self.btn_rerun.configure(state=state)

    def set_thumbnail(self, pil_img) -> None:
        if self.lbl_thumb is None or pil_img is None:
            return
        try:
            self._thumb_ctk = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(42, 42))
            self.lbl_thumb.configure(image=self._thumb_ctk, text="")
        except Exception:
            pass

    def update_custom_name(self, ext_preview: str = "") -> None:
        if self.item.custom_name:
            ext_str = f".{ext_preview}" if ext_preview else ""
            self.lbl_custom_badge.configure(text=f"→ {self._truncate(self.item.custom_name, 20)}{ext_str}")
            if not self.lbl_custom_badge.winfo_ismapped():
                self.lbl_custom_badge.pack(side="left", padx=(8, 0))
        else:
            if self.lbl_custom_badge.winfo_ismapped():
                self.lbl_custom_badge.pack_forget()

    def update_video_info(self, info: VideoInfo) -> None:
        dur = format_duration(info.duration_sec) if info.duration_sec > 0 else "--:--"
        fps_str = f" · {info.fps:g}fps" if info.fps > 0 else ""
        codec_str = info.video_codec.upper() if info.video_codec != "unknown" else "VIDEO"
        self.lbl_meta.configure(
            text=f"{info.resolution_str}{fps_str}  ·  {codec_str}  ·  {dur}  ·  {format_size(info.size_bytes)}"
        )

    def update_image_info(self, info: ImageInfo) -> None:
        self.lbl_meta.configure(
            text=f"{info.resolution_str}  ·  {info.format_name}  ·  {format_size(info.size_bytes)}"
        )

    def set_working(self, percent: float, detail: str = "") -> None:
        self.configure(border_color=self._accent)
        if not self.progress.winfo_ismapped():
            self.progress.pack(fill="x", pady=(7, 0))
        self.progress.set(max(0.0, min(1.0, percent / 100.0)))
        status_txt = f"{percent:.0f}%{(' · ' + detail) if detail else ''}"
        self.lbl_status.configure(text=status_txt, fg_color=self._accent_soft, text_color=self._accent)
        if self.lbl_result.winfo_ismapped():
            self.lbl_result.pack_forget()

    def set_finished(self, res: CompressionResult) -> None:
        if self.progress.winfo_ismapped():
            self.progress.pack_forget()

        if res.cancelled:
            self.configure(border_color=BORDER)
            self.lbl_status.configure(text="Dibatalkan", fg_color=WARNING_SOFT, text_color=WARNING)
            return

        if res.success:
            out_name = Path(res.output_path).name
            out_ext = Path(res.output_path).suffix.lstrip(".").upper()
            pct = res.saved_percent
            orig_s = format_size(res.original_bytes)
            comp_s = format_size(res.compressed_bytes)

            if self._is_convert:
                self.configure(border_color=SUCCESS)
                self.lbl_status.configure(text=f"→ {out_ext} ✓", fg_color=SUCCESS_SOFT, text_color=SUCCESS)
                self.lbl_result.configure(
                    text=f"✓ {orig_s} → {comp_s}  ·  Tersimpan: {self._truncate(out_name, 38)}",
                    text_color=SUCCESS,
                )
            elif pct >= 0:
                self.configure(border_color=SUCCESS)
                self.lbl_status.configure(text=f"Hemat {pct:.1f}% ✓", fg_color=SUCCESS_SOFT, text_color=SUCCESS)
                self.lbl_result.configure(
                    text=f"✓ {orig_s} → {comp_s}  ·  Tersimpan: {self._truncate(out_name, 38)}",
                    text_color=SUCCESS,
                )
            else:
                self.configure(border_color=WARNING)
                self.lbl_status.configure(text=f"+{abs(pct):.1f}% ⚠", fg_color=WARNING_SOFT, text_color=WARNING)
                self.lbl_result.configure(
                    text=f"⚠ File sumber sudah padat ({orig_s} → {comp_s})  ·  {self._truncate(out_name, 30)}",
                    text_color=WARNING,
                )

            if not self.lbl_result.winfo_ismapped():
                self.lbl_result.pack(fill="x", pady=(6, 0))
            if not self.btn_rerun.winfo_ismapped():
                self.btn_rerun.pack(side="left", padx=(0, 5), before=self.btn_rename)
            if not self.btn_open.winfo_ismapped():
                self.btn_open.pack(side="left", padx=(0, 5), before=self.btn_rerun)
        else:
            self.configure(border_color=DANGER)
            self.lbl_status.configure(text="Gagal ✗", fg_color=DANGER_SOFT, text_color=DANGER)
            short_err = (res.error_message or "Error").splitlines()[0][:72]
            self.lbl_result.configure(text=f"✗ {short_err}", text_color=DANGER)
            if not self.lbl_result.winfo_ismapped():
                self.lbl_result.pack(fill="x", pady=(6, 0))


class PithPressApp(ctk.CTk):
    """Main macOS-inspired desktop app with 2 Main Views (Video / Foto) × 2 Distinct Tools (Kompres / Convert)."""

    def __init__(self):
        self.current_theme = _load_theme_pref()
        ctk.set_appearance_mode(self.current_theme)
        ctk.set_default_color_theme("blue")

        super().__init__(fg_color=BG_WINDOW)
        self.title("PithPress — Video & Foto Studio")
        self.minsize(900, 620)
        self._apply_window_icon()

        self.ffmpeg_path = find_binary("ffmpeg")
        self.ffprobe_path = find_binary("ffprobe")
        self.compressor = VideoCompressor(self.ffmpeg_path, self.ffprobe_path)
        self.available_encoders: list[EncoderOption] = []

        # Navigation state: 2 Main Views ("video" | "photo") × 2 Separate Tasks ("compress" | "convert")
        self.active_media = "video"
        self.active_task_by_media = {"video": "compress", "photo": "compress"}

        # 4 completely independent queues (one per mode_key)
        self.queues: dict[str, dict[str, QueueItem]] = {k: {} for k in MODE_META}
        self.queue_orders: dict[str, list[str]] = {k: [] for k in MODE_META}
        self._id_counter = 0

        self.is_running = False
        self.stop_batch = False
        self.last_output_path: Optional[str] = None
        self.log_lines: list[str] = []
        self._log_window: Optional[ctk.CTkToplevel] = None
        self._log_textbox: Optional[ctk.CTkTextbox] = None

        # --- Video Compress settings ---
        self.vc_codec_key = "h265"
        self.vc_quality_key = "optimal"
        self.vc_custom_crf = 23
        self._accel_map: dict[str, str] = {
            "Otomatis (GPU Terbaik)": "auto",
            "CPU (Rasio Terbaik)": "cpu",
        }
        self._cpu_speed_map = {
            "Cepat (fast)": "fast",
            "Seimbang (medium)": "medium",
            "Kompresi Terbaik (slow)": "slow",
        }
        self._audio_map = {
            "Salin Asli (Lossless)": "copy",
            "AAC 192 kbps (Tinggi)": "aac_192",
            "AAC 128 kbps (Hemat)": "aac_128",
        }
        self.var_accel = tk.StringVar(value="Otomatis (GPU Terbaik)")
        self.var_cpu_speed = tk.StringVar(value="Seimbang (medium)")
        self.var_audio = tk.StringVar(value="Salin Asli (Lossless)")

        # --- Video Convert settings ---
        self.vconv_format = "mp4"
        self.vconv_mode = "smart"  # "smart" or "universal"

        # --- Photo Compress settings ---
        self.pc_quality_key = "optimal"
        self.pc_custom_q = 80
        self.pc_format = "keep"  # "keep", "jpg", "webp"

        # --- Photo Convert settings ---
        self.pconv_format = "jpg"  # "jpg", "png", "webp", "bmp", "pdf"
        self.pconv_quality = "max"  # "max", "high", "balanced"

        # --- Shared Storage & Metadata settings ---
        self.var_same_folder = tk.BooleanVar(value=True)
        self.var_output_dir = tk.StringVar(value="")
        self.var_keep_meta = tk.BooleanVar(value=True)

        # Dynamic view registries
        self._queue_stages: dict[str, ctk.CTkFrame] = {}
        self._drop_zones: dict[str, ctk.CTkFrame] = {}
        self._card_scroll_wraps: dict[str, ctk.CTkFrame] = {}
        self._card_scrolls: dict[str, ctk.CTkScrollableFrame] = {}
        self._inspector_panels: dict[str, ctk.CTkFrame] = {}
        self._storage_segs: list[ctk.CTkSegmentedButton] = []
        self._storage_custom_rows: list[ctk.CTkFrame] = []

        self._ui_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._build_ui()
        self._center_window()
        self.after(25, self._drain_ui_queue)

        set_titlebar_theme(self, dark=(self.current_theme == "dark"))
        self._drop_target = WinDropTarget(self, self._handle_dropped_paths)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if not self.ffmpeg_path:
            self._set_hw_badge("FFmpeg Tidak Ditemukan", DANGER, DANGER_SOFT)
        else:
            threading.Thread(target=self._detect_hardware_worker, daemon=True).start()

    @property
    def active_mode(self) -> str:
        return f"{self.active_media}_{self.active_task_by_media[self.active_media]}"

    def _apply_window_icon(self) -> None:
        candidates = []
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent / "pithpress.ico")
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                candidates.append(Path(meipass) / "pithpress.ico")
        candidates.append(Path(__file__).resolve().parent / "pithpress.ico")
        for ico in candidates:
            if ico.is_file():
                try:
                    self.iconbitmap(default=str(ico))
                except Exception:
                    pass
                break

    def _load_brand_icon_image(self):
        """Load the PithPress PNG app icon for the macOS-style header bar (with safe fallback)."""
        candidates = []
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent / "assets" / "logo" / "pithpress-app-icon-128.png")
            meipass = getattr(sys, "_MEIPASS", None)
            if meipass:
                candidates.append(Path(meipass) / "assets" / "logo" / "pithpress-app-icon-128.png")
                candidates.append(Path(meipass) / "pithpress-app-icon-128.png")
        candidates.append(Path(__file__).resolve().parent / "assets" / "logo" / "pithpress-app-icon-128.png")
        for png in candidates:
            if png.is_file():
                try:
                    from PIL import Image
                    img = Image.open(png).convert("RGBA")
                    return ctk.CTkImage(light_image=img, dark_image=img, size=(36, 36))
                except Exception:
                    pass
        return None

    def _center_window(self) -> None:
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        w = min(1160, max(940, int(sw * 0.84)))
        h = min(800, max(640, int(sh * 0.84)))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 2 - 16)
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _safe_ui(self, fn) -> None:
        self._ui_queue.put(fn)

    def _drain_ui_queue(self) -> None:
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                pass
        try:
            if self.winfo_exists():
                self.after(25, self._drain_ui_queue)
        except Exception:
            pass

    # --- Theme Switching (Smooth Animated Pill + Atomic WM_SETREDRAW Swap) ---

    def _on_theme_toggle(self, mode: str) -> None:
        new_mode = "light" if mode in ("light", "☀ Cerah") else "dark"
        if new_mode == self.current_theme:
            return
        self.current_theme = new_mode
        is_dark = new_mode == "dark"

        freeze_window_redraw(self)
        try:
            ctk.set_appearance_mode(new_mode)
            set_titlebar_theme(self, dark=is_dark, repaint=False)
            if hasattr(self, "theme_switch"):
                self.theme_switch.sync_theme_bg(is_dark)
            self.update_idletasks()
        finally:
            thaw_window_redraw(self)

        if self._log_window and self._log_window.winfo_exists():
            set_titlebar_theme(self._log_window, dark=is_dark, repaint=True)
        _save_theme_pref(new_mode)

    # --- UI Construction ---

    def _build_ui(self) -> None:
        outer = ctk.CTkFrame(self, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=20, pady=14)

        # 1. Top macOS Header Bar (Brand | Main Media Switcher [Video / Foto] | GPU Badge + Theme Switch)
        header = ctk.CTkFrame(outer, fg_color="transparent")
        header.pack(fill="x", pady=(0, 10))
        header.columnconfigure(0, weight=1)
        header.columnconfigure(1, weight=0)
        header.columnconfigure(2, weight=1)

        # Left Brand
        brand = ctk.CTkFrame(header, fg_color="transparent")
        brand.grid(row=0, column=0, sticky="w")

        self._brand_icon_img = self._load_brand_icon_image()
        if self._brand_icon_img is not None:
            self.lbl_app_icon = ctk.CTkLabel(
                brand,
                text="",
                image=self._brand_icon_img,
                width=36,
                height=36,
                fg_color="transparent",
            )
        else:
            self.lbl_app_icon = ctk.CTkLabel(
                brand,
                text="▶",
                width=36,
                height=36,
                corner_radius=10,
                fg_color=ACCENT,
                text_color="#FFFFFF",
                font=ctk.CTkFont(family=FONT_UI, size=15, weight="bold"),
            )
        self.lbl_app_icon.pack(side="left", padx=(0, 10))

        title_col = ctk.CTkFrame(brand, fg_color="transparent")
        title_col.pack(side="left")
        ctk.CTkLabel(
            title_col,
            text="PithPress",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=18, weight="bold"),
        ).pack(anchor="w")
        self.lbl_subtitle = ctk.CTkLabel(
            title_col,
            text="Video & Foto Studio",
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11),
        )
        self.lbl_subtitle.pack(anchor="w")

        # Center Main View Switcher: 2 Main Views (Video vs Foto)
        self.seg_main_media = ctk.CTkSegmentedButton(
            header,
            values=["🎬  Video", "🖼  Foto"],
            command=self._on_main_media_change,
            height=36,
            width=230,
            corner_radius=10,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=13, weight="bold"),
        )
        self.seg_main_media.set("🎬  Video")
        self.seg_main_media.grid(row=0, column=1, padx=12)

        # Right Status + Theme Toggle
        header_right = ctk.CTkFrame(header, fg_color="transparent")
        header_right.grid(row=0, column=2, sticky="e")

        self.hw_badge = ctk.CTkLabel(
            header_right,
            text="⏳ Mendeteksi GPU...",
            fg_color=BG_SUBTLE,
            text_color=TEXT_SECONDARY,
            corner_radius=9,
            padx=11,
            pady=5,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.hw_badge.pack(side="left", padx=(0, 10))

        self.theme_switch = ThemeToggleSwitch(
            header_right,
            initial_dark=(self.current_theme == "dark"),
            on_change=self._on_theme_toggle,
            width=64,
            height=32,
        )
        self.theme_switch.pack(side="left")

        # 2. Dedicated Tool Mode Bar (Separates Kompres vs Convert cleanly!)
        mode_strip = ctk.CTkFrame(
            outer,
            fg_color=BG_CARD,
            border_color=BORDER,
            border_width=1,
            corner_radius=12,
        )
        mode_strip.pack(fill="x", pady=(0, 12))

        ms_inner = ctk.CTkFrame(mode_strip, fg_color="transparent")
        ms_inner.pack(fill="x", padx=12, pady=8)

        self.seg_task_mode = ctk.CTkSegmentedButton(
            ms_inner,
            values=["⚡ Kompres Video", "⇄ Convert Video"],
            command=self._on_task_mode_change,
            height=32,
            corner_radius=8,
            fg_color=SEG_TRACK,
            selected_color=ACCENT,
            selected_hover_color=ACCENT_HOVER,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_task_mode.set("⚡ Kompres Video")
        self.seg_task_mode.pack(side="left")

        self.lbl_mode_desc = ctk.CTkLabel(
            ms_inner,
            text="",
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=12),
            anchor="w",
        )
        self.lbl_mode_desc.pack(side="left", padx=(14, 0), fill="x", expand=True)

        # 3. Bottom Floating Action Dock (Packed FIRST with side="bottom" so ALWAYS visible!)
        self._build_bottom_dock(outer)

        # 4. Main Workspace (Left Queue + Right Inspector)
        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=13, minsize=460)
        body.columnconfigure(1, weight=8, minsize=345)
        body.rowconfigure(0, weight=1)

        self._build_queue_pane(body)
        self._build_inspector_pane(body)

        # Initialize active mode visual state
        self._sync_active_mode_ui()

    def _build_queue_pane(self, parent) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=BG_CARD,
            border_color=BORDER,
            border_width=1,
            corner_radius=16,
        )
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 14))

        # Top toolbar inside Queue Card
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=16, pady=(13, 9))

        title_row = ctk.CTkFrame(top, fg_color="transparent")
        title_row.pack(side="left")

        self.lbl_queue_title = ctk.CTkLabel(
            title_row,
            text="Antrian Kompres Video",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=14, weight="bold"),
        )
        self.lbl_queue_title.pack(side="left")

        self.lbl_count_pill = ctk.CTkLabel(
            title_row,
            text="0",
            fg_color=BG_SUBTLE,
            text_color=TEXT_SECONDARY,
            corner_radius=8,
            padx=8,
            pady=1,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.lbl_count_pill.pack(side="left", padx=(8, 0))

        btns = ctk.CTkFrame(top, fg_color="transparent")
        btns.pack(side="right")

        self.btn_add_files = ctk.CTkButton(
            btns,
            text="+ Video",
            width=76,
            height=30,
            corner_radius=8,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=self._add_files_dialog,
        )
        self.btn_add_files.pack(side="left", padx=(0, 6))

        self.btn_add_folder = ctk.CTkButton(
            btns,
            text="+ Folder",
            width=76,
            height=30,
            corner_radius=8,
            fg_color=BG_SUBTLE,
            hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=self._add_folder_dialog,
        )
        self.btn_add_folder.pack(side="left", padx=(0, 6))

        self.btn_clear = ctk.CTkButton(
            btns,
            text="Bersihkan",
            width=76,
            height=30,
            corner_radius=8,
            fg_color="transparent",
            hover_color=DANGER_SOFT,
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=self._clear_active_queue,
        )
        self.btn_clear.pack(side="left")

        # Select-All Bar (shown cleanly whenever active queue has >= 1 item)
        self.var_select_all = tk.BooleanVar(value=False)
        self.select_all_bar = ctk.CTkFrame(
            card,
            fg_color=BG_SUBTLE,
            corner_radius=9,
        )
        sa_inner = ctk.CTkFrame(self.select_all_bar, fg_color="transparent")
        sa_inner.pack(fill="x", padx=12, pady=6)

        self.chk_select_all = ctk.CTkCheckBox(
            sa_inner,
            text="Pilih Semua",
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=5,
            border_width=2,
            border_color=TEXT_MUTED,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            checkmark_color="#FFFFFF",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            variable=self.var_select_all,
            command=self._on_toggle_select_all,
        )
        self.chk_select_all.pack(side="left")

        self.lbl_selected_pill = ctk.CTkLabel(
            sa_inner,
            text="Dipilih: 0 / 0",
            fg_color=BG_CARD,
            text_color=TEXT_SECONDARY,
            corner_radius=7,
            padx=9,
            pady=2,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.lbl_selected_pill.pack(side="right")

        # Container holding 4 independent mode stages
        self.queue_host = ctk.CTkFrame(card, fg_color="transparent")
        self.queue_host.pack(fill="both", expand=True, padx=14, pady=(0, 10))

        for mode_key, meta in MODE_META.items():
            stage = ctk.CTkFrame(self.queue_host, fg_color="transparent")
            self._queue_stages[mode_key] = stage

            # Empty Drop Zone tailored to this exact mode
            dz = ctk.CTkFrame(
                stage,
                fg_color=BG_SUBTLE,
                border_color=BORDER,
                border_width=2,
                corner_radius=14,
            )
            dz.pack(fill="both", expand=True)
            self._drop_zones[mode_key] = dz

            dz_center = ctk.CTkFrame(dz, fg_color="transparent")
            dz_center.place(relx=0.5, rely=0.5, anchor="center")

            ctk.CTkLabel(
                dz_center,
                text=meta["drop_icon"],
                width=58,
                height=58,
                corner_radius=29,
                fg_color=meta["accent_soft"],
                text_color=meta["accent"],
                font=ctk.CTkFont(family=FONT_UI, size=25, weight="bold"),
            ).pack(pady=(0, 10))

            ctk.CTkLabel(
                dz_center,
                text=meta["drop_title"],
                text_color=TEXT_PRIMARY,
                font=ctk.CTkFont(family=FONT_UI, size=15, weight="bold"),
            ).pack()

            ctk.CTkLabel(
                dz_center,
                text=meta["drop_sub"],
                text_color=TEXT_SECONDARY,
                font=ctk.CTkFont(family=FONT_UI, size=12),
                justify="center",
            ).pack(pady=(6, 16))

            dz_btns = ctk.CTkFrame(dz_center, fg_color="transparent")
            dz_btns.pack()
            ctk.CTkButton(
                dz_btns,
                text=meta["add_hero"],
                width=126,
                height=35,
                corner_radius=10,
                fg_color=meta["accent"],
                hover_color=meta["accent_hover"],
                text_color="#FFFFFF",
                font=ctk.CTkFont(family=FONT_UI, size=13, weight="bold"),
                command=self._add_files_dialog,
            ).pack(side="left", padx=(0, 8))

            ctk.CTkButton(
                dz_btns,
                text="+ Pilih Folder",
                width=116,
                height=35,
                corner_radius=10,
                fg_color=BG_CARD,
                hover_color=BG_HOVER,
                text_color=TEXT_PRIMARY,
                border_width=1,
                border_color=BORDER,
                font=ctk.CTkFont(family=FONT_UI, size=13, weight="bold"),
                command=self._add_folder_dialog,
            ).pack(side="left")

            # Scrollable card list wrapped in a plain CTkFrame (avoids CTkScrollableFrame winfo_ismapped quirk)
            scroll_wrap = ctk.CTkFrame(stage, fg_color="transparent")
            scroll = ctk.CTkScrollableFrame(
                scroll_wrap,
                fg_color="transparent",
                corner_radius=10,
                scrollbar_button_color=BG_HOVER,
                scrollbar_button_hover_color=TEXT_MUTED,
            )
            scroll.pack(fill="both", expand=True)
            self._card_scroll_wraps[mode_key] = scroll_wrap
            self._card_scrolls[mode_key] = scroll

        ctk.CTkLabel(
            card,
            text="File asli & hasil sebelumnya tidak pernah ditimpa — otomatis buat salinan (2), (3) jika nama sama.",
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(family=FONT_UI, size=11),
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 10))

    # --- 4 Dedicated Inspector Panels (Right Sidebar) ---

    def _build_inspector_pane(self, parent) -> None:
        card = ctk.CTkFrame(
            parent,
            fg_color=BG_CARD,
            border_color=BORDER,
            border_width=1,
            corner_radius=16,
        )
        card.grid(row=0, column=1, sticky="nsew")

        self.lbl_inspector_title = ctk.CTkLabel(
            card,
            text="Pengaturan Kompres Video",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=14, weight="bold"),
            anchor="w",
        )
        self.lbl_inspector_title.pack(fill="x", padx=16, pady=(13, 6))

        self.lbl_profile_summary = ctk.CTkLabel(
            card,
            text="",
            fg_color=BG_SUBTLE,
            text_color=TEXT_SECONDARY,
            corner_radius=9,
            padx=10,
            pady=7,
            font=ctk.CTkFont(family=FONT_MONO, size=11),
            anchor="w",
        )
        self.lbl_profile_summary.pack(side="bottom", fill="x", padx=14, pady=(6, 12))

        self.inspector_host = ctk.CTkFrame(card, fg_color="transparent")
        self.inspector_host.pack(fill="both", expand=True, padx=8, pady=(0, 2))

        builders = {
            "video_compress": self._build_panel_video_compress,
            "video_convert": self._build_panel_video_convert,
            "photo_compress": self._build_panel_photo_compress,
            "photo_convert": self._build_panel_photo_convert,
        }
        for key, builder in builders.items():
            wrapper = ctk.CTkFrame(self.inspector_host, fg_color="transparent")
            panel = builder(wrapper)
            panel.pack(fill="both", expand=True)
            self._inspector_panels[key] = wrapper

    def _make_scroll_panel(self, parent) -> ctk.CTkScrollableFrame:
        return ctk.CTkScrollableFrame(
            parent,
            fg_color="transparent",
            scrollbar_button_color=BG_HOVER,
            scrollbar_button_hover_color=TEXT_MUTED,
        )

    def _build_storage_section(self, scroll, meta_label: str = "Pertahankan metadata asli") -> None:
        self._inspector_label(scroll, "LOKASI SIMPAN HASIL", pad_top=6)
        store_box = ctk.CTkFrame(scroll, fg_color=BG_SUBTLE, corner_radius=12)
        store_box.pack(fill="x", padx=6, pady=(0, 6))

        seg = ctk.CTkSegmentedButton(
            store_box,
            values=["Folder Asli", "Pilih Folder"],
            command=self._on_output_seg_change,
            height=30,
            corner_radius=8,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        seg.set("Folder Asli")
        seg.pack(fill="x", padx=10, pady=(10, 6))
        self._storage_segs.append(seg)

        custom_row = ctk.CTkFrame(store_box, fg_color="transparent")
        entry = ctk.CTkEntry(
            custom_row,
            textvariable=self.var_output_dir,
            placeholder_text="Pilih folder tujuan...",
            height=30,
            corner_radius=8,
            fg_color=BG_CARD,
            border_color=BORDER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=11),
        )
        entry.pack(side="left", fill="x", expand=True, padx=(0, 6))
        ctk.CTkButton(
            custom_row,
            text="Pilih...",
            width=56,
            height=30,
            corner_radius=8,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            command=self._pick_output_dir,
        ).pack(side="right")

        sw_row = ctk.CTkFrame(store_box, fg_color="transparent")
        sw_row.pack(fill="x", padx=12, pady=(4, 10))
        ctk.CTkLabel(
            sw_row,
            text=meta_label,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12),
        ).pack(side="left")
        ctk.CTkSwitch(
            sw_row,
            text="",
            width=42,
            variable=self.var_keep_meta,
            progress_color=SUCCESS,
            button_color="#FFFFFF",
            button_hover_color="#F0F0F0",
        ).pack(side="right")

        custom_row._anchor_before = sw_row  # type: ignore[attr-defined]
        self._storage_custom_rows.append(custom_row)

    def _build_panel_video_compress(self, parent) -> ctk.CTkScrollableFrame:
        scroll = self._make_scroll_panel(parent)

        self._inspector_label(scroll, "CODEC VIDEO (MP4)")
        self.seg_vc_codec = ctk.CTkSegmentedButton(
            scroll,
            values=["H.265 (Terkecil)", "H.264 (Universal)"],
            command=self._on_vc_codec_change,
            height=34,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_vc_codec.set("H.265 (Terkecil)")
        self.seg_vc_codec.pack(fill="x", padx=6)

        self.lbl_vc_codec_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_vc_codec_desc.pack(fill="x", padx=8, pady=(5, 10))

        self._inspector_label(scroll, "KUALITAS VISUAL")
        self.seg_vc_quality = ctk.CTkSegmentedButton(
            scroll,
            values=["Ultra", "Optimal", "Hemat", "Custom"],
            command=self._on_vc_quality_change,
            height=34,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_vc_quality.set("Optimal")
        self.seg_vc_quality.pack(fill="x", padx=6)

        self.lbl_vc_qual_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_vc_qual_desc.pack(fill="x", padx=8, pady=(5, 6))

        # Custom CRF / CQ Slider (14..48) + stepper buttons
        self.vc_crf_box = ctk.CTkFrame(scroll, fg_color=BG_SUBTLE, corner_radius=10)
        crf_hdr = ctk.CTkFrame(self.vc_crf_box, fg_color="transparent")
        crf_hdr.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkLabel(
            crf_hdr, text="CRF / CQ", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        ).pack(side="left")

        crf_ctrl = ctk.CTkFrame(crf_hdr, fg_color="transparent")
        crf_ctrl.pack(side="right")
        ctk.CTkButton(
            crf_ctrl, text="−", width=24, height=22, corner_radius=6,
            fg_color=BG_CARD, hover_color=BG_HOVER, text_color=TEXT_PRIMARY,
            border_width=1, border_color=BORDER, font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=lambda: self._step_vc_crf(-1),
        ).pack(side="left", padx=(0, 6))

        self.lbl_vc_crf_val = ctk.CTkLabel(
            crf_ctrl, text="23 · Tajam", text_color=ACCENT,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.lbl_vc_crf_val.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            crf_ctrl, text="+", width=24, height=22, corner_radius=6,
            fg_color=BG_CARD, hover_color=BG_HOVER, text_color=TEXT_PRIMARY,
            border_width=1, border_color=BORDER, font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=lambda: self._step_vc_crf(1),
        ).pack(side="left")

        self.vc_crf_slider = ctk.CTkSlider(
            self.vc_crf_box, from_=14, to=48, number_of_steps=34,
            button_color=ACCENT, button_hover_color=ACCENT_HOVER,
            progress_color=ACCENT, fg_color=BG_CARD, command=self._on_vc_crf_slide,
        )
        self.vc_crf_slider.set(self.vc_custom_crf)
        self.vc_crf_slider.pack(fill="x", padx=12, pady=(2, 2))

        hints = ctk.CTkFrame(self.vc_crf_box, fg_color="transparent")
        hints.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(hints, text="14 · Paling Tajam", text_color=TEXT_MUTED, font=ctk.CTkFont(family=FONT_UI, size=10)).pack(side="left")
        ctk.CTkLabel(hints, text="48 · Ultra Kecil", text_color=TEXT_MUTED, font=ctk.CTkFont(family=FONT_UI, size=10)).pack(side="right")

        self.lbl_sec_perf = self._inspector_label(scroll, "PERFORMA & AUDIO", pad_top=6)
        perf_box = ctk.CTkFrame(scroll, fg_color=BG_SUBTLE, corner_radius=12)
        perf_box.pack(fill="x", padx=6, pady=(0, 8))

        self.opt_accel = self._setting_dropdown_row(
            perf_box, "Akselerasi", self.var_accel, list(self._accel_map.keys()),
            command=lambda _v: self._refresh_settings_summary(),
        )
        self.cpu_speed_container = ctk.CTkFrame(perf_box, fg_color="transparent")
        self.opt_cpu_speed = self._setting_dropdown_row(
            self.cpu_speed_container, "Preset CPU", self.var_cpu_speed, list(self._cpu_speed_map.keys()),
            command=lambda _v: self._refresh_settings_summary(), top_pad=0,
        )
        self.audio_row_frame = ctk.CTkFrame(perf_box, fg_color="transparent")
        self.audio_row_frame.pack(fill="x")
        self.opt_audio = self._setting_dropdown_row(
            self.audio_row_frame, "Audio", self.var_audio, list(self._audio_map.keys()),
            command=lambda _v: self._refresh_settings_summary(), bottom_pad=10,
        )

        self._build_storage_section(scroll, "Pertahankan metadata video")
        return scroll

    def _build_panel_video_convert(self, parent) -> ctk.CTkScrollableFrame:
        scroll = self._make_scroll_panel(parent)

        self._inspector_label(scroll, "FORMAT VIDEO TUJUAN")
        self.seg_vconv_fmt = ctk.CTkSegmentedButton(
            scroll,
            values=["MP4", "MKV", "MOV", "WEBM", "MP3"],
            command=self._on_vconv_fmt_change,
            height=36,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_vconv_fmt.set("MP4")
        self.seg_vconv_fmt.pack(fill="x", padx=6)

        self.lbl_vconv_fmt_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_vconv_fmt_desc.pack(fill="x", padx=8, pady=(6, 12))

        self._inspector_label(scroll, "MODE KONVERSI")
        self.seg_vconv_mode = ctk.CTkSegmentedButton(
            scroll,
            values=["Cepat (Instan)", "Universal (Re-encode)"],
            command=self._on_vconv_mode_change,
            height=34,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_vconv_mode.set("Cepat (Instan)")
        self.seg_vconv_mode.pack(fill="x", padx=6)

        self.lbl_vconv_mode_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_vconv_mode_desc.pack(fill="x", padx=8, pady=(6, 10))

        self._build_storage_section(scroll, "Pertahankan metadata video")
        return scroll

    def _build_panel_photo_compress(self, parent) -> ctk.CTkScrollableFrame:
        scroll = self._make_scroll_panel(parent)

        self._inspector_label(scroll, "KUALITAS FOTO")
        self.seg_pc_quality = ctk.CTkSegmentedButton(
            scroll,
            values=["Ultra", "Optimal", "Hemat", "Custom"],
            command=self._on_pc_quality_change,
            height=34,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_pc_quality.set("Optimal")
        self.seg_pc_quality.pack(fill="x", padx=6)

        self.lbl_pc_qual_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_pc_qual_desc.pack(fill="x", padx=8, pady=(5, 6))

        # Custom Photo Quality Slider (10..98%)
        self.pc_q_box = ctk.CTkFrame(scroll, fg_color=BG_SUBTLE, corner_radius=10)
        q_hdr = ctk.CTkFrame(self.pc_q_box, fg_color="transparent")
        q_hdr.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkLabel(
            q_hdr, text="Kualitas", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        ).pack(side="left")

        q_ctrl = ctk.CTkFrame(q_hdr, fg_color="transparent")
        q_ctrl.pack(side="right")
        ctk.CTkButton(
            q_ctrl, text="−", width=24, height=22, corner_radius=6,
            fg_color=BG_CARD, hover_color=BG_HOVER, text_color=TEXT_PRIMARY,
            border_width=1, border_color=BORDER, font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=lambda: self._step_pc_q(-2),
        ).pack(side="left", padx=(0, 6))

        self.lbl_pc_q_val = ctk.CTkLabel(
            q_ctrl, text="80% · Tajam", text_color=ACCENT,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.lbl_pc_q_val.pack(side="left", padx=(0, 6))

        ctk.CTkButton(
            q_ctrl, text="+", width=24, height=22, corner_radius=6,
            fg_color=BG_CARD, hover_color=BG_HOVER, text_color=TEXT_PRIMARY,
            border_width=1, border_color=BORDER, font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=lambda: self._step_pc_q(2),
        ).pack(side="left")

        self.pc_q_slider = ctk.CTkSlider(
            self.pc_q_box, from_=10, to=98, number_of_steps=88,
            button_color=ACCENT, button_hover_color=ACCENT_HOVER,
            progress_color=ACCENT, fg_color=BG_CARD, command=self._on_pc_q_slide,
        )
        self.pc_q_slider.set(self.pc_custom_q)
        self.pc_q_slider.pack(fill="x", padx=12, pady=(2, 2))

        q_hints = ctk.CTkFrame(self.pc_q_box, fg_color="transparent")
        q_hints.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(q_hints, text="10% · Ultra Kecil", text_color=TEXT_MUTED, font=ctk.CTkFont(family=FONT_UI, size=10)).pack(side="left")
        ctk.CTkLabel(q_hints, text="98% · Paling Tajam", text_color=TEXT_MUTED, font=ctk.CTkFont(family=FONT_UI, size=10)).pack(side="right")

        self.lbl_sec_pc_fmt = self._inspector_label(scroll, "FORMAT HASIL KOMPRES", pad_top=6)
        self.seg_pc_fmt = ctk.CTkSegmentedButton(
            scroll,
            values=["Format Asli", "JPG", "WEBP"],
            command=self._on_pc_fmt_change,
            height=34,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_pc_fmt.set("Format Asli")
        self.seg_pc_fmt.pack(fill="x", padx=6)

        self.lbl_pc_fmt_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_pc_fmt_desc.pack(fill="x", padx=8, pady=(5, 8))

        self._build_storage_section(scroll, "Pertahankan data EXIF foto")
        return scroll

    def _build_panel_photo_convert(self, parent) -> ctk.CTkScrollableFrame:
        scroll = self._make_scroll_panel(parent)

        self._inspector_label(scroll, "FORMAT FOTO TUJUAN")
        self.seg_pconv_fmt = ctk.CTkSegmentedButton(
            scroll,
            values=["JPG", "PNG", "WEBP", "BMP", "PDF"],
            command=self._on_pconv_fmt_change,
            height=36,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
        )
        self.seg_pconv_fmt.set("JPG")
        self.seg_pconv_fmt.pack(fill="x", padx=6)

        self.lbl_pconv_fmt_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_pconv_fmt_desc.pack(fill="x", padx=8, pady=(6, 12))

        self._inspector_label(scroll, "KUALITAS KONVERSI")
        self.seg_pconv_qual = ctk.CTkSegmentedButton(
            scroll,
            values=["Maksimal (95%)", "Tinggi (88%)", "Seimbang (80%)"],
            command=self._on_pconv_qual_change,
            height=34,
            corner_radius=9,
            fg_color=SEG_TRACK,
            selected_color=SEG_SELECTED,
            selected_hover_color=SEG_SELECTED,
            unselected_color=SEG_TRACK,
            unselected_hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
        )
        self.seg_pconv_qual.set("Maksimal (95%)")
        self.seg_pconv_qual.pack(fill="x", padx=6)

        self.lbl_pconv_qual_desc = ctk.CTkLabel(
            scroll, text="", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w", justify="left", wraplength=305,
        )
        self.lbl_pconv_qual_desc.pack(fill="x", padx=8, pady=(6, 10))

        self._build_storage_section(scroll, "Pertahankan data EXIF foto")
        return scroll

    def _build_bottom_dock(self, parent) -> None:
        dock = ctk.CTkFrame(
            parent,
            fg_color=BG_CARD,
            border_color=BORDER,
            border_width=1,
            corner_radius=16,
        )
        dock.pack(side="bottom", fill="x", pady=(12, 0))

        inner = ctk.CTkFrame(dock, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=(10, 12))

        # Quick Save Location Bar
        dest_bar = ctk.CTkFrame(inner, fg_color="transparent")
        dest_bar.pack(fill="x", pady=(0, 8))

        self.lbl_dest_path = ctk.CTkLabel(
            dest_bar,
            text="📁 Simpan ke: Folder file asli",
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=11),
            anchor="w",
        )
        self.lbl_dest_path.pack(side="left")

        self.btn_dock_folder = ctk.CTkButton(
            dest_bar,
            text="Pilih Lokasi Simpan...",
            width=126,
            height=24,
            corner_radius=7,
            fg_color=ACCENT_SOFT,
            hover_color=BG_HOVER,
            text_color=ACCENT,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            command=self._pick_output_dir_from_dock,
        )
        self.btn_dock_folder.pack(side="left", padx=(10, 0))

        self.btn_dock_reset_dest = ctk.CTkButton(
            dest_bar,
            text="↺ Folder Asli",
            width=84,
            height=24,
            corner_radius=7,
            fg_color="transparent",
            hover_color=BG_SUBTLE,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(family=FONT_UI, size=11, weight="bold"),
            command=self._reset_output_dir_to_same,
        )

        main_row = ctk.CTkFrame(inner, fg_color="transparent")
        main_row.pack(fill="x")

        left = ctk.CTkFrame(main_row, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=(0, 18))

        info_row = ctk.CTkFrame(left, fg_color="transparent")
        info_row.pack(fill="x", pady=(0, 7))

        self.lbl_status = ctk.CTkLabel(
            info_row,
            text="Siap — tambahkan file untuk memulai.",
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=13, weight="bold"),
            anchor="w",
        )
        self.lbl_status.pack(side="left")

        self.lbl_metrics = ctk.CTkLabel(
            info_row,
            text="",
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_MONO, size=11),
            anchor="e",
        )
        self.lbl_metrics.pack(side="right")

        self.progress_bar = ctk.CTkProgressBar(
            left,
            height=8,
            corner_radius=4,
            fg_color=BG_SUBTLE,
            progress_color=ACCENT,
        )
        self.progress_bar.pack(fill="x")
        self.progress_bar.set(0)

        right = ctk.CTkFrame(main_row, fg_color="transparent")
        right.pack(side="right")

        self.btn_log = ctk.CTkButton(
            right,
            text="Log",
            width=52,
            height=38,
            corner_radius=10,
            fg_color=BG_SUBTLE,
            hover_color=BG_HOVER,
            text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            command=self._open_log_window,
        )
        self.btn_log.pack(side="left", padx=(0, 8))

        self.btn_open_out = ctk.CTkButton(
            right,
            text="Buka Output",
            width=94,
            height=38,
            corner_radius=10,
            fg_color=BG_SUBTLE,
            hover_color=BG_HOVER,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            state="disabled",
            command=self._open_last_output,
        )
        self.btn_open_out.pack(side="left", padx=(0, 8))

        self.btn_cancel = ctk.CTkButton(
            right,
            text="Batal",
            width=68,
            height=38,
            corner_radius=10,
            fg_color=BG_SUBTLE,
            hover_color=DANGER_HOVER,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"),
            state="disabled",
            command=self._cancel_job,
        )
        self.btn_cancel.pack(side="left", padx=(0, 8))

        self.btn_start = ctk.CTkButton(
            right,
            text="▶  Mulai Kompres Video",
            width=182,
            height=38,
            corner_radius=10,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_UI, size=13, weight="bold"),
            command=self._start_active_job,
        )
        self.btn_start.pack(side="left")

    def _inspector_label(self, parent, text: str, pad_top: int = 2) -> ctk.CTkLabel:
        lbl = ctk.CTkLabel(
            parent,
            text=text,
            text_color=TEXT_MUTED,
            font=ctk.CTkFont(family=FONT_UI, size=10, weight="bold"),
            anchor="w",
        )
        lbl.pack(fill="x", padx=8, pady=(pad_top, 5))
        return lbl

    def _setting_dropdown_row(
        self,
        parent,
        label: str,
        variable: tk.StringVar,
        values: list[str],
        command,
        top_pad: int = 8,
        bottom_pad: int = 6,
    ) -> ctk.CTkOptionMenu:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=(top_pad, bottom_pad))
        ctk.CTkLabel(
            row, text=label, width=74, anchor="w", text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=12),
        ).pack(side="left")
        menu = ctk.CTkOptionMenu(
            row,
            variable=variable,
            values=values,
            command=command,
            height=30,
            corner_radius=8,
            fg_color=BG_CARD,
            button_color=BG_HOVER,
            button_hover_color=BORDER,
            dropdown_fg_color=BG_CARD,
            dropdown_hover_color=BG_SUBTLE,
            dropdown_text_color=TEXT_PRIMARY,
            text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12),
        )
        menu.pack(side="left", fill="x", expand=True)
        return menu

    # --- Navigation Switching (Video/Foto × Kompres/Convert) ---

    def _on_main_media_change(self, choice: str) -> None:
        if self.is_running:
            self.seg_main_media.set("🎬  Video" if self.active_media == "video" else "🖼  Foto")
            messagebox.showinfo("Sedang Memproses", "Tunggu proses selesai atau klik Batal sebelum berpindah tampilan.")
            return
        self.active_media = "photo" if "Foto" in choice else "video"
        self._sync_active_mode_ui()

    def _on_task_mode_change(self, choice: str) -> None:
        if self.is_running:
            cur_task = self.active_task_by_media[self.active_media]
            vals = self.seg_task_mode.cget("values")
            self.seg_task_mode.set(vals[0] if cur_task == "compress" else vals[1])
            messagebox.showinfo("Sedang Memproses", "Tunggu proses selesai atau klik Batal sebelum berpindah mode.")
            return
        self.active_task_by_media[self.active_media] = "convert" if "Convert" in choice else "compress"
        self._sync_active_mode_ui()

    def _sync_active_mode_ui(self) -> None:
        mode = self.active_mode
        meta = MODE_META[mode]
        is_convert = meta["task"] == "convert"

        # Update sub-mode segmented button labels & color
        if self.active_media == "video":
            task_vals = ["⚡ Kompres Video", "⇄ Convert Video"]
            self.lbl_subtitle.configure(text="Kompres & Convert Video · Resolusi Asli")
            self._update_hw_badge_for_media()
        else:
            task_vals = ["⚡ Kompres Foto", "⇄ Convert Foto"]
            self.lbl_subtitle.configure(text="Kompres & Convert Foto · HEIC & WEBP Ready")
            self._update_hw_badge_for_media()

        self.seg_task_mode.configure(
            values=task_vals,
            selected_color=meta["accent"],
            selected_hover_color=meta["accent_hover"],
        )
        self.seg_task_mode.set(task_vals[1] if is_convert else task_vals[0])

        if getattr(self, "_brand_icon_img", None) is None:
            self.lbl_app_icon.configure(fg_color=meta["accent"], text="⇄" if is_convert else ("🖼" if self.active_media == "photo" else "▶"))
        self.lbl_mode_desc.configure(text=meta["desc"])
        self.lbl_queue_title.configure(text=f"Antrian {meta['title']}")
        self.lbl_inspector_title.configure(text=f"Pengaturan {meta['title']}")
        self.btn_add_files.configure(text=meta["add_btn"], fg_color=meta["accent"], hover_color=meta["accent_hover"])
        self.btn_start.configure(text=meta["run_btn"], fg_color=meta["accent"], hover_color=meta["accent_hover"])
        self.progress_bar.configure(progress_color=meta["accent"])

        # Swap visible queue stage
        for k, stage in self._queue_stages.items():
            if k == mode:
                if not stage.winfo_ismapped():
                    stage.pack(fill="both", expand=True)
            else:
                if stage.winfo_ismapped():
                    stage.pack_forget()

        # Swap visible inspector panel
        for k, panel in self._inspector_panels.items():
            if k == mode:
                if not panel.winfo_ismapped():
                    panel.pack(fill="both", expand=True)
            else:
                if panel.winfo_ismapped():
                    panel.pack_forget()

        self._refresh_settings_summary()
        self._refresh_queue_state()

    # --- Hardware Detection ---

    def _detect_hardware_worker(self) -> None:
        encoders = detect_available_encoders(self.ffmpeg_path)
        self._safe_ui(lambda: self._on_encoders_detected(encoders))

    def _on_encoders_detected(self, encoders: list[EncoderOption]) -> None:
        self.available_encoders = encoders
        hw_list = [e for e in encoders if e.is_hardware]

        self._accel_map = {
            "Otomatis (GPU Terbaik)": "auto",
            "CPU (Rasio Terbaik)": "cpu",
        }
        for enc in encoders:
            self._accel_map[enc.label] = enc.id
        self.opt_accel.configure(values=list(self._accel_map.keys()))

        if hw_list:
            self._append_log(f"Hardware GPU aktif: {', '.join(e.id for e in hw_list)}")
        else:
            self._append_log("Menggunakan mode CPU (libx265 / libx264).")

        self._update_hw_badge_for_media()
        self._refresh_settings_summary()

    def _update_hw_badge_for_media(self) -> None:
        if self.active_media == "photo":
            if HEIF_AVAILABLE:
                self._set_hw_badge("✨ HEIC · WEBP · PNG · JPG", SUCCESS, SUCCESS_SOFT)
            else:
                self._set_hw_badge("✨ WEBP · PNG · JPG", SUCCESS, SUCCESS_SOFT)
            return

        if not self.ffmpeg_path:
            self._set_hw_badge("FFmpeg Tidak Ditemukan", DANGER, DANGER_SOFT)
            return
        hw_list = [e for e in self.available_encoders if e.is_hardware]
        if hw_list:
            backends = []
            for e in hw_list:
                name = {"nvenc": "NVIDIA NVENC", "qsv": "Intel QuickSync", "amf": "AMD AMF"}.get(
                    e.backend, e.backend.upper()
                )
                if name not in backends:
                    backends.append(name)
            self._set_hw_badge(f"⚡ {', '.join(backends)}", SUCCESS, SUCCESS_SOFT)
        elif self.available_encoders:
            self._set_hw_badge("🖥 Mode CPU", TEXT_PRIMARY, BG_SUBTLE)
        else:
            self._set_hw_badge("⏳ Mendeteksi GPU...", TEXT_SECONDARY, BG_SUBTLE)

    def _set_hw_badge(self, text: str, fg, bg) -> None:
        self.hw_badge.configure(text=text, text_color=fg, fg_color=bg)

    # --- Settings Handlers ---

    def _on_vc_codec_change(self, choice: str) -> None:
        self.vc_codec_key = "h265" if "265" in choice else "h264"
        self._refresh_settings_summary()

    def _on_vc_quality_change(self, choice: str) -> None:
        self.vc_quality_key = {"Ultra": "ultra", "Optimal": "optimal", "Hemat": "compact", "Custom": "custom"}.get(choice, "optimal")
        if self.vc_quality_key == "custom":
            if not self.vc_crf_box.winfo_ismapped():
                self.vc_crf_box.pack(fill="x", padx=6, pady=(2, 8), before=self.lbl_sec_perf)
        else:
            if self.vc_crf_box.winfo_ismapped():
                self.vc_crf_box.pack_forget()
        self._refresh_settings_summary()

    def _on_vc_crf_slide(self, value: float) -> None:
        self.vc_custom_crf = max(14, min(48, int(round(value))))
        self._refresh_settings_summary()

    def _step_vc_crf(self, delta: int) -> None:
        self.vc_custom_crf = max(14, min(48, self.vc_custom_crf + delta))
        self.vc_crf_slider.set(self.vc_custom_crf)
        self._refresh_settings_summary()

    def _on_vconv_fmt_change(self, choice: str) -> None:
        self.vconv_format = choice.lower()
        self._refresh_settings_summary()

    def _on_vconv_mode_change(self, choice: str) -> None:
        self.vconv_mode = "smart" if "Cepat" in choice else "universal"
        self._refresh_settings_summary()

    def _on_pc_quality_change(self, choice: str) -> None:
        self.pc_quality_key = {"Ultra": "ultra", "Optimal": "optimal", "Hemat": "compact", "Custom": "custom"}.get(choice, "optimal")
        if self.pc_quality_key == "custom":
            if not self.pc_q_box.winfo_ismapped():
                self.pc_q_box.pack(fill="x", padx=6, pady=(2, 8), before=self.lbl_sec_pc_fmt)
        else:
            if self.pc_q_box.winfo_ismapped():
                self.pc_q_box.pack_forget()
        self._refresh_settings_summary()

    def _on_pc_q_slide(self, value: float) -> None:
        self.pc_custom_q = max(10, min(98, int(round(value))))
        self._refresh_settings_summary()

    def _step_pc_q(self, delta: int) -> None:
        self.pc_custom_q = max(10, min(98, self.pc_custom_q + delta))
        self.pc_q_slider.set(self.pc_custom_q)
        self._refresh_settings_summary()

    def _on_pc_fmt_change(self, choice: str) -> None:
        self.pc_format = "keep" if "Asli" in choice else choice.lower()
        self._refresh_settings_summary()

    def _on_pconv_fmt_change(self, choice: str) -> None:
        self.pconv_format = choice.lower()
        self._refresh_settings_summary()

    def _on_pconv_qual_change(self, choice: str) -> None:
        if "95" in choice:
            self.pconv_quality = "max"
        elif "88" in choice:
            self.pconv_quality = "high"
        else:
            self.pconv_quality = "balanced"
        self._refresh_settings_summary()

    # --- Synchronized Storage Controls (Shared across all 4 panels + Bottom Dock) ---

    def _sync_storage_widgets(self) -> None:
        same = self.var_same_folder.get()
        seg_val = "Folder Asli" if same else "Pilih Folder"
        for seg in self._storage_segs:
            if seg.get() != seg_val:
                seg.set(seg_val)
        for row in self._storage_custom_rows:
            if same:
                if row.winfo_ismapped():
                    row.pack_forget()
            else:
                if not row.winfo_ismapped():
                    row.pack(fill="x", padx=10, pady=(2, 6), before=row._anchor_before)  # type: ignore[attr-defined]
        self._refresh_dest_display()

    def _on_output_seg_change(self, choice: str) -> None:
        if choice == "Folder Asli":
            self.var_same_folder.set(True)
            self._sync_storage_widgets()
        else:
            self.var_same_folder.set(False)
            self._sync_storage_widgets()
            if not self.var_output_dir.get().strip():
                self._pick_output_dir()
                if not self.var_output_dir.get().strip():
                    self.var_same_folder.set(True)
                    self._sync_storage_widgets()

    def _pick_output_dir(self) -> None:
        initial = self.var_output_dir.get().strip() or None
        folder = filedialog.askdirectory(title="Pilih Folder Tujuan Simpan Hasil", initialdir=initial)
        if folder:
            self.var_output_dir.set(folder)
            self.var_same_folder.set(False)
            self._sync_storage_widgets()

    def _pick_output_dir_from_dock(self) -> None:
        if not self.is_running:
            self._pick_output_dir()

    def _reset_output_dir_to_same(self) -> None:
        if self.is_running:
            return
        self.var_same_folder.set(True)
        self._sync_storage_widgets()

    def _refresh_dest_display(self) -> None:
        if not hasattr(self, "lbl_dest_path"):
            return
        if self.var_same_folder.get() or not self.var_output_dir.get().strip():
            self.lbl_dest_path.configure(text="📁 Simpan ke: Folder file asli", text_color=TEXT_SECONDARY)
            self.btn_dock_folder.configure(text="Pilih Lokasi Simpan...")
            if self.btn_dock_reset_dest.winfo_ismapped():
                self.btn_dock_reset_dest.pack_forget()
        else:
            folder = self.var_output_dir.get().strip()
            short = folder if len(folder) <= 46 else "…" + folder[-45:]
            self.lbl_dest_path.configure(text=f"📁 Simpan ke: {short}", text_color=ACCENT)
            self.btn_dock_folder.configure(text="Ganti Folder")
            if not self.btn_dock_reset_dest.winfo_ismapped():
                self.btn_dock_reset_dest.pack(side="left", padx=(6, 0))

    # --- Settings Builders & Summary ---

    def _get_out_dir(self) -> Optional[str]:
        return None if self.var_same_folder.get() else (self.var_output_dir.get().strip() or None)

    def _current_vc_settings(self) -> CompressionSettings:
        return CompressionSettings(
            codec_family=self.vc_codec_key,
            quality_preset=self.vc_quality_key,
            custom_crf=self.vc_custom_crf,
            accel_mode=self._accel_map.get(self.var_accel.get(), "auto"),
            cpu_speed=self._cpu_speed_map.get(self.var_cpu_speed.get(), "medium"),
            audio_mode=self._audio_map.get(self.var_audio.get(), "copy"),
            output_dir=self._get_out_dir(),
            keep_metadata=self.var_keep_meta.get(),
        )

    def _current_vconv_settings(self) -> VideoConvertSettings:
        return VideoConvertSettings(
            target_format=self.vconv_format,
            convert_mode=self.vconv_mode,
            output_dir=self._get_out_dir(),
            keep_metadata=self.var_keep_meta.get(),
        )

    def _current_pc_settings(self) -> ImageCompressSettings:
        return ImageCompressSettings(
            quality_preset=self.pc_quality_key,
            custom_quality=self.pc_custom_q,
            output_format=self.pc_format,
            output_dir=self._get_out_dir(),
            keep_metadata=self.var_keep_meta.get(),
        )

    def _current_pconv_settings(self) -> ImageConvertSettings:
        return ImageConvertSettings(
            target_format=self.pconv_format,
            quality_preset=self.pconv_quality,
            output_dir=self._get_out_dir(),
            keep_metadata=self.var_keep_meta.get(),
        )

    def _refresh_settings_summary(self) -> None:
        self._refresh_dest_display()
        mode = self.active_mode

        if mode == "video_compress":
            settings = self._current_vc_settings()
            enc = select_encoder(self.available_encoders, settings.codec_family, settings.accel_mode)
            q = get_quality_value(settings, enc)
            self.lbl_vc_codec_desc.configure(
                text=(
                    "MP4 H.265 (HEVC) — ukuran 40–70% lebih kecil & tajam. Cocok untuk VLC, HP modern & macOS."
                    if self.vc_codec_key == "h265"
                    else "MP4 H.264 (AVC) — 100% langsung jalan di Windows Media Player, semua HP, TV & WhatsApp."
                )
            )
            q_descs = {
                "ultra": "Visually lossless — nyaris mustahil dibedakan dari video asli.",
                "optimal": "Rekomendasi terbaik — kualitas tetap tajam, ukuran turun drastis.",
                "compact": "Hemat ruang maksimal — ukuran super ramping, tetap jernih.",
                "custom": "Atur CRF/CQ manual (14–48): makin besar angkanya, ukuran makin kecil.",
            }
            self.lbl_vc_qual_desc.configure(text=q_descs.get(self.vc_quality_key, ""))

            v = self.vc_custom_crf
            hint = "Lossless" if v <= 19 else ("Tajam" if v <= 25 else ("Hemat" if v <= 31 else ("Sangat Kecil" if v <= 38 else "Ultra Kecil")))
            self.lbl_vc_crf_val.configure(text=f"{v} · {hint}")

            if not enc.is_hardware:
                if not self.cpu_speed_container.winfo_ismapped():
                    self.cpu_speed_container.pack(fill="x", before=self.audio_row_frame)
            else:
                if self.cpu_speed_container.winfo_ismapped():
                    self.cpu_speed_container.pack_forget()

            q_lbl = "CQ" if enc.is_hardware else "CRF"
            m_tag = "GPU" if enc.is_hardware else f"CPU/{settings.cpu_speed}"
            self.lbl_profile_summary.configure(text=f"{enc.id} [{m_tag}] · {q_lbl} {q} · Resolusi Asli")

        elif mode == "video_convert":
            fmt_descs = {
                "mp4": "Format video paling universal — bisa diputar di semua HP, Windows, TV & web.",
                "mkv": "Container fleksibel — mendukung hampir semua codec & stream copy instan.",
                "mov": "Format standar Apple / macOS / iPhone & software editing seperti Premiere/DaVinci.",
                "webm": "Format ringan modern (VP9 + Opus) — ideal untuk website & upload ringan.",
                "mp3": "Ekstrak trek audio saja dari video menjadi file musik/suara MP3 256 kbps.",
            }
            self.lbl_vconv_fmt_desc.configure(text=fmt_descs.get(self.vconv_format, ""))
            if self.vconv_format == "mp3":
                self.lbl_vconv_mode_desc.configure(text="Mode audio: mengekstrak suara asli ke MP3 berkualitas tinggi (256 kbps).")
                self.lbl_profile_summary.configure(text="Convert → MP3 · Audio 256 kbps (libmp3lame)")
            elif self.vconv_mode == "smart":
                self.lbl_vconv_mode_desc.configure(text="Menyalin stream asli secara instan (0% turun kualitas) jika kompatibel; otomatis re-encode jika perlu.")
                self.lbl_profile_summary.configure(text=f"Convert → {self.vconv_format.upper()} · Cepat (Smart Stream Copy)")
            else:
                self.lbl_vconv_mode_desc.configure(text="Re-encode ulang ke codec standar agar 100% kompatibel di semua pemutar media.")
                self.lbl_profile_summary.configure(text=f"Convert → {self.vconv_format.upper()} · Universal Re-encode")

        elif mode == "photo_compress":
            descs = {
                "ultra": "Kualitas 92% (PNG lossless) — nyaris identik dengan foto asli.",
                "optimal": "Kualitas 82% — rekomendasi terbaik, ukuran turun jauh & tetap tajam.",
                "compact": "Kualitas 68% — sangat hemat storage & cepat dikirim lewat chat/email.",
                "custom": "Atur persentase kualitas manual (10%–98%) sesuai target ukuranmu.",
            }
            self.lbl_pc_qual_desc.configure(text=descs.get(self.pc_quality_key, ""))

            v = self.pc_custom_q
            hint = "Lossless" if v >= 90 else ("Tajam" if v >= 78 else ("Hemat" if v >= 58 else ("Sangat Kecil" if v >= 35 else "Ultra Kecil")))
            self.lbl_pc_q_val.configure(text=f"{v}% · {hint}")

            fmt_descs = {
                "keep": "Pertahankan format foto asli (JPG→JPG, PNG→PNG, WEBP→WEBP; HEIC/BMP jadi JPG).",
                "jpg": "Simpan semua hasil kompresi sebagai JPG progresif yang kompatibel di mana saja.",
                "webp": "Format modern WebP — ukuran bisa 50–80% lebih kecil daripada JPG/PNG.",
            }
            self.lbl_pc_fmt_desc.configure(text=fmt_descs.get(self.pc_format, ""))
            q_eff = self.pc_custom_q if self.pc_quality_key == "custom" else {"ultra": 92, "optimal": 82, "compact": 68}[self.pc_quality_key]
            f_lbl = "Format Asli" if self.pc_format == "keep" else self.pc_format.upper()
            self.lbl_profile_summary.configure(text=f"Kompres Foto · {f_lbl} · Q{q_eff}% · Dimensi Asli")

        elif mode == "photo_convert":
            fmt_descs = {
                "jpg": "Paling kompatibel untuk Windows & semua HP! Cocok untuk ubah HEIC iPhone / WEBP ke JPG.",
                "png": "Kualitas lossless tanpa kompresi — mempertahankan latar belakang transparan.",
                "webp": "Format gambar web modern — tajam dengan ukuran sangat ramping & dukung transparan.",
                "bmp": "Format bitmap Windows tanpa kompresi untuk kebutuhan aplikasi khusus.",
                "pdf": "Ubah tiap foto menjadi dokumen PDF siap cetak / kirim resmi.",
            }
            self.lbl_pconv_fmt_desc.configure(text=fmt_descs.get(self.pconv_format, ""))

            if self.pconv_format in ("png", "bmp"):
                self.lbl_pconv_qual_desc.configure(text=f"Format {self.pconv_format.upper()} bersifat lossless (kualitas 100% tanpa pengurangan).")
                self.lbl_profile_summary.configure(text=f"Convert Foto → {self.pconv_format.upper()} · Lossless")
            else:
                q_map = {"max": 95, "high": 88, "balanced": 80}
                qv = q_map.get(self.pconv_quality, 95)
                self.lbl_pconv_qual_desc.configure(text=f"Menyimpan hasil {self.pconv_format.upper()} dengan ketajaman {qv}% & orientasi EXIF otomatis.")
                self.lbl_profile_summary.configure(text=f"Convert Foto → {self.pconv_format.upper()} · Kualitas {qv}%")

    # --- Queue Management ---

    def _add_files_dialog(self) -> None:
        if self.is_running:
            return
        if self.active_media == "video":
            ext_pattern = " ".join(f"*{ext}" for ext in sorted(VIDEO_EXTENSIONS))
            title = "Pilih File Video"
            ftypes = [("File Video", ext_pattern), ("Semua File", "*.*")]
        else:
            ext_pattern = " ".join(f"*{ext}" for ext in sorted(IMAGE_EXTENSIONS))
            title = "Pilih File Foto (HEIC, WEBP, JPG, PNG, dll.)"
            ftypes = [("File Foto", ext_pattern), ("Semua File", "*.*")]
        paths = filedialog.askopenfilenames(title=title, filetypes=ftypes)
        if paths:
            self._enqueue_paths(list(paths), self.active_mode)

    def _add_folder_dialog(self) -> None:
        if self.is_running:
            return
        title = "Pilih Folder Berisi Video" if self.active_media == "video" else "Pilih Folder Berisi Foto"
        folder = filedialog.askdirectory(title=title)
        if folder:
            self._enqueue_paths([folder], self.active_mode)

    def _handle_dropped_paths(self, paths: list[str]) -> None:
        if self.is_running:
            messagebox.showinfo("Sedang Memproses", "Tunggu proses selesai atau klik Batal sebelum menambah file baru.")
            return
        self._enqueue_paths(paths, self.active_mode)

    def _enqueue_paths(self, raw_paths: list[str], mode_key: str) -> None:
        is_video_mode = mode_key.startswith("video_")
        allowed_exts = VIDEO_EXTENSIONS if is_video_mode else IMAGE_EXTENSIONS
        other_exts = IMAGE_EXTENSIONS if is_video_mode else VIDEO_EXTENSIONS

        q_dict = self.queues[mode_key]
        q_order = self.queue_orders[mode_key]
        existing = {os.path.normcase(os.path.abspath(it.path)) for it in q_dict.values()}
        discovered: list[str] = []
        skipped_other = 0

        for raw in raw_paths:
            p = Path(raw)
            if p.is_dir():
                for child in sorted(p.rglob("*")):
                    if child.is_file():
                        sfx = child.suffix.lower()
                        if sfx in allowed_exts:
                            norm = os.path.normcase(os.path.abspath(str(child)))
                            if norm not in existing:
                                existing.add(norm)
                                discovered.append(str(child))
                        elif sfx in other_exts:
                            skipped_other += 1
            elif p.is_file():
                sfx = p.suffix.lower()
                if sfx in allowed_exts:
                    norm = os.path.normcase(os.path.abspath(str(p)))
                    if norm not in existing:
                        existing.add(norm)
                        discovered.append(str(p))
                elif sfx in other_exts:
                    skipped_other += 1

        if not discovered:
            if skipped_other > 0:
                if is_video_mode:
                    self.lbl_status.configure(text="File foto terdeteksi — pindah ke tab '🖼 Foto' di atas untuk memproses foto.")
                else:
                    self.lbl_status.configure(text="File video terdeteksi — pindah ke tab '🎬 Video' di atas untuk memproses video.")
            return

        scroll = self._card_scrolls[mode_key]
        is_convert = MODE_META[mode_key]["task"] == "convert"
        new_pairs: list[tuple[str, str]] = []

        for path_str in discovered:
            self._id_counter += 1
            iid = f"item_{self._id_counter}"
            item = QueueItem(item_id=iid, mode_key=mode_key, path=path_str)
            card = MediaCard(
                scroll,
                item=item,
                is_convert=is_convert,
                on_toggle_select=self._on_item_select_changed,
                on_rename=self._rename_item_dialog,
                on_rerun=self._rerun_single,
                on_open_folder=self._open_item_folder,
                on_remove=self._remove_item,
            )
            card.pack(fill="x", pady=(0, 8), padx=(2, 4))
            item.card = card
            q_dict[iid] = item
            q_order.append(iid)
            new_pairs.append((iid, path_str))

        self._refresh_queue_state()
        threading.Thread(target=self._probe_items_worker, args=(mode_key, new_pairs), daemon=True).start()

    def _probe_items_worker(self, mode_key: str, items: list[tuple[str, str]]) -> None:
        is_video = mode_key.startswith("video_")
        for iid, path_str in items:
            if is_video:
                info = probe_video(path_str, self.ffprobe_path, self.ffmpeg_path)
                self._safe_ui(lambda mk=mode_key, i=iid, inf=info: self._apply_video_info(mk, i, inf))
            else:
                info = probe_image(path_str)
                thumb = create_thumbnail_pil(path_str, size=44)
                self._safe_ui(lambda mk=mode_key, i=iid, inf=info, th=thumb: self._apply_image_info(mk, i, inf, th))

    def _apply_video_info(self, mode_key: str, iid: str, info: VideoInfo) -> None:
        item = self.queues[mode_key].get(iid)
        if not item:
            return
        item.video_info = info
        if item.card and item.card.winfo_exists():
            item.card.update_video_info(info)
        if mode_key == self.active_mode:
            self._refresh_queue_state()

    def _apply_image_info(self, mode_key: str, iid: str, info: ImageInfo, thumb) -> None:
        item = self.queues[mode_key].get(iid)
        if not item:
            return
        item.image_info = info
        if item.card and item.card.winfo_exists():
            item.card.update_image_info(info)
            if thumb is not None:
                item.card.set_thumbnail(thumb)
        if mode_key == self.active_mode:
            self._refresh_queue_state()

    def _remove_item(self, mode_key: str, iid: str) -> None:
        if self.is_running:
            return
        item = self.queues[mode_key].pop(iid, None)
        if iid in self.queue_orders[mode_key]:
            self.queue_orders[mode_key].remove(iid)
        if item and item.card and item.card.winfo_exists():
            item.card.destroy()
        self._refresh_queue_state()

    def _clear_active_queue(self) -> None:
        if self.is_running:
            return
        mk = self.active_mode
        for item in self.queues[mk].values():
            if item.card and item.card.winfo_exists():
                item.card.destroy()
        self.queues[mk].clear()
        self.queue_orders[mk].clear()
        self.progress_bar.set(0)
        self.lbl_metrics.configure(text="")
        self._refresh_queue_state()

    def _on_toggle_select_all(self) -> None:
        if self.is_running:
            return
        mk = self.active_mode
        checked = bool(self.var_select_all.get())
        for iid in self.queue_orders[mk]:
            item = self.queues[mk].get(iid)
            if item and item.card and item.card.winfo_exists():
                item.card.set_selected(checked)
            elif item:
                item.selected = checked
        self._refresh_queue_state()

    def _on_item_select_changed(self, mode_key: str) -> None:
        if mode_key == self.active_mode:
            self._refresh_queue_state()

    def _refresh_queue_state(self, preserve_status: bool = False) -> None:
        mk = self.active_mode
        meta = MODE_META[mk]
        q_dict = self.queues[mk]
        q_order = self.queue_orders[mk]
        count = len(q_order)
        selected_items = [q_dict[iid] for iid in q_order if iid in q_dict and q_dict[iid].selected]
        sel_count = len(selected_items)

        self.lbl_count_pill.configure(text=str(count))

        # Show/hide Select-All bar & sync its color + checkbox state
        self.chk_select_all.configure(fg_color=meta["accent"], hover_color=meta["accent_hover"])
        if count == 0:
            self.var_select_all.set(False)
            if self.select_all_bar.winfo_ismapped():
                self.select_all_bar.pack_forget()
        else:
            self.var_select_all.set(sel_count == count)
            if not self.select_all_bar.winfo_ismapped():
                self.select_all_bar.pack(fill="x", padx=14, pady=(0, 8), before=self.queue_host)
            self.lbl_selected_pill.configure(
                text=f"Dipilih: {sel_count} / {count}",
                fg_color=meta["accent_soft"] if sel_count > 0 else BG_CARD,
                text_color=meta["accent"] if sel_count > 0 else TEXT_SECONDARY,
            )

        dz = self._drop_zones[mk]
        scroll_wrap = self._card_scroll_wraps[mk]
        if count == 0:
            if scroll_wrap.winfo_ismapped():
                scroll_wrap.pack_forget()
            if not dz.winfo_ismapped():
                dz.pack(fill="both", expand=True)
        else:
            if dz.winfo_ismapped():
                dz.pack_forget()
            if not scroll_wrap.winfo_ismapped():
                scroll_wrap.pack(fill="both", expand=True)

        if not self.is_running:
            noun = "video" if meta["media"] == "video" else "foto"
            verb_short = "Convert" if meta["task"] == "convert" else "Kompres"
            icon_sym = "⇄" if meta["task"] == "convert" else "▶"

            # Enable Start button ONLY when at least 1 item is checked!
            if sel_count > 0:
                self.btn_start.configure(
                    state="normal",
                    text=f"{icon_sym}  {verb_short} {sel_count} {noun.capitalize()}",
                    fg_color=meta["accent"],
                    hover_color=meta["accent_hover"],
                    text_color="#FFFFFF",
                )
            else:
                self.btn_start.configure(
                    state="disabled",
                    text=meta["run_btn"],
                    fg_color=BG_SUBTLE,
                    hover_color=BG_SUBTLE,
                    text_color=TEXT_MUTED,
                )

            sel_bytes = sum(
                (
                    it.video_info.size_bytes if it.video_info
                    else (it.image_info.size_bytes if it.image_info else (os.path.getsize(it.path) if os.path.exists(it.path) else 0))
                )
                for it in selected_items
            )
            done_items = [it for it in q_dict.values() if it.result and it.result.success]

            if not preserve_status:
                if count == 0:
                    self.lbl_status.configure(text=f"Siap — tambahkan {noun} untuk {meta['title'].lower()}.")
                    self.lbl_metrics.configure(text="")
                elif sel_count == 0:
                    self.lbl_status.configure(text=f"Centang {noun} yang ingin diproses (atau klik 'Pilih Semua').")
                    if done_items:
                        self.lbl_metrics.configure(text=f"Selesai: {len(done_items)}/{count} {noun}")
                    else:
                        self.lbl_metrics.configure(text="")
                else:
                    verb = "mengonversi" if meta["task"] == "convert" else "mengompres"
                    self.lbl_status.configure(
                        text=f"Siap {verb} {sel_count} dari {count} {noun} dipilih ({format_size(sel_bytes)})"
                    )
                    if done_items:
                        done_orig = sum(it.result.original_bytes for it in done_items if it.result)
                        done_comp = sum(it.result.compressed_bytes for it in done_items if it.result)
                        saved = done_orig - done_comp
                        pct = (saved / done_orig * 100.0) if done_orig > 0 else 0.0
                        if meta["task"] == "convert":
                            self.lbl_metrics.configure(text=f"Selesai: {len(done_items)}/{count} {noun}")
                        else:
                            sign = "Hemat" if saved >= 0 else "Bertambah"
                            self.lbl_metrics.configure(text=f"Total {sign}: {format_size(abs(saved))} ({abs(pct):.1f}%)")
                    else:
                        self.lbl_metrics.configure(text="")

    def _open_item_folder(self, mode_key: str, iid: str) -> None:
        item = self.queues[mode_key].get(iid)
        if not item:
            return
        target = item.output_path if item.output_path and os.path.exists(item.output_path) else item.path
        self._reveal_in_explorer(target)

    @staticmethod
    def _reveal_in_explorer(path: str) -> None:
        if not path or not os.path.exists(path):
            return
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
            else:
                subprocess.Popen(["xdg-open", str(Path(path).parent)])
        except Exception:
            pass

    # --- Rename Dialog (Works for all 4 modes with accurate live preview!) ---

    def _preview_output_path(self, item: QueueItem, custom_clean: Optional[str]) -> Path:
        mk = item.mode_key
        if mk == "video_compress":
            p = compute_output_path(item.path, self._current_vc_settings(), custom_name=custom_clean, create_dir=False)
        elif mk == "video_convert":
            s = self._current_vconv_settings()
            p = compute_convert_output_path(item.path, s.target_format, output_dir=s.output_dir, custom_name=custom_clean, create_dir=False)
        elif mk == "photo_compress":
            s = self._current_pc_settings()
            ext = resolve_compress_ext(item.path, s)
            p = compute_image_output_path(item.path, ext, output_dir=s.output_dir, suffix=s.output_suffix, custom_name=custom_clean, create_dir=False)
        else:
            s = self._current_pconv_settings()
            p = compute_image_output_path(item.path, s.target_format, output_dir=s.output_dir, suffix="", custom_name=custom_clean, create_dir=False)
        return Path(p)

    def _rename_item_dialog(self, mode_key: str, iid: str) -> None:
        if self.is_running:
            return
        item = self.queues[mode_key].get(iid)
        if not item:
            return

        src = Path(item.path)
        meta = MODE_META[mode_key]
        default_hint = f"{src.stem}_compressed" if meta["task"] == "compress" else src.stem

        dlg = ctk.CTkToplevel(self, fg_color=BG_WINDOW)
        dlg.title("Ubah Nama Output")
        dlg.geometry("480x260")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grab_set()
        set_titlebar_theme(dlg, dark=(self.current_theme == "dark"))

        dlg.update_idletasks()
        px = self.winfo_rootx() + (self.winfo_width() - 480) // 2
        py = self.winfo_rooty() + (self.winfo_height() - 260) // 2
        dlg.geometry(f"480x260+{max(0, px)}+{max(0, py)}")

        body = ctk.CTkFrame(dlg, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=20, pady=18)

        ctk.CTkLabel(
            body, text="Ubah Nama File Output", text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=15, weight="bold"), anchor="w",
        ).pack(fill="x")

        ctk.CTkLabel(
            body, text=f"Asli: {src.name}  (kosongkan untuk nama default)",
            text_color=TEXT_SECONDARY, font=ctk.CTkFont(family=FONT_UI, size=11), anchor="w",
        ).pack(fill="x", pady=(2, 12))

        var_name = tk.StringVar(value=item.custom_name)
        entry = ctk.CTkEntry(
            body, textvariable=var_name, placeholder_text=default_hint,
            height=38, corner_radius=10, fg_color=BG_CARD, border_color=meta["accent"],
            text_color=TEXT_PRIMARY, font=ctk.CTkFont(family=FONT_UI, size=13),
        )
        entry.pack(fill="x")
        dlg.after(50, lambda: (entry.focus_set(), entry.select_range(0, "end")))

        lbl_preview = ctk.CTkLabel(
            body, text="", fg_color=SUCCESS_SOFT, text_color=SUCCESS, corner_radius=8,
            padx=10, pady=7, font=ctk.CTkFont(family=FONT_MONO, size=11), anchor="w",
        )
        lbl_preview.pack(fill="x", pady=(10, 16))

        def _update_preview(*_args):
            clean = sanitize_filename_stem(var_name.get())
            out_p = self._preview_output_path(item, clean or None)
            lbl_preview.configure(text=f"Hasil:  {out_p.name}")

        var_name.trace_add("write", _update_preview)
        _update_preview()

        def _save(_event=None):
            clean = sanitize_filename_stem(var_name.get())
            item.custom_name = clean
            out_ext = self._preview_output_path(item, clean or None).suffix.lstrip(".")
            if item.card and item.card.winfo_exists():
                item.card.update_custom_name(out_ext)
            dlg.destroy()

        def _reset():
            item.custom_name = ""
            if item.card and item.card.winfo_exists():
                item.card.update_custom_name()
            dlg.destroy()

        row_btns = ctk.CTkFrame(body, fg_color="transparent")
        row_btns.pack(fill="x")

        ctk.CTkButton(
            row_btns, text="Reset Default", width=105, height=34, corner_radius=9,
            fg_color=BG_SUBTLE, hover_color=BG_HOVER, text_color=TEXT_SECONDARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"), command=_reset,
        ).pack(side="left")

        ctk.CTkButton(
            row_btns, text="Simpan", width=92, height=34, corner_radius=9,
            fg_color=meta["accent"], hover_color=meta["accent_hover"], text_color="#FFFFFF",
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"), command=_save,
        ).pack(side="right")

        ctk.CTkButton(
            row_btns, text="Batal", width=76, height=34, corner_radius=9,
            fg_color=BG_SUBTLE, hover_color=BG_HOVER, text_color=TEXT_PRIMARY,
            font=ctk.CTkFont(family=FONT_UI, size=12, weight="bold"), command=dlg.destroy,
        ).pack(side="right", padx=(0, 8))

        dlg.bind("<Return>", _save)
        dlg.bind("<Escape>", lambda _e: dlg.destroy())

    # --- Execution Engine (Handles all 4 modes cleanly) ---

    def _rerun_single(self, mode_key: str, iid: str) -> None:
        if iid in self.queues[mode_key]:
            self._start_active_job(target_override=[iid], mode_override=mode_key)

    def _start_active_job(
        self,
        target_override: Optional[list[str]] = None,
        mode_override: Optional[str] = None,
    ) -> None:
        if self.is_running:
            return
        mk = mode_override or self.active_mode
        meta = MODE_META[mk]
        q_dict = self.queues[mk]
        q_order = self.queue_orders[mk]

        if meta["media"] == "video" and not self.ffmpeg_path:
            messagebox.showerror("FFmpeg Tidak Ditemukan", "FFmpeg tidak tersedia untuk memproses video.")
            return
        if not q_order:
            noun = "video" if meta["media"] == "video" else "foto"
            messagebox.showinfo("Antrian Kosong", f"Tambahkan minimal satu {noun} terlebih dahulu.")
            return
        if not self.var_same_folder.get() and not self.var_output_dir.get().strip():
            messagebox.showwarning("Folder Output Kosong", "Pilih folder lokasi simpan terlebih dahulu atau klik 'Folder Asli'.")
            return

        if target_override:
            target_ids = list(target_override)
        else:
            target_ids = [iid for iid in q_order if iid in q_dict and q_dict[iid].selected]
            if not target_ids:
                noun = "video" if meta["media"] == "video" else "foto"
                messagebox.showinfo(
                    "Belum Ada Item Dipilih",
                    f"Centang minimal satu {noun} di daftar antrian (atau klik 'Pilih Semua') sebelum memulai.",
                )
                return

        self.is_running = True
        self.stop_batch = False
        self._set_controls_running(True)
        self.progress_bar.configure(progress_color=meta["accent"])
        self.progress_bar.set(0)

        # Snapshot settings on UI thread before spawning background worker
        if mk == "video_compress":
            cfg = self._current_vc_settings()
            enc = select_encoder(self.available_encoders, cfg.codec_family, cfg.accel_mode)
            args = (mk, target_ids, cfg, enc)
        elif mk == "video_convert":
            cfg = self._current_vconv_settings()
            enc = select_encoder(self.available_encoders, "h264", "auto")
            args = (mk, target_ids, cfg, enc)
        elif mk == "photo_compress":
            cfg = self._current_pc_settings()
            args = (mk, target_ids, cfg, None)
        else:
            cfg = self._current_pconv_settings()
            args = (mk, target_ids, cfg, None)

        threading.Thread(target=self._batch_worker, args=args, daemon=True).start()

    def _batch_worker(self, mode_key: str, item_ids: list[str], cfg, encoder: Optional[EncoderOption]) -> None:
        total = len(item_ids)
        success_count = 0
        warn_count = 0
        fail_count = 0
        q_dict = self.queues[mode_key]

        for idx, iid in enumerate(item_ids, start=1):
            if self.stop_batch:
                break

            item = q_dict.get(iid)
            if not item:
                continue

            filename = Path(item.path).name
            self._safe_ui(lambda mk=mode_key, i=iid, n=idx, t=total, fn=filename: self._on_item_started(mk, i, n, t, fn))

            if mode_key in ("video_compress", "video_convert"):
                if item.video_info is None:
                    item.video_info = probe_video(item.path, self.ffprobe_path, self.ffmpeg_path)
                    self._safe_ui(lambda mk=mode_key, i=iid, inf=item.video_info: self._apply_video_info(mk, i, inf))
                info = item.video_info

                def _progress_cb(prog: ProgressUpdate, mk=mode_key, i=iid, n=idx, t=total, fn=info.filename):
                    self._safe_ui(lambda: self._on_item_progress(mk, i, n, t, fn, prog))

                assert encoder is not None
                if mode_key == "video_compress":
                    result = self.compressor.compress(
                        video_info=info,
                        settings=cfg,
                        encoder=encoder,
                        on_progress=_progress_cb,
                        on_log=lambda msg: self._safe_ui(lambda m=msg: self._append_log(m)),
                        custom_output_name=item.custom_name or None,
                    )
                else:
                    result = self.compressor.convert(
                        video_info=info,
                        settings=cfg,
                        encoder=encoder,
                        on_progress=_progress_cb,
                        on_log=lambda msg: self._safe_ui(lambda m=msg: self._append_log(m)),
                        custom_output_name=item.custom_name or None,
                    )
            else:
                if item.image_info is None:
                    item.image_info = probe_image(item.path)
                    self._safe_ui(lambda mk=mode_key, i=iid, inf=item.image_info: self._apply_image_info(mk, i, inf, None))
                info = item.image_info
                self._safe_ui(
                    lambda mk=mode_key, i=iid, n=idx, t=total, fn=info.filename: self._on_item_progress(
                        mk, i, n, t, fn, ProgressUpdate(percent=50.0)
                    )
                )
                if mode_key == "photo_compress":
                    result = compress_image(info, cfg, custom_output_name=item.custom_name or None)
                else:
                    result = convert_image(info, cfg, custom_output_name=item.custom_name or None)

                self._safe_ui(
                    lambda mk=mode_key, i=iid, n=idx, t=total, fn=info.filename, sz=result.compressed_bytes: self._on_item_progress(
                        mk, i, n, t, fn, ProgressUpdate(percent=100.0, current_size_bytes=sz)
                    )
                )

            item.result = result
            if result.success:
                item.output_path = result.output_path
                self.last_output_path = result.output_path
                success_count += 1
                if result.warning_message:
                    warn_count += 1
            elif not result.cancelled:
                fail_count += 1

            self._safe_ui(lambda mk=mode_key, i=iid, res=result: self._on_item_finished(mk, i, res))
            if result.cancelled:
                break

        self._safe_ui(
            lambda: self._on_batch_finished(mode_key, total, success_count, warn_count, fail_count),
        )

    def _on_item_started(self, mode_key: str, iid: str, idx: int, total: int, filename: str) -> None:
        item = self.queues[mode_key].get(iid)
        if item and item.card and item.card.winfo_exists():
            item.card.set_working(0.0, "Memulai")
        self.lbl_status.configure(text=f"Memproses [{idx}/{total}] {filename}")
        self.lbl_metrics.configure(text="Memulai...")

    def _on_item_progress(
        self, mode_key: str, iid: str, idx: int, total: int, filename: str, prog: ProgressUpdate
    ) -> None:
        item = self.queues[mode_key].get(iid)
        if item and item.card and item.card.winfo_exists():
            item.card.set_working(prog.percent, prog.speed)

        overall = ((idx - 1) + (prog.percent / 100.0)) / max(1, total)
        self.progress_bar.set(max(0.0, min(1.0, overall)))
        self.lbl_status.configure(text=f"Memproses [{idx}/{total}] {filename} — {prog.percent:.0f}%")

        parts = []
        if prog.speed:
            parts.append(prog.speed)
        if prog.eta_sec is not None:
            parts.append(f"Sisa {format_duration(prog.eta_sec)}")
        if prog.current_size_bytes > 0:
            parts.append(format_size(prog.current_size_bytes))
        self.lbl_metrics.configure(text="  ·  ".join(parts))

    def _on_item_finished(self, mode_key: str, iid: str, res: CompressionResult) -> None:
        item = self.queues[mode_key].get(iid)
        if item and item.card and item.card.winfo_exists():
            item.card.set_finished(res)

        if res.success:
            self._append_log(
                f"[{MODE_META[mode_key]['title']}] {Path(res.output_path).name} | "
                f"{format_size(res.original_bytes)} -> {format_size(res.compressed_bytes)} "
                f"({res.saved_percent:+.1f}%) dalam {res.elapsed_sec:.2f}s"
            )
            if res.warning_message:
                self._append_log(f"Catatan: {res.warning_message}")
        elif not res.cancelled:
            self._append_log(f"[{MODE_META[mode_key]['title']}] Gagal: {Path(res.input_path).name} -> {res.error_message}")

        if self.last_output_path:
            self.btn_open_out.configure(state="normal")

    def _on_batch_finished(self, mode_key: str, total: int, success: int, warns: int, fails: int) -> None:
        self.is_running = False
        self._set_controls_running(False)
        noun = "video" if MODE_META[mode_key]["media"] == "video" else "foto"
        verb = "di-convert" if MODE_META[mode_key]["task"] == "convert" else "dikompres"

        if self.stop_batch:
            self.progress_bar.configure(progress_color=WARNING)
            self.progress_bar.set(0)
            self.lbl_status.configure(text="Proses dibatalkan.")
            self.lbl_metrics.configure(text="")
        elif fails == 0 and success > 0:
            self.progress_bar.configure(progress_color=SUCCESS)
            self.progress_bar.set(1.0)
            if success == 1 and self.last_output_path:
                self.lbl_status.configure(text=f"Selesai! Tersimpan: {Path(self.last_output_path).name}")
            else:
                self.lbl_status.configure(text=f"Selesai! {success}/{total} {noun} berhasil {verb}.")
        elif success > 0:
            self.progress_bar.configure(progress_color=WARNING)
            self.progress_bar.set(1.0)
            self.lbl_status.configure(text=f"Selesai sebagian: {success} berhasil, {fails} gagal. Cek Log.")
        else:
            self.progress_bar.configure(progress_color=DANGER)
            self.progress_bar.set(0)
            self.lbl_status.configure(text="Proses gagal. Klik 'Log' untuk melihat detail error.")

        self._refresh_queue_state(preserve_status=True)

    def _cancel_job(self) -> None:
        if not self.is_running:
            return
        self.stop_batch = True
        self.lbl_status.configure(text="Membatalkan proses...")
        self.compressor.cancel()

    def _set_controls_running(self, running: bool) -> None:
        st_idle = "disabled" if running else "normal"
        st_run = "normal" if running else "disabled"
        self.btn_start.configure(state=st_idle)
        self.btn_cancel.configure(
            state=st_run,
            fg_color=DANGER if running else BG_SUBTLE,
            text_color="#FFFFFF" if running else TEXT_MUTED,
        )
        self.chk_select_all.configure(state=st_idle)
        self.btn_add_files.configure(state=st_idle)
        self.btn_add_folder.configure(state=st_idle)
        self.btn_clear.configure(state=st_idle)
        self.btn_dock_folder.configure(state=st_idle)
        self.btn_dock_reset_dest.configure(state=st_idle)
        for q_dict in self.queues.values():
            for item in q_dict.values():
                if item.card and item.card.winfo_exists():
                    item.card.set_locked(running)

    def _open_last_output(self) -> None:
        if self.last_output_path and os.path.exists(self.last_output_path):
            self._reveal_in_explorer(self.last_output_path)

    # --- Log Window ---

    def _append_log(self, message: str) -> None:
        self.log_lines.append(message)
        if len(self.log_lines) > 400:
            self.log_lines = self.log_lines[-400:]
        if self._log_textbox and self._log_textbox.winfo_exists():
            self._log_textbox.configure(state="normal")
            self._log_textbox.insert("end", message + "\n")
            self._log_textbox.see("end")
            self._log_textbox.configure(state="disabled")

    def _open_log_window(self) -> None:
        if self._log_window and self._log_window.winfo_exists():
            self._log_window.lift()
            return

        win = ctk.CTkToplevel(self, fg_color=BG_WINDOW)
        win.title("PithPress — Log Aktivitas")
        win.geometry("760x420")
        set_titlebar_theme(win, dark=(self.current_theme == "dark"))

        box = ctk.CTkTextbox(
            win,
            fg_color=BG_CARD,
            text_color=TEXT_PRIMARY,
            border_color=BORDER,
            border_width=1,
            corner_radius=12,
            font=ctk.CTkFont(family=FONT_MONO, size=12),
        )
        box.pack(fill="both", expand=True, padx=14, pady=14)
        box.insert("end", "\n".join(self.log_lines) + ("\n" if self.log_lines else "Belum ada aktivitas.\n"))
        box.see("end")
        box.configure(state="disabled")

        self._log_window = win
        self._log_textbox = box

    def _on_close(self) -> None:
        if self.is_running:
            ok = messagebox.askyesno(
                "Proses Sedang Berjalan",
                "Proses masih berjalan. Batalkan dan tutup aplikasi?",
            )
            if not ok:
                return
            self.stop_batch = True
            self.compressor.cancel()
        self.destroy()


def main() -> None:
    app = PithPressApp()
    app.mainloop()


if __name__ == "__main__":
    main()
