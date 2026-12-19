import hmac
import json
import math
import os
import re
import tomllib
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


SYMBOL = "QQQ"
SUMMARY_URL = "https://lab.flashalpha.com/v1/stock/QQQ/summary"
QUOTE_URL = "https://lab.flashalpha.com/stockquote/QQQ"
DEFAULT_SNAPSHOT_PATH = Path(__file__).parent / ".data" / "qqq_snapshot.json"

st.set_page_config(page_title="QQQ GEX", page_icon="📊", layout="wide")


class FlashAlphaError(Exception):
    pass


def get_setting(name: str) -> str | None:
    value = os.environ.get(name)
    if value:
        return value

    secrets_path = Path(__file__).resolve().parent / ".streamlit" / "secrets.toml"
    try:
        with secrets_path.open("rb") as secrets_file:
            local_secrets = tomllib.load(secrets_file)
    except FileNotFoundError:
        local_secrets = {}
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise RuntimeError(f"Could not read {secrets_path}: {error}") from error
    secret = local_secrets.get(name)
    if secret:
        return str(secret)

    try:
        secret = st.secrets.get(name)
    except StreamlitSecretNotFoundError:
        return None
    return str(secret) if secret else None


def get_snapshot_path() -> Path:
    configured_path = os.environ.get("QQQ_SNAPSHOT_PATH")
    return Path(configured_path) if configured_path else DEFAULT_SNAPSHOT_PATH


def read_snapshot(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        with path.open("r", encoding="utf-8") as snapshot_file:
            snapshot = json.load(snapshot_file)
    except FileNotFoundError:
        return None, None
    except (OSError, json.JSONDecodeError) as error:
        return None, f"Could not read the saved snapshot: {error}"
    if not isinstance(snapshot, dict) or snapshot.get("symbol") != SYMBOL:
        return None, "Saved snapshot is invalid or belongs to a different symbol."
    return snapshot, None


def write_snapshot(path: Path, snapshot: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(path.suffix + ".tmp")
    try:
        with temporary_path.open("w", encoding="utf-8") as snapshot_file:
            json.dump(snapshot, snapshot_file, indent=2)
        os.replace(temporary_path, path)
    except OSError as error:
        raise FlashAlphaError(f"Could not save the local snapshot: {error}") from error


def request_json(url: str, api_key: str) -> dict[str, Any]:
    request = Request(
        url,
        headers={"X-Api-Key": api_key, "Accept": "application/json"},
        method="GET",
    )
    try:
        with urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        if error.code == 401:
            reason = "FlashAlpha rejected the API key (401). Check the rotated key."
        elif error.code == 403:
            reason = "FlashAlpha denied access (403). Check your plan and symbol access."
        elif error.code == 429:
            reason = "FlashAlpha daily request quota is exhausted (429)."
        else:
            reason = f"FlashAlpha returned HTTP {error.code}."
        raise FlashAlphaError(reason) from error
    except (URLError, TimeoutError, HTTPException) as error:
        raise FlashAlphaError(f"Could not reach FlashAlpha: {error}") from error
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise FlashAlphaError("FlashAlpha returned a response that was not valid JSON.") from error

    if not isinstance(payload, dict):
        raise FlashAlphaError("FlashAlpha returned an unexpected response shape.")
    return payload


def numeric_value(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def finite_value(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def qqq_price_from_summary(summary: dict[str, Any]) -> float | None:
    quote = summary.get("price")
    if isinstance(quote, dict):
        for field in ("mid", "lastPrice", "last"):
            price = numeric_value(quote.get(field))
            if price is not None:
                return price
        bid = numeric_value(quote.get("bid"))
        ask = numeric_value(quote.get("ask"))
        if bid is not None and ask is not None:
            return (bid + ask) / 2
        if bid is not None:
            return bid
    for field in ("lastPrice", "mid", "price"):
        price = numeric_value(summary.get(field))
        if price is not None:
            return price
    return None


def fetch_flashalpha_snapshot(api_key: str) -> dict[str, Any]:
    summary = request_json(SUMMARY_URL, api_key)
    if summary.get("symbol") not in (None, SYMBOL):
        raise FlashAlphaError("FlashAlpha returned data for a symbol other than QQQ.")
    exposure = summary.get("exposure")
    if not isinstance(exposure, dict):
        raise FlashAlphaError("FlashAlpha summary did not include exposure data.")

    qqq_price = qqq_price_from_summary(summary)
    quote_as_of = None
    if qqq_price is None:
        quote = request_json(QUOTE_URL, api_key)
        qqq_price = numeric_value(quote.get("mid"))
        if qqq_price is None:
            qqq_price = numeric_value(quote.get("lastPrice"))
        if qqq_price is None:
            raise FlashAlphaError("FlashAlpha quote did not contain a usable QQQ price.")
        quote_as_of = quote.get("lastUpdate") or quote.get("data_as_of")

    return {
        "symbol": SYMBOL,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "as_of": summary.get("as_of"),
        "snapshot_as_of": summary.get("snapshot_as_of"),
        "quote_as_of": quote_as_of,
        "qqq_price": qqq_price,
        "net_gex": finite_value(exposure.get("net_gex")),
        "gamma_flip": numeric_value(exposure.get("gamma_flip")),
        "gamma_flip_status": exposure.get("gamma_flip_status"),
        "call_wall": numeric_value(exposure.get("call_wall")),
        "put_wall": numeric_value(exposure.get("put_wall")),
        "nq_spot": None,
    }


app_password = get_setting("APP_PASSWORD")
if not app_password:
    st.error(
        "Set APP_PASSWORD in the environment or in "
        ".streamlit/secrets.toml before using this app."
    )
    st.stop()

if not st.session_state.get("authenticated", False):
    with st.form("login"):
        entered_password = st.text_input("App password", type="password")
        submitted = st.form_submit_button("Continue")
    if submitted and hmac.compare_digest(
        entered_password.encode("utf-8"), app_password.encode("utf-8")
    ):
        st.session_state["authenticated"] = True
        st.rerun()
    if submitted:
        st.error("Incorrect password.")
    st.stop()

st.markdown(
    """
    <style>
    .block-container { max-width: 1180px; padding-top: 2rem; }
    [data-testid="stMetric"] {
        background: #101827; border: 1px solid #263449; padding: 16px;
        border-radius: 12px;
    }
    .caption-box {
        background: #111827; border: 1px solid #263449; border-radius: 10px;
        padding: 12px 16px; color: #b7c3d3; margin: 8px 0 18px;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("QQQ GEX + NQ Level Estimate")
st.markdown(
    '<div class="caption-box">FlashAlpha QQQ gamma flip and walls, with an '
    "approximate NQ price-scale mapping. This is not NQ options GEX, and QQQ "
    "and NQ do not move exactly alike.</div>",
    unsafe_allow_html=True,
)

snapshot_path = get_snapshot_path()
snapshot, snapshot_error = read_snapshot(snapshot_path)
if snapshot_error:
    st.error(snapshot_error)
if snapshot is None:
    st.info("No saved FlashAlpha snapshot yet. Use Refresh to fetch the first one.")

api_key = get_setting("FLASHALPHA_API_KEY")
if not api_key:
    st.warning(
        "FlashAlpha API key is not configured. Add FLASHALPHA_API_KEY to "
        ".streamlit/secrets.toml (local) or Render environment variables."
    )

if st.button(
    "Refresh from FlashAlpha",
    type="primary",
    disabled=not bool(api_key),
    help="Manual refresh only. May use one or two of the Free plan's daily requests.",
):
    try:
        with st.spinner("Fetching the QQQ snapshot from FlashAlpha..."):
            fresh_snapshot = fetch_flashalpha_snapshot(api_key or "")
            if snapshot and snapshot.get("nq_spot"):
                fresh_snapshot["nq_spot"] = snapshot["nq_spot"]
            write_snapshot(snapshot_path, fresh_snapshot)
        st.rerun()
    except FlashAlphaError as error:
        st.error(f"Refresh failed; the previous saved snapshot was kept. {error}")

if snapshot is None:
    st.stop()

fetched_at = snapshot.get("fetched_at", "unknown")
snapshot_meta = snapshot.get("snapshot_as_of")
delayed = snapshot_meta.get("delayed") if isinstance(snapshot_meta, dict) else None
data_timestamp = snapshot.get("as_of") or (
    snapshot_meta.get("captured_at") if isinstance(snapshot_meta, dict) else None
)
delay_label = "Delayed snapshot" if delayed is not False else "Provider live snapshot"
st.caption(
    f"Saved locally: {fetched_at} · Data timestamp: {data_timestamp or 'not supplied'} "
    f"· {delay_label} · No automatic API calls."
)

metric_columns = st.columns(4)
metric_columns[0].metric("QQQ price", f"${snapshot['qqq_price']:,.2f}")
metric_columns[1].metric(
    "QQQ net GEX",
    f"{snapshot['net_gex'] / 1_000_000:+,.1f}M USD"
    if snapshot.get("net_gex") is not None
    else "Not supplied",
)
metric_columns[2].metric(
    "QQQ gamma flip",
    f"${snapshot['gamma_flip']:,.2f}"
    if snapshot.get("gamma_flip") is not None
    and snapshot.get("gamma_flip_status") == "available"
    else "Unavailable",
)
metric_columns[3].metric(
    "Flip status", str(snapshot.get("gamma_flip_status") or "not supplied")
)

st.subheader("FlashAlpha QQQ levels")
level_columns = st.columns(2)
level_columns[0].metric(
    "Call wall",
    f"${snapshot['call_wall']:,.2f}" if snapshot.get("call_wall") else "Not supplied",
)
level_columns[1].metric(
    "Put wall",
    f"${snapshot['put_wall']:,.2f}" if snapshot.get("put_wall") else "Not supplied",
)

st.subheader("Approximate NQ price-level mapping")
st.caption(
    "Enter the current NQ futures price from your broker. We scale QQQ levels by "
    "NQ spot ÷ QQQ spot. This is only a rough price-scale conversion; it does not "
    "convert QQQ GEX into NQ GEX."
)
saved_nq_spot = numeric_value(snapshot.get("nq_spot")) or 0.0
raw_nq_spot = st.text_input(
    "Current NQ futures price",
    value=f"{saved_nq_spot:,.2f}" if saved_nq_spot else "",
    placeholder="e.g. 25,123.50",
    help="Enter the full NQ futures quote; commas are optional. This does not use an API request.",
)
nq_text = raw_nq_spot.strip()
nq_spot = 0.0
if nq_text:
    if re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", nq_text):
        nq_spot = float(nq_text.replace(",", ""))
        if nq_spot <= 0:
            nq_spot = 0.0
    else:
        st.warning("Enter the full NQ price, for example 25,123.50 or 25123.50.")
if nq_spot > 0 and nq_spot != saved_nq_spot:
    snapshot["nq_spot"] = nq_spot
    try:
        write_snapshot(snapshot_path, snapshot)
    except FlashAlphaError as error:
        st.error(f"Could not save the NQ reference price: {error}")

if nq_spot > 0:
    mapping_ratio = nq_spot / snapshot["qqq_price"]
    st.caption(f"Current mapping ratio: {mapping_ratio:,.4f} NQ points per QQQ point.")
    mapped_columns = st.columns(3)
    for column, label, key in zip(
        mapped_columns,
        ("Estimated NQ flip area", "Estimated NQ call-wall area", "Estimated NQ put-wall area"),
        ("gamma_flip", "call_wall", "put_wall"),
    ):
        qqq_level = snapshot.get(key)
        if key == "gamma_flip" and snapshot.get("gamma_flip_status") != "available":
            qqq_level = None
        column.metric(
            label,
            f"{qqq_level * mapping_ratio:,.2f}" if qqq_level is not None else "Unavailable",
        )
else:
    st.info("Enter the current NQ quote to calculate approximate mapped QQQ levels.")

st.warning(
    "QQQ options data is not NQ options data. Open interest does not reveal dealer "
    "long/short positions. Treat these levels as rough context, not a trading signal."
)
