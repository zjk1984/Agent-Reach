# -*- coding: utf-8
"""Multi-source A-share quote fetch with retry and coverage tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from agent_reach.daily_run.retry_utils import retry_with_backoff

DEFAULT_QUOTE_SOURCES: tuple[str, ...] = (
    "eastmoney",
    "xueqiu",
    "sina",
    "tencent",
    "akshare",
)


def normalize_code(code: str) -> str:
    text = str(code).strip()
    if text.isdigit():
        return text.zfill(6)[-6:]
    return text


def code_to_xueqiu_symbol(code: str) -> str:
    text = code.strip().upper()
    for prefix in ("SH", "SZ", "BJ"):
        if text.startswith(prefix):
            return text
    text = text.zfill(6)
    if text.startswith(("5", "6", "9")):
        return f"SH{text}"
    if text.startswith(("4", "8")):
        return f"BJ{text}"
    return f"SZ{text}"


def code_to_market_prefix_symbol(code: str) -> str:
    """Lowercase market prefix symbol for Sina/Tencent (e.g. sh600000)."""
    upper = code_to_xueqiu_symbol(code)
    return upper[:2].lower() + upper[2:]


def code_to_eastmoney_secid(code: str) -> str:
    """Eastmoney secid: 1.{sh/sz/bj code}."""
    text = normalize_code(code)
    if text.startswith(("5", "6", "9")):
        market = "1"
    elif text.startswith(("4", "8")):
        market = "0"
    else:
        market = "0"
    return f"{market}.{text}"


_EASTMONEY_FIELDS = "f43,f44,f45,f46,f47,f48,f58,f60,f169,f170,f162,f168,f116"
_EASTMONEY_UA = "Mozilla/5.0 (compatible; AgentReach/1.0)"
_EASTMONEY_REFERER = "https://quote.eastmoney.com/"
_SINA_REFERER = "https://finance.sina.com.cn"
_TENCENT_REFERER = "https://finance.qq.com"


@dataclass
class _SourceFetchOutcome:
    quotes: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)


def _source_error(source: str, reason: str) -> str:
    return f"{source}: {reason}"


def _parse_eastmoney_change_pct(data: dict[str, Any]) -> Optional[float]:
    """Parse daily change % from Eastmoney push2 stock/get (f170 is pct * 100)."""
    raw = data.get("f170")
    if raw is not None:
        return round(float(raw) / 100.0, 2)
    raw_price = data.get("f43")
    prev_close = data.get("f60")
    if raw_price is not None and prev_close:
        price = float(raw_price) / 100.0
        prev = float(prev_close) / 100.0
        if prev > 0:
            return round((price - prev) / prev * 100, 2)
    return None


def _optional_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed <= 0 or parsed != parsed:
        return None
    return parsed


def _parse_eastmoney_nonneg(value: Any) -> Optional[float]:
    """Like _optional_float but keeps 0 (needed for volume/turnover suspension checks)."""
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if parsed < 0 or parsed != parsed:
        return None
    return parsed


def _parse_eastmoney_pe_ttm(data: dict[str, Any]) -> Optional[float]:
    raw = _optional_float(data.get("f162"))
    if raw is None:
        return None
    if raw > 10000:
        return None
    if raw > 500:
        return round(raw / 100.0, 2)
    return round(raw, 2)


def _parse_eastmoney_turnover(data: dict[str, Any]) -> Optional[float]:
    from agent_reach.daily_run.valuation_metrics import normalize_turnover_pct

    raw = _optional_float(data.get("f168"))
    if raw is None:
        return None
    if raw > 100:
        raw = raw / 100.0
    return normalize_turnover_pct(raw)


def _parse_eastmoney_market_cap(data: dict[str, Any]) -> Optional[float]:
    from agent_reach.daily_run.valuation_metrics import normalize_market_cap_yuan

    return normalize_market_cap_yuan(data.get("f116"))


def _parse_eastmoney_valuation(data: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    pe = _parse_eastmoney_pe_ttm(data)
    if pe is not None:
        out["pe_ttm"] = pe
    turnover = _parse_eastmoney_turnover(data)
    if turnover is not None:
        out["turnover_rate"] = turnover
    market_cap = _parse_eastmoney_market_cap(data)
    if market_cap is not None:
        out["market_capital"] = market_cap
    return out


def _fetch_eastmoney(codes: list[str], *, max_retries: int) -> _SourceFetchOutcome:
    """Per-symbol Eastmoney push2 API — lighter than AKShare full spot table."""
    import json
    import ssl
    import urllib.request

    out: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    ctx = ssl.create_default_context()

    def _fetch_one(code: str) -> Optional[dict[str, Any]]:
        secid = code_to_eastmoney_secid(code)
        url = (
            "https://push2.eastmoney.com/api/qt/stock/get"
            f"?secid={secid}&fields={_EASTMONEY_FIELDS}"
        )
        req = urllib.request.Request(
            url,
            headers={"User-Agent": _EASTMONEY_UA, "Referer": _EASTMONEY_REFERER},
        )
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        data = payload.get("data") or {}
        raw_price = data.get("f43")
        if raw_price is None:
            return None
        price = float(raw_price) / 100.0
        prev_raw = data.get("f60")
        prev_close = float(prev_raw) / 100.0 if prev_raw is not None else price
        row = {
            "code": normalize_code(code),
            "name": str(data.get("f58") or code),
            "price": price,
            "change_pct": _parse_eastmoney_change_pct(data),
            "reference_price": prev_close,
            "source": "eastmoney",
        }
        open_raw = data.get("f46")
        if open_raw is not None:
            open_px = round(float(open_raw) / 100.0, 2)
            if open_px > 0:
                row["open"] = open_px
        high_raw = data.get("f44")
        low_raw = data.get("f45")
        if high_raw is not None:
            row["day_high"] = round(float(high_raw) / 100.0, 2)
        if low_raw is not None:
            row["day_low"] = round(float(low_raw) / 100.0, 2)
        volume_lots = _parse_eastmoney_nonneg(data.get("f47"))
        if volume_lots is not None:
            row["volume"] = volume_lots * 100  # 手 -> 股
        amount = _parse_eastmoney_nonneg(data.get("f48"))
        if amount is not None:
            row["turnover"] = amount
        row.update(_parse_eastmoney_valuation(data))
        return row

    for code in codes:
        norm = normalize_code(code)
        try:
            row = retry_with_backoff(
                lambda c=code: _fetch_one(c),
                max_retries=max_retries,
                label=f"eastmoney_{norm}",
            )
        except Exception as exc:
            errors[norm] = _source_error("eastmoney", str(exc))
            continue
        if row and row.get("price"):
            out[norm] = row
        else:
            errors[norm] = _source_error("eastmoney", "empty_response")
    return _SourceFetchOutcome(quotes=out, errors=errors)


_VALUATION_KEYS = ("pe_ttm", "turnover_rate", "market_capital", "volume", "turnover")


def _merge_valuation_fields(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key in _VALUATION_KEYS:
        if out.get(key) is None and extra.get(key) is not None:
            out[key] = extra[key]
    return out


@dataclass
class QuoteFetchResult:
    quotes: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    sources_used: list[str] = field(default_factory=list)
    source_traces: dict[str, list[str]] = field(default_factory=dict)
    flags: dict[str, Any] = field(default_factory=dict)

    @property
    def coverage(self) -> float:
        return 0.0

    def coverage_for(self, codes: list[str]) -> float:
        if not codes:
            return 1.0
        unique = list(dict.fromkeys(normalize_code(c) for c in codes if c))
        if not unique:
            return 1.0
        hit = sum(1 for c in unique if c in self.quotes)
        return hit / len(unique)


def _append_trace(result: QuoteFetchResult, code: str, message: str) -> None:
    traces = result.source_traces.setdefault(code, [])
    if message not in traces:
        traces.append(message)


def _fetch_xueqiu(codes: list[str], *, max_retries: int) -> _SourceFetchOutcome:
    out: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}

    def _load_channel():
        from agent_reach.channels import xueqiu as xq_mod

        xq_mod._ensure_cookies()
        return xq_mod.XueqiuChannel()

    try:
        channel = retry_with_backoff(
            _load_channel, max_retries=max_retries, label="xueqiu_channel"
        )
    except Exception as exc:
        for code in codes:
            norm = normalize_code(code)
            errors[norm] = _source_error("xueqiu", str(exc))
        return _SourceFetchOutcome(quotes=out, errors=errors)

    for code in codes:
        norm = normalize_code(code)
        try:
            q = retry_with_backoff(
                lambda c=code: channel.get_stock_quote(code_to_xueqiu_symbol(c)),
                max_retries=max_retries,
                label=f"xueqiu_{code}",
            )
        except Exception as exc:
            errors[norm] = _source_error("xueqiu", str(exc))
            continue
        price = q.get("current")
        if price is None:
            errors[norm] = _source_error("xueqiu", "empty_response")
            continue
        out[norm] = {
            "code": norm,
            "name": q.get("name", norm),
            "price": float(price),
            "change_pct": float(q.get("percent") or 0),
            "reference_price": float(q.get("last_close") or price),
            "source": "xueqiu",
        }
        volume = q.get("volume")
        if volume is not None:
            try:
                out[norm]["volume"] = float(volume)
            except (TypeError, ValueError):
                pass
        amount = q.get("amount")
        if amount is not None:
            try:
                out[norm]["turnover"] = float(amount)
            except (TypeError, ValueError):
                pass
        pe = q.get("pe_ttm")
        if pe is not None:
            try:
                out[norm]["pe_ttm"] = float(pe)
            except (TypeError, ValueError):
                pass
        turnover = q.get("turnover_rate")
        if turnover is not None:
            try:
                out[norm]["turnover_rate"] = float(turnover)
            except (TypeError, ValueError):
                pass
        market_cap = q.get("market_capital")
        if market_cap is not None:
            try:
                out[norm]["market_capital"] = float(market_cap)
            except (TypeError, ValueError):
                pass
    return _SourceFetchOutcome(quotes=out, errors=errors)


def _parse_sina_stock_line(line: str, *, market_symbol: str) -> Optional[dict[str, Any]]:
    prefix = f"var hq_str_{market_symbol}="
    if not line.startswith(prefix):
        return None
    try:
        body = line.split('"', 1)[1].rsplit('"', 1)[0]
    except IndexError:
        return None
    if not body.strip():
        return None
    fields = body.split(",")
    if len(fields) < 4:
        return None
    try:
        price = float(fields[3])
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    name = fields[0].strip() or market_symbol
    prev_close: Optional[float] = None
    try:
        if fields[2]:
            prev_close = float(fields[2])
    except (TypeError, ValueError):
        prev_close = None
    change_pct: Optional[float] = None
    if prev_close and prev_close > 0:
        change_pct = round((price - prev_close) / prev_close * 100.0, 2)
    row: dict[str, Any] = {
        "code": normalize_code(market_symbol[2:]),
        "name": name,
        "price": round(price, 4),
        "change_pct": change_pct,
        "reference_price": prev_close or price,
        "source": "sina",
    }
    if len(fields) > 1 and fields[1]:
        try:
            open_px = float(fields[1])
            if open_px > 0:
                row["open"] = round(open_px, 4)
        except (TypeError, ValueError):
            pass
    if len(fields) > 4 and fields[4]:
        try:
            row["day_high"] = round(float(fields[4]), 4)
        except (TypeError, ValueError):
            pass
    if len(fields) > 5 and fields[5]:
        try:
            row["day_low"] = round(float(fields[5]), 4)
        except (TypeError, ValueError):
            pass
    if len(fields) > 8 and fields[8]:
        try:
            row["volume"] = float(fields[8])
        except (TypeError, ValueError):
            pass
    if len(fields) > 9 and fields[9]:
        try:
            row["turnover"] = float(fields[9])
        except (TypeError, ValueError):
            pass
    return row


def _fetch_sina(codes: list[str], *, max_retries: int) -> _SourceFetchOutcome:
    import urllib.request

    out: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    if not codes:
        return _SourceFetchOutcome()

    symbol_map = {normalize_code(c): code_to_market_prefix_symbol(c) for c in codes}

    def _fetch_batch() -> str:
        symbols = ",".join(symbol_map.values())
        url = f"https://hq.sinajs.cn/list={symbols}"
        req = urllib.request.Request(url, headers={"Referer": _SINA_REFERER})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("gbk", "replace")

    try:
        text = retry_with_backoff(_fetch_batch, max_retries=max_retries, label="sina_batch")
    except Exception as exc:
        for norm in symbol_map:
            errors[norm] = _source_error("sina", str(exc))
        return _SourceFetchOutcome(quotes=out, errors=errors)

    for line in text.splitlines():
        for norm, sym in symbol_map.items():
            if norm in out:
                continue
            if not line.startswith(f"var hq_str_{sym}="):
                continue
            row = _parse_sina_stock_line(line, market_symbol=sym)
            if row:
                out[norm] = row
            break

    for norm in symbol_map:
        if norm not in out:
            errors[norm] = _source_error("sina", "empty_response")
    return _SourceFetchOutcome(quotes=out, errors=errors)


def _parse_tencent_stock_line(line: str, *, market_symbol: str) -> Optional[dict[str, Any]]:
    prefix = f"v_{market_symbol}="
    if not line.startswith(prefix):
        return None
    try:
        body = line.split('"', 1)[1].rsplit('"', 1)[0]
    except IndexError:
        return None
    if not body.strip():
        return None
    fields = body.split("~")
    if len(fields) < 5:
        return None
    try:
        price = float(fields[3])
    except (TypeError, ValueError):
        return None
    if price <= 0:
        return None
    prev_close: Optional[float] = None
    try:
        if fields[4]:
            prev_close = float(fields[4])
    except (TypeError, ValueError):
        prev_close = None
    change_pct: Optional[float] = None
    if prev_close and prev_close > 0:
        change_pct = round((price - prev_close) / prev_close * 100.0, 2)
    name = fields[1].strip() if len(fields) > 1 else market_symbol
    row: dict[str, Any] = {
        "code": normalize_code(market_symbol[2:]),
        "name": name,
        "price": round(price, 4),
        "change_pct": change_pct,
        "reference_price": prev_close or price,
        "source": "tencent",
    }
    if len(fields) > 5 and fields[5]:
        try:
            open_px = float(fields[5])
            if open_px > 0:
                row["open"] = round(open_px, 4)
        except (TypeError, ValueError):
            pass
    if len(fields) > 6 and fields[6]:
        try:
            vol = float(fields[6])
            if vol >= 0:
                row["volume"] = vol * 100  # 手 -> 股
        except (TypeError, ValueError):
            pass
    return row


def _fetch_tencent(codes: list[str], *, max_retries: int) -> _SourceFetchOutcome:
    import urllib.request

    out: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    if not codes:
        return _SourceFetchOutcome()

    symbol_map = {normalize_code(c): code_to_market_prefix_symbol(c) for c in codes}

    def _fetch_batch() -> str:
        symbols = ",".join(symbol_map.values())
        url = f"https://qt.gtimg.cn/q={symbols}"
        req = urllib.request.Request(url, headers={"Referer": _TENCENT_REFERER})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read().decode("gbk", "replace")

    try:
        text = retry_with_backoff(_fetch_batch, max_retries=max_retries, label="tencent_batch")
    except Exception as exc:
        for norm in symbol_map:
            errors[norm] = _source_error("tencent", str(exc))
        return _SourceFetchOutcome(quotes=out, errors=errors)

    for line in text.splitlines():
        for norm, sym in symbol_map.items():
            if norm in out:
                continue
            if not line.startswith(f"v_{sym}="):
                continue
            row = _parse_tencent_stock_line(line, market_symbol=sym)
            if row:
                out[norm] = row
            break

    for norm in symbol_map:
        if norm not in out:
            errors[norm] = _source_error("tencent", "empty_response")
    return _SourceFetchOutcome(quotes=out, errors=errors)


def _fetch_akshare(codes: list[str], *, max_retries: int, ttl: int) -> _SourceFetchOutcome:
    from agent_reach.daily_run.akshare_adapter import fetch_quotes_batch

    out: dict[str, dict[str, Any]] = {}
    errors: dict[str, str] = {}
    try:
        batch = retry_with_backoff(
            lambda: fetch_quotes_batch(codes, ttl=ttl),
            max_retries=max_retries,
            label="akshare_batch",
        )
    except Exception as exc:
        for code in codes:
            norm = normalize_code(code)
            errors[norm] = _source_error("akshare", str(exc))
        return _SourceFetchOutcome(quotes=out, errors=errors)

    for code in codes:
        norm = normalize_code(code)
        row = batch.get(norm)
        if row and row.get("price"):
            merged = dict(row)
            merged["source"] = merged.get("source") or "akshare"
            out[norm] = merged
        else:
            errors[norm] = _source_error("akshare", "empty_response")
    return _SourceFetchOutcome(quotes=out, errors=errors)


def _xueqiu_degraded_flag() -> bool:
    from agent_reach.channels.xueqiu_hints import credential_state

    cred = credential_state()
    return not bool(cred.get("has_xq_a_token"))


def fetch_quotes_map(
    codes: list[str],
    config=None,
    *,
    settings: Optional[dict[str, Any]] = None,
) -> QuoteFetchResult:
    """Fetch quotes using configured source priority with retry."""
    from agent_reach.daily_run.settings import load_settings

    cfg = settings or load_settings()
    qcfg = cfg.get("quote_fetch") or {}
    order = qcfg.get("sources") or list(DEFAULT_QUOTE_SOURCES)
    max_retries = int(qcfg.get("max_retries", 2))
    ttl = int((cfg.get("akshare") or {}).get("spot_ttl", 60))

    unique = list(dict.fromkeys(normalize_code(c) for c in codes if c))
    result = QuoteFetchResult()
    missing = list(unique)

    fetchers: dict[str, Callable[[list[str]], _SourceFetchOutcome]] = {
        "eastmoney": lambda cs: _fetch_eastmoney(cs, max_retries=max_retries),
        "xueqiu": lambda cs: _fetch_xueqiu(cs, max_retries=max_retries),
        "sina": lambda cs: _fetch_sina(cs, max_retries=max_retries),
        "tencent": lambda cs: _fetch_tencent(cs, max_retries=max_retries),
        "akshare": lambda cs: _fetch_akshare(cs, max_retries=max_retries, ttl=ttl),
    }

    for source in order:
        if not missing:
            break
        fn = fetchers.get(source)
        if fn is None:
            for code in missing:
                msg = _source_error(source, "unknown_source")
                _append_trace(result, code, msg)
                result.errors.setdefault(code, msg)
            continue
        try:
            outcome = fn(missing)
        except Exception as exc:
            for code in missing:
                msg = _source_error(source, str(exc))
                _append_trace(result, code, msg)
                result.errors[code] = msg
            continue

        for code in missing:
            err = outcome.errors.get(code)
            if err:
                _append_trace(result, code, err)
                if code not in result.quotes:
                    result.errors[code] = err

        if outcome.quotes:
            result.sources_used.append(source)
        if source == "xueqiu":
            degraded = _xueqiu_degraded_flag()
            if "xueqiu" in order and not outcome.quotes and outcome.errors:
                degraded = True
                result.flags.setdefault(
                    "xueqiu_degraded_reason",
                    "missing or invalid xq_a_token cookie",
                )
            if degraded:
                result.flags["xueqiu_degraded"] = True

        for code in list(missing):
            if code in outcome.quotes:
                result.quotes[code] = outcome.quotes[code]
                missing.remove(code)
                result.errors.pop(code, None)
        for code, row in outcome.quotes.items():
            if code in result.quotes:
                result.quotes[code] = _merge_valuation_fields(result.quotes[code], row)

    for code in missing:
        result.errors.setdefault(code, "no quote from configured sources")
    return result