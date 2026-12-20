import unittest
from datetime import datetime, timezone

from core import (
    map_qqq_level,
    provider_delay_label,
    snapshot_age,
    snapshot_age_text,
    validate_nq_input,
    validate_snapshot,
)


def valid_snapshot() -> dict:
    return {
        "symbol": "QQQ",
        "qqq_price": 679.35,
        "net_gex": 2089190705.0,
        "gamma_flip": 676.05,
        "gamma_flip_status": "available",
        "call_wall": 680.0,
        "put_wall": 650.0,
        "as_of": "2026-12-20T16:00:00Z",
        "fetched_at": "2026-12-20T16:40:00Z",
        "nq_spot": 27100.0,
    }


class SnapshotValidationTests(unittest.TestCase):
    def test_requires_positive_qqq_price(self):
        snapshot = valid_snapshot()
        snapshot["qqq_price"] = 0
        result = validate_snapshot(snapshot)
        self.assertFalse(result.is_valid)
        self.assertIsNone(result.snapshot)

    def test_optional_invalid_field_does_not_reject_snapshot(self):
        snapshot = valid_snapshot()
        snapshot["call_wall"] = "bad"
        result = validate_snapshot(snapshot)
        self.assertTrue(result.is_valid)
        self.assertIsNone(result.snapshot["call_wall"])
        self.assertTrue(result.warnings)

    def test_unavailable_gamma_status_is_valid(self):
        snapshot = valid_snapshot()
        snapshot["gamma_flip"] = None
        snapshot["gamma_flip_status"] = "unavailable"
        result = validate_snapshot(snapshot)
        self.assertTrue(result.is_valid)
        self.assertIsNone(result.snapshot["gamma_flip"])


class NQValidationTests(unittest.TestCase):
    def test_rejects_implausible_2788(self):
        result = validate_nq_input("2788", 679.35, 27100.0)
        self.assertIsNone(result.value)
        self.assertIsNotNone(result.error)

    def test_accepts_close_27088(self):
        result = validate_nq_input("27088", 679.35, 27100.0)
        self.assertEqual(result.value, 27088.0)
        self.assertIsNone(result.error)

    def test_rejects_invalid_text(self):
        result = validate_nq_input("27,88", 679.35, 27100.0)
        self.assertIsNone(result.value)
        self.assertIsNotNone(result.error)

    def test_uses_ratio_range_without_saved_reference(self):
        result = validate_nq_input("25123.50", 679.35)
        self.assertEqual(result.value, 25123.5)


class MappingAndAgeTests(unittest.TestCase):
    def test_mapping_formula(self):
        self.assertAlmostEqual(map_qqq_level(680.0, 27100.0, 679.35), 27125.93, 2)

    def test_age_uses_as_of_not_fetched_at(self):
        snapshot = valid_snapshot()
        age = snapshot_age(
            snapshot,
            datetime(2026, 12, 20, 16, 30, tzinfo=timezone.utc),
        )
        self.assertEqual(age.age_minutes, 30.0)
        self.assertTrue(age.is_stale)
        self.assertEqual(snapshot_age_text(age), "QQQ price data is 30 minutes old")

    def test_missing_as_of_is_unknown(self):
        snapshot = valid_snapshot()
        snapshot.pop("as_of")
        age = snapshot_age(
            snapshot,
            datetime(2026, 12, 20, 16, 30, tzinfo=timezone.utc),
        )
        self.assertTrue(age.is_unknown)
        self.assertEqual(snapshot_age_text(age), "QQQ price timestamp unknown")

    def test_missing_delay_status_is_unknown(self):
        snapshot = valid_snapshot()
        snapshot["snapshot_as_of"] = None
        self.assertEqual(provider_delay_label(snapshot), "Delay status unknown")


if __name__ == "__main__":
    unittest.main()
