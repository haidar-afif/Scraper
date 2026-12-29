"""
Kerangka modul terpisah untuk sumber data Facebook Marketplace (opsional/eksperimental).

Catatan Teknis:
- Facebook Marketplace mewajibkan login aktif dan menerapkan proteksi anti-bot ketat
  (checkpoint akun, deteksi otomasi, dan pembatasan scroll berulang).
- Pendekatan paling realistis adalah Playwright dengan persistent browser profile
  (`launch_persistent_context`) agar sesi login pengguna tersimpan secara lokal tanpa
  menyimpan password di kode, serta tetap berhenti otomatis saat login/CAPTCHA diminta.
"""

import json
import os
import random
import re
import subprocess
import sys
import time
from typing import Callable, Dict, List, Optional
from urllib.parse import quote_plus, urljoin

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from bs4 import BeautifulSoup
from playwright.sync_api import BrowserContext, TimeoutError as PlaywrightTimeoutError, sync_playwright

from processor import clean_price, clean_text, extract_year, matches_filters

FB_BASE_URL = "https://www.facebook.com"
FB_PROFILE_DIR = os.path.join("data", "fb_browser_profile")
FB_ITEM_ID_PATTERN = re.compile(r"/marketplace/item/(\d+)")

AUTH_OR_SECURITY_MARKERS = (
    "log in to facebook",
    "masuk ke facebook",
    "you must log in",
    "anda harus masuk",
    "checkpoint",
    "security check",
    "verify you are human",
)


def _polite_delay(min_sec: float = 2.5, max_sec: float = 5.0) -> None:
    time.sleep(random.uniform(min_sec, max_sec))


def _normalize_fb_item_url(raw_href: str) -> Optional[str]:
    if not raw_href:
        return None
    match = FB_ITEM_ID_PATTERN.search(raw_href)
    if match:
        return f"{FB_BASE_URL}/marketplace/item/{match.group(1)}"
    full = urljoin(FB_BASE_URL, raw_href).split("?")[0].split("#")[0].rstrip("/")
    return full if "/marketplace/item/" in full else None


def _is_login_or_blocked(current_url: str, html_text: str, soup: Optional[BeautifulSoup] = None) -> bool:
    lower_url = (current_url or "").lower()
    lower_body = (html_text or "").lower()
    if "/login" in lower_url or "checkpoint" in lower_url:
        return True
    if any(marker in lower_body for marker in AUTH_OR_SECURITY_MARKERS):
        return True
    if soup is not None:
        has_login_form = bool(soup.select('input[name="email"], input[name="pass"]'))
        has_items = bool(soup.select('a[href*="/marketplace/item/"]'))
        if has_login_form and not has_items:
            return True
    return False


def _parse_fb_listings(
    html: str,
    limit: int,
    location_filter: str = "",
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
) -> tuple[List[Dict], int]:
    """Ekstrak kartu iklan Facebook Marketplace secara aman beserta deduplikasi ID/URL."""
    soup = BeautifulSoup(html, "html.parser")
    links = soup.select('a[href*="/marketplace/item/"]')

    results: List[Dict] = []
    seen_urls = set()
    filtered_out = 0
    loc_tokens = [
        tok for tok in re.split(r"[\s,./-]+", (location_filter or "").strip().lower())
        if tok and tok not in {"indonesia", "semua", "kota", "kab"}
    ]

    for link in links:
        norm_url = _normalize_fb_item_url(link.get("href", ""))
        if not norm_url or norm_url in seen_urls:
            continue

        texts = [clean_text(t) for t in link.stripped_strings]
        texts = [t for t in texts if t]
        if not texts:
            filtered_out += 1
            continue

        price_text = next((t for t in texts if "rp" in t.lower() or re.match(r"^[\d.,]+$", t)), None)
        title = next((t for t in texts if t != price_text), None)
        item_location = texts[-1] if len(texts) >= 3 else (location_filter or None)

        if not title:
            filtered_out += 1
            continue

        if loc_tokens and item_location:
            loc_lower = item_location.lower()
            if not all(tok in loc_lower for tok in loc_tokens):
                filtered_out += 1
                continue

        img = link.find("img")
        image_url = clean_text(img.get("src") if img else None)

        candidate = {
            "source": "Facebook Marketplace",
            "title": title,
            "price": clean_price(price_text) if price_text else None,
            "year": extract_year(None, title),
            "location": item_location,
            "posted_at": None,
            "url": norm_url,
            "image_url": image_url,
        }

        if not matches_filters(
            candidate,
            min_price=min_price,
            max_price=max_price,
            min_year=min_year,
            max_year=max_year,
        ):
            filtered_out += 1
            continue

        seen_urls.add(norm_url)
        results.append(candidate)
        if len(results) >= limit:
            break

    return results[:limit], filtered_out


def _run_fb_scrape(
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
    Kerangka scraping Facebook Marketplace menggunakan persistent browser session Playwright.
    Tidak melakukan bypass login/CAPTCHA: langsung berhenti jika sesi login belum tersedia.
    """
    def log(msg: str) -> None:
        if progress_callback:
            progress_callback(msg)

    keyword_clean = (keyword or "").strip()
    location_clean = (location or "").strip()
    max_items = max(1, int(max_items))

    if not keyword_clean:
        return {
            "items": [],
            "filtered_out": 0,
            "location_applied": False,
            "status": "error",
            "message": "Kata kunci produk wajib diisi.",
            "warnings": [],
        }

    os.makedirs(FB_PROFILE_DIR, exist_ok=True)
    search_query = f"{keyword_clean} {location_clean}".strip()
    target_url = f"{FB_BASE_URL}/marketplace/search/?query={quote_plus(search_query)}"
    if min_price is not None:
        target_url += f"&minPrice={int(min_price)}"
    if max_price is not None:
        target_url += f"&maxPrice={int(max_price)}"

    context: Optional[BrowserContext] = None
    warnings: List[str] = []

    try:
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                user_data_dir=os.path.abspath(FB_PROFILE_DIR),
                headless=False,
                locale="id-ID",
                viewport={"width": 1280, "height": 800},
            )
            page = context.pages[0] if context.pages else context.new_page()

            log(f"Membuka Facebook Marketplace (profil sesi lokal): {target_url}")
            page.goto(target_url, wait_until="domcontentloaded", timeout=35000)
            _polite_delay(3.0, 4.5)

            html = page.content()
            soup = BeautifulSoup(html, "html.parser")
            plain_text = soup.get_text(" ", strip=True)

            if _is_login_or_blocked(page.url, plain_text, soup):
                return {
                    "items": [],
                    "filtered_out": 0,
                    "location_applied": False,
                    "status": "blocked",
                    "message": (
                        "Facebook Marketplace meminta login atau verifikasi keamanan. "
                        "Demi mematuhi ketentuan akses platform, proses dihentikan otomatis (tanpa bypass)."
                    ),
                    "warnings": [
                        f"Modul Facebook Marketplace menggunakan persistent browser profile di '{FB_PROFILE_DIR}'. "
                        "Jika ingin menguji dengan akun Anda sendiri, login secara manual terlebih dahulu pada profil tersebut, "
                        "namun tetap perhatikan risiko pembatasan/checkpoint dari Meta."
                    ],
                }

            # Jika sesi login valid tersedia, lakukan scroll bertahap sampai target tercapai atau habis
            stagnant_rounds = 0
            last_count = 0
            for scroll_idx in range(1, 16):
                current_items, _ = _parse_fb_listings(
                    page.content(),
                    limit=max_items,
                    location_filter=location_clean,
                    min_price=min_price,
                    max_price=max_price,
                    min_year=min_year,
                    max_year=max_year,
                )
                if len(current_items) >= max_items:
                    break

                log(f"Menggulir halaman Facebook Marketplace (scroll {scroll_idx}, terkumpul {len(current_items)})...")
                page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                _polite_delay(2.5, 4.5)

                new_count = page.locator('a[href*="/marketplace/item/"]').count()
                if new_count <= last_count:
                    stagnant_rounds += 1
                    if stagnant_rounds >= 3:
                        break
                else:
                    stagnant_rounds = 0
                    last_count = new_count

            parsed_items, filtered_out = _parse_fb_listings(
                page.content(),
                limit=max_items,
                location_filter=location_clean,
                min_price=min_price,
                max_price=max_price,
                min_year=min_year,
                max_year=max_year,
            )
            parsed_items = parsed_items[:max_items]

            if not parsed_items:
                return {
                    "items": [],
                    "filtered_out": filtered_out,
                    "location_applied": bool(location_clean),
                    "status": "empty",
                    "message": "Tidak ditemukan iklan Facebook Marketplace yang sesuai filter.",
                    "warnings": warnings,
                }

            return {
                "items": parsed_items,
                "filtered_out": filtered_out,
                "location_applied": bool(location_clean),
                "status": "ok",
                "message": f"Berhasil mengambil {len(parsed_items)} iklan dari Facebook Marketplace.",
                "warnings": warnings,
            }
    except PlaywrightTimeoutError:
        return {
            "items": [],
            "filtered_out": 0,
            "location_applied": False,
            "status": "error",
            "message": "Waktu tunggu memuat Facebook Marketplace habis (timeout).",
            "warnings": warnings,
        }
    except Exception as exc:
        return {
            "items": [],
            "filtered_out": 0,
            "location_applied": False,
            "status": "error",
            "message": f"Terjadi kendala pada modul Facebook Marketplace ({type(exc).__name__}): {exc}",
            "warnings": warnings,
        }
    finally:
        if context is not None:
            try:
                context.close()
            except Exception:
                pass


def scrape_facebook_marketplace(
    keyword: str,
    location: str = "",
    max_items: int = 50,
    min_price: Optional[int] = None,
    max_price: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> Dict:
    """Wrapper subproses agar aman dijalankan dari Streamlit di Windows."""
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
            "message": f"Proses scraping Facebook Marketplace berhenti tanpa hasil. {stderr_output}".strip(),
            "warnings": [],
        }
    except Exception as exc:
        return {
            "items": [],
            "status": "error",
            "message": f"Gagal menjalankan modul Facebook Marketplace ({type(exc).__name__}): {exc}",
            "warnings": [],
        }


if __name__ == "__main__":
    if "--worker" in sys.argv:
        raw_input_data = sys.stdin.read()
        params = json.loads(raw_input_data) if raw_input_data.strip() else {}
        worker_max_items = max(1, int(params.get("max_items", 50)))
        res = _run_fb_scrape(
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
