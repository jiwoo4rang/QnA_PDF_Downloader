import json
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.remote.webdriver import WebDriver


TITLE_XPATHS = [
    "//th[contains(normalize-space(), '제목')]/following-sibling::td[1]",
    "//dt[contains(normalize-space(), '제목')]/following-sibling::dd[1]",
    "//tr[th[contains(normalize-space(), '제목')]]/td[1]",
    "//*[contains(@class, 'view_tit')]",
    "//*[contains(@class, 'title')]",
]

MEETING_VIEW_SELECTORS = [
    (By.LINK_TEXT, "회의록보기"),
    (By.PARTIAL_LINK_TEXT, "회의록보기"),
    (By.XPATH, "//a[contains(., '회의록보기')]"),
    (By.XPATH, "//button[contains(., '회의록보기')]"),
    (By.XPATH, "//*[contains(text(), '회의록보기')]"),
    (By.XPATH, "//*[@title='회의록보기']"),
    (By.XPATH, "//a[contains(@href, '/viewer/minutes.do')]"),
    (By.XPATH, "//a[contains(@href, 'viewer')]"),
]

DOWNLOAD_ICON_SELECTORS = [
    (By.XPATH, "//button[.//i[contains(@class, 'material-icons') and normalize-space()='file_download']]"),
    (By.XPATH, "//a[.//i[contains(@class, 'material-icons') and normalize-space()='file_download']]"),
    (By.XPATH, "//*[(@onclick or self::button or self::a)][.//i[contains(@class, 'material-icons') and normalize-space()='file_download']]"),
    (By.XPATH, "//i[contains(@class, 'material-icons') and normalize-space()='file_download']"),
]


@dataclass(frozen=True)
class Config:
    list_url: str = "https://council.chungnam.go.kr/kr/minutes/qna.do?page={}"
    start_page: int = 1
    end_page: int = 1
    min_post_no: int = 1
    max_post_no: int = 180
    posts_per_page: int = 1
    wait_sec: int = 20
    sleep_sec: float = 1.0
    download_timeout: int = 120
    min_valid_file_size: int = 5000
    download_dir: Path = Path.cwd() / "output_chungnam_qna_pdf"
    debug_html_prefix: str = "debug_"


CONFIG = Config()


def ensure_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)


def safe_filename(name: str) -> str:
    cleaned = name.replace("\n", " ").replace("\r", " ")
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:120] if cleaned else "untitled"


def setup_driver(config: Config) -> WebDriver:
    ensure_dir(config.download_dir)

    chrome_options = Options()
    chrome_options.add_argument("--start-maximized")
    # chrome_options.add_argument("--headless=new")
    chrome_options.add_experimental_option(
        "prefs",
        {
            "download.default_directory": str(config.download_dir.resolve()),
            "download.prompt_for_download": False,
            "download.directory_upgrade": True,
            "plugins.always_open_pdf_externally": False,
            "safebrowsing.enabled": True,
        },
    )
    chrome_options.set_capability("goog:loggingPrefs", {"performance": "ALL"})

    driver = webdriver.Chrome(options=chrome_options)
    driver.execute_cdp_cmd("Network.enable", {})
    return driver


def get_existing_numbers(download_dir: Path) -> set[int]:
    numbers = set()
    for file_path in download_dir.iterdir():
        match = re.match(r"^(\d+)_", file_path.name)
        if match:
            numbers.add(int(match.group(1)))
    return numbers


def switch_to_new_window_if_opened(driver: WebDriver, old_handles: list[str]) -> bool:
    time.sleep(1)
    current_handles = driver.window_handles
    if len(current_handles) <= len(old_handles):
        return False

    for handle in current_handles:
        if handle not in old_handles:
            driver.switch_to.window(handle)
            return True
    return False


def close_extra_window_if_needed(driver: WebDriver, opened_new_window: bool) -> None:
    if not opened_new_window:
        return

    try:
        driver.close()
        if driver.window_handles:
            driver.switch_to.window(driver.window_handles[0])
    except Exception:
        pass


def clear_performance_logs(driver: WebDriver) -> None:
    try:
        driver.get_log("performance")
    except Exception:
        pass


def get_pdf_candidates_from_performance_logs(driver: WebDriver) -> list[dict]:
    logs = driver.get_log("performance")
    found: list[dict] = []

    for entry in logs:
        try:
            message = json.loads(entry["message"])["message"]
            if message.get("method") != "Network.responseReceived":
                continue

            response = message.get("params", {}).get("response", {})
            url = response.get("url", "")
            mime = response.get("mimeType", "") or response.get("headers", {}).get("content-type", "")
            status = response.get("status")

            if status == 200 and ("pdf" in str(mime).lower() or ".pdf" in url.lower()):
                found.append({"url": url, "mime": mime, "status": status})
        except Exception:
            continue

    unique: list[dict] = []
    seen_urls = set()
    for item in found:
        url = item["url"]
        if url not in seen_urls:
            seen_urls.add(url)
            unique.append(item)

    return unique


def choose_best_pdf_candidate(candidates: list[dict]) -> Optional[dict]:
    if not candidates:
        return None

    def score(item: dict) -> int:
        url = item["url"].lower()
        mime = str(item.get("mime", "")).lower()

        value = 0
        if "application/pdf" in mime:
            value += 100
        if ".pdf" in url:
            value += 50
        if "download" in url:
            value += 20
        if "original" in url:
            value += 20
        return value

    return max(candidates, key=score)


def wait_for_new_download(download_dir: Path, before_files: set[str], timeout: int) -> Optional[str]:
    start = time.time()

    while time.time() - start < timeout:
        current_files = {path.name for path in download_dir.iterdir()}
        temp_files = [name for name in current_files if name.endswith(".crdownload")]
        new_completed = [name for name in (current_files - before_files) if not name.endswith(".crdownload")]

        if new_completed and not temp_files:
            new_completed.sort(
                key=lambda name: (download_dir / name).stat().st_mtime,
                reverse=True,
            )
            return new_completed[0]

        time.sleep(1)

    return None


def rename_downloaded_file(download_dir: Path, old_name: str, new_name: str) -> Optional[str]:
    old_path = download_dir / old_name
    new_path = download_dir / new_name

    if not old_path.exists():
        return None

    if not new_path.exists():
        old_path.rename(new_path)
        return new_name

    stem = new_path.stem
    suffix = new_path.suffix
    index = 2
    while True:
        candidate_name = f"{stem}_{index}{suffix}"
        candidate_path = download_dir / candidate_name
        if not candidate_path.exists():
            old_path.rename(candidate_path)
            return candidate_name
        index += 1


def collect_posts_from_page(driver: WebDriver, page: int, config: Config) -> list[dict]:
    url = config.list_url.format(page)
    print(f"\n[INFO] Opening list page: {url}")
    driver.get(url)
    time.sleep(config.sleep_sec)

    posts: list[dict] = []
    seen_numbers = set()
    rows = driver.find_elements(By.XPATH, "//table//tbody//tr")

    for row in rows:
        try:
            cells = row.find_elements(By.XPATH, "./td")
            if not cells:
                continue

            post_no_text = cells[0].text.strip()
            if not post_no_text.isdigit():
                continue

            post_no = int(post_no_text)
            if not (config.min_post_no <= post_no <= config.max_post_no):
                continue
            if post_no in seen_numbers:
                continue

            link_element = row.find_element(By.XPATH, ".//a[contains(@href, 'qnaview.do')]")
            detail_url = link_element.get_attribute("href")
            if not detail_url:
                continue

            seen_numbers.add(post_no)
            posts.append({"post_no": post_no, "detail_url": detail_url})
        except Exception:
            continue

    posts.sort(key=lambda item: item["post_no"], reverse=True)
    print(f"[INFO] Collected posts: {len(posts)}")
    return posts


def extract_post_title_from_detail(driver: WebDriver) -> str:
    for xpath in TITLE_XPATHS:
        try:
            for element in driver.find_elements(By.XPATH, xpath):
                text = re.sub(r"\s+", " ", element.text).strip()
                if len(text) >= 2:
                    return safe_filename(text)
        except Exception:
            continue

    try:
        texts = []
        for link in driver.find_elements(By.XPATH, "//a"):
            text = link.text.strip()
            if text and len(text) >= 5 and not text.isdigit():
                texts.append(text)
        if texts:
            return safe_filename(max(texts, key=len))
    except Exception:
        pass

    return "untitled"


def click_first_matching_element(driver: WebDriver, selectors: list[tuple[str, str]]) -> bool:
    for by, value in selectors:
        try:
            elements = driver.find_elements(by, value)
        except Exception:
            continue

        for element in elements:
            try:
                if not element.is_displayed():
                    continue
                driver.execute_script("arguments[0].scrollIntoView({block:'center'});", element)
                time.sleep(0.3)
                driver.execute_script("arguments[0].click();", element)
                return True
            except Exception:
                continue

    return False


def click_meeting_view_button(driver: WebDriver) -> tuple[bool, bool]:
    old_handles = driver.window_handles
    clicked = click_first_matching_element(driver, MEETING_VIEW_SELECTORS)
    if not clicked:
        return False, False

    time.sleep(1)
    opened_new_window = switch_to_new_window_if_opened(driver, old_handles)
    return True, opened_new_window


def click_download_icon(driver: WebDriver) -> bool:
    if click_first_matching_element(driver, DOWNLOAD_ICON_SELECTORS):
        return True

    for iframe in driver.find_elements(By.TAG_NAME, "iframe"):
        try:
            driver.switch_to.default_content()
            driver.switch_to.frame(iframe)
            if click_first_matching_element(driver, DOWNLOAD_ICON_SELECTORS):
                driver.switch_to.default_content()
                return True
        except Exception:
            continue

    driver.switch_to.default_content()
    return False


def finalize_latest_download(post_no: int, title: str, before_files: set[str], config: Config) -> bool:
    clean_title = safe_filename(title)
    filename = f"{post_no}_{clean_title}.pdf"
    print(f"[INFO] Target filename: {filename}")

    downloaded = wait_for_new_download(config.download_dir, before_files, timeout=config.download_timeout)
    if not downloaded:
        print("[FAIL] Could not detect a completed download.")
        return False

    downloaded_ext = Path(downloaded).suffix.lower()
    if downloaded_ext and downloaded_ext != ".pdf":
        filename = f"{post_no}_{clean_title}{downloaded_ext}"

    new_name = rename_downloaded_file(config.download_dir, downloaded, filename)
    if not new_name:
        print("[FAIL] Could not rename the downloaded file.")
        return False

    saved_path = config.download_dir / new_name
    size = saved_path.stat().st_size
    print(f"[DONE] Saved: {new_name} ({size} bytes)")

    if size < config.min_valid_file_size:
        print("[FAIL] File is too small to be treated as a valid download.")
        try:
            saved_path.unlink()
        except Exception:
            pass
        return False

    return True


def save_debug_html(driver: WebDriver, post_no: int, config: Config) -> None:
    try:
        debug_file = config.download_dir / f"{config.debug_html_prefix}{post_no}.html"
        debug_file.write_text(driver.page_source, encoding="utf-8")
        print(f"[DEBUG] Saved page source: {debug_file}")
    except Exception:
        pass


def process_one_post(
    driver: WebDriver,
    post_no: int,
    detail_url: str,
    existing_numbers: set[int],
    config: Config,
) -> bool:
    if post_no in existing_numbers:
        print(f"[SKIP] Already downloaded post number: {post_no}")
        return True

    print(f"\n[INFO] Opening detail page for post: {post_no}")
    driver.get(detail_url)
    time.sleep(config.sleep_sec)

    title = extract_post_title_from_detail(driver)
    print(f"[INFO] Title: {title}")

    moved, opened_new_window = click_meeting_view_button(driver)
    if not moved:
        print(f"[FAIL] Could not find the '회의록보기' button: {post_no}")
        return False

    time.sleep(2)

    try:
        print(f"[DEBUG] Current URL: {driver.current_url}")
        print(f"[DEBUG] Page title: {driver.title}")
    except Exception:
        pass

    clear_performance_logs(driver)
    before_files = {path.name for path in config.download_dir.iterdir()}

    if not click_download_icon(driver):
        print(f"[FAIL] Could not find the download icon: {post_no}")
        close_extra_window_if_needed(driver, opened_new_window)
        return False

    print(f"[INFO] Clicked download icon: {post_no}")
    time.sleep(3)

    pdf_candidates = get_pdf_candidates_from_performance_logs(driver)
    if not pdf_candidates:
        print(f"[FAIL] Could not find a PDF URL in the performance logs: {post_no}")
        save_debug_html(driver, post_no, config)
        close_extra_window_if_needed(driver, opened_new_window)
        return False

    print(f"[DEBUG] PDF candidates found: {len(pdf_candidates)}")
    for item in pdf_candidates[:5]:
        print(" -", item["status"], item["mime"], item["url"])

    best_candidate = choose_best_pdf_candidate(pdf_candidates)
    if not best_candidate:
        print(f"[FAIL] Could not select the best PDF candidate: {post_no}")
        close_extra_window_if_needed(driver, opened_new_window)
        return False

    print(f"[INFO] Selected PDF URL: {best_candidate['url']}")

    succeeded = finalize_latest_download(post_no, title, before_files, config)
    if succeeded:
        existing_numbers.add(post_no)

    close_extra_window_if_needed(driver, opened_new_window)
    time.sleep(config.sleep_sec)
    return succeeded


def main() -> None:
    config = CONFIG
    ensure_dir(config.download_dir)

    driver = setup_driver(config)
    success_count = 0
    fail_count = 0
    existing_numbers = get_existing_numbers(config.download_dir)

    print(f"[INFO] Download directory: {config.download_dir}")
    print(f"[INFO] Existing downloaded posts: {len(existing_numbers)}")

    try:
        for page in range(config.start_page, config.end_page + 1):
            posts = collect_posts_from_page(driver, page, config)
            posts_to_process = posts[: config.posts_per_page] if config.posts_per_page else posts

            for index, post in enumerate(posts_to_process, start=1):
                post_no = post["post_no"]
                detail_url = post["detail_url"]
                print(f"[RUN] page={page} ({index}/{len(posts_to_process)}) / post={post_no}")

                try:
                    if process_one_post(driver, post_no, detail_url, existing_numbers, config):
                        success_count += 1
                    else:
                        fail_count += 1
                except Exception as exc:
                    fail_count += 1
                    print(f"[ERROR] post={post_no}: {exc}")

                    try:
                        if driver.window_handles:
                            driver.switch_to.window(driver.window_handles[0])
                    except Exception:
                        pass

                    time.sleep(config.sleep_sec)
    finally:
        driver.quit()

    print("\n[COMPLETE]")
    print(f"Success: {success_count}")
    print(f"Fail: {fail_count}")
    print(f"Download directory: {config.download_dir}")


if __name__ == "__main__":
    main()
