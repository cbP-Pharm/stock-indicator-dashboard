# 기술적 지표 대시보드 (모의투자)

종목을 검색하면 이동평균·볼린저밴드·RSI·MACD·거래량 지표를 차트로 보여주는 Streamlit 앱.
국내 종목은 한글 이름으로, 해외 종목은 티커로 검색한다. 시세는 yfinance에서 받는다.

## 인수인계 사항

| 항목 | 내용 |
| --- | --- |
| 배포 주소 | https://stock-signal-check-caupharm-bsc.streamlit.app/ |
| 배포 서비스 | Streamlit Community Cloud |
| 소스 저장소 | https://github.com/cbP-Pharm/stock-indicator-dashboard (`main` 브랜치) |
| 시작 파일 | `app.py` |
| 비밀값 | 없음 (API 키 없이 동작) |

- 배포 설정은 Streamlit Community Cloud 계정 쪽에만 저장되고 이 폴더에는 없다.
- Streamlit Community Cloud는 기본적으로 `main`에 푸시하면 자동으로 다시 배포한다. 이 앱에서 실제로 그렇게 동작하는지는 아직 확인하지 않았다.
- 배포된 앱은 한국거래소 사이트에 접속하지 못한다. 그래서 종목 목록을 `krx_list.csv`로 저장소에 넣어 두었다.

## 로컬 실행

```
.venv\Scripts\python.exe -m streamlit run app.py --server.port 8501 --server.headless true
```

실행 후 http://localhost:8501 을 연다.
`--server.headless true`를 빼면 처음 실행할 때 이메일 입력을 기다리다가 종료될 수 있다.

가상환경이 없으면 먼저 만든다.

```
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 파일 구성

| 파일 | 역할 |
| --- | --- |
| `app.py` | 앱 전체 (검색, 지표 계산, 차트) |
| `krx_list.csv` | 국내 종목 이름·코드 목록 |
| `update_krx_list.py` | `krx_list.csv`를 한국거래소에서 새로 받는 스크립트 |
| `requirements.txt` | 필요한 패키지 |

## 정기 작업

- 신규 상장 종목을 반영하려면 국내 네트워크에서 `python update_krx_list.py`를 실행하고 바뀐 `krx_list.csv`를 커밋·푸시한다.

## 화면 규칙

- 상승은 빨강, 하락은 파랑 (국내 관례).

## 변경 기록

- 2026-12-28: 대시보드 첫 버전, 종목 목록 내장, 등락 색상 적용, Streamlit Community Cloud 배포, README 작성.
