"""Dashboard utama Vehicle Scraper menggunakan Streamlit (satu halaman)."""

import streamlit as st

from database import (
    dataframe_to_csv_bytes,
    dataframe_to_excel_bytes,
    init_db,
    load_vehicles,
    save_vehicles,
)
from processor import clean_and_deduplicate
from scraper import scrape_olx

st.set_page_config(
    page_title="Vehicle Scraper",
    page_icon="🚗",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Inisialisasi database SQLite saat aplikasi dimulai
init_db()

# CSS minimalis: background abu-abu muda/putih, aksen hijau, tanpa elemen ramai
st.markdown(
    """
    <style>
        /* Sembunyikan kontrol sidebar karena aplikasi hanya memiliki satu halaman */
        [data-testid="collapsedControl"], section[data-testid="stSidebar"] {
            display: none;
        }
        .block-container {
            max-width: 1200px;
            padding-top: 2rem;
            padding-bottom: 3rem;
        }
        .app-header {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-left: 5px solid #16A34A;
            border-radius: 10px;
            padding: 1.25rem 1.5rem;
            margin-bottom: 1.5rem;
        }
        .app-header h1 {
            margin: 0;
            font-size: 1.75rem;
            font-weight: 700;
            color: #0F172A;
        }
        .app-header p {
            margin: 0.35rem 0 0 0;
            font-size: 0.98rem;
            color: #475569;
        }
        .metric-card {
            background-color: #FFFFFF;
            border: 1px solid #E2E8F0;
            border-top: 3px solid #16A34A;
            border-radius: 10px;
            padding: 1rem 1.2rem;
        }
        .metric-label {
            font-size: 0.85rem;
            color: #64748B;
            margin-bottom: 0.25rem;
        }
        .metric-value {
            font-size: 1.65rem;
            font-weight: 700;
            color: #0F172A;
        }
        .section-title {
            font-size: 1.08rem;
            font-weight: 600;
            color: #0F172A;
            margin-top: 1.25rem;
            margin-bottom: 0.6rem;
        }
        div.stButton > button[kind="primary"] {
            background-color: #16A34A;
            border-color: #16A34A;
            color: #FFFFFF;
            font-weight: 600;
        }
        div.stButton > button[kind="primary"]:hover {
            background-color: #15803D;
            border-color: #15803D;
        }
    </style>
    """,
    unsafe_allow_html=True,
)

# Simpan ringkasan scraping terakhir di session state
if "last_summary" not in st.session_state:
    st.session_state["last_summary"] = {
        "found": 0,
        "saved": 0,
        "skipped": 0,
    }

# A. HEADER
st.markdown(
    """
    <div class="app-header">
        <h1>Vehicle Scraper</h1>
        <p>Aplikasi pengumpulan data iklan kendaraan secara otomatis.</p>
    </div>
    """,
    unsafe_allow_html=True,
)

# B. FORM PENCARIAN
st.markdown('<div class="section-title">Pengaturan Pencarian</div>', unsafe_allow_html=True)

with st.form("scrape_form"):
    col1, col2, col3, col4 = st.columns([1.1, 2.2, 1.8, 1.2])

    with col1:
        source = st.selectbox("Sumber Data", options=["OLX"], index=0)
    with col2:
        keyword = st.text_input(
            "Kata Kunci Kendaraan",
            placeholder="Contoh: Honda Vario atau Toyota Avanza",
        )
    with col3:
        location = st.text_input(
            "Lokasi Pencarian",
            placeholder="Contoh: Surabaya (kosongkan = semua)",
        )
    with col4:
        max_items = st.number_input(
            "Jumlah Maksimal Data",
            min_value=1,
            max_value=100,
            value=20,
            step=5,
        )

    submitted = st.form_submit_button(
        "Mulai Scraping",
        type="primary",
        width="stretch",
    )

if submitted:
    if not keyword.strip():
        st.warning("Mohon masukkan kata kunci kendaraan terlebih dahulu (contoh: Honda Vario).")
    else:
        status_box = st.empty()
        with st.spinner("Sedang mengambil data iklan kendaraan dari OLX..."):
            result = scrape_olx(
                keyword=keyword,
                location=location,
                max_items=int(max_items),
                progress_callback=lambda msg: status_box.info(msg),
            )

        status_box.empty()
        raw_items = result.get("items", [])
        found_count = len(raw_items)

        cleaned_items, clean_skipped = clean_and_deduplicate(raw_items)
        saved_count, db_skipped = save_vehicles(cleaned_items)
        total_skipped = clean_skipped + db_skipped

        st.session_state["last_summary"] = {
            "found": found_count,
            "saved": saved_count,
            "skipped": total_skipped,
        }

        status = result.get("status")
        message = result.get("message", "")
        if status == "ok":
            st.success(message)
        elif status in ("blocked", "error"):
            st.error(message)
        else:
            st.warning(message)

        for warn in result.get("warnings", []):
            st.info(warn)

# C. RINGKASAN DATA
summary = st.session_state["last_summary"]
st.markdown('<div class="section-title">Ringkasan Data</div>', unsafe_allow_html=True)

m1, m2, m3 = st.columns(3)
with m1:
    st.markdown(
        f"""
        <div class="metric-card">
            <div class="metric-label">Total Iklan Berhasil Ditemukan</div>
            <div class="metric-value">{summary['found']}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with m2:
    st.markdown(
        f"""
        <div class="metric-card">
            <div class="metric-label">Total Data Berhasil Disimpan</div>
            <div class="metric-value">{summary['saved']}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )
with m3:
    st.markdown(
        f"""
        <div class="metric-card">
            <div class="metric-label">Total Data Duplikat / Gagal Diproses</div>
            <div class="metric-value">{summary['skipped']}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )

# D. TABEL HASIL SCRAPING
df_vehicles = load_vehicles()
st.markdown(
    f'<div class="section-title">Tabel Hasil Scraping ({len(df_vehicles)} data tersimpan)</div>',
    unsafe_allow_html=True,
)

if df_vehicles.empty:
    st.info("Belum ada data tersimpan. Isi form di atas lalu klik 'Mulai Scraping' untuk mengumpulkan data.")
else:
    display_df = df_vehicles.copy().reset_index(drop=True)
    display_df.insert(0, "No.", range(1, len(display_df) + 1))
    display_df.columns = [
        "No.",
        "Source",
        "Title",
        "Price",
        "Year",
        "Location",
        "Posted_at",
        "URL",
        "Image_url",
    ]

    st.dataframe(
        display_df,
        width="stretch",
        hide_index=True,
        column_config={
            "No.": st.column_config.NumberColumn("No.", format="%d", width="small"),
            "Source": st.column_config.TextColumn("Source", width="small"),
            "Title": st.column_config.TextColumn("Title", width="large"),
            "Price": st.column_config.NumberColumn("Price", format="%d"),
            "Year": st.column_config.NumberColumn("Year", format="%d", width="small"),
            "Location": st.column_config.TextColumn("Location", width="medium"),
            "Posted_at": st.column_config.TextColumn("Posted_at", width="small"),
            "URL": st.column_config.LinkColumn("URL", display_text="Buka Iklan"),
            "Image_url": st.column_config.ImageColumn("Image_url", width="small"),
        },
    )

# E. EXPORT DATA
st.markdown('<div class="section-title">Export Data</div>', unsafe_allow_html=True)

exp1, exp2 = st.columns(2)
with exp1:
    st.download_button(
        label="Download CSV",
        data=dataframe_to_csv_bytes(df_vehicles),
        file_name="vehicle_scraping_olx.csv",
        mime="text/csv",
        disabled=df_vehicles.empty,
        width="stretch",
    )
with exp2:
    st.download_button(
        label="Download Excel",
        data=dataframe_to_excel_bytes(df_vehicles),
        file_name="vehicle_scraping_olx.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        disabled=df_vehicles.empty,
        width="stretch",
    )
