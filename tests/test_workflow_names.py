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
                    self.assertFalse(any("impl:" in s or "record:" in s for s in labels))
                    if lang == "Türkçe":
                        self.assertRegex(" ".join(labels), "[çğıöşüİ]")
                        if module is build:
                            self.assertIn("T1 · Uygula · Write greet", labels)
                            self.assertEqual(labels[-1], "Dalın tamamını incele")
                        if module is research:
                            self.assertIn("S1 · Araştır · Section 1", labels)
                        if module is ideas:
                            self.assertIn("Kullanıcı deneyimi", " ".join(labels))

    def test_high_risk_serial_review_and_retry_labels(self):
        start = copy.deepcopy(build.START)
        start["tasks"][0].update(risk="high", effort="low")
        result = build.WorkflowTest().play(start=start, gateFails={"T1":1})
        self.assertEqual([c["label"] for c in result["calls"]][:5], ["start", "impl:T1", "fix:T1", "check:T1", "impl:T2"])
        for lang, words in (("Türkçe", ("Uygula", "Sonucu kaydet", "Düzelt", "Sonucu yeniden kaydet")),
                            ("English", ("Implement", "Record the result", "Fix", "Record the result again"))):
            played = build.WorkflowTest().play(args={**build.ARGS, "language": lang}, fail=["impl:T1", "fix:T1"])
            labels = [c["display"] for c in played["calls"]]
            self.assertEqual([s.split(" · ")[:2] for s in labels[1:5]], [["T1", word] for word in words])
            self.assertEqual(len(set(labels)), len(labels))
            self.assertEqual([c["phase"] for c in played["calls"][1:5]], ["Implement the plan"] * 2 + ["Repair failed checks"] * 2)
        failed = build.WorkflowTest().play(start=start, fail=["check:T1"])
        self.assertFalse(failed["result"]["ok"])
        self.assertNotIn("impl:T2", [c["label"] for c in failed["calls"]])
