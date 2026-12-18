"""Modul web scraping iklan kendaraan dari OLX Indonesia menggunakan Playwright & BeautifulSoup."""

import json
import os
import random
import re
import subprocess
import sys
import time
from typing import Callable, Dict, List, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.sync_api import Browser, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

BASE_URL = "https://www.olx.co.id"

# Pemetaan lokasi populer agar langsung membuka URL publik tanpa harus mengetik autocomplete
CITY_SLUG_MAP = {
    "surabaya": "surabaya-kota",
    "surabaya kota": "surabaya-kota",
    "bandung": "bandung-kota",
    "bandung kota": "bandung-kota",
    "semarang": "semarang-kota",
    "semarang kota": "semarang-kota",
    "medan": "medan-kota",
    "medan kota": "medan-kota",
    "yogyakarta": "yogyakarta-kota",
    "jogja": "yogyakarta-kota",
    "malang": "malang-kota",
    "makassar": "makassar-kota",
    "denpasar": "denpasar-kota",
    "bekasi": "bekasi-kota",
    "depok": "depok-kota",
    "tangerang": "tangerang-kota",
    "tangerang selatan": "tangerang-selatan-kota",
    "bogor": "bogor-kota",
    "sidoarjo": "sidoarjo-kab",
    "palembang": "palembang-kota",
    "jakarta": "jakarta-dki",
    "jakarta dki": "jakarta-dki",
    "jakarta selatan": "jakarta-selatan",
    "jakarta timur": "jakarta-timur",
    "jakarta barat": "jakarta-barat",
    "jakarta pusat": "jakarta-pusat",
    "jakarta utara": "jakarta-utara",
}

BLOCK_KEYWORDS = (
    "aktivitas yang tidak biasa",
    "akses ditolak",
    "verify you are human",
    "captcha",
    "security check",
)


def _slugify_keyword(keyword: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9\s-]", " ", keyword.strip().lower())
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned


def _polite_delay(min_sec: float = 2.0, max_sec: float = 5.0) -> None:
    """Beri jeda acak 2-5 detik antar permintaan untuk menghormati batas akses server."""
    time.sleep(random.uniform(min_sec, max_sec))


def _is_blocked_page(title: str, html_text: str) -> bool:
    lower_title = (title or "").strip().lower()
    lower_body = (html_text or "").lower()
    if lower_title == "error":
        return True
    return any(kw in lower_body for kw in BLOCK_KEYWORDS)


def _build_search_url(keyword: str, location_slug: Optional[str] = None) -> str:
    kw_slug = _slugify_keyword(keyword)
    prefix = f"/{location_slug}" if location_slug else "/items"
    if kw_slug:
        return f"{BASE_URL}{prefix}/q-{kw_slug}"
    return f"{BASE_URL}{prefix}"


def _extract_item_from_card(card) -> Optional[Dict]:
    """Ekstrak satu kartu iklan OLX secara aman; return None jika elemen inti hilang."""
    try:
        link_el = card.find("a", href=True)
        if not link_el:
            return None
        href = link_el.get("href", "").strip()
        if not href:
            return None
        full_url = urljoin(BASE_URL, href)

        title_el = card.select_one('[data-aut-id="itemTitle"]')
        title = title_el.get_text(" ", strip=True) if title_el else None
        if not title:
            return None

        price_el = card.select_one('[data-aut-id="itemPrice"]')
        price = price_el.get_text(" ", strip=True) if price_el else None

        details_el = card.select_one('[data-aut-id="itemDetails"]')
        year = details_el.get_text(" ", strip=True) if details_el else None

        loc_el = card.select_one('[data-aut-id="item-location"]')
        location = loc_el.get_text(" ", strip=True) if loc_el else None

        posted_at = None
        if loc_el and loc_el.parent:
            for sibling in loc_el.parent.find_all("span", recursive=False):
                if sibling is loc_el or sibling.get("data-aut-id") == "item-location":
                    continue
                text = sibling.get_text(" ", strip=True)
                if text:
                    posted_at = text
                    break

        image_url = None
        fig_el = card.select_one('[data-aut-id="itemImage"]') or card
        for img in fig_el.find_all("img"):
            alt = (img.get("alt") or "").strip().lower()
            src = (img.get("src") or img.get("data-src") or "").strip()
            if not src or alt == "featured" or "statics.olx.co.id" in src:
                continue
            image_url = src
            break

        return {
            "source": "OLX",
            "title": title,
            "price": price,
            "year": year,
            "location": location,
            "posted_at": posted_at,
            "url": full_url,
            "image_url": image_url,
        }
    except Exception:
        return None


def _parse_listings(html: str) -> List[Dict]:
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select('li[data-aut-id^="itemBox"]')
    results: List[Dict] = []
    for card in cards:
        item = _extract_item_from_card(card)
        if item:
            results.append(item)
    return results


def _resolve_location_via_ui(page: Page, location_query: str) -> Optional[str]:
    """
    Jika nama lokasi tidak ada di CITY_SLUG_MAP, cari melalui kotak lokasi OLX
    untuk mendapatkan URL halaman lokasi yang valid.
    """
    try:
        loc_input = page.locator('input[placeholder*="Cari kota"]').first
        if loc_input.count() == 0:
            return None
        loc_input.click()
        loc_input.fill("")
        loc_input.press_sequentially(location_query.strip(), delay=70)
        page.wait_for_timeout(2200)
        options = page.locator('[data-aut-id="locationItem"]')
        if options.count() == 0:
            return None
        options.first.click()
        page.wait_for_timeout(3000)
        return page.url
    except Exception:
        return None


def _run_olx_scrape(
    keyword: str,
    location: str = "",
    max_items: int = 20,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> Dict:
    """Jalankan scraping OLX secara sinkron di dalam thread Playwright."""
    def log(msg: str) -> None:
        if progress_callback:
            progress_callback(msg)

    keyword_clean = (keyword or "").strip()
    location_clean = (location or "").strip()
    if not keyword_clean:
        return {
            "items": [],
            "status": "error",
            "message": "Kata kunci kendaraan wajib diisi.",
            "warnings": [],
        }

    max_items = max(1, int(max_items))
    loc_key = location_clean.lower()
    loc_slug = CITY_SLUG_MAP.get(loc_key) if loc_key else None
    target_url = _build_search_url(keyword_clean, loc_slug)

    warnings: List[str] = []
    browser: Optional[Browser] = None

    try:
        with sync_playwright() as p:
            # Menggunakan Chromium normal (headed) karena mode headless-shell sering ditolak sistem proteksi situs.
            browser = p.chromium.launch(headless=False)
            context = browser.new_context(
                locale="id-ID",
                viewport={"width": 1280, "height": 800},
            )
            page = context.new_page()

            log(f"Membuka halaman pencarian OLX: {target_url}")
            resp = page.goto(target_url, wait_until="domcontentloaded", timeout=35000)
            _polite_delay(2.5, 4.0)

            # Jika user memasukkan lokasi custom yang belum ada di CITY_SLUG_MAP,
            # cari URL lokasinya lewat dropdown lokasi lalu muat ulang secara normal.
            if location_clean and not loc_slug:
                log(f"Mencari wilayah '{location_clean}' pada filter lokasi OLX...")
                resolved_url = _resolve_location_via_ui(page, location_clean)
                if resolved_url and resolved_url != target_url:
                    _polite_delay(2.0, 4.0)
                    log(f"Memuat halaman wilayah: {resolved_url}")
                    resp = page.goto(resolved_url, wait_until="domcontentloaded", timeout=35000)
                    _polite_delay(2.5, 4.0)
                else:
                    warnings.append(
                        f"Lokasi '{location_clean}' tidak ditemukan di daftar wilayah OLX; menampilkan hasil seluruh Indonesia."
                    )

            status_code = resp.status if resp else None
            page_title = page.title()
            html = page.content()
            plain_text = BeautifulSoup(html, "html.parser").get_text(" ", strip=True)

            if (status_code and status_code >= 400) or _is_blocked_page(page_title, plain_text):
                return {
                    "items": [],
                    "status": "blocked",
                    "message": (
                        "Akses ke halaman OLX dibatasi oleh sistem keamanan situs "
                        "(halaman Error/verifikasi). Proses dihentikan untuk menghormati proteksi situs."
                    ),
                    "warnings": warnings,
                }

            # Tangani pagination tombol "muat lainnya" jika user meminta lebih banyak data
            pagination_blocked = False
            attempts = 0
            max_attempts = max(0, (max_items - 1) // 20)

            while attempts < max_attempts:
                current_count = page.locator('li[data-aut-id^="itemBox"]').count()
                if current_count >= max_items:
                    break

                load_more_btn = page.locator('[data-aut-id="btnLoadMore"]')
                if load_more_btn.count() == 0:
                    break

                attempts += 1
                log(f"Mencoba memuat halaman berikutnya (percobaan {attempts})...")
                try:
                    load_more_btn.first.scroll_into_view_if_needed()
                    _polite_delay(2.0, 4.5)
                    load_more_btn.first.click()

                    increased = False
                    for _ in range(12):
                        page.wait_for_timeout(500)
                        new_count = page.locator('li[data-aut-id^="itemBox"]').count()
                        if new_count > current_count:
                            increased = True
                            break

                    if not increased:
                        pagination_blocked = True
                        break
                except PlaywrightTimeoutError:
                    pagination_blocked = True
                    break

            if pagination_blocked:
                warnings.append(
                    "Pagination tambahan ('muat lainnya') menggunakan endpoint /api/ OLX yang dibatasi "
                    "(HTTP 403 / robots.txt), sehingga data yang diambil berasal dari halaman utama hasil pencarian."
                )

            final_html = page.content()
            parsed_items = _parse_listings(final_html)

            if len(parsed_items) > max_items:
                parsed_items = parsed_items[:max_items]

            if not parsed_items:
                return {
                    "items": [],
                    "status": "empty",
                    "message": (
                        f"Tidak ditemukan iklan untuk kata kunci '{keyword_clean}'"
                        + (f" di '{location_clean}'." if location_clean else ".")
                    ),
                    "warnings": warnings,
                }

            log(f"Berhasil membaca {len(parsed_items)} iklan dari halaman OLX.")
            return {
                "items": parsed_items,
                "status": "ok",
                "message": f"Berhasil mengambil {len(parsed_items)} iklan dari OLX.",
                "warnings": warnings,
            }

    except PlaywrightTimeoutError:
        return {
            "items": [],
            "status": "error",
            "message": "Waktu tunggu memuat halaman OLX habis (timeout). Periksa koneksi internet Anda.",
            "warnings": warnings,
        }
    except Exception as exc:
        return {
            "items": [],
            "status": "error",
            "message": f"Terjadi kendala saat scraping OLX ({type(exc).__name__}): {exc}",
            "warnings": warnings,
        }
    finally:
        if browser is not None:
            try:
                browser.close()
            except Exception:
                pass


def scrape_olx(
    keyword: str,
    location: str = "",
    max_items: int = 20,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> Dict:
    """
    Jalankan scraping OLX pada proses Python terpisah agar aman dari konflik event loop
    Tornado/Streamlit di Windows dan agar progress_callback berjalan di thread utama UI.
    """
    payload = json.dumps(
        {
            "keyword": keyword,
            "location": location,
            "max_items": int(max_items),
        }
    )

    try:
        proc = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write(payload)
        proc.stdin.close()

        result_data: Optional[Dict] = None
        for raw_line in proc.stdout:
            line = raw_line.rstrip("\r\n")
            if line.startswith("PROGRESS:"):
                if progress_callback:
                    progress_callback(line[len("PROGRESS:"):].strip())
            elif line.startswith("RESULT_JSON:"):
                result_data = json.loads(line[len("RESULT_JSON:"):])

        stderr_output = proc.stderr.read().strip() if proc.stderr else ""
        proc.wait(timeout=15)

        if result_data is not None:
            return result_data

        return {
            "items": [],
            "status": "error",
            "message": f"Proses scraping berhenti tanpa hasil. {stderr_output}".strip(),
            "warnings": [],
        }
    except Exception as exc:
        return {
            "items": [],
            "status": "error",
            "message": f"Gagal menjalankan proses scraping ({type(exc).__name__}): {exc}",
            "warnings": [],
        }


if __name__ == "__main__":
    if "--worker" in sys.argv:
        raw_input_data = sys.stdin.read()
        params = json.loads(raw_input_data) if raw_input_data.strip() else {}
        res = _run_olx_scrape(
            keyword=params.get("keyword", ""),
            location=params.get("location", ""),
            max_items=int(params.get("max_items", 20)),
            progress_callback=lambda msg: print(f"PROGRESS:{msg}", flush=True),
        )
        print("RESULT_JSON:" + json.dumps(res, ensure_ascii=False), flush=True)
