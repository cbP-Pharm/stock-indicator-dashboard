"""종목 기술적 지표 대시보드 (Streamlit + yfinance)

실행:  streamlit run app.py
"""

import io
import re
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
import yfinance as yf
from plotly.subplots import make_subplots

# ── 지표 설정값 ────────────────────────────────────────────────
RSI_PERIOD = 14
RSI_OVERSOLD = 30
RSI_OVERBOUGHT = 70
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
MA_WINDOWS = [5, 20, 60, 120]
BB_WINDOW, BB_STD = 20, 2
VOL_WINDOW = 20
VOL_SPIKE = 1.5  # 20일 평균 대비 배수

UP_COLOR = "#e03131"  # 상승 (국내 관례: 빨강)
DOWN_COLOR = "#1971c2"  # 하락 (파랑)
MA_COLORS = {5: "#f08c00", 20: "#2f9e44", 60: "#7048e8", 120: "#868e96"}

PERIODS = {"3개월": 63, "6개월": 126, "1년": 252, "2년": 504}


KRX_LIST_URL = "https://kind.krx.co.kr/corpgeneral/corpList.do?method=download&searchType=13"
KRX_LIST_FILE = Path(__file__).parent / "krx_list.csv"
KRX_MARKETS = {"유가": ("코스피", ".KS"), "코스닥": ("코스닥", ".KQ")}  # 코넥스는 야후 시세가 없어 제외
KR_CODE = re.compile(r"\d[0-9A-Z]{5}")  # 국내 종목 코드 (신규 상장분은 영문자 포함)
MAX_RESULTS = 30


# ── 데이터 ─────────────────────────────────────────────────────
def candidate_symbols(query: str) -> list[str]:
    """입력값을 yfinance 심볼 후보로 바꾼다. 국내 6자리 코드는 코스피/코스닥 순으로 시도."""
    q = query.strip().upper()
    if KR_CODE.fullmatch(q):
        return [f"{q}.KS", f"{q}.KQ"]
    return [q]


@st.cache_data(ttl=86400, show_spinner=False)
def load_krx_list() -> pd.DataFrame:
    """한국거래소 상장법인 목록(회사명·코드·시장). 한글 이름 검색에 쓴다. ETF는 들어 있지 않다.

    거래소 사이트는 해외 클라우드 서버의 요청을 받지 않는다. 그럴 때는 저장소에 함께
    넣어 둔 목록(krx_list.csv)을 쓴다. 이 파일은 update_krx_list.py로 갱신한다.
    """
    try:
        out = fetch_krx_list(timeout=6)
    except Exception:
        out = pd.read_csv(KRX_LIST_FILE, dtype=str)
    out["key"] = out["name"].map(normalize)
    return out.reset_index(drop=True)


def fetch_krx_list(timeout: float = 20) -> pd.DataFrame:
    resp = requests.get(KRX_LIST_URL, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
    resp.raise_for_status()
    df = pd.read_html(io.BytesIO(resp.content), encoding="euc-kr", converters={"종목코드": str})[0]
    df = df[df["시장구분"].isin(KRX_MARKETS)]
    code = df["종목코드"].str.strip().str.upper()
    return pd.DataFrame({
        "name": df["회사명"].str.strip(),
        "code": code,
        "market": df["시장구분"].map(lambda m: KRX_MARKETS[m][0]),
        "symbol": code + df["시장구분"].map(lambda m: KRX_MARKETS[m][1]),
    })


def krx_list() -> pd.DataFrame:
    """목록을 못 받아도 앱은 계속 돌게 한다 (실패는 캐시되지 않아 다음 실행 때 다시 시도)."""
    try:
        return load_krx_list()
    except Exception:
        return pd.DataFrame(columns=["name", "code", "market", "symbol", "key"])


@st.cache_data(ttl=3600, show_spinner=False)
def yahoo_search(query: str) -> list[dict]:
    """야후 종목 검색. 영문 이름·티커용 (한글 검색어는 결과가 없다)."""
    quotes = yf.Search(query, max_results=10, news_count=0).quotes
    return [
        {
            "symbol": q["symbol"],
            "name": q.get("shortname") or q.get("longname") or q["symbol"],
            "market": q.get("exchDisp") or "",
        }
        for q in quotes
        if q.get("symbol") and q.get("quoteType") in ("EQUITY", "ETF", "INDEX")
    ]


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def search_candidates(query: str) -> list[dict]:
    """이름·코드·티커 어느 것이든 받아 종목 후보 목록을 만든다. 앞에 올수록 잘 맞는 후보."""
    q = query.strip()
    krx = krx_list()

    # 1) 국내 종목 코드
    if KR_CODE.fullmatch(q.upper()):
        hit = krx[krx["code"] == q.upper()]
        if not hit.empty:
            return hit[["symbol", "name", "market"]].to_dict("records")
        symbol, _ = resolve(q)  # 목록에 없는 코드 (ETF 등)
        return [{"symbol": symbol, "name": load_meta(symbol)["name"], "market": ""}] if symbol else []

    # 2) 국내 종목 이름: 완전 일치 → 앞부분 일치 → 포함 순
    key = normalize(q)
    exact = krx[krx["key"] == key]
    starts = krx[krx["key"].str.startswith(key) & (krx["key"] != key)].sort_values("name")
    contains = krx[krx["key"].str.contains(key, regex=False) & ~krx["key"].str.startswith(key)].sort_values("name")
    cols = ["symbol", "name", "market"]
    results = exact[cols].to_dict("records")
    partial = pd.concat([starts, contains])[cols].to_dict("records")

    if re.search(r"[가-힣]", q):
        return (results + partial)[:MAX_RESULTS]

    # 3) 영문 이름·티커: 야후 검색 결과를 국내 부분 일치보다 앞에 둔다
    try:
        yahoo = yahoo_search(q)
    except Exception:
        yahoo = []
    kr_names = dict(zip(krx["symbol"], krx["name"]))
    for item in yahoo:
        item = dict(item, name=kr_names.get(item["symbol"], item["name"]))
        if item["symbol"].upper() == q.upper():
            results.insert(0, item)  # 티커를 정확히 입력한 경우
        else:
            results.append(item)
    results += partial

    seen, unique = set(), []
    for item in results:
        if item["symbol"] not in seen:
            seen.add(item["symbol"])
            unique.append(item)
    if unique:
        return unique[:MAX_RESULTS]

    # 4) 검색에 안 잡히는 티커는 직접 조회
    if " " not in q:
        symbol, _ = resolve(q)
        if symbol:
            return [{"symbol": symbol, "name": load_meta(symbol)["name"], "market": ""}]
    return []


@st.cache_data(ttl=600, show_spinner=False)
def load_prices(symbol: str) -> pd.DataFrame:
    """일봉 5년치. 120일선 등 긴 지표의 초기 구간을 채우려고 화면 표시 기간보다 길게 받는다."""
    df = yf.Ticker(symbol).history(period="5y", interval="1d", auto_adjust=True)
    if df.empty:
        return df
    df.index = pd.to_datetime(df.index).tz_localize(None).normalize()
    df = df[["Open", "High", "Low", "Close", "Volume"]]
    return df.dropna(subset=["Close"])


@st.cache_data(ttl=3600, show_spinner=False)
def load_meta(symbol: str) -> dict:
    try:
        info = yf.Ticker(symbol).info
        return {
            "name": info.get("shortName") or info.get("longName") or symbol,
            "currency": info.get("currency") or "",
            "type": info.get("quoteType") or "",
        }
    except Exception:
        return {"name": symbol, "currency": "", "type": ""}


def resolve(query: str) -> tuple[str | None, pd.DataFrame]:
    """후보 중 실제 종목을 고른다.

    야후는 국내 종목을 반대 시장 접미사(.KS/.KQ)로 조회해도 갱신이 멈춘 유령 시세를
    돌려준다(종류가 MUTUALFUND로 표시됨). 그래서 후보를 모두 받아 유령을 걸러 내고
    가장 최근까지 갱신된 쪽을 쓴다.
    """
    found = []
    for symbol in candidate_symbols(query):
        try:
            df = load_prices(symbol)
        except Exception:
            continue
        if not df.empty:
            found.append((symbol, df))
    if not found:
        return None, pd.DataFrame()
    if len(found) > 1:
        real = [f for f in found if load_meta(f[0])["type"] != "MUTUALFUND"]
        found = real or found
    return max(found, key=lambda f: f[1].index[-1])


# ── 지표 계산 ──────────────────────────────────────────────────
def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    close = out["Close"]

    # RSI (Wilder 평활)
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / RSI_PERIOD, min_periods=RSI_PERIOD, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / RSI_PERIOD, min_periods=RSI_PERIOD, adjust=False).mean()
    out["RSI"] = 100 - 100 / (1 + gain / loss)

    # MACD
    ema_fast = close.ewm(span=MACD_FAST, adjust=False).mean()
    ema_slow = close.ewm(span=MACD_SLOW, adjust=False).mean()
    out["MACD"] = ema_fast - ema_slow
    out["MACD_signal"] = out["MACD"].ewm(span=MACD_SIGNAL, adjust=False).mean()
    out["MACD_hist"] = out["MACD"] - out["MACD_signal"]

    # 이동평균선
    for w in MA_WINDOWS:
        out[f"MA{w}"] = close.rolling(w).mean()

    # 볼린저 밴드
    mid = close.rolling(BB_WINDOW).mean()
    std = close.rolling(BB_WINDOW).std(ddof=0)
    out["BB_mid"] = mid
    out["BB_upper"] = mid + BB_STD * std
    out["BB_lower"] = mid - BB_STD * std

    # 거래량 평균
    out["VOL_avg"] = out["Volume"].rolling(VOL_WINDOW).mean()
    return out


def buy_signals(df: pd.DataFrame) -> list[dict]:
    """최근 봉 기준 매수 신호 5종. 값이 없으면(데이터 부족) 꺼짐으로 처리한다."""
    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) > 1 else last

    def ok(*values) -> bool:
        return all(pd.notna(v) for v in values)

    signals = []

    on = ok(last.RSI) and last.RSI <= RSI_OVERSOLD
    signals.append({
        "name": "RSI",
        "on": on,
        "rule": f"RSI {RSI_OVERSOLD} 이하 (과매도)",
        "value": f"RSI {last.RSI:.1f}" if ok(last.RSI) else "데이터 부족",
    })

    on = ok(last.MACD, last.MACD_signal) and last.MACD > last.MACD_signal
    signals.append({
        "name": "MACD",
        "on": on,
        "rule": "MACD선이 시그널선 위",
        "value": f"MACD {last.MACD:.2f} / 시그널 {last.MACD_signal:.2f}" if ok(last.MACD) else "데이터 부족",
    })

    on = ok(last.MA5, last.MA20) and last.Close > last.MA20 and last.MA5 > last.MA20
    signals.append({
        "name": "이동평균선",
        "on": on,
        "rule": "종가 > 20일선, 5일선 > 20일선",
        "value": f"5일 {last.MA5:,.2f} / 20일 {last.MA20:,.2f}" if ok(last.MA5, last.MA20) else "데이터 부족",
    })

    on = ok(last.BB_lower) and last.Close <= last.BB_lower
    if ok(last.BB_lower, last.BB_upper) and last.BB_upper > last.BB_lower:
        pct_b = (last.Close - last.BB_lower) / (last.BB_upper - last.BB_lower) * 100
        value = f"밴드 내 위치 {pct_b:.0f}% (0=하단, 100=상단)"
    else:
        value = "데이터 부족"
    signals.append({
        "name": "볼린저 밴드",
        "on": on,
        "rule": "종가가 하단 밴드 이하",
        "value": value,
    })

    on = (
        ok(last.VOL_avg)
        and last.VOL_avg > 0
        and last.Volume >= VOL_SPIKE * last.VOL_avg
        and last.Close > prev.Close
    )
    signals.append({
        "name": "거래량",
        "on": on,
        "rule": f"{VOL_WINDOW}일 평균의 {VOL_SPIKE}배 이상 + 상승 마감",
        "value": f"평균 대비 {last.Volume / last.VOL_avg:.2f}배" if ok(last.VOL_avg) and last.VOL_avg > 0 else "데이터 부족",
    })
    return signals


# ── 차트 ───────────────────────────────────────────────────────
def build_chart(df: pd.DataFrame, show_ma: list[int], show_bb: bool) -> go.Figure:
    fig = make_subplots(
        rows=4,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.5, 0.15, 0.15, 0.2],
        subplot_titles=("가격 · 이동평균선 · 볼린저 밴드", "거래량", f"RSI ({RSI_PERIOD})", "MACD"),
    )

    # 1) 가격
    if show_bb:
        fig.add_trace(go.Scatter(x=df.index, y=df.BB_upper, name="볼린저 상단",
                                 line=dict(color="rgba(100,100,100,0.5)", width=1)), row=1, col=1)
        fig.add_trace(go.Scatter(x=df.index, y=df.BB_lower, name="볼린저 하단",
                                 line=dict(color="rgba(100,100,100,0.5)", width=1),
                                 fill="tonexty", fillcolor="rgba(130,130,130,0.10)"), row=1, col=1)
    fig.add_trace(go.Candlestick(
        x=df.index, open=df.Open, high=df.High, low=df.Low, close=df.Close, name="가격",
        increasing=dict(line=dict(color=UP_COLOR), fillcolor=UP_COLOR),
        decreasing=dict(line=dict(color=DOWN_COLOR), fillcolor=DOWN_COLOR),
    ), row=1, col=1)
    for w in show_ma:
        fig.add_trace(go.Scatter(x=df.index, y=df[f"MA{w}"], name=f"{w}일선",
                                 line=dict(color=MA_COLORS[w], width=1.3)), row=1, col=1)

    # 2) 거래량
    vol_colors = [UP_COLOR if c >= o else DOWN_COLOR for o, c in zip(df.Open, df.Close)]
    fig.add_trace(go.Bar(x=df.index, y=df.Volume, name="거래량", marker_color=vol_colors,
                         showlegend=False), row=2, col=1)
    fig.add_trace(go.Scatter(x=df.index, y=df.VOL_avg, name=f"거래량 {VOL_WINDOW}일 평균",
                             line=dict(color="#f08c00", width=1.2)), row=2, col=1)

    # 3) RSI
    fig.add_trace(go.Scatter(x=df.index, y=df.RSI, name="RSI",
                             line=dict(color="#7048e8", width=1.4), showlegend=False), row=3, col=1)
    fig.add_hline(y=RSI_OVERBOUGHT, line=dict(color=UP_COLOR, width=1, dash="dot"), row=3, col=1)
    fig.add_hline(y=RSI_OVERSOLD, line=dict(color=DOWN_COLOR, width=1, dash="dot"), row=3, col=1)
    fig.update_yaxes(range=[0, 100], tickvals=[RSI_OVERSOLD, 50, RSI_OVERBOUGHT], row=3, col=1)

    # 4) MACD
    hist_colors = [UP_COLOR if v >= 0 else DOWN_COLOR for v in df.MACD_hist.fillna(0)]
    fig.add_trace(go.Bar(x=df.index, y=df.MACD_hist, name="MACD 히스토그램",
                         marker_color=hist_colors, showlegend=False), row=4, col=1)
    fig.add_trace(go.Scatter(x=df.index, y=df.MACD, name="MACD",
                             line=dict(color="#1971c2", width=1.4)), row=4, col=1)
    fig.add_trace(go.Scatter(x=df.index, y=df.MACD_signal, name="시그널",
                             line=dict(color="#f08c00", width=1.4)), row=4, col=1)

    # 휴장일(주말·공휴일) 공백 제거
    all_days = pd.date_range(df.index[0], df.index[-1], freq="D")
    closed = all_days.difference(df.index)
    fig.update_xaxes(rangebreaks=[dict(values=closed.strftime("%Y-%m-%d").tolist())])

    fig.update_layout(
        height=900,
        margin=dict(l=10, r=10, t=60, b=10),
        hovermode="x unified",
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.03, x=0),
        bargap=0.15,
    )
    return fig


# ── 화면 ───────────────────────────────────────────────────────
st.set_page_config(page_title="기술적 지표 대시보드", page_icon="📈", layout="wide")
st.title("📈 기술적 지표 대시보드")

with st.sidebar:
    st.header("종목 검색")
    query = st.text_input(
        "종목 이름 · 코드 · 티커",
        value="삼성전자",
        help="이름(예: 삼성전자, 카카오, Apple) · 국내 6자리 코드(예: 005930) · 해외 티커(예: AAPL)",
    )
    candidates = []
    if query.strip():
        with st.spinner("종목을 찾는 중..."):
            candidates = search_candidates(query)
    choice = None
    if len(candidates) == 1:
        choice = candidates[0]
    elif candidates:
        choice = st.selectbox(
            f"검색 결과 {len(candidates)}건",
            candidates,
            format_func=lambda c: " · ".join(x for x in (c["name"], c["symbol"], c["market"]) if x),
            key=f"pick_{query.strip()}",
        )
        if len(candidates) == MAX_RESULTS:
            st.caption(f"상위 {MAX_RESULTS}건만 표시합니다. 이름을 더 길게 입력해 보세요.")
    period_label = st.selectbox("차트 기간", list(PERIODS), index=1)
    show_ma = st.multiselect(
        "이동평균선", MA_WINDOWS, default=[5, 20, 60], format_func=lambda w: f"{w}일"
    )
    show_bb = st.checkbox("볼린저 밴드 표시", value=True)

if not query.strip():
    st.info("왼쪽에서 종목 이름이나 코드를 입력하세요.")
    st.stop()

if choice is None:
    message = f"'{query}' 종목을 찾지 못했습니다. 이름이나 코드를 확인해 주세요."
    if re.search(r"[가-힣]", query):
        if krx_list().empty:
            message = "국내 종목 목록을 불러오지 못해 한글 이름 검색을 할 수 없습니다. 종목 코드로 검색해 주세요."
        else:
            message += " 한글 이름은 국내 상장 기업만 검색됩니다. ETF와 해외 종목은 코드·티커나 영문 이름으로 찾아 주세요."
    st.error(message)
    st.stop()

symbol = choice["symbol"]
with st.spinner("시세를 불러오는 중..."):
    try:
        raw = load_prices(symbol)
    except Exception:
        raw = pd.DataFrame()

if raw.empty:
    st.error(f"{choice['name']} ({symbol})의 시세를 야후 파이낸스에서 불러오지 못했습니다.")
    st.stop()

if len(raw) < 30:
    st.warning("상장 기간이 짧아 일부 지표가 계산되지 않을 수 있습니다.")

meta = dict(load_meta(symbol), name=choice["name"])
data = add_indicators(raw)
view = data.tail(PERIODS[period_label])
last = data.iloc[-1]
prev_close = data["Close"].iloc[-2] if len(data) > 1 else last.Close
change = last.Close - prev_close
change_pct = change / prev_close * 100 if prev_close else 0.0

st.subheader(f"{meta['name']} ({symbol})")
st.caption(
    f"기준일 {data.index[-1]:%Y-%m-%d} · 일봉 · 수정주가 기준"
    + (f" · 통화 {meta['currency']}" if meta["currency"] else "")
)

signals = buy_signals(data)
on_count = sum(s["on"] for s in signals)

c1, c2, c3, c4 = st.columns(4)
c1.metric("현재가", f"{last.Close:,.2f}", f"{change:+,.2f} ({change_pct:+.2f}%)", delta_color="red" if change >= 0 else "blue")
c2.metric("매수 신호", f"{on_count} / {len(signals)}")
c3.metric("RSI", f"{last.RSI:.1f}" if pd.notna(last.RSI) else "-")
c4.metric("거래량", f"{last.Volume:,.0f}")

st.markdown("#### 매수 신호")
st.progress(on_count / len(signals))
cols = st.columns(len(signals))
for col, s in zip(cols, signals):
    with col.container(border=True):
        st.markdown(f"**{s['name']}**")
        st.markdown("🟢 **켜짐**" if s["on"] else "⚪ 꺼짐")
        st.caption(f"조건: {s['rule']}")
        st.caption(f"현재: {s['value']}")

st.plotly_chart(build_chart(view, sorted(show_ma), show_bb), width="stretch")

with st.expander("최근 지표 값 보기"):
    table_cols = ["Close", "Volume", "RSI", "MACD", "MACD_signal", "MA5", "MA20", "MA60", "MA120",
                  "BB_upper", "BB_lower"]
    table = view[table_cols].tail(30).iloc[::-1]
    table.index = table.index.strftime("%Y-%m-%d")
    st.dataframe(table.style.format("{:,.2f}"), width="stretch")

st.caption(
    "장중에는 마지막 봉이 아직 확정되지 않아 신호가 바뀔 수 있습니다. "
    "이 화면은 지표를 기계적으로 계산한 참고 자료이며 투자 권유가 아닙니다."
)
