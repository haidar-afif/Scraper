"""Modul pembersihan dan normalisasi data hasil scraping menggunakan Pandas."""

import re
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

YEAR_PATTERN = re.compile(r"\b(19[7-9]\d|20[0-2]\d)\b")
URL_CLEAN_PATTERN = re.compile(r"[?#].*$")


def clean_price(raw_price: Any) -> Optional[int]:
    """
    Ubah teks harga menjadi angka bersih (int) tanpa simbol Rp dan tanda titik.
    Mengembalikan None jika harga tidak tersedia atau tidak valid.
    """
    if raw_price is None or (isinstance(raw_price, float) and pd.isna(raw_price)):
        return None

    if isinstance(raw_price, int):
        return raw_price if raw_price > 0 else None

    text = str(raw_price).strip()
    if not text:
        return None

    digits = re.sub(r"[^\d]", "", text)
    if not digits:
        return None

    try:
        value = int(digits)
        return value if value > 0 else None
    except ValueError:
        return None


def extract_year(raw_year: Any, fallback_text: Optional[str] = None) -> Optional[int]:
    """
    Ekstrak tahun kendaraan (1970-2029) dari field year atau judul/deskripsi iklan.
    Mengembalikan None jika tidak ditemukan.
    """
    for candidate in (raw_year, fallback_text):
        if candidate is None or (isinstance(candidate, float) and pd.isna(candidate)):
            continue
        match = YEAR_PATTERN.search(str(candidate))
        if match:
            year_val = int(match.group(1))
            if 1970 <= year_val <= 2027:
                return year_val
    return None


def clean_text(value: Any) -> Optional[str]:
    """Rapikan teks dengan menghapus spasi berlebih; kembalikan None jika kosong."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    cleaned = re.sub(r"\s+", " ", str(value)).strip()
    return cleaned if cleaned else None


def normalize_url(raw_url: Any) -> Optional[str]:
    """Normalisasi URL iklan agar konsisten untuk deteksi duplikasi."""
    url = clean_text(raw_url)
    if not url:
        return None
    if url.startswith("/"):
        url = f"https://www.olx.co.id{url}"
    # Hilangkan query string tracking agar iklan sama tidak dianggap berbeda
    url = URL_CLEAN_PATTERN.sub("", url).rstrip("/")
    if not url.startswith("http"):
        return None
    return url


def clean_and_deduplicate(raw_records: List[Dict]) -> Tuple[List[Dict], int]:
    """
    Bersihkan data hasil scraping dan hapus duplikat/data tidak valid dalam batch.

    Mengembalikan tuple (cleaned_records, invalid_or_duplicate_count).
    """
    if not raw_records:
        return [], 0

    df = pd.DataFrame(raw_records)
    total_input = len(df)

    for col in ("source", "title", "price", "year", "location", "posted_at", "url", "image_url"):
        if col not in df.columns:
            df[col] = None

    df["source"] = df["source"].apply(lambda v: clean_text(v) or "OLX")
    df["title"] = df["title"].apply(clean_text)
    df["price"] = df["price"].apply(clean_price)
    df["year"] = df.apply(
        lambda row: extract_year(row.get("year"), row.get("title")), axis=1
    )
    df["location"] = df["location"].apply(clean_text)
    df["posted_at"] = df["posted_at"].apply(clean_text)
    df["url"] = df["url"].apply(normalize_url)
    df["image_url"] = df["image_url"].apply(clean_text)

    # Buang baris yang tidak punya URL atau judul
    valid_df = df.dropna(subset=["url", "title"]).copy()

    # Hilangkan duplikasi URL dalam satu batch scraping
    valid_df = valid_df.drop_duplicates(subset=["url"], keep="first")

    cleaned_records: List[Dict] = []
    for record in valid_df.to_dict(orient="records"):
        # Pastikan nilai NaN dari Pandas dikonversi ke None agar kompatibel dengan SQLite
        normalized_record = {
            k: (None if pd.isna(v) else v) for k, v in record.items()
        }
        if normalized_record.get("price") is not None:
            normalized_record["price"] = int(normalized_record["price"])
        if normalized_record.get("year") is not None:
            normalized_record["year"] = int(normalized_record["year"])
        cleaned_records.append(normalized_record)

    skipped_count = total_input - len(cleaned_records)
    return cleaned_records, skipped_count


def matches_filters(
    item: Dict[str, Any],
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
) -> bool:
    """
    Periksa apakah satu iklan memenuhi filter opsional rentang harga dan tahun.
    Bekerja baik pada data mentah maupun data yang sudah dibersihkan.
    """
    if min_price is not None or max_price is not None:
        price_val = clean_price(item.get("price"))
        if price_val is None:
            return False
        if min_price is not None and price_val < min_price:
            return False
        if max_price is not None and price_val > max_price:
            return False

    if min_year is not None or max_year is not None:
        year_val = extract_year(item.get("year"), item.get("title"))
        if year_val is None:
            return False
        if min_year is not None and year_val < min_year:
            return False
        if max_year is not None and year_val > max_year:
            return False

    return True


def filter_records(
    records: List[Dict],
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
) -> Tuple[List[Dict], int]:
    """
    Saring daftar iklan sesuai filter opsional harga & tahun.
    Mengembalikan (filtered_records, filtered_out_count).
    """
    if not records:
        return [], 0

    if all(v is None for v in (min_price, max_price, min_year, max_year)):
        return records, 0

    matched = [
        item for item in records
        if matches_filters(
            item,
            min_price=min_price,
            max_price=max_price,
            min_year=min_year,
            max_year=max_year,
        )
    ]
    return matched, len(records) - len(matched)
