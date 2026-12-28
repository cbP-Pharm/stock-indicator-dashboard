"""국내 종목 목록(krx_list.csv)을 한국거래소에서 새로 받아 저장한다.

배포된 앱은 거래소 사이트에 접속하지 못해 이 파일로 한글 이름을 검색한다.
신규 상장 종목을 반영하려면 국내에서 이 스크립트를 실행한 뒤 파일을 커밋한다.

실행:  python update_krx_list.py
"""

import io
import sys

import pandas as pd
import requests

URL = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13"
MARKETS = {"유가": ("코스피", ".KS"), "코스닥": ("코스닥", ".KQ")}


def main() -> None:
    resp = requests.get(URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    resp.raise_for_status()
    df = pd.read_html(io.BytesIO(resp.content), encoding="euc-kr", converters={"종목코드": str})[0]
    df = df[df["시장구분"].isin(MARKETS)]
    code = df["종목코드"].str.strip().str.upper()
    out = pd.DataFrame({
        "name": df["회사명"].str.strip(),
        "code": code,
        "market": df["시장구분"].map(lambda m: MARKETS[m][0]),
        "symbol": code + df["시장구분"].map(lambda m: MARKETS[m][1]),
    }).sort_values("code")
    if len(out) < 2000:
        sys.exit(f"목록이 비정상적으로 짧습니다 ({len(out)}건). 저장하지 않았습니다.")
    out.to_csv("krx_list.csv", index=False, encoding="utf-8")
    print(f"krx_list.csv 저장: {len(out)}건")


if __name__ == "__main__":
    main()
