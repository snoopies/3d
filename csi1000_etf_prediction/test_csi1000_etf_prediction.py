import sys
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import csi1000_etf_prediction as pipeline


def synthetic_market_data(rows: int = 520) -> pd.DataFrame:
    rng = np.random.default_rng(7)
    dates = pd.bdate_range("2020-01-01", periods=rows)
    close = 1.0 * np.exp(np.cumsum(rng.normal(0.0003, 0.015, rows)))
    open_ = close * np.exp(rng.normal(0, 0.004, rows))
    high = np.maximum(open_, close) * (1 + rng.uniform(0.001, 0.015, rows))
    low = np.minimum(open_, close) * (1 - rng.uniform(0.001, 0.015, rows))
    adjustment_factor = np.where(np.arange(rows) < 300, 0.9, 1.0)
    return pd.DataFrame({
        "Date": dates,
        "Open": open_,
        "High": high,
        "Low": low,
        "Close": close,
        "Adj Close": close * adjustment_factor,
        "Volume": rng.integers(1_000_000, 5_000_000, rows),
    })


class PipelineTests(unittest.TestCase):
    def test_features_do_not_change_when_future_is_modified(self):
        data = synthetic_market_data()
        original, features = pipeline.build_frame(data)
        cutoff_date = original["Date"].iloc[350]
        modified = data.copy()
        future = modified["Date"] > cutoff_date
        for column in ("Open", "High", "Low", "Close", "Adj Close"):
            modified.loc[future, column] *= 2.5
        changed, _ = pipeline.build_frame(modified)
        columns = ["Date", *features]
        pd.testing.assert_frame_equal(
            original.loc[original["Date"] <= cutoff_date, columns].reset_index(drop=True),
            changed.loc[changed["Date"] <= cutoff_date, columns].reset_index(drop=True),
        )

    def test_adjusted_targets_and_derived_amplitude_are_consistent(self):
        data = synthetic_market_data()
        frame, _ = pipeline.build_frame(data)
        row = frame.iloc[100]
        source_index = data.index[data["Date"] == row["Date"]][0]
        factor_now = data.loc[source_index, "Adj Close"] / data.loc[source_index, "Close"]
        factor_next = data.loc[source_index + 1, "Adj Close"] / data.loc[source_index + 1, "Close"]
        adjusted_close = data.loc[source_index, "Close"] * factor_now
        next_high = data.loc[source_index + 1, "High"] * factor_next
        next_low = data.loc[source_index + 1, "Low"] * factor_next
        self.assertAlmostEqual(row["target_high"], next_high / adjusted_close - 1)
        self.assertAlmostEqual(row["target_low"], next_low / adjusted_close - 1)
        self.assertGreaterEqual(row["target_high"], row["target_low"])
        self.assertTrue(np.isnan(frame[["target_high", "target_low"]].iloc[-1]).all())

    def test_folds_are_chronological_and_cover_test_period_once(self):
        tests = []
        for fold in range(3):
            train, val, test = pipeline.fold_positions(1200, fold, 3, 252, 126, 60)
            self.assertLess(train[-1], val[0])
            self.assertLess(val[-1], test[0])
            self.assertGreaterEqual(train[0], 59)
            tests.extend(test.tolist())
        self.assertEqual(tests, list(range(948, 1200)))

    def test_model_parameterization_cannot_cross_high_and_low(self):
        prediction = np.array([[0.01, np.log(0.02)], [-0.03, np.log(0.01)]])
        restored = pipeline.restore_high_low(prediction)
        np.testing.assert_allclose(restored[:, 0] - restored[:, 1], [0.02, 0.01])
        self.assertTrue((restored[:, 0] > restored[:, 1]).all())

    def test_metrics_include_price_and_amplitude_errors(self):
        positions = np.arange(100, 120)
        frame, _ = pipeline.build_frame(synthetic_market_data())
        predicted = pipeline.baseline_predictions("persistence", frame, positions)
        records = pipeline.prediction_records(
            frame.iloc[:-1], positions, "persistence", predicted, np.array([0.01, 0.01]), 1
        )
        result = pipeline.metrics(records)
        self.assertEqual(result["rows"], 20)
        self.assertTrue(np.isfinite(result["score"]))
        self.assertGreaterEqual(result["high_80_coverage"], 0)
        self.assertLessEqual(result["high_80_coverage"], 1)

    def test_source_union_preserves_new_sina_date_and_adjustment(self):
        raw = synthetic_market_data(4).iloc[[0, 1, 3]].copy()
        raw["Dividends"] = 0.0
        raw["Stock Splits"] = 0.0
        recent = synthetic_market_data(4).iloc[[2, 3]].copy()
        recent[["Open", "High", "Low", "Close", "Volume"]] *= 1.1
        merged = pipeline.merge_recent_prices(raw, recent)
        self.assertEqual(len(merged), 4)
        inserted = merged.loc[merged["Date"] == recent["Date"].iloc[0]].iloc[0]
        self.assertEqual(inserted["Close"], recent["Close"].iloc[0])
        self.assertAlmostEqual(inserted["Adj Close"], inserted["Close"] * 0.9)
        self.assertEqual(inserted["Dividends"], 0)

    def test_raw_price_conversion_accounts_for_factor_change(self):
        prices = pipeline.adjusted_returns_to_raw_prices(
            10.0, np.array([0.05, -0.05]), current_factor=0.8, next_factor=0.4
        )
        np.testing.assert_allclose(prices, [21.0, 19.0])


if __name__ == "__main__":
    unittest.main()
