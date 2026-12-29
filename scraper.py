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

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from bs4 import BeautifulSoup
from playwright.sync_api import Browser, Page, TimeoutError as PlaywrightTimeoutError, sync_playwright

from processor import clean_text, matches_filters, normalize_url

BASE_URL = "https://www.olx.co.id"
OLX_AD_ID_PATTERN = re.compile(r"-iid-(\d+)(?:$|[/?#])")
NATIONWIDE_ALIASES = {"", "indonesia", "semua", "semua indonesia", "seluruh indonesia"}

JAKARTA_SUB_SLUGS = (
    "jakarta-selatan",
    "jakarta-timur",
    "jakarta-barat",
    "jakarta-pusat",
    "jakarta-utara",
)

MAJOR_CITY_SLUGS = (
    "jakarta-dki",
    "surabaya-kota",
    "bandung-kota",
    "medan-kota",
    "semarang-kota",
    "yogyakarta-kota",
    "bekasi-kota",
    "tangerang-kota",
    "denpasar-kota",
    "makassar-kota",
)

PUBLIC_SORT_PARAMS = (
    "?sorting=desc-creation",
    "?sorting=asc-price",
    "?sorting=desc-price",
)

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

LOCATION_ALIASES = {
    "jogja": ("jogja", "yogyakarta"),
    "yogyakarta": ("yogyakarta", "jogja"),
}

ADMIN_STOPWORDS = {"kota", "kab", "kabupaten", "dki", "di"}


def matches_location(item_location: Optional[str], requested_location: str) -> bool:
    """
    Verifikasi apakah lokasi iklan sesuai dengan filter lokasi yang diminta user.
    Jika filter lokasi kosong, semua iklan dianggap sesuai.
    """
    req_clean = (requested_location or "").strip().lower()
    if not req_clean:
        return True

    if not item_location:
        return False

    item_lower = item_location.strip().lower()
    if req_clean in LOCATION_ALIASES:
        return any(alias in item_lower for alias in LOCATION_ALIASES[req_clean])

    tokens = [
        tok for tok in re.split(r"[\s,./-]+", req_clean)
        if tok and tok not in ADMIN_STOPWORDS
    ]
    if not tokens:
        return req_clean in item_lower

    return all(tok in item_lower for tok in tokens)


def _extract_olx_ad_id(url: str) -> str:
    """Ekstrak ID iklan unik OLX jika tersedia, fallback ke URL yang dinormalisasi."""
    match = OLX_AD_ID_PATTERN.search(url or "")
    return match.group(1) if match else (url or "")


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


def _parse_listings_with_stats(
    html: str,
    limit: Optional[int] = None,
    location_filter: str = "",
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    seen_keys: Optional[set] = None,
) -> tuple[List[Dict], int]:
    """
    Parse kartu iklan dari HTML OLX dengan validasi, filter lokasi, filter harga/tahun,
    dan deduplikasi berdasarkan URL/ID iklan. Langsung berhenti saat mencapai limit.
    """
    if limit is not None and limit <= 0:
        return [], 0

    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select('li[data-aut-id^="itemBox"]')
    results: List[Dict] = []
    local_seen = seen_keys if seen_keys is not None else set()
    filtered_out = 0

    for card in cards:
        item = _extract_item_from_card(card)
        if not item:
            filtered_out += 1
            continue

        norm_url = normalize_url(item.get("url"))
        clean_title = clean_text(item.get("title"))
        if not norm_url or not clean_title:
            filtered_out += 1
            continue

        dedup_key = _extract_olx_ad_id(norm_url)
        if norm_url in local_seen or dedup_key in local_seen:
            continue

        if location_filter and not matches_location(item.get("location"), location_filter):
            filtered_out += 1
            continue

        if not matches_filters(
            item,
            min_price=min_price,
            max_price=max_price,
            min_year=min_year,
            max_year=max_year,
        ):
            filtered_out += 1
            continue

        item["url"] = norm_url
        item["title"] = clean_title
        local_seen.add(norm_url)
        local_seen.add(dedup_key)
        results.append(item)

        if limit is not None and len(results) >= limit:
            break

    capped = results[:limit] if limit is not None else results
    return capped, filtered_out


def _parse_listings(
    html: str,
    limit: Optional[int] = None,
    location_filter: str = "",
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
) -> List[Dict]:
    """Parse daftar kartu iklan valid & unik dari HTML OLX sampai batas limit."""
    results, _ = _parse_listings_with_stats(
        html,
        limit=limit,
        location_filter=location_filter,
        min_price=min_price,
        max_price=max_price,
        min_year=min_year,
        max_year=max_year,
    )
    return results


def _build_extra_public_urls(
    base_search_url: str,
    keyword_clean: str,
    loc_key: str,
    active_loc_filter: str,
) -> List[str]:
    """
    Bangun daftar URL publik tambahan (pengurutan & sub-wilayah yang diizinkan robots.txt)
    untuk mengumpulkan 50-100 data unik saat tombol 'muat lainnya' (/api/) dibatasi server.
    """
    clean_base = base_search_url.split("?")[0].rstrip("/")
    extra_urls: List[str] = [f"{clean_base}{q}" for q in PUBLIC_SORT_PARAMS]

    if loc_key in ("jakarta", "jakarta dki"):
        for sub_slug in JAKARTA_SUB_SLUGS:
            extra_urls.append(_build_search_url(keyword_clean, sub_slug))
        for sub_slug in JAKARTA_SUB_SLUGS:
            sub_base = _build_search_url(keyword_clean, sub_slug)
            extra_urls.append(f"{sub_base}?sorting=asc-price")
            extra_urls.append(f"{sub_base}?sorting=desc-price")
    elif not active_loc_filter:
        for city_slug in MAJOR_CITY_SLUGS:
            extra_urls.append(_build_search_url(keyword_clean, city_slug))

    return extra_urls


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
    max_items: int = 50,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> Dict:
    """Jalankan scraping OLX secara sinkron di dalam proses Playwright."""
    def log(msg: str) -> None:
        if progress_callback:
            progress_callback(msg)

    keyword_clean = (keyword or "").strip()
    location_clean = (location or "").strip()
    if not keyword_clean:
        return {
            "items": [],
            "filtered_out": 0,
            "location_applied": False,
            "status": "error",
            "message": "Kata kunci produk wajib diisi.",
            "warnings": [],
        }

    max_items = max(1, int(max_items))
    loc_key = location_clean.lower()
    is_nationwide = loc_key in NATIONWIDE_ALIASES
    loc_slug = None if is_nationwide else CITY_SLUG_MAP.get(loc_key)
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
            resolved_ok = False
            if not is_nationwide and not loc_slug:
                log(f"Mencari wilayah '{location_clean}' pada filter lokasi OLX...")
                resolved_url = _resolve_location_via_ui(page, location_clean)
                if resolved_url and resolved_url != target_url:
                    _polite_delay(2.0, 4.0)
                    log(f"Memuat halaman wilayah: {resolved_url}")
                    resp = page.goto(resolved_url, wait_until="domcontentloaded", timeout=35000)
                    _polite_delay(2.5, 4.0)
                    resolved_ok = True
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
                    "filtered_out": 0,
                    "location_applied": False,
                    "status": "blocked",
                    "message": (
                        "Akses ke halaman OLX dibatasi oleh sistem keamanan situs "
                        "(halaman Error/verifikasi). Proses dihentikan untuk menghormati proteksi situs."
                    ),
                    "warnings": warnings,
                }

            active_loc_filter = "" if is_nationwide else (location_clean if (loc_slug or resolved_ok) else "")
            resolved_base_url = page.url

            seen_keys = set()
            collected_items: List[Dict] = []
            total_filtered_out = 0

            # Ambil batch awal dari halaman utama
            initial_items, initial_filtered = _parse_listings_with_stats(
                html,
                limit=max_items,
                location_filter=active_loc_filter,
                min_price=min_price,
                max_price=max_price,
                min_year=min_year,
                max_year=max_year,
                seen_keys=seen_keys,
            )
            collected_items.extend(initial_items)
            total_filtered_out += initial_filtered

            # 1) Coba scroll & klik tombol "muat lainnya" terlebih dahulu sampai target tercapai atau habis
            pagination_blocked = False
            attempts = 0
            max_load_more_attempts = max(1, (max_items // 15) + 2)

            while len(collected_items) < max_items and attempts < max_load_more_attempts:
                current_count = page.locator('li[data-aut-id^="itemBox"]').count()
                load_more_btn = page.locator('[data-aut-id="btnLoadMore"]')
                if load_more_btn.count() == 0:
                    break

                attempts += 1
                log(
                    f"Memuat data tambahan (halaman {attempts + 1}, terkumpul {len(collected_items)}/{max_items})..."
                )
                try:
                    load_more_btn.first.scroll_into_view_if_needed()
                    _polite_delay(2.0, 4.0)
                    load_more_btn.first.click()

                    increased = False
                    for _ in range(8):
                        page.wait_for_timeout(500)
                        new_count = page.locator('li[data-aut-id^="itemBox"]').count()
                        if new_count > current_count:
                            increased = True
                            break

                    if not increased:
                        pagination_blocked = True
                        break

                    remaining = max_items - len(collected_items)
                    more_items, more_filtered = _parse_listings_with_stats(
                        page.content(),
                        limit=remaining,
                        location_filter=active_loc_filter,
                        min_price=min_price,
                        max_price=max_price,
                        min_year=min_year,
                        max_year=max_year,
                        seen_keys=seen_keys,
                    )
                    collected_items.extend(more_items)
                    total_filtered_out += more_filtered
                except PlaywrightTimeoutError:
                    pagination_blocked = True
                    break

            # 2) Jika tombol "muat lainnya" dibatasi /api/ (403) atau target belum tercapai,
            # kunjungi halaman publik variasi pengurutan & sub-wilayah yang diizinkan robots.txt.
            if len(collected_items) < max_items:
                extra_urls = _build_extra_public_urls(
                    base_search_url=resolved_base_url,
                    keyword_clean=keyword_clean,
                    loc_key=loc_key,
                    active_loc_filter=active_loc_filter,
                )
                for idx, extra_url in enumerate(extra_urls, start=1):
                    if len(collected_items) >= max_items:
                        break

                    log(
                        f"Mengambil variasi halaman publik {idx}/{len(extra_urls)} "
                        f"(terkumpul {len(collected_items)}/{max_items})..."
                    )
                    _polite_delay(2.0, 3.5)
                    try:
                        extra_resp = page.goto(extra_url, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(800)
                        extra_status = extra_resp.status if extra_resp else None
                        extra_html = page.content()
                        extra_title = page.title()
                        extra_text = BeautifulSoup(extra_html, "html.parser").get_text(" ", strip=True)
                        if (extra_status and extra_status >= 400) or _is_blocked_page(extra_title, extra_text):
                            continue

                        remaining = max_items - len(collected_items)
                        new_items, new_filtered = _parse_listings_with_stats(
                            extra_html,
                            limit=remaining,
                            location_filter=active_loc_filter,
                            min_price=min_price,
                            max_price=max_price,
                            min_year=min_year,
                            max_year=max_year,
                            seen_keys=seen_keys,
                        )
                        collected_items.extend(new_items)
                        total_filtered_out += new_filtered
                    except PlaywrightTimeoutError:
                        continue

            # Pengaman akhir agar jumlah item tidak pernah melebihi max_items
            parsed_items = collected_items[:max_items]

            if pagination_blocked and len(parsed_items) < max_items:
                warnings.append(
                    f"Tombol 'muat lainnya' OLX memanggil endpoint /api/ yang dibatasi (HTTP 403 / robots.txt), "
                    f"sehingga scraper melengkapinya lewat halaman pengurutan & wilayah publik yang diizinkan. "
                    f"Berhasil mengumpulkan {len(parsed_items)} data unik sesuai filter."
                )

            if any(v is not None for v in (min_price, max_price, min_year, max_year)):
                warnings.append(
                    "Filter harga dan tahun diterapkan setelah data diambil (karena parameter filter_* pada URL OLX "
                    "dilarang oleh robots.txt)."
                )

            if not parsed_items:
                return {
                    "items": [],
                    "filtered_out": total_filtered_out,
                    "location_applied": bool(active_loc_filter),
                    "status": "empty",
                    "message": (
                        f"Tidak ditemukan iklan yang sesuai untuk '{keyword_clean}'"
                        + (f" di '{location_clean}'." if active_loc_filter else ".")
                    ),
                    "warnings": warnings,
                }

            log(f"Berhasil membaca {len(parsed_items)} iklan valid & unik dari halaman OLX.")
            return {
                "items": parsed_items,
                "filtered_out": total_filtered_out,
                "location_applied": bool(active_loc_filter),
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
    max_items: int = 50,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> Dict:
    """
    Jalankan scraping OLX pada proses Python terpisah agar aman dari konflik event loop
    Tornado/Streamlit di Windows dan agar progress_callback berjalan di thread utama UI.
    """
    safe_max_items = max(1, int(max_items))
    payload = json.dumps(
        {
            "keyword": keyword,
            "location": location,
            "max_items": safe_max_items,
            "min_price": min_price,
            "max_price": max_price,
            "min_year": min_year,
            "max_year": max_year,
        }
    )

    try:
        worker_env = os.environ.copy()
        worker_env["PYTHONIOENCODING"] = "utf-8"
        worker_env["PYTHONUTF8"] = "1"

        proc = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), "--worker"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=worker_env,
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
            if isinstance(result_data.get("items"), list):
                result_data["items"] = result_data["items"][:safe_max_items]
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
        worker_max_items = max(1, int(params.get("max_items", 50)))
        res = _run_olx_scrape(
            keyword=params.get("keyword", ""),
            location=params.get("location", ""),
            max_items=worker_max_items,
            min_price=params.get("min_price"),
            max_price=params.get("max_price"),
            min_year=params.get("min_year"),
            max_year=params.get("max_year"),
            progress_callback=lambda msg: print(f"PROGRESS:{msg}", flush=True),
        )
        if isinstance(res.get("items"), list):
            res["items"] = res["items"][:worker_max_items]
        print("RESULT_JSON:" + json.dumps(res, ensure_ascii=True), flush=True)
