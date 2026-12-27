import shutil
import tempfile
import unittest
from pathlib import Path

import test_build as build
import vafer_verify as verify

setUpModule, tearDownModule = build.setUpModule, build.tearDownModule
EMPTY = "running 0 tests\ntest result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out\n"
PASS = "running 1 test\ntest result: ok. 1 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out\n"


class CargoSummaries(unittest.TestCase):
    def test_aggregate_across_targets(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log"
            for body, code, result in [
                (EMPTY, 0, "INCOMPLETE"), (EMPTY.replace("0 ignored", "1 ignored"), 0, "INCOMPLETE"),
                (EMPTY + PASS + EMPTY, 0, "PASS"), (EMPTY, 101, "FAIL"),
                (PASS + EMPTY.replace("0 failed", "1 failed"), 0, "FAIL"),
                ("no tests ran\nerror: failed\n", 1, "FAIL"),
                ("running 0 tests\n", 0, "INCOMPLETE")
            ]:
                log.write_text("$ cargo test\n" + body, encoding="utf-8")
                with self.subTest(body=body, code=code):
                    self.assertEqual(verify.test_result(log, code), result)


class CargoGate(build.RepoCase):
    def test_gate_and_package(self):
        empty = 'python -c "print(\'test result: ok. 0 passed; 0 failed; 1 ignored; 0 measured; 0 filtered out\')"'
        self.start(build.plan(build.block("T1", run=empty), build.block("T2"),
                              header=f"Goal: Example\nSuite: {empty}"))
        self.write("src/t1.py", "a = 2")
        code, out = self.cli("gate", self.run, "--tasks", "T1")
        self.assertEqual((code, out["results"][0]["commit"]), (1, None))
        self.assertEqual(out["results"][0]["result"], "INCOMPLETE")
        self.assertEqual(self.cli("status", self.run)[1]["result"], "INCOMPLETE")
        (self.repo / "src/t1.py").unlink()
        self.write("src/t2.py", "b = 3")
        self.assertEqual(self.cli("gate", self.run, "--tasks", "T2")[0], 0)
        self.assertEqual(self.cli("package", self.run)[1]["suite"]["result"], "INCOMPLETE")

    @unittest.skipUnless(shutil.which("cargo"), "Cargo unavailable")
    def test_real_filtered_rust_library(self):
        self.write("Cargo.toml", '[package]\nname="filtered"\nversion="0.1.0"\nedition="2021"\n')
        self.write("src/lib.rs", "#[test] fn real_test() { assert_eq!(2+2,4); }\n")
        for name, expected in [("missing_filter", "INCOMPLETE"), ("real_test", "PASS")]:
            _, report = verify.standalone(self.repo, self.repo / ".vafer/verify" / name, "full",
                                          "cargo test --offline --lib " + name, 90)
            self.assertEqual(report["result"], expected, Path(report["log"]).read_text(encoding="utf-8"))
