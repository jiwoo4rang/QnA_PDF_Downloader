# 📄 충청남도 의회 QnA PDF Downloader

Selenium을 사용해 충청남도의회 질의응답 목록 페이지를 순회하고, 각 게시물의 회의록 보기 화면에서 PDF 파일을 자동으로 다운로드하는 스크립트입니다.

현재 프로젝트는 `test.py` 중심으로 구성되어 있으며, 다운로드된 파일은 게시물 번호와 제목을 조합한 이름으로 저장됩니다.

## ✨ 주요 기능

- 질의응답 목록 페이지에서 게시물 번호와 상세 페이지 링크 수집
- 게시물 상세 페이지에서 제목 추출
- 회의록 보기 버튼 클릭 후 다운로드 아이콘 탐색
- Chrome 성능 로그를 활용해 PDF 응답 후보 감지
- 새로 다운로드된 파일을 `게시물번호_제목.pdf` 형식으로 변경
- 이미 다운로드한 게시물 번호는 다시 처리하지 않음
- 실패 시 디버깅용 HTML 저장 가능

## 📁 파일 구성

- [test.py](./test.py): Selenium 기반 다운로드 스크립트
- [README.md](./README.md): 프로젝트 사용 안내 문서
- [.gitignore](./.gitignore): 업로드 제외 파일 설정

## 🛠 실행 환경

다음 환경이 준비되어 있어야 합니다.

- Python 3.10 이상 권장
- Google Chrome 설치
- Chrome 버전에 맞는 ChromeDriver 사용 가능 상태
- Python 패키지 `selenium`

## 📦 설치

```bash
pip install selenium
```

ChromeDriver는 Selenium Manager가 자동 처리하는 환경이라면 별도 설치 없이 동작할 수 있습니다. 다만 환경에 따라 직접 ChromeDriver를 준비해야 할 수도 있습니다.

## ▶️ 실행 방법

프로젝트 폴더에서 아래 명령으로 실행합니다.

```bash
python test.py
```

실행이 시작되면 스크립트는 목록 페이지에 접속하고, 조건에 맞는 게시물을 찾아 PDF 다운로드를 시도합니다.

## ⚙️ 설정 방법

현재 스크립트는 `Config` dataclass로 설정값을 관리합니다.

```python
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
```

각 항목의 의미는 다음과 같습니다.

- `start_page`, `end_page`: 탐색할 목록 페이지 범위
- `min_post_no`, `max_post_no`: 처리할 게시물 번호 범위
- `posts_per_page`: 페이지당 처리할 게시물 수
- `wait_sec`: 기본 Selenium 대기 시간 용도
- `sleep_sec`: 각 단계 사이의 기본 대기 시간
- `download_timeout`: 다운로드 완료를 기다리는 최대 시간
- `min_valid_file_size`: 정상 파일로 판단할 최소 크기
- `download_dir`: PDF 저장 폴더
- `debug_html_prefix`: 실패 시 저장할 HTML 파일 접두사

`posts_per_page = 1`이면 각 페이지에서 첫 번째 게시물만 처리하고, `posts_per_page = 0`으로 바꾸면 해당 페이지의 게시물을 모두 처리할 수 있습니다.

## 📥 다운로드 결과

다운로드 파일은 기본적으로 아래 폴더에 저장됩니다.

```text
output_chungnam_qna_pdf
```

파일명 예시는 다음과 같습니다.

```text
123_게시물 제목.pdf
```

같은 이름의 파일이 이미 있으면 `_2`, `_3` 같은 접미사가 붙어 중복을 피합니다.

실패 상황에서는 아래와 같은 디버그 파일이 함께 저장될 수 있습니다.

```text
debug_123.html
```

## 🔄 동작 흐름

1. 목록 페이지에서 게시물 번호와 상세 링크를 읽습니다.
2. 게시물 상세 페이지에서 제목을 추출합니다.
3. 회의록 보기 버튼을 찾아 클릭합니다.
4. 다운로드 아이콘을 클릭해 PDF 다운로드를 유도합니다.
5. Chrome 성능 로그에서 PDF 응답 후보를 확인합니다.
6. 다운로드 완료 파일을 감지한 뒤 제목 기반 파일명으로 변경합니다.

## ⚠️ 주의사항

- 대상 사이트 구조가 바뀌면 XPath 선택자가 동작하지 않을 수 있습니다.
- PDF가 새 창, iframe 또는 뷰어 내부에서 열리는 방식이 바뀌면 다운로드 로직 수정이 필요할 수 있습니다.
- 브라우저 다운로드 정책이나 보안 설정에 따라 자동 다운로드가 차단될 수 있습니다.
- 제목이나 버튼 텍스트가 사이트 개편으로 바뀌면 선택자 업데이트가 필요할 수 있습니다.

## 🧩 문제 해결

### 다운로드가 되지 않는 경우

- Chrome과 ChromeDriver 버전 호환 여부를 확인합니다.
- 사이트 접속 후 수동으로도 PDF 다운로드가 가능한지 확인합니다.
- 다운로드 폴더에 `.crdownload` 파일이 계속 남아 있는지 확인합니다.

### 파일명이 기대와 다른 경우

- 상세 페이지 제목 추출용 XPath가 현재 사이트 구조와 맞는지 확인합니다.
- 제목에 파일명으로 사용할 수 없는 문자가 포함되면 자동으로 `_`로 치환됩니다.

### 일부 게시물만 처리되는 경우

- `start_page`, `end_page`, `min_post_no`, `max_post_no` 값을 확인합니다.
- `posts_per_page` 값이 `1`로 되어 있으면 페이지당 하나만 처리합니다.
- 모든 게시물을 처리하려면 `posts_per_page = 0`으로 변경합니다.

## 📝 참고

이 스크립트는 대상 웹사이트의 HTML 구조와 다운로드 동작 방식에 의존합니다. 사이트 개편이나 버튼 구조 변경이 있으면 선택자와 다운로드 처리 로직을 함께 점검하는 것이 좋습니다.
