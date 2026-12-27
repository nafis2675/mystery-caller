"""Exercise benchmark completion and source checks with simulated calls."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


class Benchmark(unittest.TestCase):
    def run_fixture(self, verdict, change_inputs=False):
        import full_test

        agent = {"id": "restaurant"}
        test = {"id": "T01", "title": "Fixture", "source": "Reference"}
        revision = "frozen"

        def work(_agent, runs):
            nonlocal revision
            runs[0]["verdict"] = verdict
            if change_inputs:
                revision = "changed"

        with TemporaryDirectory() as directory:
            output = StringIO()
            folder = Path(directory)
            with patch.multiple(full_test, OUT=folder, version=lambda: revision), patch.multiple(
                full_test.server,
                agents=lambda: [agent],
                get_tests=lambda _agent_id: [test],
                new_run=lambda *args, **kwargs: {"id": "fixture", "verdict": ""},
                work=work,
            ), patch.object(full_test.sys, "argv", ["full_test.py", "1"]), redirect_stdout(output):
                full_test.main()
            return output.getvalue(), (folder / "score.txt").exists()

    def test_input_change_during_a_call_cannot_finish_a_benchmark(self):
        output, score = self.run_fixture("PASS", change_inputs=True)
        self.assertIn("STOPPED: a file changed", output)
        self.assertNotIn("FULL TEST DONE", output)
        self.assertFalse(score)

    def test_call_errors_are_reported_as_incomplete(self):
        output, score = self.run_fixture("ERROR")
        self.assertIn("INCOMPLETE: 2 calls need a retry", output)
        self.assertNotIn("FULL TEST DONE", output)
        self.assertFalse(score)

    def test_stable_benchmark_writes_a_score(self):
        output, score = self.run_fixture("PASS")
        self.assertIn("FULL TEST DONE", output)
        self.assertTrue(score)
