# Vehicle Scraper Dashboard

Aplikasi web scraping berbasis Python dan Streamlit untuk mengumpulkan data iklan jual-beli kendaraan bermotor dari **OLX Indonesia**, membersihkannya secara otomatis, menyimpannya ke database **SQLite** tanpa duplikasi, dan mengekspor hasilnya ke **CSV** maupun **Excel**.

## Teknologi yang Digunakan

- **Python** — bahasa pemrograman utama
- **Streamlit** — dashboard web satu halaman yang minimalis
- **Playwright** — browser automation untuk memuat halaman OLX Indonesia
- **BeautifulSoup** — parsing HTML daftar iklan
- **Pandas** — pembersihan data harga, tahun, dan penghapusan duplikasi
- **SQLite (`sqlite3`)** — penyimpanan data permanen dengan `url` sebagai unique identifier
- **Openpyxl** — export data ke format Excel (`.xlsx`)

## Struktur Project

```text
Tugas Scraping/
├── .streamlit/
│   └── config.toml         # Tema tampilan (background terang, aksen hijau)
├── data/
│   ├── vehicles.db         # Database SQLite permanen
│   ├── sample_vehicles.csv # Contoh hasil scraping (CSV)
│   └── sample_vehicles.xlsx# Contoh hasil scraping (Excel)
├── app.py                  # Halaman utama dashboard Streamlit
├── scraper.py              # Modul scraping OLX Indonesia (Playwright + BeautifulSoup)
├── processor.py            # Modul pembersihan data & deteksi duplikasi (Pandas)
├── database.py             # Modul koneksi SQLite dan export CSV/Excel
├── requirements.txt        # Daftar library Python yang dibutuhkan
└── README.md               # Dokumentasi project & panduan demonstrasi
```

## Instalasi & Cara Menjalankan (Windows PowerShell)

1. **Buka PowerShell dan masuk ke folder project:**
   ```powershell
   cd "c:\Apip Magang\Tugas Scraping"
   ```

2. **Buat dan aktifkan virtual environment (jika belum ada):**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. **Install semua library Python:**
   ```powershell
   pip install -r requirements.txt
   ```

4. **Install browser Chromium untuk Playwright:**
   ```powershell
   playwright install chromium
   ```

5. **Jalankan aplikasi dashboard:**
   ```powershell
   streamlit run app.py
   ```
   Dashboard akan terbuka di browser pada `http://localhost:8501`.

## Catatan Kepatuhan & Batasan Scraping

- **Menghormati `robots.txt` dan proteksi situs:** Scraper hanya mengakses halaman pencarian publik OLX dan memberi jeda acak **2–5 detik** antar permintaan, tanpa melakukan bypass CAPTCHA atau pembatasan server.
- **Pagination OLX:** Halaman utama pencarian OLX memuat 20 iklan secara *server-side rendering* (SSR). Tombol *"muat lainnya"* di OLX memanggil endpoint `/api/` yang dibatasi pada akses otomatis (HTTP 403 dan tercantum pada `Disallow: /api/` di `robots.txt`), sehingga scraper akan memberi informasi secara transparan bila pagination tambahan tidak diizinkan server.
- **Penyimpanan kumulatif:** Karena `url` bersifat `UNIQUE` di SQLite, Anda dapat menjalankan pencarian dengan beberapa kata kunci/kota berbeda dan seluruh data unik akan terakumulasi tanpa duplikat.
- **Facebook Marketplace (Fase 3):** Tidak diaktifkan karena Facebook Marketplace mewajibkan login dan membatasi akses scraping otomatis sesuai ketentuan platform.

## Panduan Demonstrasi Aplikasi (5–10 Menit)

Gunakan alur berikut saat melakukan presentasi atau demo:

1. **Pembukaan & Tujuan (1 menit)**
   - Jelaskan masalah: mengumpulkan data iklan kendaraan (harga, tahun, lokasi, link, foto) secara manual memakan waktu.
   - Tunjukkan struktur project yang terpisah rapi (`app.py`, `scraper.py`, `processor.py`, `database.py`).

2. **Tampilan Dashboard & Fitur Form (1–2 menit)**
   - Jalankan `streamlit run app.py`.
   - Tunjukkan desain satu halaman yang minimalis (aksen hijau, tanpa sidebar/menu berlebihan).
   - Tunjukkan komponen: Header, Form Pencarian (Sumber `OLX`, Kata Kunci, Lokasi, Jumlah Maksimal Data), Ringkasan Data, Tabel Hasil, dan Tombol Export.

3. **Demo Live Scraping & Error Handling (2–3 menit)**
   - Masukkan kata kunci misalnya `Honda Vario` dan lokasi `Surabaya`, lalu klik **Mulai Scraping**.
   - Jelaskan bahwa Playwright membuka halaman publik OLX dengan jeda 2–5 detik dan BeautifulSoup mengambil 8 field wajib (`source`, `title`, `price`, `year`, `location`, `posted_at`, `url`, `image_url`).
   - Tunjukkan 3 metrik **Ringkasan Data**: Total iklan ditemukan, data baru tersimpan, dan duplikat/gagal.

4. **Demo Pembersihan Data & Anti-Duplikasi SQLite (1–2 menit)**
   - Tunjukkan kolom **Price** di tabel sudah menjadi angka bersih tanpa `Rp` dan titik, dan **Year** terekstrak otomatis.
   - Tunjukkan thumbnail foto kendaraan tampil di kolom **Image_url**.
   - Klik **Mulai Scraping** lagi dengan kata kunci yang sama untuk membuktikan data lama tetap aman di SQLite dan iklan yang sama otomatis terdeteksi sebagai duplikat (`Total Data Berhasil Disimpan = 0`, masuk hitungan duplikat).

5. **Demo Export CSV & Excel + Penutup (1 menit)**
   - Klik **Download CSV** dan **Download Excel** untuk mengunduh data bersih.
   - Tutup dengan menjelaskan kepatuhan terhadap `robots.txt` OLX dan alasan fitur bonus Facebook Marketplace tidak dijalankan secara otomatis.
