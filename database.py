"""Modul penyimpanan data kendaraan ke SQLite dan export CSV/Excel."""

import io
import os
import sqlite3
from datetime import datetime
from typing import Dict, List, Tuple

import pandas as pd

DEFAULT_DB_PATH = os.path.join("data", "vehicles.db")

DISPLAY_COLUMNS = [
    "source",
    "title",
    "price",
    "year",
    "location",
    "posted_at",
    "url",
    "image_url",
]


def _ensure_parent_dir(db_path: str) -> None:
    parent = os.path.dirname(db_path)
    if parent:
        os.makedirs(parent, exist_ok=True)


def init_db(db_path: str = DEFAULT_DB_PATH) -> None:
    """Inisialisasi tabel vehicles di database SQLite jika belum ada."""
    _ensure_parent_dir(db_path)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS vehicles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,
                title TEXT,
                price INTEGER,
                year INTEGER,
                location TEXT,
                posted_at TEXT,
                url TEXT NOT NULL UNIQUE,
                image_url TEXT,
                scraped_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_vehicles(
    records: List[Dict], db_path: str = DEFAULT_DB_PATH
) -> Tuple[int, int]:
    """
    Simpan daftar iklan ke SQLite tanpa duplikasi berdasarkan kolom url.

    Mengembalikan tuple (saved_count, duplicate_or_failed_count).
    """
    init_db(db_path)
    if not records:
        return 0, 0

    saved_count = 0
    duplicate_or_failed = 0
    scraped_at = datetime.now().isoformat(timespec="seconds")

    with sqlite3.connect(db_path) as conn:
        cursor = conn.cursor()
        for item in records:
            url = item.get("url")
            if not url:
                duplicate_or_failed += 1
                continue

            try:
                cursor.execute(
                    """
                    INSERT OR IGNORE INTO vehicles (
                        source, title, price, year, location,
                        posted_at, url, image_url, scraped_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        item.get("source") or "OLX",
                        item.get("title"),
                        item.get("price"),
                        item.get("year"),
                        item.get("location"),
                        item.get("posted_at"),
                        url,
                        item.get("image_url"),
                        scraped_at,
                    ),
                )
                if cursor.rowcount == 1:
                    saved_count += 1
                else:
                    duplicate_or_failed += 1
            except sqlite3.Error:
                duplicate_or_failed += 1

        conn.commit()

    return saved_count, duplicate_or_failed


def _normalize_dataframe_types(df: pd.DataFrame) -> pd.DataFrame:
    """Pastikan kolom standar lengkap dan tipe numerik Nullable rapi."""
    if df is None or df.empty:
        return pd.DataFrame(columns=DISPLAY_COLUMNS)

    clean_df = df.copy()
    for col in DISPLAY_COLUMNS:
        if col not in clean_df.columns:
            clean_df[col] = None

    clean_df = clean_df[DISPLAY_COLUMNS].reset_index(drop=True)
    clean_df["price"] = pd.to_numeric(clean_df["price"], errors="coerce").astype("Int64")
    clean_df["year"] = pd.to_numeric(clean_df["year"], errors="coerce").astype("Int64")
    return clean_df


def records_to_dataframe(records: List[Dict]) -> pd.DataFrame:
    """Konversi list dict hasil scraping menjadi DataFrame bertipe standar."""
    if not records:
        return pd.DataFrame(columns=DISPLAY_COLUMNS)
    return _normalize_dataframe_types(pd.DataFrame(records))


def load_vehicles(db_path: str = DEFAULT_DB_PATH) -> pd.DataFrame:
    """Ambil seluruh data kendaraan dari SQLite dalam bentuk DataFrame."""
    init_db(db_path)
    with sqlite3.connect(db_path) as conn:
        df = pd.read_sql_query(
            """
            SELECT source, title, price, year, location, posted_at, url, image_url
            FROM vehicles
            ORDER BY id DESC
            """,
            conn,
        )

    return _normalize_dataframe_types(df)


def prepare_display_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Siapkan DataFrame dengan kolom tampilan/export standar dan nomor urut."""
    return _prepare_export_dataframe(df)


def dataframe_to_csv_bytes(df: pd.DataFrame) -> bytes:
    """Konversi DataFrame hasil scraping yang sudah bersih menjadi bytes CSV."""
    export_df = _prepare_export_dataframe(df)
    return export_df.to_csv(index=False).encode("utf-8-sig")


def dataframe_to_excel_bytes(df: pd.DataFrame) -> bytes:
    """Konversi DataFrame hasil scraping yang sudah bersih menjadi bytes Excel (.xlsx)."""
    export_df = _prepare_export_dataframe(df)
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        export_df.to_excel(writer, index=False, sheet_name="Vehicles")
    return buffer.getvalue()


def _prepare_export_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Siapkan DataFrame dengan kolom standar dan nomor urut."""
    if df is None or df.empty:
        return pd.DataFrame(columns=["No.", "Source", "Title", "Price", "Year", "Location", "Posted_at", "URL", "Image_url"])

    clean_df = _normalize_dataframe_types(df)
    clean_df.insert(0, "No.", range(1, len(clean_df) + 1))
    clean_df.columns = [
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
    return clean_df
