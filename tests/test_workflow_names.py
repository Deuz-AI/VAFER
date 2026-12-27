"""Check the actual agent labels passed to the host, not just fixture routing keys."""
import copy
import unittest
import test_build as build
import test_brainstorm as ideas
import test_deep_research as research
import test_eval_workflow as experiment


class ProgressTests(unittest.TestCase):
    def test_visible_labels_and_phases(self):
        for suite, module in [(build.WorkflowTest, build), (ideas.WorkflowTests, ideas),
                              (research.WorkflowTests, research), (experiment.EvalWorkflowTest, experiment)]:
            with self.subTest(module=module.__name__):
                for lang in ("Türkçe", "English"):
                    play = suite().play(args={**module.ARGS, "language":lang})
                    labels = [c["display"] for c in play["calls"]]
                    self.assertTrue(all(6 <= len(s) <= 85 and "\n" not in s for s in labels), labels)
                    self.assertEqual(len(labels), len(set(labels)), labels)
                    self.assertTrue(all(" " in c["phase"] for c in play["calls"]))
                    self.assertFalse(any("impl:" in s or "gate:" in s for s in labels))
                    if lang == "Türkçe":
                        self.assertRegex(" ".join(labels), "[çğıöşüİ]")
                        if module is build:
                            self.assertIn("T1 · Uygula · Write greet", labels)
                            self.assertIn("T1 · Testleri çalıştır", labels)
                        if module is research:
                            self.assertIn("S1 · Araştır · Section 1", labels)
                        if module is ideas:
                            self.assertIn("Kullanıcı deneyimi", " ".join(labels))

    def test_high_risk_serial_review_and_retry_labels(self):
        start = copy.deepcopy(build.START)
        start["tasks"][0].update(risk="high", effort="low")
        result = build.WorkflowTest().play(start=start, gateFails={"T1":1})
        self.assertEqual([c["label"] for c in result["calls"]][:7],
                         ["start", "impl:T1", "gate:T1", "fix:T1", "regate:T1", "check:T1", "impl:T2"])
        self.assertEqual(len({c["display"] for c in result["calls"]}), len(result["calls"]))
        check = next(c["prompt"] for c in result["calls"] if c["label"] == "check:T1")
        self.assertIn("logs/T1-removed.log", check)
        self.assertNotIn("T1-red.log", check)
        failed = build.WorkflowTest().play(start=start, fail=["check:T1"])
        self.assertFalse(failed["result"]["ok"])
        self.assertNotIn("impl:T2", [c["label"] for c in failed["calls"]])
