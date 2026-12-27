"""The console page in a real browser. Skipped when Playwright or its browser is not installed."""
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import server

try:
    from playwright.sync_api import Error, sync_playwright
except ImportError:
    sync_playwright = None


@unittest.skipUnless(sync_playwright, "Playwright is not installed")
class Page(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        data = Path(folder.name)
        change = patch.multiple(server, DATA=data, RUNS=data / "runs", WORKER={"thread": None}, STOP=threading.Event(), LIVE=type(server.LIVE)(),
                                api_key=lambda: "x")
        change.start()
        self.addCleanup(change.stop)
        agent = server.get_agent("restaurant")
        tests = [server.tidy_test({"id": f"T0{n}", "title": f"Test {n}", "goal": f"Goal {n}", "opening": "Hello?", "checks": ["Answers"], "day": "2026-12-24"}) for n in (1, 2)]
        server.write_json(server.tests_path("restaurant"), tests)
        self.runs = []
        for test, verdict in zip(tests, ("PASS", "ERROR")):
            run = server.new_run(agent, test, "normal", False)
            run.update(status="done", verdict=verdict, ended="caller finished", turns=[{"who": "agent", "text": test["title"], "audio": False}])
            server.write_json(server.RUNS / run["id"] / "run.json", run)
            self.runs.append(run["id"])
        listener = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        listener.daemon_threads = True
        threading.Thread(target=listener.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(listener.server_close)
        self.addCleanup(listener.shutdown)
        tool = sync_playwright().start()
        self.addCleanup(tool.stop)
        try:
            browser = tool.chromium.launch()
        except Error:
            self.skipTest("The Playwright browser is not installed")
        self.addCleanup(browser.close)
        self.page = browser.new_page()
        self.page.goto(f"http://127.0.0.1:{listener.server_address[1]}/?agent=restaurant")
        self.page.wait_for_function("shown !== null")

    def busy(self):
        """A call that this page does not watch, for example from another tab. Stop ends it."""
        server.STOP.clear()
        server.WORKER["thread"] = threading.Thread(target=server.STOP.wait, args=(20,), daemon=True)
        server.WORKER["thread"].start()
        self.addCleanup(server.STOP.set)
        self.page.evaluate("load()")
        self.page.wait_for_function("document.getElementById('call').disabled")

    def test_the_picked_test_is_shown_when_answers_come_back_out_of_order(self):
        self.page.evaluate("""slow => { const real = api; api = async (path, ...rest) => {
            const data = await real(path, ...rest); if (path.includes(slow)) await wait(400); return data; }; }""", self.runs[0])
        self.page.evaluate("Promise.all([choose('T01'), choose('T02')])")
        self.assertEqual(["T02", "T02"], self.page.evaluate("[picked, shown.test_id]"))

    def test_the_buttons_work_again_after_a_call_that_the_page_did_not_watch(self):
        self.busy()
        server.STOP.set()
        self.page.wait_for_function("!document.getElementById('call').disabled", timeout=4000)

    def test_stop_still_stops_a_call_after_a_replay(self):
        self.page.evaluate("replay(shown)")
        self.busy()
        self.page.click("#stop")
        self.assertTrue(server.STOP.wait(2))

    def test_a_call_without_a_verdict_can_be_graded_from_the_page(self):
        def grade(run, agent, test):
            time.sleep(0.2)
            run["caller_ok"] = True
            return [{"check": "Answers", "result": "pass", "reason": "<img src=x>", "quote": "", "quote_found": False}]
        self.page.evaluate("choose('T02')")
        with patch.object(server, "grade", side_effect=grade):
            self.page.click("#gradeAgain")
            self.page.wait_for_function("document.getElementById('verdict').textContent === 'PASS'", timeout=5000)
        self.page.wait_for_function("!document.getElementById('call').disabled", timeout=4000)
        self.assertEqual(0, self.page.locator("#checks img").count())  # words from a model are never HTML


if __name__ == "__main__":
    unittest.main()
