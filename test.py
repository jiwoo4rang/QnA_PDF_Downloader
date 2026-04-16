import json
import os
import re
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


# =========================
# 설정
# =========================
LIST_URL = "https://council.chungnam.go.kr/kr/minutes/qna.do?page={}"

START_PAGE = 1
END_PAGE = 1          # 180 ~ 1
MIN_POST_NO = 1
MAX_POST_NO = 180

DOWNLOAD_DIR = str(Path.cwd() / "output_chungnam_qna_pdf")
WAIT_SEC = 20
SLEEP_SEC = 1.0


# =========================
# 공통 함수
# =========================
def ensure_dir(path: str):
    os.makedirs(path, exist_ok=True)


def safe_filename(name: str) -> str:
    name = name.replace("\n", " ").replace("\r", " ")
    name = re.sub(r'[\\/:*?"<>|]+', "_", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name[:120] if name else "untitled"


def setup_driver():
    ensure_dir(DOWNLOAD_DIR)

    chrome_options = Options()
    chrome_options.add_argument("--start-maximized")
    # chrome_options.add_argument("--headless=new")

    prefs = {
        "download.default_directory": os.path.abspath(DOWNLOAD_DIR),
        "download.prompt_for_download": False,
        "download.directory_upgrade": True,
        "plugins.always_open_pdf_externally": False,
        "safebrowsing.enabled": True,
    }
    chrome_options.add_experimental_option("prefs", prefs)
    chrome_options.set_capability("goog:loggingPrefs", {"performance": "ALL"})

    driver = webdriver.Chrome(options=chrome_options)
    driver.execute_cdp_cmd("Network.enable", {})
    return driver


def get_existing_numbers(download_dir: str):
    nums = set()
    for file in os.listdir(download_dir):
        m = re.match(r"^(\d+)_", file)
        if m:
            nums.add(int(m.group(1)))
    return nums


def switch_to_new_window_if_opened(driver, old_handles):
    time.sleep(1)
    new_handles = driver.window_handles
    if len(new_handles) > len(old_handles):
        for handle in new_handles:
            if handle not in old_handles:
                driver.switch_to.window(handle)
                return True
    return False


def clear_performance_logs(driver):
    try:
        driver.get_log("performance")
    except Exception:
        pass


def get_pdf_candidates_from_performance_logs(driver):
    logs = driver.get_log("performance")
    found = []

    for entry in logs:
        try:
            msg = json.loads(entry["message"])["message"]
            method = msg.get("method")
            params = msg.get("params", {})

            if method == "Network.responseReceived":
                response = params.get("response", {})
                url = response.get("url", "")
                mime = response.get("mimeType", "") or response.get("headers", {}).get("content-type", "")
                status = response.get("status")

                if status == 200 and ("pdf" in str(mime).lower() or ".pdf" in url.lower()):
                    found.append({
                        "url": url,
                        "mime": mime,
                        "status": status,
                    })
        except Exception:
            continue

    unique = []
    seen = set()
    for item in found:
        key = item["url"]
        if key not in seen:
            seen.add(key)
            unique.append(item)

    return unique


def choose_best_pdf_candidate(candidates):
    if not candidates:
        return None

    def score(item):
        url = item["url"].lower()
        mime = str(item.get("mime", "")).lower()

        s = 0
        if "application/pdf" in mime:
            s += 100
        if ".pdf" in url:
            s += 50
        if "download" in url:
            s += 20
        if "original" in url:
            s += 20
        return s

    return sorted(candidates, key=score, reverse=True)[0]


def wait_for_new_download(download_dir: str, before_files: set, timeout=120):
    start = time.time()

    while time.time() - start < timeout:
        now_files = set(os.listdir(download_dir))
        temp_files = [f for f in now_files if f.endswith(".crdownload")]

        new_completed = [
            f for f in (now_files - before_files)
            if not f.endswith(".crdownload")
        ]

        if new_completed and not temp_files:
            new_completed.sort(
                key=lambda x: os.path.getmtime(os.path.join(download_dir, x)),
                reverse=True
            )
            return new_completed[0]

        time.sleep(1)

    return None


def rename_downloaded_file(download_dir: str, old_name: str, new_name: str):
    old_path = os.path.join(download_dir, old_name)
    new_path = os.path.join(download_dir, new_name)

    if not os.path.exists(old_path):
        return None

    if not os.path.exists(new_path):
        os.rename(old_path, new_path)
        return new_name

    stem, ext = os.path.splitext(new_name)
    idx = 2
    while True:
        candidate = f"{stem}_{idx}{ext}"
        candidate_path = os.path.join(download_dir, candidate)
        if not os.path.exists(candidate_path):
            os.rename(old_path, candidate_path)
            return candidate
        idx += 1


# =========================
# 목록 수집
# =========================
def collect_posts_from_page(driver, page: int):
    url = LIST_URL.format(page)
    print(f"\n[INFO] 목록 페이지 접속: {url}")
    driver.get(url)
    time.sleep(SLEEP_SEC)

    posts = []
    seen = set()

    rows = driver.find_elements(By.XPATH, "//table//tbody//tr")

    for row in rows:
        try:
            tds = row.find_elements(By.XPATH, "./td")
            if len(tds) < 1:
                continue

            post_no_text = tds[0].text.strip()
            if not post_no_text.isdigit():
                continue

            post_no = int(post_no_text)

            if not (MIN_POST_NO <= post_no <= MAX_POST_NO):
                continue

            if post_no in seen:
                continue

            # 상세페이지 링크만 확보
            link_el = row.find_element(By.XPATH, ".//a[contains(@href, 'qnaview.do')]")
            href = link_el.get_attribute("href")
            if not href:
                continue

            seen.add(post_no)
            posts.append({
                "post_no": post_no,
                "detail_url": href,
            })

        except Exception:
            continue

    posts.sort(key=lambda x: x["post_no"], reverse=True)
    print(f"[INFO] 수집 게시물 수: {len(posts)}")
    return posts


# =========================
# 상세페이지 제목 추출
# =========================
def extract_post_title_from_detail(driver):
    candidates = [
        "//th[contains(normalize-space(), '제목')]/following-sibling::td[1]",
        "//dt[contains(normalize-space(), '제목')]/following-sibling::dd[1]",
        "//tr[th[contains(normalize-space(), '제목')]]/td[1]",
        "//*[contains(@class, 'view_tit')]",
        "//*[contains(@class, 'title')]",
    ]

    for xpath in candidates:
        try:
            elems = driver.find_elements(By.XPATH, xpath)
            for el in elems:
                text = el.text.strip()
                if text and len(text) >= 2:
                    text = re.sub(r"\s+", " ", text).strip()
                    return safe_filename(text)
        except Exception:
            continue

    # fallback: qnaview 페이지 안에서 가장 긴 a 텍스트
    try:
        links = driver.find_elements(By.XPATH, "//a")
        texts = []
        for a in links:
            t = a.text.strip()
            if t and len(t) >= 5 and not t.isdigit():
                texts.append(t)
        if texts:
            texts.sort(key=len, reverse=True)
            return safe_filename(texts[0])
    except Exception:
        pass

    return "untitled"


# =========================
# 상세 -> 회의록 보기
# =========================
def click_meeting_view_button(driver, wait):
    candidates = [
        (By.LINK_TEXT, "회의록 보기"),
        (By.PARTIAL_LINK_TEXT, "회의록 보기"),
        (By.XPATH, "//a[contains(., '회의록 보기')]"),
        (By.XPATH, "//button[contains(., '회의록 보기')]"),
        (By.XPATH, "//*[contains(text(), '회의록 보기')]"),
        (By.XPATH, "//*[@title='회의록 보기']"),
        (By.XPATH, "//a[contains(@href, '/viewer/minutes.do')]"),
        (By.XPATH, "//a[contains(@href, 'viewer')]"),
    ]

    old_handles = driver.window_handles

    for by, value in candidates:
        try:
            elems = driver.find_elements(by, value)
            for elem in elems:
                try:
                    if not elem.is_displayed():
                        continue
                    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", elem)
                    time.sleep(0.3)
                    driver.execute_script("arguments[0].click();", elem)
                    time.sleep(1)

                    opened_new = switch_to_new_window_if_opened(driver, old_handles)
                    return True, opened_new
                except Exception:
                    continue
        except Exception:
            continue

    return False, False


# =========================
# 다운로드 아이콘 클릭
# =========================
def click_download_icon(driver):
    candidates = [
        (By.XPATH, "//button[.//i[contains(@class, 'material-icons') and normalize-space()='file_download']]"),
        (By.XPATH, "//a[.//i[contains(@class, 'material-icons') and normalize-space()='file_download']]"),
        (By.XPATH, "//*[(@onclick or self::button or self::a)][.//i[contains(@class, 'material-icons') and normalize-space()='file_download']]"),
        (By.XPATH, "//i[contains(@class, 'material-icons') and normalize-space()='file_download']"),
    ]

    for by, value in candidates:
        try:
            elems = driver.find_elements(by, value)
            for elem in elems:
                try:
                    if not elem.is_displayed():
                        continue
                    driver.execute_script("arguments[0].scrollIntoView({block:'center'});", elem)
                    time.sleep(0.3)
                    driver.execute_script("arguments[0].click();", elem)
                    return True
                except Exception:
                    continue
        except Exception:
            continue

    iframes = driver.find_elements(By.TAG_NAME, "iframe")
    for frame in iframes:
        try:
            driver.switch_to.default_content()
            driver.switch_to.frame(frame)

            for by, value in candidates:
                try:
                    elems = driver.find_elements(by, value)
                    for elem in elems:
                        try:
                            if not elem.is_displayed():
                                continue
                            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", elem)
                            time.sleep(0.3)
                            driver.execute_script("arguments[0].click();", elem)
                            driver.switch_to.default_content()
                            return True
                        except Exception:
                            continue
                except Exception:
                    continue
        except Exception:
            continue

    driver.switch_to.default_content()
    return False


# =========================
# 브라우저로 직접 PDF 다운로드
# =========================
def finalize_downloaded_pdf(post_no: int, title: str, before_files: set):
    clean_title = safe_filename(title)
    filename = f"{post_no}_{clean_title}.pdf"
    print(f"[파일명 확인] {filename}")

    downloaded = wait_for_new_download(DOWNLOAD_DIR, before_files, timeout=120)
    if not downloaded:
        print("[실패] 브라우저 다운로드 확인 실패")
        return False

    new_name = rename_downloaded_file(DOWNLOAD_DIR, downloaded, filename)
    if not new_name:
        print("[실패] 다운로드 파일명 변경 실패")
        return False

    save_path = os.path.join(DOWNLOAD_DIR, new_name)
    size = os.path.getsize(save_path)
    print(f"[저장 완료] {new_name} ({size} bytes)")

    if size < 5000:
        print("[실패] 파일 크기가 너무 작음. 손상 파일로 판단")
        try:
            os.remove(save_path)
        except Exception:
            pass
        return False

    return True


def finalize_latest_download(post_no: int, title: str, before_files: set):
    clean_title = safe_filename(title)
    filename = f"{post_no}_{clean_title}.pdf"
    print(f"[파일명 확인] {filename}")

    downloaded = wait_for_new_download(DOWNLOAD_DIR, before_files, timeout=120)
    if not downloaded:
        print("[실패] 다운로드 완료 파일을 찾지 못했습니다")
        return False

    downloaded_ext = os.path.splitext(downloaded)[1].lower()
    if downloaded_ext and downloaded_ext != ".pdf":
        filename = f"{post_no}_{clean_title}{downloaded_ext}"

    new_name = rename_downloaded_file(DOWNLOAD_DIR, downloaded, filename)
    if not new_name:
        print("[실패] 다운로드 파일명 변경 실패")
        return False

    save_path = os.path.join(DOWNLOAD_DIR, new_name)
    size = os.path.getsize(save_path)
    print(f"[저장 완료] {new_name} ({size} bytes)")

    if size < 5000:
        print("[실패] 파일 크기가 너무 작아 손상 파일로 판단")
        try:
            os.remove(save_path)
        except Exception:
            pass
        return False

    return True


# =========================
# 1건 처리
# =========================
def process_one_post(driver, post_no: int, detail_url: str, existing_numbers: set):
    if post_no in existing_numbers:
        print(f"[건너뜀] 이미 다운로드한 게시물 번호: {post_no}")
        return True

    wait = WebDriverWait(driver, WAIT_SEC)

    print(f"\n[INFO] 상세페이지 접속: {post_no}")
    driver.get(detail_url)
    time.sleep(SLEEP_SEC)

    title = extract_post_title_from_detail(driver)
    print(f"[INFO] 제목: {title}")

    moved, opened_new_window = click_meeting_view_button(driver, wait)
    if not moved:
        print(f"[실패] '회의록 보기' 버튼을 찾지 못함: {post_no}")
        return False

    time.sleep(2)

    try:
        print(f"[DEBUG] 현재 URL: {driver.current_url}")
        print(f"[DEBUG] 페이지 제목: {driver.title}")
    except Exception:
        pass

    clear_performance_logs(driver)
    before_files = set(os.listdir(DOWNLOAD_DIR))

    clicked = click_download_icon(driver)
    if not clicked:
        print(f"[실패] file_download 아이콘을 찾지 못함: {post_no}")

        if opened_new_window:
            try:
                driver.close()
                driver.switch_to.window(driver.window_handles[0])
            except Exception:
                pass
        return False

    print(f"[INFO] 다운로드 아이콘 클릭 성공: {post_no}")
    time.sleep(3)

    pdf_candidates = get_pdf_candidates_from_performance_logs(driver)

    if not pdf_candidates:
        print(f"[실패] 네트워크 로그에서 PDF URL을 찾지 못함: {post_no}")

        try:
            debug_file = Path(DOWNLOAD_DIR) / f"debug_{post_no}.html"
            debug_file.write_text(driver.page_source, encoding="utf-8")
            print(f"[디버깅] HTML 저장: {debug_file}")
        except Exception:
            pass

        if opened_new_window:
            try:
                driver.close()
                driver.switch_to.window(driver.window_handles[0])
            except Exception:
                pass
        return False

    print(f"[DEBUG] PDF 후보 수: {len(pdf_candidates)}")
    for item in pdf_candidates[:5]:
        print(" -", item["status"], item["mime"], item["url"])

    best = choose_best_pdf_candidate(pdf_candidates)
    if not best:
        print(f"[실패] 적절한 PDF 후보를 고르지 못함: {post_no}")

        if opened_new_window:
            try:
                driver.close()
                driver.switch_to.window(driver.window_handles[0])
            except Exception:
                pass
        return False

    print(f"[선택된 PDF URL] {best['url']}")

    ok = finalize_latest_download(post_no, title, before_files)
    if ok:
        existing_numbers.add(post_no)

    if opened_new_window:
        try:
            driver.close()
            driver.switch_to.window(driver.window_handles[0])
        except Exception:
            pass

    time.sleep(SLEEP_SEC)
    return ok


# =========================
# 메인
# =========================
def main():
    ensure_dir(DOWNLOAD_DIR)
    driver = setup_driver()

    success_count = 0
    fail_count = 0
    existing_numbers = get_existing_numbers(DOWNLOAD_DIR)

    print(f"[INFO] 다운로드 폴더: {DOWNLOAD_DIR}")
    print(f"[INFO] 기존 다운로드 게시물 수: {len(existing_numbers)}")

    try:
        for page in range(START_PAGE, END_PAGE + 1):
            posts = collect_posts_from_page(driver, page)

            for idx, post in enumerate(posts[:1], start=1):
                post_no = post["post_no"]
                detail_url = post["detail_url"]

                print(f"[진행] page={page} ({idx}/{len(posts)}) / 게시물={post_no}")

                try:
                    ok = process_one_post(driver, post_no, detail_url, existing_numbers)
                    if ok:
                        success_count += 1
                    else:
                        fail_count += 1
                except Exception as e:
                    fail_count += 1
                    print(f"[에러] 게시물 {post_no}: {e}")

                    try:
                        if driver.window_handles:
                            driver.switch_to.window(driver.window_handles[0])
                    except Exception:
                        pass

                    time.sleep(SLEEP_SEC)

    finally:
        driver.quit()

    print("\n[완료]")
    print(f"성공: {success_count}")
    print(f"실패: {fail_count}")
    print(f"저장 폴더: {DOWNLOAD_DIR}")


if __name__ == "__main__":
    main()
