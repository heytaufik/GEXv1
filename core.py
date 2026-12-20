import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


SYMBOL = "QQQ"
MIN_NQ_RATIO = 30.0
MAX_NQ_RATIO = 60.0
MAX_SAVED_NQ_DEVIATION = 0.05
DEFAULT_STALE_MINUTES = 30.0


@dataclass(frozen=True)
class SnapshotValidation:
    snapshot: dict[str, Any] | None
    errors: tuple[str, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def is_valid(self) -> bool:
        return self.snapshot is not None and not self.errors


@dataclass(frozen=True)
class NQInputValidation:
    value: float | None
    error: str | None = None


@dataclass(frozen=True)
class SnapshotAge:
    timestamp: datetime | None
    age_minutes: float | None
    is_stale: bool
    is_unknown: bool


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


def validate_snapshot(raw_snapshot: Any) -> SnapshotValidation:
    if not isinstance(raw_snapshot, dict):
        return SnapshotValidation(None, ("Saved snapshot is not a JSON object.",))

    errors: list[str] = []
    warnings: list[str] = []
    if raw_snapshot.get("symbol") != SYMBOL:
        errors.append("Saved snapshot is invalid or belongs to a different symbol.")

    qqq_price = numeric_value(raw_snapshot.get("qqq_price"))
    if qqq_price is None:
        errors.append("QQQ price is missing or invalid.")

    if errors:
        return SnapshotValidation(None, tuple(errors))

    snapshot = dict(raw_snapshot)
    snapshot["symbol"] = SYMBOL
    snapshot["qqq_price"] = qqq_price

    optional_positive_fields = ("gamma_flip", "call_wall", "put_wall")
    for field in optional_positive_fields:
        value = numeric_value(raw_snapshot.get(field))
        if raw_snapshot.get(field) is not None and value is None:
            warnings.append(f"{field} is invalid and was marked unavailable.")
        snapshot[field] = value

    net_gex = finite_value(raw_snapshot.get("net_gex"))
    if raw_snapshot.get("net_gex") is not None and net_gex is None:
        warnings.append("net_gex is invalid and was marked unavailable.")
    snapshot["net_gex"] = net_gex

    nq_spot = numeric_value(raw_snapshot.get("nq_spot"))
    snapshot["nq_spot"] = nq_spot

    gamma_status = raw_snapshot.get("gamma_flip_status")
    if gamma_status is not None and not isinstance(gamma_status, str):
        warnings.append("gamma_flip_status is invalid and was marked unavailable.")
        snapshot["gamma_flip_status"] = None

    return SnapshotValidation(snapshot, warnings=tuple(warnings))


def validate_nq_input(
    raw_value: str,
    qqq_price: float,
    saved_nq_spot: float | None = None,
) -> NQInputValidation:
    text = raw_value.strip()
    if not text:
        return NQInputValidation(None, "Enter the full NQ futures price.")

    if not re.fullmatch(r"(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", text):
        return NQInputValidation(
            None,
            "Use the full NQ price, for example 25,123.50 or 25123.50.",
        )

    nq_spot = numeric_value(text.replace(",", ""))
    if nq_spot is None:
        return NQInputValidation(None, "NQ price must be a positive finite number.")

    qqq_value = numeric_value(qqq_price)
    if qqq_value is None:
        return NQInputValidation(None, "QQQ price is missing or invalid.")

    ratio = nq_spot / qqq_value
    if ratio < MIN_NQ_RATIO or ratio > MAX_NQ_RATIO:
        return NQInputValidation(
            None,
            "NQ price is implausible for this QQQ price "
            f"(ratio {ratio:.1f}; expected {MIN_NQ_RATIO:.0f}-{MAX_NQ_RATIO:.0f}).",
        )

    saved_value = numeric_value(saved_nq_spot)
    if saved_value is not None:
        deviation = abs(nq_spot - saved_value) / saved_value
        if deviation > MAX_SAVED_NQ_DEVIATION:
            return NQInputValidation(
                None,
                "NQ price differs by more than 5% from the saved reference. "
                "Check that you entered the full NQ quote.",
            )

    return NQInputValidation(nq_spot)


def map_qqq_level(qqq_level: float, nq_spot: float, qqq_price: float) -> float:
    return qqq_level * (nq_spot / qqq_price)


def parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        timestamp = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc)


def snapshot_age(
    snapshot: dict[str, Any],
    now: datetime,
    stale_after_minutes: float = DEFAULT_STALE_MINUTES,
) -> SnapshotAge:
    timestamp = parse_timestamp(snapshot.get("as_of"))
    if timestamp is None:
        return SnapshotAge(None, None, False, True)

    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    age_minutes = max(0.0, (now - timestamp).total_seconds() / 60.0)
    return SnapshotAge(
        timestamp,
        age_minutes,
        age_minutes >= stale_after_minutes,
        False,
    )


def snapshot_age_text(age: SnapshotAge) -> str:
    if age.is_unknown or age.age_minutes is None:
        return "QQQ price timestamp unknown"
    if age.age_minutes < 1:
        return "QQQ price data is less than 1 minute old"
    if age.age_minutes < 60:
        return f"QQQ price data is {int(age.age_minutes)} minutes old"
    hours = int(age.age_minutes / 60)
    return f"QQQ price data is {hours} hours old"


def provider_delay_label(snapshot: dict[str, Any]) -> str:
    snapshot_as_of = snapshot.get("snapshot_as_of")
    if not isinstance(snapshot_as_of, dict):
        return "Delay status unknown"
    delayed = snapshot_as_of.get("delayed")
    if delayed is True:
        return "Delayed snapshot"
    if delayed is False:
        return "Provider live snapshot"
    return "Delay status unknown"
