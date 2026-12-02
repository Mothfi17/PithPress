"""Core FFmpeg video compression engine with GPU hardware acceleration & auto CPU fallback."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".avi", ".webm", ".flv", ".wmv",
    ".m4v", ".mpeg", ".mpg", ".ts", ".mts", ".m2ts", ".3gp", ".ogv",
}

MP4_SAFE_AUDIO_CODECS = {"aac", "mp3", "ac3", "eac3", "alac", "opus"}

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class VideoInfo:
    path: str
    filename: str
    size_bytes: int
    duration_sec: float = 0.0
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: str = "unknown"
    video_stream_index: int = 0
    audio_codec: Optional[str] = None
    audio_codecs: list[str] = field(default_factory=list)
    bitrate_bps: int = 0
    pix_fmt: str = ""

    @property
    def resolution_str(self) -> str:
        if self.width and self.height:
            return f"{self.width}×{self.height}"
        return "-"

    @property
    def bitrate_kbps(self) -> int:
        return self.bitrate_bps // 1000 if self.bitrate_bps else 0


@dataclass
class EncoderOption:
    id: str              # e.g., "hevc_nvenc", "libx265"
    codec_family: str    # "h265" or "h264"
    backend: str         # "nvenc", "qsv", "amf", "cpu"
    label: str           # Human-readable label
    is_hardware: bool


@dataclass
class CompressionSettings:
    codec_family: str = "h265"       # "h265" or "h264"
    quality_preset: str = "optimal"  # "ultra", "optimal", "compact", "custom"
    custom_crf: int = 22             # 10..51
    accel_mode: str = "auto"         # "auto", "cpu", or specific encoder id
    cpu_speed: str = "medium"        # "fast", "medium", "slow"
    audio_mode: str = "copy"         # "copy", "aac_192", "aac_128"
    output_dir: Optional[str] = None # None = same folder as input
    output_suffix: str = "_compressed"
    keep_metadata: bool = True


@dataclass
class VideoConvertSettings:
    target_format: str = "mp4"       # "mp4", "mkv", "mov", "webm", "mp3"
    convert_mode: str = "smart"      # "smart" (stream copy if compatible) or "universal" (re-encode)
    output_dir: Optional[str] = None
    keep_metadata: bool = True


@dataclass
class ProgressUpdate:
    percent: float = 0.0
    elapsed_sec: float = 0.0
    eta_sec: Optional[float] = None
    speed: str = ""
    fps: float = 0.0
    current_size_bytes: int = 0


@dataclass
class CompressionResult:
    input_path: str
    output_path: str
    success: bool
    cancelled: bool = False
    original_bytes: int = 0
    compressed_bytes: int = 0
    elapsed_sec: float = 0.0
    encoder_used: str = ""
    error_message: str = ""
    warning_message: str = ""
    command: list[str] = field(default_factory=list)

    @property
    def saved_bytes(self) -> int:
        return self.original_bytes - self.compressed_bytes

    @property
    def saved_percent(self) -> float:
        if self.original_bytes <= 0:
            return 0.0
        return (self.saved_bytes / self.original_bytes) * 100.0


def format_size(num_bytes: int) -> str:
    if num_bytes < 0:
        return f"-{format_size(-num_bytes)}"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            if unit in ("B", "KB"):
                return f"{value:.0f} {unit}"
            return f"{value:.2f} {unit}"
        value /= 1024.0
    return f"{num_bytes} B"


def format_duration(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "--:--"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def _app_search_dirs() -> list[Path]:
    """Return candidate directories for bundled binaries (works both in script & PyInstaller)."""
    dirs: list[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        dirs.append(exe_dir)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(Path(meipass))
    script_dir = Path(__file__).resolve().parent
    if script_dir not in dirs:
        dirs.append(script_dir)
    return dirs


def find_binary(name: str) -> Optional[str]:
    """Locate ffmpeg/ffprobe in bundled app directories or system PATH."""
    for base in _app_search_dirs():
        for candidate in (
            base / "bin" / f"{name}.exe",
            base / f"{name}.exe",
            base / "bin" / name,
            base / name,
        ):
            if candidate.is_file():
                return str(candidate)
    return shutil.which(name)


def _run_hidden(cmd: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def _encoder_video_args(encoder_id: str, quality_val: int, cpu_speed: str = "medium") -> list[str]:
    """Return consistent FFmpeg video encoder arguments for both probing and encoding."""
    if encoder_id == "libx264":
        return [
            "-c:v", "libx264",
            "-preset", cpu_speed,
            "-crf", str(quality_val),
            "-pix_fmt", "yuv420p",
        ]
    if encoder_id == "libx265":
        return [
            "-c:v", "libx265",
            "-preset", cpu_speed,
            "-crf", str(quality_val),
            "-pix_fmt", "yuv420p",
            "-tag:v", "hvc1",
            "-x265-params", "log-level=error",
        ]
    if encoder_id == "h264_nvenc":
        return [
            "-c:v", "h264_nvenc",
            "-preset", "p6",
            "-tune", "hq",
            "-rc", "vbr",
            "-cq", str(quality_val),
            "-b:v", "0",
            "-rc-lookahead", "20",
            "-spatial-aq", "1",
            "-pix_fmt", "yuv420p",
        ]
    if encoder_id == "hevc_nvenc":
        return [
            "-c:v", "hevc_nvenc",
            "-preset", "p6",
            "-tune", "hq",
            "-rc", "vbr",
            "-cq", str(quality_val),
            "-b:v", "0",
            "-rc-lookahead", "20",
            "-spatial-aq", "1",
            "-pix_fmt", "yuv420p",
            "-tag:v", "hvc1",
        ]
    if encoder_id == "h264_qsv":
        return [
            "-c:v", "h264_qsv",
            "-preset", "slow",
            "-global_quality", str(quality_val),
            "-pix_fmt", "nv12",
        ]
    if encoder_id == "hevc_qsv":
        return [
            "-c:v", "hevc_qsv",
            "-preset", "slow",
            "-global_quality", str(quality_val),
            "-pix_fmt", "nv12",
            "-tag:v", "hvc1",
        ]
    if encoder_id == "h264_amf":
        return [
            "-c:v", "h264_amf",
            "-quality", "quality",
            "-rc", "cqp",
            "-qp_i", str(quality_val),
            "-qp_p", str(quality_val),
            "-pix_fmt", "yuv420p",
        ]
    if encoder_id == "hevc_amf":
        return [
            "-c:v", "hevc_amf",
            "-quality", "quality",
            "-rc", "cqp",
            "-qp_i", str(quality_val),
            "-qp_p", str(quality_val),
            "-pix_fmt", "yuv420p",
            "-tag:v", "hvc1",
        ]
    return ["-c:v", encoder_id, "-pix_fmt", "yuv420p"]


def _test_encoder(ffmpeg_path: str, encoder_id: str) -> bool:
    """Test if FFmpeg can actually initialize this encoder with our real flags on current GPU."""
    cmd = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel", "error",
        "-f", "lavfi",
        "-i", "color=c=black:s=256x256:d=0.1",
        "-vframes", "2",
        *_encoder_video_args(encoder_id, quality_val=25),
        "-f", "null",
        "-",
    ]
    try:
        res = _run_hidden(cmd, timeout=8.0)
        return res.returncode == 0
    except Exception:
        return False


def detect_available_encoders(ffmpeg_path: Optional[str] = None) -> list[EncoderOption]:
    """Probe working GPU hardware encoders and CPU encoders."""
    ffmpeg = ffmpeg_path or find_binary("ffmpeg")
    if not ffmpeg:
        return []

    try:
        enc_out = _run_hidden([ffmpeg, "-hide_banner", "-encoders"], timeout=6.0).stdout
    except Exception:
        enc_out = ""

    candidates = [
        EncoderOption("hevc_nvenc", "h265", "nvenc", "NVIDIA NVENC (H.265 GPU)", True),
        EncoderOption("h264_nvenc", "h264", "nvenc", "NVIDIA NVENC (H.264 GPU)", True),
        EncoderOption("hevc_qsv", "h265", "qsv", "Intel QuickSync (H.265 GPU)", True),
        EncoderOption("h264_qsv", "h264", "qsv", "Intel QuickSync (H.264 GPU)", True),
        EncoderOption("hevc_amf", "h265", "amf", "AMD AMF (H.265 GPU)", True),
        EncoderOption("h264_amf", "h264", "amf", "AMD AMF (H.264 GPU)", True),
        EncoderOption("libx265", "h265", "cpu", "CPU x265 (H.265 Kualitas Maksimal)", False),
        EncoderOption("libx264", "h264", "cpu", "CPU x264 (H.264 Kompatibel)", False),
    ]

    working: list[EncoderOption] = []
    for opt in candidates:
        if enc_out and opt.id not in enc_out:
            continue
        if not opt.is_hardware:
            working.append(opt)
        else:
            if _test_encoder(ffmpeg, opt.id):
                working.append(opt)
    return working


def select_encoder(
    available: list[EncoderOption],
    codec_family: str,
    accel_mode: str = "auto",
) -> EncoderOption:
    """Pick the best encoder for requested codec family and acceleration mode."""
    family_opts = [e for e in available if e.codec_family == codec_family]

    if accel_mode not in ("auto", "cpu"):
        for e in available:
            if e.id == accel_mode:
                return e

    if accel_mode == "cpu":
        for e in family_opts:
            if not e.is_hardware:
                return e

    for e in family_opts:
        if e.is_hardware:
            return e
    for e in family_opts:
        return e

    if codec_family == "h265":
        return EncoderOption("libx265", "h265", "cpu", "CPU x265 (H.265)", False)
    return EncoderOption("libx264", "h264", "cpu", "CPU x264 (H.264)", False)


def _cpu_fallback_for(codec_family: str) -> EncoderOption:
    if codec_family == "h265":
        return EncoderOption("libx265", "h265", "cpu", "CPU x265 (H.265 Kualitas Maksimal)", False)
    return EncoderOption("libx264", "h264", "cpu", "CPU x264 (H.264 Kompatibel)", False)


def _probe_with_ffmpeg_stderr(file_path: str, ffmpeg_path: str, info: VideoInfo) -> VideoInfo:
    """Fallback metadata probe using only ffmpeg.exe (when ffprobe.exe is not bundled)."""
    try:
        res = _run_hidden([ffmpeg_path, "-hide_banner", "-i", file_path], timeout=12.0)
        text = res.stderr or ""
    except Exception:
        return info

    # Duration: 00:01:23.45
    dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if dur_m:
        h, m, s = float(dur_m.group(1)), float(dur_m.group(2)), float(dur_m.group(3))
        info.duration_sec = h * 3600.0 + m * 60.0 + s

    br_m = re.search(r"bitrate:\s*(\d+)\s*kb/s", text)
    if br_m:
        info.bitrate_bps = int(br_m.group(1)) * 1000

    video_idx = 0
    for line in text.splitlines():
        if "Stream #" not in line:
            continue
        if "Video:" in line and "(attached pic)" not in line.lower():
            if info.video_codec == "unknown":
                info.video_stream_index = video_idx
                vm = re.search(r"Video:\s*([a-zA-Z0-9_]+)", line)
                if vm:
                    info.video_codec = vm.group(1).lower()
                rm = re.search(r",\s*(\d{2,5})x(\d{2,5})(?:[\s,\[])", line)
                if rm:
                    info.width = int(rm.group(1))
                    info.height = int(rm.group(2))
                fm = re.search(r",\s*(\d+(?:\.\d+)?)\s*fps", line)
                if fm:
                    info.fps = round(float(fm.group(1)), 2)
            video_idx += 1
        elif "Audio:" in line:
            am = re.search(r"Audio:\s*([a-zA-Z0-9_]+)", line)
            if am:
                acodec = am.group(1).lower()
                info.audio_codecs.append(acodec)
                if info.audio_codec is None:
                    info.audio_codec = acodec

    return info


def probe_video(
    file_path: str,
    ffprobe_path: Optional[str] = None,
    ffmpeg_path: Optional[str] = None,
) -> VideoInfo:
    """Extract video metadata using ffprobe (or ffmpeg fallback if ffprobe is absent)."""
    p = Path(file_path)
    size_bytes = p.stat().st_size if p.exists() else 0
    info = VideoInfo(path=str(p), filename=p.name, size_bytes=size_bytes)
    if not p.exists():
        return info

    ffprobe = ffprobe_path or find_binary("ffprobe")
    if not ffprobe:
        ffmpeg = ffmpeg_path or find_binary("ffmpeg")
        if ffmpeg:
            return _probe_with_ffmpeg_stderr(str(p), ffmpeg, info)
        return info

    cmd = [
        ffprobe,
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-print_format", "json",
        str(p),
    ]
    try:
        res = _run_hidden(cmd, timeout=15.0)
        if res.returncode != 0:
            return info
        data = json.loads(res.stdout)
    except Exception:
        return info

    fmt = data.get("format", {})
    try:
        info.duration_sec = float(fmt.get("duration") or 0.0)
    except (ValueError, TypeError):
        info.duration_sec = 0.0
    try:
        info.bitrate_bps = int(fmt.get("bit_rate") or 0)
    except (ValueError, TypeError):
        info.bitrate_bps = 0

    video_idx = 0
    for stream in data.get("streams", []):
        ctype = stream.get("codec_type")
        if ctype == "video":
            disp = stream.get("disposition", {})
            is_attached_pic = bool(disp.get("attached_pic", 0))
            if not is_attached_pic and info.video_codec == "unknown":
                info.video_stream_index = video_idx
                info.video_codec = (stream.get("codec_name") or "unknown").lower()
                info.width = int(stream.get("width") or 0)
                info.height = int(stream.get("height") or 0)
                info.pix_fmt = stream.get("pix_fmt", "")
                if info.duration_sec <= 0:
                    try:
                        info.duration_sec = float(stream.get("duration") or 0.0)
                    except (ValueError, TypeError):
                        pass
                fps_str = stream.get("avg_frame_rate") or stream.get("r_frame_rate") or "0/1"
                try:
                    num, den = fps_str.split("/")
                    if float(den) > 0:
                        info.fps = round(float(num) / float(den), 2)
                except Exception:
                    info.fps = 0.0
            video_idx += 1
        elif ctype == "audio":
            acodec = (stream.get("codec_name") or "unknown").lower()
            info.audio_codecs.append(acodec)
            if info.audio_codec is None:
                info.audio_codec = acodec

    return info


def get_quality_value(settings: CompressionSettings, encoder: EncoderOption) -> int:
    """Map human quality preset to calibrated CRF/CQ value per encoder."""
    if settings.quality_preset == "custom":
        return max(10, min(51, int(settings.custom_crf)))

    table = {
        ("h264", "cpu"):   {"ultra": 18, "optimal": 21, "compact": 24},
        ("h265", "cpu"):   {"ultra": 20, "optimal": 23, "compact": 26},
        ("h264", "nvenc"): {"ultra": 22, "optimal": 25, "compact": 28},
        ("h265", "nvenc"): {"ultra": 23, "optimal": 26, "compact": 29},
        ("h264", "qsv"):   {"ultra": 21, "optimal": 24, "compact": 27},
        ("h265", "qsv"):   {"ultra": 22, "optimal": 25, "compact": 28},
        ("h264", "amf"):   {"ultra": 21, "optimal": 24, "compact": 27},
        ("h265", "amf"):   {"ultra": 22, "optimal": 25, "compact": 28},
    }
    presets = table.get((encoder.codec_family, encoder.backend), {"ultra": 19, "optimal": 22, "compact": 25})
    return presets.get(settings.quality_preset, presets["optimal"])


def sanitize_filename_stem(raw_name: Optional[str], strip_ext: Optional[str] = None) -> str:
    """Clean user-supplied output name (without extension) to a safe Windows filename stem."""
    if not raw_name:
        return ""
    name = raw_name.strip()
    exts = [".mp4", ".mkv", ".mov", ".webm", ".mp3", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".pdf"]
    if strip_ext:
        e = strip_ext if strip_ext.startswith(".") else f".{strip_ext}"
        if e.lower() not in exts:
            exts.append(e.lower())
    lower = name.lower()
    for ext in exts:
        if lower.endswith(ext):
            name = name[: -len(ext)].strip()
            break
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    name = name.rstrip(" .")
    return name


def compute_convert_output_path(
    input_path: str,
    target_format: str,
    output_dir: Optional[str] = None,
    custom_name: Optional[str] = None,
    create_dir: bool = True,
) -> str:
    """Compute non-colliding output path for format conversion (clean <stem>.<ext>, auto (2), (3))."""
    src = Path(input_path)
    out_dir = Path(output_dir) if output_dir else src.parent
    if create_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    ext = target_format.lower().lstrip(".")
    clean_custom = sanitize_filename_stem(custom_name, strip_ext=ext)
    base_stem = clean_custom if clean_custom else src.stem

    candidate = out_dir / f"{base_stem}.{ext}"
    src_resolved = src.resolve() if src.exists() else None

    def _is_taken(path: Path) -> bool:
        if path.exists():
            return True
        if src_resolved is not None:
            try:
                if path.resolve() == src_resolved:
                    return True
            except OSError:
                pass
        return False

    counter = 2
    while _is_taken(candidate):
        candidate = out_dir / f"{base_stem} ({counter}).{ext}"
        counter += 1
    return str(candidate)


def compute_output_path(
    input_path: str,
    settings: CompressionSettings,
    custom_name: Optional[str] = None,
    create_dir: bool = True,
) -> str:
    """Compute non-colliding output .mp4 path, auto-numbering (2), (3), ... instead of overwriting."""
    src = Path(input_path)
    out_dir = Path(settings.output_dir) if settings.output_dir else src.parent
    if create_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    clean_custom = sanitize_filename_stem(custom_name)
    if clean_custom:
        base_stem = clean_custom
    else:
        suffix = settings.output_suffix if settings.output_suffix else "_compressed"
        base_stem = f"{src.stem}{suffix}"

    candidate = out_dir / f"{base_stem}.mp4"
    src_resolved = src.resolve() if src.exists() else None

    def _is_taken(path: Path) -> bool:
        if path.exists():
            return True
        if src_resolved is not None:
            try:
                if path.resolve() == src_resolved:
                    return True
            except OSError:
                pass
        return False

    counter = 2
    while _is_taken(candidate):
        candidate = out_dir / f"{base_stem} ({counter}).mp4"
        counter += 1
    return str(candidate)


def build_ffmpeg_command(
    ffmpeg_path: str,
    video_info: VideoInfo,
    output_path: str,
    settings: CompressionSettings,
    encoder: EncoderOption,
) -> list[str]:
    """Build optimized FFmpeg command preserving native resolution, aspect ratio & visual quality."""
    q = get_quality_value(settings, encoder)

    cmd = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel", "error",
        "-i", video_info.path,
        "-map", f"0:v:{video_info.video_stream_index}",
    ]

    if video_info.audio_codecs or video_info.audio_codec is not None:
        cmd.extend(["-map", "0:a?"])

    # Only pad by 1px if width/height is odd (yuv420p requires even dims) — never scales or changes aspect ratio
    if (video_info.width and video_info.width % 2 != 0) or (
        video_info.height and video_info.height % 2 != 0
    ):
        cmd.extend(["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"])

    # Video encoder flags
    cmd.extend(_encoder_video_args(encoder.id, q, settings.cpu_speed))

    # Preserve variable/constant frame timestamps accurately without duplicating frames
    cmd.extend(["-fps_mode", "passthrough"])

    # Per-stream audio handling: copy every MP4-safe track losslessly, transcode only incompatible ones
    audio_list = video_info.audio_codecs or ([video_info.audio_codec] if video_info.audio_codec else [])
    if audio_list:
        if settings.audio_mode == "copy":
            for idx, acodec in enumerate(audio_list):
                if acodec and acodec.lower() in MP4_SAFE_AUDIO_CODECS:
                    cmd.extend([f"-c:a:{idx}", "copy"])
                else:
                    cmd.extend([f"-c:a:{idx}", "aac", f"-b:a:{idx}", "192k"])
        elif settings.audio_mode == "aac_128":
            cmd.extend(["-c:a", "aac", "-b:a", "128k"])
        else:
            cmd.extend(["-c:a", "aac", "-b:a", "192k"])

    # Metadata & MP4 faststart
    if settings.keep_metadata:
        cmd.extend(["-map_metadata", "0"])
    else:
        cmd.extend(["-map_metadata", "-1"])

    cmd.extend([
        "-movflags", "+faststart",
        "-progress", "pipe:1",
        "-nostats",
        output_path,
    ])
    return cmd


class VideoCompressor:
    """Manages running FFmpeg compression jobs with live progress, cancel & auto CPU fallback."""

    def __init__(self, ffmpeg_path: Optional[str] = None, ffprobe_path: Optional[str] = None):
        self.ffmpeg_path = ffmpeg_path or find_binary("ffmpeg")
        self.ffprobe_path = ffprobe_path or find_binary("ffprobe")
        self._current_proc: Optional[subprocess.Popen] = None
        self._cancel_requested = False

    def cancel(self) -> None:
        self._cancel_requested = True
        proc = self._current_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass

    def compress(
        self,
        video_info: VideoInfo,
        settings: CompressionSettings,
        encoder: EncoderOption,
        on_progress: Optional[Callable[[ProgressUpdate], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        custom_output_name: Optional[str] = None,
    ) -> CompressionResult:
        res = self._run_single(
            video_info, settings, encoder, on_progress, on_log, custom_output_name=custom_output_name
        )

        # Automatic fallback to CPU if hardware GPU encoder failed on an unusual video/resolution
        if (
            not res.success
            and not res.cancelled
            and encoder.is_hardware
            and settings.accel_mode == "auto"
        ):
            cpu_enc = _cpu_fallback_for(encoder.codec_family)
            if on_log:
                on_log(
                    f"GPU encoder ({encoder.id}) gagal pada video ini; otomatis beralih ke {cpu_enc.id} (CPU)..."
                )
            res = self._run_single(
                video_info, settings, cpu_enc, on_progress, on_log, custom_output_name=custom_output_name
            )
        return res

    def _run_single(
        self,
        video_info: VideoInfo,
        settings: CompressionSettings,
        encoder: EncoderOption,
        on_progress: Optional[Callable[[ProgressUpdate], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        custom_output_name: Optional[str] = None,
    ) -> CompressionResult:
        self._cancel_requested = False
        start_time = time.monotonic()

        if not self.ffmpeg_path:
            return CompressionResult(
                input_path=video_info.path,
                output_path="",
                success=False,
                original_bytes=video_info.size_bytes,
                error_message="FFmpeg tidak ditemukan di sistem maupun folder aplikasi.",
            )

        final_output = compute_output_path(video_info.path, settings, custom_name=custom_output_name)
        temp_output = str(Path(final_output).with_name(f".{Path(final_output).stem}.tmp.mp4"))

        cmd = build_ffmpeg_command(
            self.ffmpeg_path,
            video_info,
            temp_output,
            settings,
            encoder,
        )

        if on_log:
            on_log(f"Encoder: {encoder.label} ({encoder.id})")
            on_log("Command: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
            self._current_proc = proc

            duration_us = video_info.duration_sec * 1_000_000.0 if video_info.duration_sec > 0 else 0.0
            cur_out_us = 0.0
            cur_speed = ""
            cur_fps = 0.0
            cur_size = 0

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._cancel_requested:
                    break
                line = raw_line.strip()
                if "=" not in line:
                    continue
                key, val = line.split("=", 1)
                if key == "out_time_us":
                    try:
                        cur_out_us = max(0.0, float(val))
                    except ValueError:
                        pass
                elif key == "speed":
                    cur_speed = val.strip()
                elif key == "fps":
                    try:
                        cur_fps = float(val)
                    except ValueError:
                        pass
                elif key == "total_size":
                    try:
                        cur_size = int(val)
                    except ValueError:
                        pass
                elif key == "progress":
                    elapsed = time.monotonic() - start_time
                    pct = 0.0
                    eta: Optional[float] = None
                    if duration_us > 0:
                        pct = min(99.9, (cur_out_us / duration_us) * 100.0)
                        if val == "end":
                            pct = 100.0
                        elif pct > 0.5:
                            eta = elapsed * (100.0 - pct) / pct
                    if on_progress:
                        on_progress(
                            ProgressUpdate(
                                percent=pct,
                                elapsed_sec=elapsed,
                                eta_sec=eta,
                                speed=cur_speed,
                                fps=cur_fps,
                                current_size_bytes=cur_size,
                            )
                        )

            stderr_text = ""
            if proc.stderr:
                stderr_text = proc.stderr.read().strip()
            retcode = proc.wait()
            self._current_proc = None
            elapsed = time.monotonic() - start_time

            if self._cancel_requested:
                self._safe_delete(temp_output)
                return CompressionResult(
                    input_path=video_info.path,
                    output_path=final_output,
                    success=False,
                    cancelled=True,
                    original_bytes=video_info.size_bytes,
                    elapsed_sec=elapsed,
                    encoder_used=encoder.id,
                    command=cmd,
                )

            if retcode != 0 or not os.path.exists(temp_output):
                self._safe_delete(temp_output)
                if on_log and stderr_text:
                    on_log(f"FFmpeg Error: {stderr_text}")
                return CompressionResult(
                    input_path=video_info.path,
                    output_path=final_output,
                    success=False,
                    original_bytes=video_info.size_bytes,
                    elapsed_sec=elapsed,
                    encoder_used=encoder.id,
                    error_message=stderr_text or f"FFmpeg keluar dengan kode {retcode}",
                    command=cmd,
                )

            os.replace(temp_output, final_output)
            compressed_bytes = os.path.getsize(final_output)

            warning = ""
            if compressed_bytes >= video_info.size_bytes and video_info.size_bytes > 0:
                warning = (
                    "Video sumber sudah sangat terkompresi; hasil tidak lebih kecil "
                    "(coba preset 'Optimal' atau 'Hemat Maksimal', atau codec H.265)."
                )

            if on_progress:
                on_progress(
                    ProgressUpdate(
                        percent=100.0,
                        elapsed_sec=elapsed,
                        eta_sec=0.0,
                        speed=cur_speed,
                        fps=cur_fps,
                        current_size_bytes=compressed_bytes,
                    )
                )

            return CompressionResult(
                input_path=video_info.path,
                output_path=final_output,
                success=True,
                original_bytes=video_info.size_bytes,
                compressed_bytes=compressed_bytes,
                elapsed_sec=elapsed,
                encoder_used=encoder.id,
                warning_message=warning,
                command=cmd,
            )

        except Exception as exc:
            self._current_proc = None
            self._safe_delete(temp_output)
            return CompressionResult(
                input_path=video_info.path,
                output_path=final_output,
                success=False,
                original_bytes=video_info.size_bytes,
                elapsed_sec=time.monotonic() - start_time,
                encoder_used=encoder.id,
                error_message=str(exc),
                command=cmd,
            )

    def convert(
        self,
        video_info: VideoInfo,
        settings: VideoConvertSettings,
        encoder: EncoderOption,
        on_progress: Optional[Callable[[ProgressUpdate], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        custom_output_name: Optional[str] = None,
    ) -> CompressionResult:
        """Convert video to another container/format (MP4, MKV, MOV, WEBM, MP3)."""
        target = settings.target_format.lower().lstrip(".")
        can_copy = (settings.convert_mode == "smart") and self._can_stream_copy(video_info, target)

        res = self._run_convert_cmd(
            video_info, settings, encoder, use_copy=can_copy,
            on_progress=on_progress, on_log=on_log, custom_output_name=custom_output_name,
        )
        # If stream copy failed for any muxing quirk, cleanly retry with universal re-encode
        if not res.success and not res.cancelled and can_copy:
            if on_log:
                on_log("Stream copy tidak kompatibel dengan file ini; otomatis beralih ke re-encode...")
            res = self._run_convert_cmd(
                video_info, settings, encoder, use_copy=False,
                on_progress=on_progress, on_log=on_log, custom_output_name=custom_output_name,
            )
        # If GPU re-encode failed, fallback to CPU
        if not res.success and not res.cancelled and encoder.is_hardware and target != "mp3":
            cpu_enc = _cpu_fallback_for(encoder.codec_family)
            if on_log:
                on_log(f"GPU convert ({encoder.id}) gagal; beralih otomatis ke {cpu_enc.id}...")
            res = self._run_convert_cmd(
                video_info, settings, cpu_enc, use_copy=False,
                on_progress=on_progress, on_log=on_log, custom_output_name=custom_output_name,
            )
        return res

    @staticmethod
    def _can_stream_copy(video_info: VideoInfo, target: str) -> bool:
        if target == "mp3":
            return False
        vcodec = (video_info.video_codec or "").lower()
        acodecs = [a.lower() for a in (video_info.audio_codecs or ([video_info.audio_codec] if video_info.audio_codec else [])) if a]
        if target == "mkv":
            return vcodec not in ("", "unknown")
        if target == "mp4":
            return vcodec in ("h264", "hevc", "av1") and all(a in MP4_SAFE_AUDIO_CODECS for a in acodecs)
        if target == "mov":
            mov_audio = MP4_SAFE_AUDIO_CODECS | {"pcm_s16le", "pcm_s24le", "pcm_s16be"}
            return vcodec in ("h264", "hevc", "prores") and all(a in mov_audio for a in acodecs)
        if target == "webm":
            return vcodec in ("vp8", "vp9", "av1") and all(a in ("opus", "vorbis") for a in acodecs)
        return False

    def _run_convert_cmd(
        self,
        video_info: VideoInfo,
        settings: VideoConvertSettings,
        encoder: EncoderOption,
        use_copy: bool,
        on_progress: Optional[Callable[[ProgressUpdate], None]] = None,
        on_log: Optional[Callable[[str], None]] = None,
        custom_output_name: Optional[str] = None,
    ) -> CompressionResult:
        self._cancel_requested = False
        start_time = time.monotonic()

        if not self.ffmpeg_path:
            return CompressionResult(
                input_path=video_info.path,
                output_path="",
                success=False,
                original_bytes=video_info.size_bytes,
                error_message="FFmpeg tidak ditemukan di sistem maupun folder aplikasi.",
            )

        target = settings.target_format.lower().lstrip(".")
        final_output = compute_convert_output_path(
            video_info.path, target, output_dir=settings.output_dir, custom_name=custom_output_name
        )
        temp_output = str(Path(final_output).with_name(f".{Path(final_output).stem}.tmp.{target}"))

        cmd = [
            self.ffmpeg_path,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-i", video_info.path,
        ]

        if target == "mp3":
            if not video_info.audio_codecs and video_info.audio_codec is None:
                return CompressionResult(
                    input_path=video_info.path,
                    output_path=final_output,
                    success=False,
                    original_bytes=video_info.size_bytes,
                    error_message="Video ini tidak memiliki trek audio untuk diekstrak ke MP3.",
                )
            cmd.extend(["-vn", "-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", "256k"])
            used_label = "libmp3lame"
        elif use_copy:
            cmd.extend(["-map", f"0:v:{video_info.video_stream_index}", "-map", "0:a?", "-c", "copy"])
            if target in ("mp4", "mov"):
                if (video_info.video_codec or "").lower() == "hevc":
                    cmd.extend(["-tag:v", "hvc1"])
                cmd.extend(["-movflags", "+faststart"])
            used_label = "copy (instan)"
        else:
            cmd.extend(["-map", f"0:v:{video_info.video_stream_index}", "-map", "0:a?"])
            if (video_info.width and video_info.width % 2 != 0) or (
                video_info.height and video_info.height % 2 != 0
            ):
                cmd.extend(["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"])

            if target == "webm":
                cmd.extend(["-c:v", "libvpx-vp9", "-crf", "30", "-b:v", "0", "-deadline", "good", "-cpu-used", "4", "-pix_fmt", "yuv420p"])
                cmd.extend(["-c:a", "libopus", "-b:a", "160k"])
                used_label = "libvpx-vp9"
            else:
                # High-quality universal H.264 + AAC for MP4 / MOV / MKV
                q = 21 if encoder.is_hardware else 19
                cmd.extend(_encoder_video_args(encoder.id, q, cpu_speed="medium"))
                cmd.extend(["-fps_mode", "passthrough"])
                cmd.extend(["-c:a", "aac", "-b:a", "192k"])
                if target in ("mp4", "mov"):
                    cmd.extend(["-movflags", "+faststart"])
                used_label = encoder.id

        if settings.keep_metadata:
            cmd.extend(["-map_metadata", "0"])
        else:
            cmd.extend(["-map_metadata", "-1"])

        cmd.extend(["-progress", "pipe:1", "-nostats", temp_output])

        if on_log:
            on_log(f"Convert -> {target.upper()} ({used_label})")
            on_log("Command: " + " ".join(f'"{c}"' if " " in c else c for c in cmd))

        try:
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
            )
            self._current_proc = proc

            duration_us = video_info.duration_sec * 1_000_000.0 if video_info.duration_sec > 0 else 0.0
            cur_out_us = 0.0
            cur_speed = ""
            cur_fps = 0.0
            cur_size = 0

            assert proc.stdout is not None
            for raw_line in proc.stdout:
                if self._cancel_requested:
                    break
                line = raw_line.strip()
                if "=" not in line:
                    continue
                key, val = line.split("=", 1)
                if key == "out_time_us":
                    try:
                        cur_out_us = max(0.0, float(val))
                    except ValueError:
                        pass
                elif key == "speed":
                    cur_speed = val.strip()
                elif key == "fps":
                    try:
                        cur_fps = float(val)
                    except ValueError:
                        pass
                elif key == "total_size":
                    try:
                        cur_size = int(val)
                    except ValueError:
                        pass
                elif key == "progress":
                    elapsed = time.monotonic() - start_time
                    pct = 0.0
                    eta: Optional[float] = None
                    if duration_us > 0:
                        pct = min(99.9, (cur_out_us / duration_us) * 100.0)
                        if val == "end":
                            pct = 100.0
                        elif pct > 0.5:
                            eta = elapsed * (100.0 - pct) / pct
                    if on_progress:
                        on_progress(
                            ProgressUpdate(
                                percent=pct,
                                elapsed_sec=elapsed,
                                eta_sec=eta,
                                speed=cur_speed,
                                fps=cur_fps,
                                current_size_bytes=cur_size,
                            )
                        )

            stderr_text = proc.stderr.read().strip() if proc.stderr else ""
            retcode = proc.wait()
            self._current_proc = None
            elapsed = time.monotonic() - start_time

            if self._cancel_requested:
                self._safe_delete(temp_output)
                return CompressionResult(
                    input_path=video_info.path,
                    output_path=final_output,
                    success=False,
                    cancelled=True,
                    original_bytes=video_info.size_bytes,
                    elapsed_sec=elapsed,
                    encoder_used=used_label,
                    command=cmd,
                )

            if retcode != 0 or not os.path.exists(temp_output):
                self._safe_delete(temp_output)
                if on_log and stderr_text:
                    on_log(f"FFmpeg Convert Error: {stderr_text}")
                return CompressionResult(
                    input_path=video_info.path,
                    output_path=final_output,
                    success=False,
                    original_bytes=video_info.size_bytes,
                    elapsed_sec=elapsed,
                    encoder_used=used_label,
                    error_message=stderr_text or f"FFmpeg keluar dengan kode {retcode}",
                    command=cmd,
                )

            os.replace(temp_output, final_output)
            out_bytes = os.path.getsize(final_output)
            if on_progress:
                on_progress(
                    ProgressUpdate(
                        percent=100.0,
                        elapsed_sec=elapsed,
                        eta_sec=0.0,
                        speed=cur_speed,
                        fps=cur_fps,
                        current_size_bytes=out_bytes,
                    )
                )

            return CompressionResult(
                input_path=video_info.path,
                output_path=final_output,
                success=True,
                original_bytes=video_info.size_bytes,
                compressed_bytes=out_bytes,
                elapsed_sec=elapsed,
                encoder_used=used_label,
                command=cmd,
            )

        except Exception as exc:
            self._current_proc = None
            self._safe_delete(temp_output)
            return CompressionResult(
                input_path=video_info.path,
                output_path=final_output,
                success=False,
                original_bytes=video_info.size_bytes,
                elapsed_sec=time.monotonic() - start_time,
                encoder_used=used_label,
                error_message=str(exc),
                command=cmd,
            )

    @staticmethod
    def _safe_delete(path: str) -> None:
        try:
            if path and os.path.exists(path):
                os.remove(path)
        except OSError:
            pass
