"""Dashboard utama Vehicle Scraper menggunakan Streamlit (satu halaman)."""

import streamlit as st

from database import (
    dataframe_to_csv_bytes,
    dataframe_to_excel_bytes,
    init_db,
    load_vehicles,
    prepare_display_dataframe,
    records_to_dataframe,
    save_vehicles,
)
from fb_scraper import scrape_facebook_marketplace
from processor import clean_and_deduplicate
from scraper import matches_location, scrape_olx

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

# Simpan ringkasan dan hasil pencarian aktif di session state
if "last_summary" not in st.session_state:
    st.session_state["last_summary"] = {
        "found": 0,
        "saved": 0,
        "skipped": 0,
    }
if "active_results" not in st.session_state:
    st.session_state["active_results"] = []
if "active_query" not in st.session_state:
    st.session_state["active_query"] = None


def _render_vehicles_table(df) -> None:
    """Tampilkan tabel hasil scraping dengan kolom standar dan preview gambar."""
    display_df = prepare_display_dataframe(df)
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
    col1, col2, col3, col4 = st.columns([1.2, 2.1, 1.8, 1.2])

    with col1:
        source_choice = st.selectbox(
            "Sumber Data",
            options=["olx", "fb"],
            format_func=lambda s: "OLX" if s == "olx" else "Facebook Marketplace (Kerangka)",
            index=0,
        )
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
            value=50,
            step=5,
        )

    submitted = st.form_submit_button(
        "Mulai Scraping",
        type="primary",
        width="stretch",
    )

if submitted:
    req_keyword = keyword.strip()
    req_location = location.strip()
    req_limit = int(max_items)

    if not req_keyword:
        st.warning("Mohon masukkan kata kunci kendaraan terlebih dahulu (contoh: Honda Vario).")
    else:
        status_box = st.empty()
        source_label = "OLX" if source_choice == "olx" else "Facebook Marketplace"
        with st.spinner(f"Sedang mengambil data dari {source_label}..."):
            if source_choice == "olx":
                result = scrape_olx(
                    keyword=req_keyword,
                    location=req_location,
                    max_items=req_limit,
                    progress_callback=lambda msg: status_box.info(msg),
                )
            else:
                result = scrape_facebook_marketplace(
                    keyword=req_keyword,
                    location=req_location,
                    max_items=req_limit,
                    progress_callback=lambda msg: status_box.info(msg),
                )

        status_box.empty()
        raw_items = result.get("items", [])

        cleaned_items, clean_skipped = clean_and_deduplicate(raw_items)

        # Verifikasi ulang filter lokasi & batas maksimal pada hasil akhir aktif
        loc_mismatch_count = 0
        if req_location and result.get("location_applied", False):
            location_valid_items = [
                item for item in cleaned_items
                if matches_location(item.get("location"), req_location)
            ]
            loc_mismatch_count = len(cleaned_items) - len(location_valid_items)
            cleaned_items = location_valid_items

        cleaned_items = cleaned_items[:req_limit]
        found_count = len(cleaned_items)

        saved_count, db_skipped = save_vehicles(cleaned_items)
        scrape_filtered_out = int(result.get("filtered_out", 0))
        total_skipped = (
            clean_skipped
            + db_skipped
            + scrape_filtered_out
            + loc_mismatch_count
        )

        st.session_state["active_results"] = cleaned_items
        st.session_state["active_query"] = {
            "source": source_label,
            "keyword": req_keyword,
            "location": req_location if req_location else "Semua Indonesia",
            "limit": req_limit,
        }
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
active_df = records_to_dataframe(st.session_state["active_results"])
history_df = load_vehicles()

st.markdown('<div class="section-title">Tabel Hasil Scraping</div>', unsafe_allow_html=True)

tab_active, tab_history = st.tabs([
    f"Hasil Pencarian Terbaru ({len(active_df)})",
    f"Riwayat Semua Data ({len(history_df)})",
])

with tab_active:
    active_query = st.session_state.get("active_query")
    if active_query:
        st.caption(
            f"Sumber: **{active_query.get('source', 'OLX')}** | Kata kunci: **{active_query['keyword']}** "
            f"| Lokasi: **{active_query['location']}** | Maksimal: **{active_query['limit']}**"
        )
    if active_df.empty:
        st.info("Belum ada data pada sesi pencarian ini. Isi form di atas lalu klik 'Mulai Scraping'.")
    else:
        _render_vehicles_table(active_df)

with tab_history:
    st.caption(
        f"Seluruh akumulasi data permanen di SQLite ({len(history_df)} data unik dari semua pencarian)."
    )
    if history_df.empty:
        st.info("Database riwayat masih kosong.")
    else:
        _render_vehicles_table(history_df)

# E. EXPORT DATA
st.markdown('<div class="section-title">Export Data (Hasil Pencarian Terbaru)</div>', unsafe_allow_html=True)

exp1, exp2 = st.columns(2)
with exp1:
    st.download_button(
        label="Download CSV",
        data=dataframe_to_csv_bytes(active_df),
        file_name="vehicle_scraping_olx.csv",
        mime="text/csv",
        disabled=active_df.empty,
        width="stretch",
    )
with exp2:
    st.download_button(
        label="Download Excel",
        data=dataframe_to_excel_bytes(active_df),
        file_name="vehicle_scraping_olx.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        disabled=active_df.empty,
        width="stretch",
    )
