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
├── fb_scraper.py           # Kerangka modul terpisah Facebook Marketplace (opsional)
├── processor.py            # Modul pembersihan data, filter harga/tahun & deduplikasi (Pandas)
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
- **Pengambilan 50–100 Data OLX:** Scraper mencoba tombol *"muat lainnya"* terlebih dahulu; jika endpoint `/api/` dibatasi (HTTP 403 / `Disallow: /api/` di `robots.txt`), scraper otomatis melanjutkan melalui variasi halaman pengurutan & sub-wilayah publik yang diizinkan `robots.txt` disertai deduplikasi URL/ID iklan.
- **Penyimpanan kumulatif & tampilan sesi aktif:** Tabel utama default menampilkan hasil pencarian terbaru (termasuk target export CSV/Excel), sementara seluruh akumulasi data unik di SQLite tetap tersimpan pada tab **Riwayat Semua Data**.
- **Facebook Marketplace (Kerangka Terpisah di `fb_scraper.py`):** Disediakan sebagai modul terpisah berbasis Playwright *persistent browser profile* (`data/fb_browser_profile`). Jika belum ada sesi login aktif atau muncul checkpoint keamanan, proses berhenti otomatis tanpa melakukan bypass.
