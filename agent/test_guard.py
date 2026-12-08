"""Run with: python -m unittest discover agent"""

import unittest

import guard


def findings(**changes):
    base = {
        "metrics": {
            "v1.0": {"requests": 500, "error_percent": 0.0, "p95_ms": 48},
            "v2.0": {"requests": 60, "error_percent": 0.0, "p95_ms": 50},
        },
        "orders": {
            "v1.0": {"orders": 250, "average_quantity": 12.5},
            "v2.0": {"orders": 30, "average_quantity": 12.1},
        },
        "tested": {1, 10, 50},
        "wrong": [],
    }
    return base | changes


def decide(decision, **changes):
    return guard.apply(decision, "reason", findings(**changes), "v1.0", "v2.0")[0]


class GuardTest(unittest.TestCase):
    def test_good_candidate_may_be_promoted(self):
        self.assertEqual(decide("promote"), "promote")

    def test_promote_without_any_checks_becomes_hold(self):
        self.assertEqual(guard.apply("promote", "", {}, "v1.0", "v2.0")[0], "hold")

    def test_wrong_test_order_blocks_promotion(self):
        self.assertEqual(decide("promote", wrong=[{"ordered": 12, "saved": 1}]), "hold")
        self.assertEqual(decide("promote", wrong=[{"ordered": 12, "error": "timeout"}]), "hold")

    def test_unusual_quantities_block_promotion(self):
        orders = {
            "v1.0": {"orders": 250, "average_quantity": 12.5},
            "v2.0": {"orders": 30, "average_quantity": 3.2},
        }
        self.assertEqual(decide("promote", orders=orders), "hold")

    def test_slow_failing_or_unmeasured_candidate_blocks_promotion(self):
        good = {"requests": 60, "error_percent": 0.0, "p95_ms": 50}
        for bad in ({"p95_ms": 900}, {"error_percent": 5.0}, {"requests": 3}, {"p95_ms": None}):
            self.assertEqual(decide("promote", metrics={"v1.0": good, "v2.0": good | bad}), "hold", bad)

    def test_rollback_is_always_allowed(self):
        self.assertEqual(guard.apply("rollback", "", {}, "v1.0", "v2.0")[0], "rollback")


if __name__ == "__main__":
    unittest.main()
