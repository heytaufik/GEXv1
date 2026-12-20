import hmac
import json
import os
import tomllib
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError

from core import (
    SYMBOL,
    finite_value,
    map_qqq_level,
    numeric_value,
    provider_delay_label,
    snapshot_age,
    snapshot_age_text,
    validate_nq_input,
    validate_snapshot,
)
from ui import level_card_html

SUMMARY_URL = "https://lab.flashalpha.com/v1/stock/QQQ/summary"
QUOTE_URL = "https://lab.flashalpha.com/stockquote/QQQ"
DEFAULT_SNAPSHOT_PATH = Path(__file__).parent / ".data" / "qqq_snapshot.json"

st.set_page_config(page_title="NQ Level Desk", page_icon="◈", layout="wide")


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


def read_snapshot(
    path: Path,
) -> tuple[dict[str, Any] | None, str | None, str | None, str | None]:
    try:
        with path.open("r", encoding="utf-8") as snapshot_file:
            snapshot = json.load(snapshot_file)
    except FileNotFoundError:
        return None, None, None, None
    except (OSError, json.JSONDecodeError) as error:
        return None, f"Could not read the saved snapshot: {error}", None, None

    raw_saved_nq = snapshot.get("nq_spot") if isinstance(snapshot, dict) else None
    validation = validate_snapshot(snapshot)
    if not validation.is_valid:
        return None, "; ".join(validation.errors), None, None

    normalized_snapshot = validation.snapshot
    if normalized_snapshot is None:
        return None, "Saved snapshot is invalid.", None, None

    nq_warning = None
    if raw_saved_nq is not None:
        nq_validation = validate_nq_input(
            str(raw_saved_nq),
            normalized_snapshot["qqq_price"],
        )
        if nq_validation.value is None:
            normalized_snapshot["nq_spot"] = None
            nq_warning = f"Saved NQ reference ignored: {nq_validation.error}"

    snapshot_warning = "; ".join(validation.warnings) or None
    return normalized_snapshot, None, nq_warning, snapshot_warning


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

    snapshot = {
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
    validation = validate_snapshot(snapshot)
    if not validation.is_valid or validation.snapshot is None:
        raise FlashAlphaError("; ".join(validation.errors))
    return validation.snapshot


st.markdown(
    """
    <style>
    :root {
        --bg: #05090f;
        --panel: rgba(13, 24, 38, 0.88);
        --panel-strong: #0d1826;
        --border: rgba(130, 162, 199, 0.22);
        --muted: #9aa9ba;
        --text: #f3f7fb;
        --cyan: #73c8ff;
        --blue: #5e79ff;
        --green: #8df2bd;
    }
    [data-testid="stAppViewContainer"] {
        background:
            radial-gradient(circle at 82% 18%, rgba(71, 100, 180, 0.20), transparent 34%),
            radial-gradient(circle at 18% 68%, rgba(46, 180, 190, 0.10), transparent 30%),
            var(--bg);
        color: var(--text);
    }
    [data-testid="stHeader"] { background: transparent; }
    .block-container { max-width: 1180px; padding-top: 2rem; padding-bottom: 3rem; }
    h1, h2, h3, p, span, label { color: var(--text); }
    .brand-eyebrow {
        color: var(--cyan); font-size: 0.74rem; font-weight: 700;
        letter-spacing: 0.22em; text-transform: uppercase; margin-bottom: 0.45rem;
    }
    .dashboard-title {
        font-size: clamp(2.2rem, 5vw, 4.5rem); font-weight: 750;
        letter-spacing: -0.045em; line-height: 1.02; margin: 0.15rem 0 0.65rem;
    }
    .dashboard-subtitle {
        color: var(--muted); font-size: 1.05rem; max-width: 760px;
        margin-bottom: 1.4rem;
    }
    .caption-box, [data-testid="stForm"], [data-testid="stInfo"],
    [data-testid="stWarning"], [data-testid="stError"] {
        background: var(--panel) !important;
        border: 1px solid var(--border) !important;
        border-radius: 18px !important;
        box-shadow: 0 22px 70px rgba(0, 0, 0, 0.28);
    }
    .caption-box {
        padding: 15px 18px; color: var(--muted); margin: 8px 0 18px;
    }
    .qqq-stale-warning {
        background: linear-gradient(120deg, #d9e6f2, #91a9ff) !important;
        border: 1px solid #b8cbe0 !important;
        border-radius: 18px;
        color: #102033 !important;
        font-weight: 650;
        margin: 0.75rem 0 1.15rem;
        padding: 0.85rem 1rem;
        box-shadow: 0 14px 45px rgba(145, 169, 255, 0.16);
    }
    .qqq-disclaimer {
        background: linear-gradient(120deg, #d9e6f2, #91a9ff) !important;
        border: 1px solid #b8cbe0 !important;
        border-radius: 18px;
        color: #102033 !important;
        font-weight: 650;
        margin: 1.15rem 0 0.5rem;
        padding: 0.85rem 1rem;
        box-shadow: 0 14px 45px rgba(145, 169, 255, 0.16);
    }
    [data-testid="stForm"] {
        padding: 1.35rem; margin-top: 0.8rem;
    }
    [data-testid="stMetric"] {
        background: linear-gradient(145deg, rgba(19, 34, 52, 0.94), rgba(8, 18, 31, 0.94));
        border: 1px solid var(--border); padding: 18px;
        border-radius: 18px; min-height: 122px;
        box-shadow: 0 18px 55px rgba(0, 0, 0, 0.24);
    }
    [data-testid="stMetricLabel"] { color: var(--muted); font-size: 0.86rem; }
    [data-testid="stMetricValue"] { color: var(--text); font-weight: 700; }
    [data-testid="stTextInput"] input {
        background: #091321 !important; border: 1px solid var(--border) !important;
        color: var(--text) !important; border-radius: 12px !important;
        padding: 0.72rem 0.85rem;
    }
    [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button {
        background: linear-gradient(100deg, #f2f6fa, #dbe6ef) !important;
        color: #07101b !important; border: 0 !important;
        border-radius: 999px !important; min-height: 2.85rem;
        font-weight: 700 !important;
    }
    [data-testid="stButton"] button p,
    [data-testid="stFormSubmitButton"] button p {
        color: #07101b !important;
    }
    [data-testid="stButton"] button[kind="primary"] {
        background: linear-gradient(100deg, var(--cyan), #91a9ff) !important;
    }
    .login-hero {
        min-height: 47vh; display: flex; flex-direction: column;
        justify-content: center; align-items: center; text-align: center;
        padding: 2.2rem 1rem 1.2rem;
    }
    .login-mark {
        width: 68px; height: 68px; border-radius: 22px;
        display: grid; place-items: center;
        background: linear-gradient(145deg, rgba(115,200,255,.24), rgba(94,121,255,.12));
        border: 1px solid rgba(115,200,255,.35);
        color: var(--cyan); font-size: 1.28rem; font-weight: 800;
        box-shadow: 0 0 55px rgba(91, 130, 255, .20);
    }
    .login-title {
        font-size: clamp(2.2rem, 6vw, 4.3rem); line-height: 1.02;
        letter-spacing: -0.045em; margin: 1.35rem 0 0.85rem;
    }
    .login-copy { color: var(--muted); font-size: 1.12rem; max-width: 620px; }
    .login-foot { color: var(--muted); text-align: center; margin-top: 1.1rem; }
    .login-form-heading {
        color: var(--text); font-size: 1.12rem; font-weight: 750;
        text-align: center; margin: 0.15rem 0 0.35rem;
    }
    .login-form-copy {
        color: var(--muted); font-size: 0.92rem; text-align: center;
        margin-bottom: 0.85rem;
    }
    .level-section-title {
        margin: 2.2rem 0 0.8rem; font-size: 1.45rem; font-weight: 750;
    }
    .level-section-copy {
        color: var(--muted); margin: -0.45rem 0 1.15rem;
    }
    .level-card-grid {
        display: grid; grid-template-columns: repeat(3, minmax(0, 1fr));
        gap: 1rem; margin-bottom: 1.5rem;
    }
    .level-card {
        position: relative; overflow: hidden;
        background: linear-gradient(145deg, rgba(19, 34, 52, .96), rgba(7, 16, 28, .96));
        border: 1px solid var(--border); border-radius: 22px;
        padding: 1.15rem 1.15rem 0.9rem;
        box-shadow: 0 24px 70px rgba(0, 0, 0, .30);
    }
    .level-card::before {
        content: ""; position: absolute; inset: -45% 24% auto -35%;
        height: 85%; background: radial-gradient(circle, var(--level-accent), transparent 64%);
        opacity: .13; pointer-events: none;
    }
    .level-card-head {
        display: flex; justify-content: space-between; align-items: flex-start;
        position: relative;
    }
    .level-card-kicker {
        color: var(--level-accent); font-size: .68rem; font-weight: 800;
        letter-spacing: .18em; margin-bottom: .35rem;
    }
    .level-card h3 {
        font-size: 1.06rem; font-weight: 650; margin: 0;
    }
    .level-card-dot {
        width: 8px; height: 8px; border-radius: 50%;
        background: var(--level-accent); box-shadow: 0 0 18px var(--level-accent);
    }
    .level-card-value {
        font-size: clamp(1.7rem, 3vw, 2.55rem); font-weight: 760;
        letter-spacing: -.035em; margin-top: .8rem;
    }
    .level-card-source {
        color: var(--muted); font-size: .78rem; margin-top: .15rem;
    }
    .level-chart {
        display: block; width: 100%; height: 150px; margin-top: .35rem;
    }
    .chart-grid line {
        stroke: rgba(155, 184, 212, .12); stroke-width: 1;
    }
    .chart-line {
        stroke-width: 2.2; stroke-linecap: round; stroke-linejoin: round;
        filter: drop-shadow(0 0 6px var(--level-accent));
    }
    .level-card-foot {
        color: var(--muted); font-size: .68rem; text-align: right;
        margin-top: -.25rem;
    }
    @media (max-width: 900px) {
        .level-card-grid { grid-template-columns: 1fr; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

app_password = get_setting("APP_PASSWORD")
if not app_password:
    st.error(
        "Set APP_PASSWORD in the environment or in "
        ".streamlit/secrets.toml before using this app."
    )
    st.stop()

if not st.session_state.get("authenticated", False):
    st.markdown(
        """
        <div class="login-hero">
            <div class="login-mark">NQ</div>
            <div class="brand-eyebrow">Private market desk</div>
            <h1 class="login-title">Welcome to NQ Level Desk</h1>
            <p class="login-copy">
                Current QQQ-derived levels, translated to the NQ price scale.
                Password protected for private use.
            </p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    left, center, right = st.columns([1, 2, 1])
    with center:
        st.markdown(
            '<div class="login-form-heading">Private sign in</div>'
            '<div class="login-form-copy">'
            "Enter your password to open the NQ Level Desk."
            "</div>",
            unsafe_allow_html=True,
        )
        with st.form("login"):
            entered_password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Enter dashboard", use_container_width=True)
        st.markdown(
            '<div class="login-foot">Private dashboard · manual refresh only</div>',
            unsafe_allow_html=True,
        )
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
    <div class="brand-eyebrow">NQ Level Desk</div>
    <h1 class="dashboard-title">QQQ levels, NQ scale</h1>
    <p class="dashboard-subtitle">
        FlashAlpha QQQ gamma flip and walls, translated with your current NQ
        futures quote. This is a rough price-scale mapping, not NQ options GEX.
    </p>
    """,
    unsafe_allow_html=True,
)

snapshot_path = get_snapshot_path()
snapshot, snapshot_error, nq_warning, snapshot_warning = read_snapshot(snapshot_path)
if snapshot_error:
    st.error(snapshot_error)
if snapshot_warning:
    st.warning(snapshot_warning)
if nq_warning:
    st.warning(nq_warning)

if snapshot is None:
    st.info("No valid saved FlashAlpha snapshot yet. Use Refresh to fetch the first one.")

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
            if snapshot and snapshot.get("nq_spot") is not None:
                nq_validation = validate_nq_input(
                    str(snapshot["nq_spot"]),
                    fresh_snapshot["qqq_price"],
                )
                if nq_validation.value is not None:
                    fresh_snapshot["nq_spot"] = nq_validation.value
            write_snapshot(snapshot_path, fresh_snapshot)
        st.rerun()
    except FlashAlphaError as error:
        st.error(f"Refresh failed; the previous saved snapshot was kept. {error}")

if snapshot is None:
    st.stop()

fetched_at = snapshot.get("fetched_at", "unknown")
age = snapshot_age(snapshot, datetime.now(timezone.utc))
st.caption(
    f"Saved locally: {fetched_at} · {provider_delay_label(snapshot)} "
    "· No automatic API calls."
)
if age.is_unknown:
    st.warning(
        "QQQ price timestamp unknown. This snapshot may be stale; "
        "do not assume that it is live."
    )
elif age.is_stale:
    st.markdown(
        '<div class="qqq-stale-warning">'
        f"{snapshot_age_text(age)}. Current NQ input may be compared "
        "with stale QQQ levels."
        "</div>",
        unsafe_allow_html=True,
    )
else:
    st.caption(snapshot_age_text(age))

metric_columns = st.columns(4)
metric_columns[0].metric("QQQ price", f"${snapshot['qqq_price']:,.2f}")
metric_columns[1].metric(
    "QQQ net GEX",
    f"{snapshot['net_gex'] / 1_000_000:+,.1f}M USD"
    if snapshot.get("net_gex") is not None
    else "Unavailable",
)
metric_columns[2].metric(
    "QQQ gamma flip",
    f"${snapshot['gamma_flip']:,.2f}"
    if snapshot.get("gamma_flip") is not None
    and snapshot.get("gamma_flip_status") == "available"
    else "Unavailable",
)
metric_columns[3].metric(
    "Flip status",
    str(snapshot.get("gamma_flip_status") or "not supplied"),
)

st.subheader("FlashAlpha QQQ levels")
level_columns = st.columns(2)
level_columns[0].metric(
    "Call wall",
    f"${snapshot['call_wall']:,.2f}"
    if snapshot.get("call_wall") is not None
    else "Unavailable",
)
level_columns[1].metric(
    "Put wall",
    f"${snapshot['put_wall']:,.2f}"
    if snapshot.get("put_wall") is not None
    else "Unavailable",
)

st.subheader("Approximate NQ price-level mapping")
st.caption(
    "Enter the current NQ futures price from your broker. QQQ levels are scaled "
    "by NQ spot ÷ QQQ spot. This does not convert QQQ GEX into NQ GEX."
)
saved_nq_spot = numeric_value(snapshot.get("nq_spot"))
raw_nq_spot = st.text_input(
    "Current NQ futures price",
    value=f"{saved_nq_spot:,.2f}" if saved_nq_spot else "",
    placeholder="e.g. 25,123.50",
    help="Enter the full NQ futures quote; commas are optional. This does not use an API request.",
)
nq_spot = None
if raw_nq_spot.strip():
    nq_validation = validate_nq_input(
        raw_nq_spot,
        snapshot["qqq_price"],
        saved_nq_spot,
    )
    if nq_validation.error:
        st.warning(nq_validation.error)
    else:
        nq_spot = nq_validation.value
        if nq_spot is not None and nq_spot != saved_nq_spot:
            snapshot["nq_spot"] = nq_spot
            try:
                write_snapshot(snapshot_path, snapshot)
            except FlashAlphaError as error:
                st.error(f"Could not save the NQ reference price: {error}")

if nq_spot is not None:
    mapping_ratio = nq_spot / snapshot["qqq_price"]
    st.caption(f"Current mapping ratio: {mapping_ratio:,.4f} NQ points per QQQ point.")
    mapped_columns = st.columns(3)
    for column, label, key in zip(
        mapped_columns,
        (
            "Scaled QQQ gamma flip (NQ scale)",
            "Scaled QQQ call wall (NQ scale)",
            "Scaled QQQ put wall (NQ scale)",
        ),
        ("gamma_flip", "call_wall", "put_wall"),
    ):
        qqq_level = snapshot.get(key)
        if key == "gamma_flip" and snapshot.get("gamma_flip_status") != "available":
            qqq_level = None
        column.metric(
            label,
            f"{map_qqq_level(qqq_level, nq_spot, snapshot['qqq_price']):,.2f}"
            if qqq_level is not None
            else "Unavailable",
        )
else:
    st.info("Enter a valid current NQ quote to calculate mapped QQQ levels.")

level_cards = []
for label, key, accent in (
    ("Gamma flip", "gamma_flip", "#73c8ff"),
    ("Call wall", "call_wall", "#8df2bd"),
    ("Put wall", "put_wall", "#91a9ff"),
):
    source_value = snapshot.get(key)
    if key == "gamma_flip" and snapshot.get("gamma_flip_status") != "available":
        source_value = None
    mapped_value = (
        map_qqq_level(source_value, nq_spot, snapshot["qqq_price"])
        if nq_spot is not None and source_value is not None
        else None
    )
    level_cards.append(
        level_card_html(label, mapped_value, source_value, accent)
    )

st.markdown(
    '<div class="level-section-title">NQ-scaled level cards</div>'
    '<div class="level-section-copy">'
    "Stylized visual preview of the mapped QQQ levels. The chart is not a "
    "historical price chart."
    "</div>",
    unsafe_allow_html=True,
)
st.markdown(
    '<div class="level-card-grid">' + "".join(level_cards) + "</div>",
    unsafe_allow_html=True,
)

st.markdown(
    '<div class="qqq-disclaimer">'
    "QQQ options data is not NQ options data. Open interest does not reveal dealer "
    "long/short positions. Treat these levels as rough context, not a trading signal."
    "</div>",
    unsafe_allow_html=True,
)
