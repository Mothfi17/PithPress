"""Photo compression & format conversion engine (supports HEIC/HEIF, WEBP, PNG, JPG, AVIF, BMP, TIFF)."""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from PIL import Image, ImageOps

from compressor import CompressionResult, sanitize_filename_stem

HEIF_AVAILABLE = False
try:
    import pillow_heif

    pillow_heif.register_heif_opener()
    HEIF_AVAILABLE = True
except Exception:
    HEIF_AVAILABLE = False

IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif",
    ".bmp", ".tiff", ".tif", ".avif", ".gif",
}


@dataclass
class ImageInfo:
    path: str
    filename: str
    size_bytes: int
    width: int = 0
    height: int = 0
    format_name: str = "IMG"
    mode: str = ""

    @property
    def resolution_str(self) -> str:
        if self.width and self.height:
            return f"{self.width}×{self.height}"
        return "-"


@dataclass
class ImageCompressSettings:
    quality_preset: str = "optimal"   # "ultra", "optimal", "compact", "custom"
    custom_quality: int = 80          # 10..98
    output_format: str = "keep"       # "keep", "jpg", "webp"
    output_dir: Optional[str] = None
    output_suffix: str = "_compressed"
    keep_metadata: bool = True


@dataclass
class ImageConvertSettings:
    target_format: str = "jpg"        # "jpg", "png", "webp", "bmp", "pdf"
    quality_preset: str = "max"       # "max" (95), "high" (88), "balanced" (80)
    output_dir: Optional[str] = None
    keep_metadata: bool = True


def probe_image(file_path: str) -> ImageInfo:
    """Quickly read image dimensions and format without full pixel decode."""
    p = Path(file_path)
    size_bytes = p.stat().st_size if p.exists() else 0
    ext_label = p.suffix.lstrip(".").upper() or "IMG"
    info = ImageInfo(path=str(p), filename=p.name, size_bytes=size_bytes, format_name=ext_label)
    if not p.exists():
        return info
    try:
        with Image.open(p) as im:
            w, h = im.size
            # Account for EXIF 90/270 rotation in displayed dimensions
            exif = im.getexif()
            orient = exif.get(274, 1) if exif else 1
            if orient in (5, 6, 7, 8):
                w, h = h, w
            info.width = w
            info.height = h
            info.format_name = (im.format or ext_label).upper()
            info.mode = im.mode
    except Exception:
        pass
    return info


def create_thumbnail_pil(file_path: str, size: int = 44) -> Optional[Image.Image]:
    """Create a crisp square center-cropped PIL thumbnail for queue cards."""
    try:
        with Image.open(file_path) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "RGBA"):
                im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
            thumb = ImageOps.fit(im, (size, size), method=Image.Resampling.LANCZOS)
            return thumb.copy()
    except Exception:
        return None


def resolve_compress_ext(input_path: str, settings: ImageCompressSettings) -> str:
    if settings.output_format in ("jpg", "webp"):
        return settings.output_format
    ext = Path(input_path).suffix.lower().lstrip(".")
    if ext in ("jpg", "jpeg"):
        return "jpg"
    if ext in ("png", "webp"):
        return ext
    # HEIC/HEIF/BMP/TIFF/AVIF/GIF compress into universal JPG when 'keep' is set
    return "jpg"


def compute_image_output_path(
    input_path: str,
    target_ext: str,
    output_dir: Optional[str] = None,
    suffix: str = "",
    custom_name: Optional[str] = None,
    create_dir: bool = True,
) -> str:
    """Compute non-colliding image output path with automatic (2), (3) numbering."""
    src = Path(input_path)
    out_dir = Path(output_dir) if output_dir else src.parent
    if create_dir:
        out_dir.mkdir(parents=True, exist_ok=True)

    ext = target_ext.lower().lstrip(".")
    clean_custom = sanitize_filename_stem(custom_name, strip_ext=ext)
    if clean_custom:
        base_stem = clean_custom
    else:
        base_stem = f"{src.stem}{suffix}"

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


def _flatten_to_rgb(im: Image.Image) -> Image.Image:
    """Convert any image (including RGBA/LA/P with alpha) cleanly onto a white RGB canvas."""
    if im.mode == "RGB":
        return im
    if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[3])
        return bg
    return im.convert("RGB")


def _extract_safe_exif(im: Image.Image, keep_metadata: bool) -> Optional[bytes]:
    if not keep_metadata:
        return None
    try:
        exif = im.getexif()
        if exif:
            # Reset orientation tag to 1 because exif_transpose already rotated pixels
            if 274 in exif:
                exif[274] = 1
            return exif.tobytes()
    except Exception:
        pass
    return None


def _get_compress_quality(settings: ImageCompressSettings) -> int:
    if settings.quality_preset == "custom":
        return max(10, min(98, int(settings.custom_quality)))
    return {"ultra": 92, "optimal": 82, "compact": 68}.get(settings.quality_preset, 82)


def compress_image(
    info: ImageInfo,
    settings: ImageCompressSettings,
    custom_output_name: Optional[str] = None,
) -> CompressionResult:
    """Compress photo file size while preserving original resolution & aspect ratio."""
    start = time.monotonic()
    target_ext = resolve_compress_ext(info.path, settings)
    final_output = compute_image_output_path(
        info.path,
        target_ext=target_ext,
        output_dir=settings.output_dir,
        suffix=settings.output_suffix or "_compressed",
        custom_name=custom_output_name,
        create_dir=True,
    )
    temp_output = str(Path(final_output).with_name(f".{Path(final_output).stem}.tmp.{target_ext}"))
    q = _get_compress_quality(settings)

    try:
        with Image.open(info.path) as raw_im:
            icc = raw_im.info.get("icc_profile") if settings.keep_metadata else None
            exif_bytes = _extract_safe_exif(raw_im, settings.keep_metadata)
            im = ImageOps.exif_transpose(raw_im)

            if target_ext == "jpg":
                rgb = _flatten_to_rgb(im)
                save_kw = {
                    "format": "JPEG",
                    "quality": q,
                    "optimize": True,
                    "progressive": True,
                    "subsampling": 0 if q >= 90 else 2,
                }
                if icc:
                    save_kw["icc_profile"] = icc
                if exif_bytes:
                    save_kw["exif"] = exif_bytes
                rgb.save(temp_output, **save_kw)

            elif target_ext == "webp":
                out_im = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA" if "A" in im.getbands() else "RGB")
                save_kw = {
                    "format": "WEBP",
                    "quality": q,
                    "method": 6,
                }
                if icc:
                    save_kw["icc_profile"] = icc
                if exif_bytes:
                    save_kw["exif"] = exif_bytes
                out_im.save(temp_output, **save_kw)

            elif target_ext == "png":
                # Ultra: lossless maximum PNG compression; Optimal/Compact/Custom: smart adaptive palette
                png_kw = {"format": "PNG", "optimize": True, "compress_level": 9}
                if icc:
                    png_kw["icc_profile"] = icc

                if settings.quality_preset == "ultra" or q >= 90:
                    im.save(temp_output, **png_kw)
                else:
                    # Adaptive palette quantization (huge PNG savings while preserving alpha cleanly)
                    colors = 256 if q >= 75 else (192 if q >= 55 else 128)
                    rgba = im.convert("RGBA") if ("A" in im.getbands() or im.mode == "P") else im.convert("RGB")
                    method = Image.Quantize.FASTOCTREE if rgba.mode == "RGBA" else Image.Quantize.MEDIANCUT
                    quantized = rgba.quantize(colors=colors, method=method, dither=Image.Dither.FLOYDSTEINBERG)
                    quantized.save(temp_output, **png_kw)

        os.replace(temp_output, final_output)
        out_bytes = os.path.getsize(final_output)
        elapsed = time.monotonic() - start

        warn = ""
        if out_bytes >= info.size_bytes and info.size_bytes > 0:
            warn = "Foto sumber sudah sangat terkompresi (coba preset 'Hemat' / Custom lebih rendah, atau format WebP)."

        return CompressionResult(
            input_path=info.path,
            output_path=final_output,
            success=True,
            original_bytes=info.size_bytes,
            compressed_bytes=out_bytes,
            elapsed_sec=elapsed,
            encoder_used=f"{target_ext.upper()} Q{q}",
            warning_message=warn,
        )
    except Exception as exc:
        try:
            if os.path.exists(temp_output):
                os.remove(temp_output)
        except OSError:
            pass
        return CompressionResult(
            input_path=info.path,
            output_path=final_output,
            success=False,
            original_bytes=info.size_bytes,
            elapsed_sec=time.monotonic() - start,
            error_message=str(exc),
        )


def convert_image(
    info: ImageInfo,
    settings: ImageConvertSettings,
    custom_output_name: Optional[str] = None,
) -> CompressionResult:
    """Convert photo format (HEIC/WEBP/PNG/AVIF/BMP/TIFF -> JPG, PNG, WEBP, BMP, PDF)."""
    start = time.monotonic()
    target_ext = settings.target_format.lower().lstrip(".")
    if target_ext == "jpeg":
        target_ext = "jpg"

    final_output = compute_image_output_path(
        info.path,
        target_ext=target_ext,
        output_dir=settings.output_dir,
        suffix="",
        custom_name=custom_output_name,
        create_dir=True,
    )
    temp_output = str(Path(final_output).with_name(f".{Path(final_output).stem}.tmp.{target_ext}"))
    q = {"max": 95, "high": 88, "balanced": 80}.get(settings.quality_preset, 95)

    try:
        with Image.open(info.path) as raw_im:
            icc = raw_im.info.get("icc_profile") if settings.keep_metadata else None
            exif_bytes = _extract_safe_exif(raw_im, settings.keep_metadata)
            im = ImageOps.exif_transpose(raw_im)

            if target_ext == "jpg":
                rgb = _flatten_to_rgb(im)
                save_kw = {
                    "format": "JPEG",
                    "quality": q,
                    "optimize": True,
                    "progressive": True,
                    "subsampling": 0 if q >= 90 else 2,
                }
                if icc:
                    save_kw["icc_profile"] = icc
                if exif_bytes:
                    save_kw["exif"] = exif_bytes
                rgb.save(temp_output, **save_kw)

            elif target_ext == "png":
                out_im = im if im.mode in ("RGB", "RGBA", "L", "LA") else im.convert("RGBA" if "A" in im.getbands() else "RGB")
                save_kw = {"format": "PNG", "optimize": True, "compress_level": 6}
                if icc:
                    save_kw["icc_profile"] = icc
                out_im.save(temp_output, **save_kw)

            elif target_ext == "webp":
                out_im = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA" if "A" in im.getbands() else "RGB")
                save_kw = {"format": "WEBP", "quality": q, "method": 5}
                if icc:
                    save_kw["icc_profile"] = icc
                if exif_bytes:
                    save_kw["exif"] = exif_bytes
                out_im.save(temp_output, **save_kw)

            elif target_ext == "bmp":
                rgb = _flatten_to_rgb(im)
                rgb.save(temp_output, format="BMP")

            elif target_ext == "pdf":
                rgb = _flatten_to_rgb(im)
                rgb.save(temp_output, format="PDF", resolution=150.0)

            else:
                raise ValueError(f"Format target tidak didukung: {target_ext}")

        os.replace(temp_output, final_output)
        out_bytes = os.path.getsize(final_output)
        elapsed = time.monotonic() - start

        return CompressionResult(
            input_path=info.path,
            output_path=final_output,
            success=True,
            original_bytes=info.size_bytes,
            compressed_bytes=out_bytes,
            elapsed_sec=elapsed,
            encoder_used=f"→ {target_ext.upper()}",
        )
    except Exception as exc:
        try:
            if os.path.exists(temp_output):
                os.remove(temp_output)
        except OSError:
            pass
        return CompressionResult(
            input_path=info.path,
            output_path=final_output,
            success=False,
            original_bytes=info.size_bytes,
            elapsed_sec=time.monotonic() - start,
            error_message=str(exc),
        )
