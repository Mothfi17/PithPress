<p align="center">
  <img src="assets/logo/pithpress-banner.png" alt="PithPress — Open-Source Video &amp; Photo Compressor + Converter" width="100%" />
</p>

<p align="center">
  <strong>Trim the bloat, keep the pith.</strong><br/>
  Aplikasi desktop open-source bergaya modern macOS untuk <strong>kompres</strong> dan <strong>convert</strong> file <strong>Video &amp; Foto</strong> secara lokal, cepat, dan aman di Windows.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%2F11-007AFF?style=flat-square" alt="Windows" />
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square" alt="Python" />
  <img src="https://img.shields.io/badge/Engine-FFmpeg%20%2B%20Pillow-5856D6?style=flat-square" alt="FFmpeg + Pillow" />
  <img src="https://img.shields.io/badge/License-MIT-30D158?style=flat-square" alt="MIT License" />
</p>

<p align="center">
  <a href="https://github.com/Mothfi17/PithPress/releases/latest">
    <img src="https://img.shields.io/badge/Download_for_Windows_(.exe_Portable)-Latest_Release-007AFF?style=for-the-badge&logo=windows&logoColor=white" alt="Download PithPress Portable for Windows" />
  </a>
</p>

> **Langsung pakai (tanpa install Python/FFmpeg):** klik tombol **Download** di atas, unduh **`PithPress_Portable.zip`** di bagian *Assets*, ekstrak, lalu klik ganda **`PithPress.exe`**.

---

## Fitur Utama

**PithPress** memisahkan ruang kerja menjadi **2 Tampilan Utama × 2 Mode Terpisah** agar tetap ringkas dan anti-ribet:

### 1. Video Studio
- **Kompres Video:** Kecilkan ukuran video (**H.265 / H.264**) tanpa mengubah resolusi, rasio aspek, maupun FPS asli. Mendukung akselerasi GPU otomatis (**NVIDIA NVENC**, **Intel QuickSync**, **AMD AMF**) dengan fallback CPU yang aman, serta preset *Ultra / Optimal / Hemat / Custom CRF-CQ (14–48)*.
- **Convert Video:** Ubah format video ke **MP4, MKV, MOV, WEBM**, atau ekstrak audionya langsung ke **MP3 (256 kbps)**. Mode *Cepat* menyalin stream secara instan (0% turun kualitas) bila codec kompatibel.

### 2. Foto Studio
- **Kompres Foto:** Kecilkan ukuran **JPG, PNG, WEBP, HEIC (iPhone), BMP, TIFF** tanpa mengubah dimensi aslinya (*Ultra / Optimal / Hemat / Custom 10–98%*), lengkap dengan preview thumbnail langsung di antrian.
- **Convert Foto:** Ubah **HEIC / WEBP / PNG / AVIF / BMP / TIFF** menjadi **JPG, PNG, WEBP, BMP, atau PDF** — otomatis memperbaiki rotasi EXIF iPhone dan mengisi latar putih saat mengonversi PNG transparan ke JPG.

### Keunggulan Lainnya
- **100% Offline & Privat:** Semua proses berlangsung lokal di PC — tidak ada file yang diunggah ke server mana pun.
- **Mode Cerah & Gelap Animasi:** Tombol geser Matahari/Bulan dengan transisi atomic anti-kedip (`WM_SETREDRAW`) + sinkronisasi warna titlebar Windows 10/11.
- **Drag & Drop Stabil:** Tarik satu atau banyak file/folder langsung ke jendela aplikasi.
- **Centang per Item & Pilih Semua:** Item baru default belum tercentang agar tidak terproses tanpa sengaja.
- **Anti-Timpa Otomatis:** File asli dan output lama tidak pernah ditimpa; otomatis menomori `(2)`, `(3)`, dst., plus tombol ganti nama per item.

---

## Cara Menjalankan (Dari Source)

### Prasyarat
- **Windows 10 / 11**
- **Python 3.10+**
- **FFmpeg** tersedia di `PATH` sistem (atau diletakkan di folder `bin/ffmpeg.exe`)

### Instalasi & Jalankan
```bash
git clone https://github.com/Mothfi17/PithPress.git
cd PithPress
pip install -r requirements.txt
python main.py
```
Atau cukup klik ganda **`Jalankan_PithPress.bat`** di Windows.

---

## Build Versi Portable (`.exe` + ZIP)

Untuk memaketkan **PithPress** menjadi aplikasi Windows portable siap bagikan (sudah termasuk FFmpeg & dukungan HEIC tanpa perlu install Python di PC tujuan):

```bash
pip install pyinstaller
python build_portable.py
```

Hasil build akan tersimpan di:
- `dist/PithPress/PithPress.exe`
- `dist/PithPress_Portable.zip`

---

## Identitas & Aset Logo

Seluruh aset logo resmi PithPress (*Dual Shift* mark) tersedia di folder [`assets/logo/`](assets/logo/):
- SVG master (full color `#5856D6` + `#007AFF`, hitam, putih, dan app icon squircle)
- PNG multi-resolusi (`128px`, `256px`, `512px`) & banner README
- `pithpress.ico` multi-resolusi (`16px`–`256px`) untuk Windows

---

## Lisensi

Dirilis di bawah lisensi [MIT](LICENSE) — bebas dipakai, dimodifikasi, dan dibagikan.
