"""Build script to package PithPress into a standalone Windows Portable (.exe + FFmpeg) bundle & ZIP."""

from __future__ import annotations

import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
APP_NAME = "PithPress"
ICON_PATH = ROOT / "pithpress.ico"
LOGO_PNG = ROOT / "assets" / "logo" / "pithpress-app-icon-128.png"


def build() -> None:
    ffmpeg_src = shutil.which("ffmpeg")
    if not ffmpeg_src:
        raise RuntimeError("ffmpeg.exe tidak ditemukan di PATH. Pastikan FFmpeg terinstall sebelum build.")

    print("1/4 Memeriksa ikon & aset logo PithPress...")
    if not ICON_PATH.is_file():
        raise FileNotFoundError(f"Ikon aplikasi tidak ditemukan: {ICON_PATH}")

    print("2/4 Menjalankan PyInstaller (--onedir --windowed)...")
    cmd = [
        sys.executable,
        "-m", "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--windowed",
        "--name", APP_NAME,
        "--icon", str(ICON_PATH),
        "--add-data", f"{ICON_PATH};.",
        "--collect-data", "customtkinter",
        "--collect-all", "pillow_heif",
    ]
    if LOGO_PNG.is_file():
        cmd.extend(["--add-data", f"{LOGO_PNG};assets/logo"])
    cmd.append(str(ROOT / "main.py"))

    subprocess.run(cmd, cwd=str(ROOT), check=True)

    out_app_dir = DIST_DIR / APP_NAME
    bin_dir = out_app_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    print(f"3/4 Menyalin ffmpeg.exe ke {bin_dir}...")
    shutil.copy2(ffmpeg_src, bin_dir / "ffmpeg.exe")
    ffprobe_src = shutil.which("ffprobe") or str(Path(ffmpeg_src).with_name("ffprobe.exe"))
    if ffprobe_src and Path(ffprobe_src).is_file():
        shutil.copy2(ffprobe_src, bin_dir / "ffprobe.exe")

    # Add quick user guide inside portable folder
    readme_txt = out_app_dir / "BACA_DULU.txt"
    readme_txt.write_text(
        "PithPress Portable — Video & Foto Studio (Kompres & Convert)\n"
        "============================================================\n\n"
        "Cara Menggunakan:\n"
        "1. Ekstrak seluruh isi file ZIP ke satu folder terlebih dahulu\n"
        "   (jangan jalankan langsung dari dalam ZIP).\n"
        "2. Klik ganda 'PithPress.exe'.\n"
        "   *Jika muncul pop-up Windows SmartScreen pada pemakaian pertama,\n"
        "    klik 'More info' -> 'Run anyway'.\n"
        "3. Pilih tampilan utama di bagian atas: 'Video' atau 'Foto'.\n"
        "4. Pilih mode yang diinginkan:\n"
        "   - Video -> Kompres Video : mengecilkan ukuran video (H.265 / H.264,\n"
        "                              preset Ultra/Optimal/Hemat atau Custom 14-48).\n"
        "   - Video -> Convert Video : ubah format ke MP4, MKV, MOV, WEBM, atau MP3.\n"
        "   - Foto  -> Kompres Foto  : mengecilkan ukuran JPG, PNG, WEBP, HEIC, BMP, TIFF.\n"
        "   - Foto  -> Convert Foto  : ubah HEIC (iPhone) / WEBP / PNG / AVIF / BMP / TIFF\n"
        "                              menjadi JPG, PNG, WEBP, BMP, atau PDF.\n"
        "5. Tarik & lepas (Drag & Drop) file/folder ke aplikasi, atau klik '+ Video' / '+ Foto'.\n"
        "6. CENTANG item yang ingin diproses (atau klik 'Pilih Semua' di atas daftar).\n"
        "   *Secara default item belum tercentang agar tidak memproses semuanya tanpa sengaja.\n"
        "7. (Opsional) Klik 'Nama' pada item untuk ganti nama hasil, atau klik\n"
        "   'Pilih Lokasi Simpan...' di bar bawah untuk memilih folder tujuan.\n"
        "8. Klik tombol 'Kompres' / 'Convert' di pojok kanan bawah.\n\n"
        "Fitur & Catatan Penting:\n"
        "- Portable: tidak perlu install Python, FFmpeg, atau codec HEIC di PC tujuan.\n"
        "- Anti-Timpa: file asli maupun hasil sebelumnya TIDAK pernah ditimpa;\n"
        "  otomatis membuat salinan baru (2), (3), dst. jika nama file sama.\n"
        "- Kualitas & Rasio Terjaga: resolusi, rasio aspek, dan FPS asli dipertahankan.\n"
        "- Akselerasi GPU Otomatis: otomatis memakai NVIDIA NVENC / Intel QuickSync / AMD AMF\n"
        "  jika tersedia, dan otomatis beralih ke CPU jika GPU tidak mendukung.\n"
        "- Mode Cerah & Gelap: klik tombol geser Matahari/Bulan di pojok kanan atas.\n",
        encoding="utf-8",
    )

    zip_path = DIST_DIR / f"{APP_NAME}_Portable.zip"
    print(f"4/4 Membuat arsip siap bagikan: {zip_path}...")
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(out_app_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(APP_NAME) / file_path.relative_to(out_app_dir)
                zf.write(file_path, arcname)

    folder_mb = sum(f.stat().st_size for f in out_app_dir.rglob("*") if f.is_file()) / (1024 * 1024)
    zip_mb = zip_path.stat().st_size / (1024 * 1024)
    print("\nBUILD SELESAI!")
    print(f"  Folder Portable : {out_app_dir} ({folder_mb:.1f} MB)")
    print(f"  File ZIP Share  : {zip_path} ({zip_mb:.1f} MB)")


if __name__ == "__main__":
    build()
