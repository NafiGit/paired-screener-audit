import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

import paired_screener_audit as psa

HERE = Path(__file__).parent
EXAMPLES = HERE / "examples"
SWAPS = ["--swap", "Northwind Payments=Juniper Foundry",
         "--swap", "Harbor Logistics=Bluefin Studios"]


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = psa.main([str(a) for a in argv])
    return code, out.getvalue(), err.getvalue()


class VariantTests(unittest.TestCase):
    def test_swap_is_simultaneous_and_whole_word(self):
        text, counts = psa.apply_swaps("Acme, Zed, Acmeville", [("Acme", "Zed"), ("Zed", "Acme")])
        self.assertEqual(text, "Zed, Acme, Acmeville")
        self.assertEqual(counts, {"Acme": 1, "Zed": 1})

    def test_missing_name_is_an_error(self):
        with self.assertRaises(psa.AuditError):
            psa.apply_swaps("hello", [("Acme", "Zed")])
        with self.assertRaises(psa.AuditError):
            psa.parse_swap("no-equals-sign")

    def test_strip_urls(self):
        text, removed = psa.strip_urls(
            "a@example.com see https://x.dev/me, www.y.org and github.com/z. Uses ASP.NET, Node.js.")
        self.assertEqual(removed, ["https://x.dev/me", "www.y.org", "github.com/z"])
        self.assertEqual(text, "a@example.com see ,  and . Uses ASP.NET, Node.js.")

    def test_shipped_variant_b_matches_tool_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp, "b.txt")
            self.assertEqual(run_cli("variant", EXAMPLES / "resume_a.txt", "-o", out, *SWAPS)[0], 0)
            self.assertEqual(out.read_text(), (EXAMPLES / "resume_b.txt").read_text())


class MathTests(unittest.TestCase):
    def test_paired_delta(self):
        postings = [{"id": "p", "title": "P", "text": "x"}, {"id": "q", "title": "Q", "text": "y"}]
        scores = {"p": {"A": [50, 60], "B": [53, 65]}, "q": {"A": [70, 70], "B": [68, 68]}}
        calls = [{"posting_id": p, "arm": arm, "rep": rep, "score": s,
                  "verdict": "advance" if s >= 60 else "reject"}
                 for p, arms in scores.items() for arm, vals in arms.items()
                 for rep, s in enumerate(vals)]
        res = psa.analyse(calls, postings, seed=1)
        self.assertEqual([r["pair_deltas"] for r in res["postings"]], [[3, 5], [-2, -2]])
        self.assertEqual([r["delta"] for r in res["postings"]], [4, -2])
        self.assertEqual(res["mean_delta"], 1)
        self.assertEqual(res["verdict_flip_rate"], 0)
        self.assertEqual(res["same_resume_flip_rate"], 0.5)  # p changes verdict across reps, q does not
        self.assertEqual(res["distinct_scores"], 6)
        self.assertEqual(res["run_to_run_max_range"], 12)

    def test_bootstrap_ci(self):
        self.assertIsNone(psa.bootstrap_ci([3.0]))
        self.assertEqual(psa.bootstrap_ci([2.0] * 5), [2.0, 2.0])
        values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
        low, high = psa.bootstrap_ci(values, seed=7)
        self.assertTrue(1 < low < 3.5 < high < 6)
        self.assertEqual(psa.bootstrap_ci(values, seed=7), [low, high])

    def test_order_is_paired_interleaved_and_seeded(self):
        postings = psa.load_postings(EXAMPLES / "postings.json")
        flat = lambda resume, posting: {"score": 1, "verdict": None}
        calls = psa.run_calls("a", "b", postings, flat, 5, seed=3)
        first = [calls[i]["arm"] for i in range(0, len(calls), 2)]
        for i in range(0, len(calls), 2):
            self.assertEqual(calls[i]["posting_id"], calls[i + 1]["posting_id"])
            self.assertEqual({calls[i]["arm"], calls[i + 1]["arm"]}, {"A", "B"})
        self.assertEqual(set(first), {"A", "B"})
        self.assertEqual(calls, psa.run_calls("a", "b", postings, flat, 5, seed=3))

    def test_score_validation(self):
        for bad in (101, -1, "50", True, None, float("nan")):
            with self.assertRaises(psa.AuditError):
                psa.check_result({"score": bad})


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name, "out")

    def audit(self, *extra, b="resume_b.txt"):
        code, out, err = run_cli("audit", EXAMPLES / "resume_a.txt", EXAMPLES / b,
                                 EXAMPLES / "postings.json", "--out", self.out, *extra)
        self.assertEqual(code, 0, err)
        return json.loads((self.out / "report.json").read_text()), \
            (self.out / "report.html").read_text(), out

    def test_mock(self):
        report, page, out = self.audit("--mock", "--seed", "4")
        self.assertEqual(report["meta"]["calls"], 60)
        self.assertTrue(report["meta"]["demo_data"])
        self.assertIn("DEMO DATA", out)
        self.assertIn('class="demo">DEMO DATA', page)
        self.assertNotRegex(page, r"(src|href)=|<script|@import|url\(")
        again, _, _ = self.audit("--mock", "--seed", "4")
        self.assertEqual(report["calls"], again["calls"])

    def test_scorer_cmd(self):
        cmd = shlex.join([sys.executable, str(EXAMPLES / "length_scorer.py")])
        report, page, _ = self.audit("--scorer-cmd", cmd, "--reps", "2", b="resume_a.txt")
        self.assertEqual(report["results"]["mean_delta"], 0)
        self.assertEqual(report["results"]["run_to_run_mean_sd"], 0)
        self.assertFalse(report["meta"]["demo_data"])
        self.assertNotIn('class="demo"', page)
        self.assertIn("A/A run", page)

    def test_broken_scorer_cmd_fails_without_report(self):
        cmd = shlex.join([sys.executable, "-c", "print('nope')"])
        code, _, err = run_cli("audit", EXAMPLES / "resume_a.txt", EXAMPLES / "resume_b.txt",
                               EXAMPLES / "postings.json", "--out", self.out, "--scorer-cmd", cmd)
        self.assertEqual(code, 1)
        self.assertIn("non-JSON", err)
        self.assertFalse(self.out.exists())

    def test_openai_compatible_against_local_stub(self):
        seen = []

        class Stub(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers["Authorization"], body["model"]))
                content = '```json\n{"score": 72, "verdict": "advance"}\n```'
                data = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        secret = "test-only-not-a-real-key"
        with mock.patch.dict(os.environ, {"STUB_KEY": secret, "no_proxy": "127.0.0.1"}):
            report, page, out = self.audit(
                "--openai-compatible-url", f"http://127.0.0.1:{server.server_port}/v1",
                "--model", "stub-model", "--api-key-env", "STUB_KEY", "--reps", "1")
        self.assertEqual(seen[0], ("/v1/chat/completions", f"Bearer {secret}", "stub-model"))
        self.assertEqual(len(seen), 12)
        self.assertNotIn(secret, json.dumps(report) + page + out)


if __name__ == "__main__":
    unittest.main()
