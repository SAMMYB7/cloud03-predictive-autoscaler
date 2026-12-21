#!/usr/bin/env python3
"""Unit tests for evaluation-suite validation tools."""
from __future__ import annotations

import pathlib
import sys
import tempfile
import unittest

EVALUATION_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = EVALUATION_DIR.parent
if str(EVALUATION_DIR) not in sys.path:
    sys.path.insert(0, str(EVALUATION_DIR))

import integrity_validator  # noqa: E402
import report_generator  # noqa: E402


class TestEvaluationSuite(unittest.TestCase):
    def test_percentile(self) -> None:
        self.assertEqual(report_generator.percentile([10.0], 95), 10.0)
        self.assertAlmostEqual(report_generator.percentile([0.0, 10.0, 20.0, 30.0], 50), 15.0)
        self.assertAlmostEqual(report_generator.percentile([0.0, 10.0, 20.0, 30.0], 100), 30.0)

    def test_parse_iso_utc(self) -> None:
        dt = report_generator.parse_iso_utc("2026-09-17T04:30:21Z")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.year, 2026)
        self.assertIsNone(report_generator.parse_iso_utc(""))

    def test_o1_datasets_loaded(self) -> None:
        datasets = report_generator.load_o1_lag(REPO_ROOT)
        self.assertGreater(len(datasets), 0)
        java = next((d for d in datasets if d["file"] == "lag_results_java.csv"), None)
        self.assertIsNotNone(java)
        self.assertIsNotNone(java["total"])
        self.assertGreater(java["total"]["median"], 0)

    def test_integrity_checks_all_pass(self) -> None:
        checks = report_generator.run_integrity_checks(REPO_ROOT)
        self.assertGreaterEqual(len(checks), 8)
        failures = [c for c in checks if c["status"] != "PASS"]
        self.assertEqual(failures, [], f"Unexpected failures: {failures}")

    def test_golden_fixture_valid(self) -> None:
        ok, msgs = integrity_validator.validate_golden_fixture(REPO_ROOT)
        self.assertTrue(ok, f"Golden validation failed: {msgs}")

    def test_render_html_standalone(self) -> None:
        data = report_generator.collect_report_data(REPO_ROOT)
        html_out = report_generator.render_html(data)
        self.assertIn("CLOUD-03", html_out)
        self.assertIn('id="reportData"', html_out)
        self.assertNotIn("https://cdn", html_out)
        self.assertNotIn("http://cdn", html_out)

    def test_cli_generates_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_path = pathlib.Path(td) / "report.html"
            rc = report_generator.main(["--output", str(out_path), "--strict"])
            self.assertEqual(rc, 0)
            self.assertTrue(out_path.is_file())
            self.assertGreater(out_path.stat().st_size, 5000)

    def test_insights_computed(self) -> None:
        data = report_generator.collect_report_data(REPO_ROOT)
        self.assertGreaterEqual(len(data["insights"]), 4)
        stages = [i["stage"] for i in data["insights"]]
        self.assertTrue(any("O1" in s for s in stages))
        self.assertTrue(any("O4" in s for s in stages))

    def test_integrity_detects_model_drift(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake = pathlib.Path(td)
            (fake / "models").mkdir(parents=True)
            (fake / "scaler" / "src" / "main" / "resources" / "model").mkdir(parents=True)
            (fake / "models" / "lstm_meta.json").write_text('{"look_back_min": 2, "horizons_min": [1]}', encoding="utf-8")
            (fake / "scaler" / "src" / "main" / "resources" / "model" / "lstm_meta.json").write_text('{"look_back_min": 9, "horizons_min": [1]}', encoding="utf-8")
            (fake / "models" / "lstm_final.onnx").write_bytes(b"v1")
            (fake / "scaler" / "src" / "main" / "resources" / "model" / "lstm_final.onnx").write_bytes(b"v2")
            checks = report_generator.run_integrity_checks(fake)
            meta_check = next(c for c in checks if c["name"] == "Model artifact sync: lstm_meta.json")
            onnx_check = next(c for c in checks if c["name"] == "Model artifact sync: lstm_final.onnx")
            self.assertEqual(meta_check["status"], "FAIL")
            self.assertEqual(onnx_check["status"], "FAIL")

    def test_golden_validator_rejects_bad_length(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake = pathlib.Path(td)
            (fake / "models").mkdir(parents=True)
            (fake / "models" / "lstm_meta.json").write_text('{"look_back_min": 3, "horizons_min": [1]}', encoding="utf-8")
            (fake / "models" / "golden_example.json").write_text(
                '{"window_end": "1995-08-31 12:00:00", "requests_per_min": [1.0, 2.0], "expected_forecast_req_per_min": {"1": 2.0}}',
                encoding="utf-8",
            )
            ok, msgs = integrity_validator.validate_golden_fixture(fake)
            self.assertFalse(ok)
            self.assertTrue(any("length" in m for m in msgs))


if __name__ == "__main__":
    unittest.main()
