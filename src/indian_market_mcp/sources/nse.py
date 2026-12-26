from __future__ import annotations

import asyncio
from urllib.parse import urlencode
from curl_cffi.requests import AsyncSession
from .cache import cached

BASE = "https://www.nseindia.com"
API = f"{BASE}/api"

_session: AsyncSession | None = None
_initialized = False


async def _get_session() -> AsyncSession:
    global _session, _initialized
    if _session is None:
        _session = AsyncSession(impersonate="chrome")
    if not _initialized:
        await _session.get(BASE)
        _initialized = True
        await asyncio.sleep(1)
    return _session


async def _fetch(path: str, params: dict | None = None) -> dict:
    session = await _get_session()
    url = f"{API}/{path}"
    if params:
        url = f"{url}?{urlencode(params)}"
    resp = await session.get(url)
    if resp.status_code == 403:
        global _initialized
        _initialized = False
        session = await _get_session()
        resp = await session.get(url)
    if resp.status_code != 200:
        raise Exception(f"NSE API error {resp.status_code} for {path}")
    return resp.json()


# ── Stock Quote (NSE blocked → use yfinance) ─────────────────

@cached(ttl=60)
async def get_quote(symbol: str) -> dict:
    try:
        return await _fetch("quote-equity", {"symbol": symbol.upper()})
    except Exception:
        return await asyncio.to_thread(_yf_quote, symbol)


def _yf_chart_quote(ticker: str) -> dict:
    """Latest session's prices from Yahoo's price-history endpoint.

    Yahoo refuses its company-info endpoint (Ticker.info) on some cloud hosts and
    returns blanks; price history still works there. Raises if there is no data.
    """
    import yfinance as yf
    t = yf.Ticker(ticker)
    df = t.history(period="5d", auto_adjust=False)
    if not df.empty:
        df = df.dropna(subset=["Close"])
    if df.empty:
        raise ValueError(f"No price data available for {ticker}")
    meta = t.history_metadata or {}
    row = df.iloc[-1]
    last = round(float(row["Close"]), 2)
    # chartPreviousClose is the close before the whole range, not before the last
    # session, so it is only usable when Yahoo returns a single row.
    prev = df["Close"].iloc[-2] if len(df) > 1 else meta.get("chartPreviousClose")
    prev = round(float(prev), 2) if prev else None
    return {
        "name": meta.get("longName") or meta.get("shortName") or "",
        "last": last,
        "previousClose": prev,
        "change": round(last - prev, 2) if prev else None,
        "pChange": round((last - prev) / prev * 100, 2) if prev else None,
        "open": round(float(row["Open"]), 2),
        "high": round(float(row["High"]), 2),
        "low": round(float(row["Low"]), 2),
        "volume": int(row["Volume"]),
        "yearHigh": meta.get("fiftyTwoWeekHigh"),
        "yearLow": meta.get("fiftyTwoWeekLow"),
    }


def _yf_quote(symbol: str) -> dict:
    q = _yf_chart_quote(f"{symbol.upper()}.NS")
    return {
        "info": {"companyName": q["name"], "symbol": symbol.upper()},
        "priceInfo": {
            "lastPrice": q["last"],
            "change": q["change"],
            "pChange": q["pChange"],
            "open": q["open"],
            "close": q["previousClose"],
            "intraDayHighLow": {"max": q["high"], "min": q["low"]},
            "weekHighLow": {"max": q["yearHigh"], "min": q["yearLow"]},
        },
        "securityWiseDP": {"quantityTraded": q["volume"]},
    }


# ── Search (NSE blocked → use yfinance) ──────────────────────

@cached(ttl=120)
async def search_stock(query: str) -> dict:
    try:
        return await _fetch("search/autocomplete", {"q": query})
    except Exception:
        return _yf_search(query)


def _yf_search(query: str) -> dict:
    import yfinance as yf
    results = []
    for suffix in [".NS", ".BO"]:
        try:
            t = yf.Ticker(f"{query.upper()}{suffix}")
            info = t.info
            if info.get("regularMarketPrice") or info.get("currentPrice"):
                results.append({
                    "symbol": info.get("symbol", "").replace(".NS", "").replace(".BO", ""),
                    "symbol_info": info.get("longName", info.get("shortName", "")),
                })
        except Exception:
            pass
    return {"symbols": results}


# ── Derivative Quote (NSE blocked → use yfinance for basic) ──

@cached(ttl=60)
async def get_quote_derivative(symbol: str) -> dict:
    try:
        return await _fetch("quote-derivative", {"symbol": symbol.upper()})
    except Exception:
        return {"stocks": [], "info": {"symbol": symbol.upper()}, "error": "Derivative data temporarily unavailable from NSE. Try during market hours."}


# ── Option Chain (NSE blocked → return helpful error) ────────

@cached(ttl=120)
async def get_option_chain_index(symbol: str) -> dict:
    try:
        return await _fetch("option-chain-indices", {"symbol": symbol.upper()})
    except Exception:
        return {"records": {"expiryDates": [], "underlyingValue": None, "strikePrices": [], "data": []}, "filtered": {"CE": {"totOI": 0}, "PE": {"totOI": 0}, "data": []}, "error": "Option chain temporarily unavailable from NSE. Works during market hours."}


@cached(ttl=120)
async def get_option_chain_equity(symbol: str) -> dict:
    try:
        return await _fetch("option-chain-equities", {"symbol": symbol.upper()})
    except Exception:
        return {"records": {"expiryDates": [], "data": []}, "filtered": {"CE": {"totOI": 0}, "PE": {"totOI": 0}, "data": []}, "error": "Option chain temporarily unavailable from NSE. Works during market hours."}


# ── Index Data (NSE blocked → extract from allIndices, then Yahoo) ──

# NSE index name → Yahoo symbol, for when NSE refuses the request
YF_INDICES = {
    "NIFTY 50": "^NSEI",
    "NIFTY NEXT 50": "^NSMIDCP",
    "NIFTY 100": "^CNX100",
    "NIFTY 200": "^CNX200",
    "NIFTY 500": "^CRSLDX",
    "NIFTY MIDCAP 50": "^NSEMDCP50",
    "NIFTY MIDCAP 100": "NIFTY_MIDCAP_100.NS",
    "NIFTY MIDCAP SELECT": "NIFTY_MID_SELECT.NS",
    "NIFTY SMALLCAP 100": "^CNXSC",
    "NIFTY BANK": "^NSEBANK",
    "NIFTY PRIVATE BANK": "NIFTY_PVT_BANK.NS",
    "NIFTY PSU BANK": "^CNXPSUBANK",
    "NIFTY FINANCIAL SERVICES": "NIFTY_FIN_SERVICE.NS",
    "NIFTY IT": "^CNXIT",
    "NIFTY AUTO": "^CNXAUTO",
    "NIFTY PHARMA": "^CNXPHARMA",
    "NIFTY HEALTHCARE INDEX": "NIFTY_HEALTHCARE.NS",
    "NIFTY FMCG": "^CNXFMCG",
    "NIFTY CONSUMER DURABLES": "NIFTY_CONSR_DURBL.NS",
    "NIFTY METAL": "^CNXMETAL",
    "NIFTY OIL & GAS": "NIFTY_OIL_AND_GAS.NS",
    "NIFTY ENERGY": "^CNXENERGY",
    "NIFTY REALTY": "^CNXREALTY",
    "NIFTY MEDIA": "^CNXMEDIA",
    "NIFTY INFRASTRUCTURE": "^CNXINFRA",
    "INDIA VIX": "^INDIAVIX",
}


async def _yf_all_indices() -> dict:
    limit = asyncio.Semaphore(5)

    async def one(name: str, ticker: str) -> dict | None:
        async with limit:
            try:
                q = await asyncio.to_thread(_yf_chart_quote, ticker)
            except Exception:
                return None
        return {
            "index": name,
            "last": q["last"],
            "variation": q["change"],
            "percentChange": q["pChange"],
            "open": q["open"],
            "high": q["high"],
            "low": q["low"],
            "previousClose": q["previousClose"],
        }

    rows = await asyncio.gather(*(one(n, s) for n, s in YF_INDICES.items()))
    rows = [r for r in rows if r]
    if not rows:
        raise Exception("Index data unavailable from both NSE and Yahoo Finance")
    return {"data": rows}


@cached(ttl=60)
async def get_index_data(index: str) -> dict:
    try:
        return await _fetch("equity-stockIndices", {"index": index})
    except Exception:
        all_data = await get_all_indices()
        for idx in all_data.get("data", []):
            if idx.get("index", "").upper() == index.upper():
                return {
                    "metadata": {
                        "last": idx.get("last"),
                        "open": idx.get("open"),
                        "high": idx.get("high"),
                        "low": idx.get("low"),
                        "previousClose": idx.get("previousClose"),
                        "change": idx.get("variation"),
                        "percChange": idx.get("percentChange"),
                    },
                    "advance": {},
                    "data": [],
                }
        return {"metadata": {}, "data": [], "error": f"Index {index} not found"}


@cached(ttl=300)
async def get_all_indices() -> dict:
    try:
        return await _fetch("allIndices")
    except Exception:
        return await _yf_all_indices()


# ── FII/DII (NSE blocked → use moneycontrol or return empty) ─

@cached(ttl=120)
async def get_fii_dii() -> dict:
    try:
        return await _fetch("fipiitrddata")
    except Exception:
        return {"error": "FII/DII data temporarily unavailable from NSE. Try during market hours."}


@cached(ttl=300)
async def get_market_status() -> dict:
    return await _fetch("marketStatus")


@cached(ttl=120)
async def get_gainers_losers() -> dict:
    return await _fetch("live-analysis-variations", {"index": "gainers"})


@cached(ttl=120)
async def get_top_losers() -> dict:
    return await _fetch("live-analysis-variations", {"index": "losers"})


@cached(ttl=300)
async def get_advances_declines() -> dict:
    return await _fetch("market-data-pre-open", {"key": "ALL"})


@cached(ttl=600)
async def get_ipo_current() -> dict:
    return await _fetch("all-upcoming-issues", {"type": "ipo"})


@cached(ttl=600)
async def get_ipo_past() -> dict:
    try:
        return await _fetch("all-past-issues", {"type": "ipo"})
    except Exception:
        return {"data": [], "error": "Past IPO data temporarily unavailable."}


@cached(ttl=300)
async def get_etf_list() -> dict:
    return await _fetch("etf")


@cached(ttl=300)
async def get_corporate_actions(symbol: str) -> dict:
    return await _fetch("corporates-corporateActions", {"index": "equities", "symbol": symbol.upper()})


@cached(ttl=600)
async def get_sgb_list() -> dict:
    return await _fetch("sovereign-gold-bonds")


@cached(ttl=300)
async def get_currency_data() -> dict:
    try:
        return await _fetch("currency-derivatives-data")
    except Exception:
        return {"error": "Currency derivatives data temporarily unavailable."}


@cached(ttl=300)
async def get_historical(symbol: str, series: str = "EQ", from_date: str = "", to_date: str = "") -> dict:
    params = {"symbol": symbol.upper(), "series": f'["{series}"]'}
    if from_date:
        params["from"] = from_date
    if to_date:
        params["to"] = to_date
    try:
        return await _fetch("historical/cm/equity", params)
    except Exception:
        return _yf_historical(symbol, from_date, to_date)


def _yf_historical(symbol: str, from_date: str = "", to_date: str = "") -> dict:
    import yfinance as yf
    from datetime import date, timedelta
    ticker = yf.Ticker(f"{symbol.upper()}.NS")
    kwargs = {"period": "6mo"}
    if from_date and to_date:
        parts_from = from_date.split("-")
        parts_to = to_date.split("-")
        if len(parts_from) == 3 and len(parts_to) == 3:
            # Yahoo excludes the end date, so ask for one day more
            end = date(int(parts_to[2]), int(parts_to[1]), int(parts_to[0])) + timedelta(days=1)
            kwargs = {
                "start": f"{parts_from[2]}-{parts_from[1]}-{parts_from[0]}",
                "end": end.isoformat(),
            }
    df = ticker.history(auto_adjust=False, **kwargs)
    data = []
    for idx, row in df.iterrows():
        data.append({
            "CH_TIMESTAMP": idx.strftime("%Y-%m-%d"),
            "CH_OPENING_PRICE": round(row["Open"], 2),
            "CH_TRADE_HIGH_PRICE": round(row["High"], 2),
            "CH_TRADE_LOW_PRICE": round(row["Low"], 2),
            "CH_CLOSING_PRICE": round(row["Close"], 2),
            "CH_TOT_TRADED_QTY": int(row["Volume"]),
        })
    return {"data": data}


@cached(ttl=300)
async def get_index_historical(index: str, from_date: str = "", to_date: str = "") -> dict:
    params = {"indexType": index}
    if from_date:
        params["from"] = from_date
    if to_date:
        params["to"] = to_date
    try:
        return await _fetch("historical/indicesHistory", params)
    except Exception:
        return await asyncio.to_thread(_yf_index_historical, index, from_date, to_date)


def _yf_index_historical(index: str, from_date: str = "", to_date: str = "") -> dict:
    import yfinance as yf
    from datetime import datetime, timedelta

    empty = {"data": {"indexCloseOnlineRecords": []}}
    ticker = YF_INDICES.get(index.upper())
    if not ticker:
        return {**empty, "error": f"No history available for index {index}. Available: {', '.join(YF_INDICES)}"}
    kwargs = {"period": "6mo"}
    if from_date and to_date:
        start = datetime.strptime(from_date, "%d-%m-%Y")
        end = datetime.strptime(to_date, "%d-%m-%Y") + timedelta(days=1)  # Yahoo excludes the end date
        kwargs = {"start": start.strftime("%Y-%m-%d"), "end": end.strftime("%Y-%m-%d")}
    df = yf.Ticker(ticker).history(auto_adjust=False, **kwargs)
    if df.empty:
        return {**empty, "error": f"Yahoo Finance has no history for {index} in this period."}
    records = [
        {
            "EOD_INDEX_NAME": index.upper(),
            "EOD_TIMESTAMP": idx.strftime("%Y-%m-%d"),
            "EOD_OPEN_INDEX_VAL": round(float(row["Open"]), 2),
            "EOD_HIGH_INDEX_VAL": round(float(row["High"]), 2),
            "EOD_LOW_INDEX_VAL": round(float(row["Low"]), 2),
            "EOD_CLOSE_INDEX_VAL": round(float(row["Close"]), 2),
        }
        for idx, row in df.iterrows()
    ]
    return {"data": {"indexCloseOnlineRecords": records}}


@cached(ttl=120)
async def get_sector_performance() -> dict:
    return await get_all_indices()


@cached(ttl=120)
async def get_52week_high() -> dict:
    return await _fetch("live-analysis-52Week", {"index": "high"})


@cached(ttl=120)
async def get_52week_low() -> dict:
    return await _fetch("live-analysis-52Week", {"index": "low"})


@cached(ttl=120)
async def get_most_active_by_volume() -> dict:
    return await _fetch("live-analysis-most-active-securities", {"index": "volume"})


@cached(ttl=120)
async def get_most_active_by_value() -> dict:
    return await _fetch("live-analysis-most-active-securities", {"index": "value"})


# ── Corporate endpoints (some blocked → graceful fallback) ───

@cached(ttl=600)
async def get_shareholding(symbol: str) -> dict:
    try:
        return await _fetch("corporates-shareholding", {"index": "equities", "symbol": symbol.upper()})
    except Exception:
        return {"error": "Shareholding data temporarily unavailable from NSE."}


@cached(ttl=600)
async def get_board_meetings(symbol: str) -> dict:
    try:
        return await _fetch("corporates-boardMeetings", {"index": "equities", "symbol": symbol.upper()})
    except Exception:
        return {"error": "Board meetings data temporarily unavailable from NSE."}


@cached(ttl=600)
async def get_announcements(index: str = "equities", symbol: str = "") -> dict:
    params = {"index": index}
    if symbol:
        params["symbol"] = symbol.upper()
    try:
        return await _fetch("corporates-announcements", params)
    except Exception:
        return {"error": "Announcements data temporarily unavailable from NSE."}


@cached(ttl=300)
async def get_nifty500_list() -> dict:
    return await _fetch("equity-stockIndices", {"index": "NIFTY 500"})


@cached(ttl=600)
async def get_financial_results(symbol: str) -> dict:
    try:
        return await _fetch("corporates-financial-results-data", {"index": "equities", "symbol": symbol.upper()})
    except Exception:
        return {"error": "Financial results temporarily unavailable from NSE."}
