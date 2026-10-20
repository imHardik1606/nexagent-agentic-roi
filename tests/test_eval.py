import io
import os
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

from backend import CloudBackend, LocalBackend
from eval import run
from eval.tasks import checker_self_test


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        import json
        return json.dumps(self.payload).encode("utf-8")


class FakeCloudCompletions:
    def __init__(self):
        self.messages = None

    def create(self, **kwargs):
        self.messages = kwargs["messages"]
        return type("Response", (), {
            "choices": [type("Choice", (), {"message": type("Message", (), {"content": "done", "tool_calls": []})()})()],
            "usage": type("Usage", (), {"prompt_tokens": 1, "completion_tokens": 1})(),
        })()


class FakeLocalClient:
    def __init__(self):
        self.messages = None

    def chat(self, **kwargs):
        self.messages = kwargs["messages"]
        return {"message": {"content": "done", "tool_calls": []}, "prompt_eval_count": 1, "eval_count": 1}


class EvalTests(unittest.TestCase):
    def test_checker_self_test(self):
        self.assertEqual(checker_self_test()["smoke_simple"], False)

    def test_all_local_preflight_does_not_require_cloud_key(self):
        payload = {"models": [{"name": "llama3.2:3b"}]}
        with patch.dict(os.environ, {}, clear=True), patch.object(run.urllib.request, "urlopen", return_value=FakeResponse(payload)):
            self.assertTrue(run.preflight_check("all_local"))

    def test_cloud_preflight_failure_writes_nothing(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), redirect_stderr(output):
            with self.assertRaises(SystemExit):
                run.preflight_check("all_cloud")
        self.assertIn("GROQ_API_KEY is not set", output.getvalue())

    def test_backend_tool_message_payloads(self):
        history = [
            {"role": "user", "content": "start"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_one", "type": "function",
                "function": {"name": "read_file", "arguments": {"path": "one.txt"}},
            }]},
            {"role": "tool", "tool_call_id": "call_one", "tool_name": "read_file", "content": "one"},
            {"role": "assistant", "content": "", "tool_calls": [{
                "id": "call_two", "type": "function",
                "function": {"name": "read_file", "arguments": {"path": "two.txt"}},
            }]},
            {"role": "tool", "tool_call_id": "call_two", "tool_name": "read_file", "content": "two"},
        ]

        cloud_client = FakeCloudCompletions()
        cloud = CloudBackend.__new__(CloudBackend)
        cloud.client = type("Client", (), {"chat": type("Chat", (), {"completions": cloud_client})()})()
        cloud.chat(history, [])
        cloud_calls = [message["tool_calls"][0] for message in cloud_client.messages if message.get("tool_calls")]
        self.assertTrue(all(call["id"] for call in cloud_calls))
        self.assertTrue(all(call["type"] == "function" and "function" in call for call in cloud_calls))
        self.assertIsInstance(cloud_calls[0]["function"]["arguments"], str)

        local_client = FakeLocalClient()
        local = LocalBackend.__new__(LocalBackend)
        local.client = local_client
        local.chat(history, [])
        local_calls = [message["tool_calls"][0] for message in local_client.messages if message.get("tool_calls")]
        self.assertTrue(all(call["id"] for call in local_calls))
        self.assertTrue(all("function" in call for call in local_calls))
        self.assertIsInstance(local_calls[0]["function"]["arguments"], dict)

    def test_output_parse_failed_produces_failed_run_and_eval_continues(self):
        import tempfile
        import groq
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"
            
            # Setup a fake client that raises BadRequestError with output_parse_failed on cloud chat
            mock_client = type("MockGroq", (), {})()
            def fake_create(*args, **kwargs):
                raise groq.BadRequestError(
                    message="failed_generation: model generated bad json",
                    response=type("R", (), {"status_code": 400, "headers": {}, "request": None})(),
                    body={"error": {"code": "output_parse_failed", "message": "failed_generation"}},
                )
            mock_client.chat = type("Chat", (), {"completions": type("C", (), {"create": staticmethod(fake_create)})()})()

            cloud = CloudBackend.__new__(CloudBackend)
            cloud.client = mock_client

            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.CloudBackend", return_value=cloud), \
                 patch("eval.run.CloudBackend", return_value=cloud), \
                 patch.object(eval_run, "preflight_check", return_value=True):
                # Run eval on 2 tasks
                task1 = TASKS[0]
                task2 = TASKS[1]
                with patch.object(eval_run, "TASKS", [task1, task2]):
                    with patch("sys.argv", ["eval.run", "--mode", "all_cloud", "--repeats", "1"]):
                        eval_run.main()

            # Verify runs.csv has 2 rows, both failed with provider_parse_error: output_parse_failed
            runs_csv = res_dir / "runs.csv"
            self.assertTrue(runs_csv.exists())
            import csv
            with runs_csv.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["passed"], "False")
            self.assertEqual(rows[0]["failure_reason"], "provider_parse_error: output_parse_failed")
            self.assertEqual(rows[1]["passed"], "False")
            self.assertEqual(rows[1]["failure_reason"], "provider_parse_error: output_parse_failed")

            # Verify calls.csv has 2 rows with tool_call_valid=False and error=output_parse_failed
            calls_csv = res_dir / "calls.csv"
            self.assertTrue(calls_csv.exists())
            with calls_csv.open(encoding="utf-8") as f:
                c_rows = list(csv.DictReader(f))
            self.assertEqual(len(c_rows), 2)
            self.assertEqual(c_rows[0]["tool_call_valid"], "False")
            self.assertEqual(c_rows[0]["error"], "output_parse_failed")

            # Verify traces were created
            traces_dir = res_dir / "traces"
            self.assertTrue(traces_dir.exists())
            self.assertEqual(len(list(traces_dir.glob("*.json"))), 2)

    def test_fake_404_aborts_with_no_runs_and_no_partial_calls(self):
        import tempfile
        import groq
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"

            mock_client = type("MockGroq", (), {})()
            def fake_create(*args, **kwargs):
                raise groq.NotFoundError(
                    message="Model not found",
                    response=type("R", (), {"status_code": 404, "headers": {}, "request": None})(),
                    body={"error": {"code": "model_not_found"}},
                )
            mock_client.chat = type("Chat", (), {"completions": type("C", (), {"create": staticmethod(fake_create)})()})()

            cloud = CloudBackend.__new__(CloudBackend)
            cloud.client = mock_client

            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.CloudBackend", return_value=cloud), \
                 patch("eval.run.CloudBackend", return_value=cloud), \
                 patch.object(eval_run, "preflight_check", return_value=True):
                with patch.object(eval_run, "TASKS", [TASKS[0]]):
                    with patch("sys.argv", ["eval.run", "--mode", "all_cloud", "--repeats", "1"]):
                        with self.assertRaises(SystemExit) as cm:
                            eval_run.main()
                        self.assertEqual(cm.exception.code, 1)

            # Check that runs.csv does not exist or has 0 rows
            runs_csv = res_dir / "runs.csv"
            calls_csv = res_dir / "calls.csv"
            self.assertFalse(runs_csv.exists())
            self.assertFalse(calls_csv.exists())

    def test_fake_429_retry_produces_retry_row_and_success_row(self):
        import tempfile
        import groq
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"

            call_count = 0
            mock_client = type("MockGroq", (), {})()
            def fake_create(*args, **kwargs):
                nonlocal call_count
                call_count += 1
                if call_count == 1:
                    raise groq.RateLimitError(
                        message="Rate limit reached. Please try again in 2s.",
                        response=type("R", (), {"status_code": 429, "headers": {"retry-after": "2"}, "request": None})(),
                        body={"error": {"message": "Rate limit reached"}},
                    )
                return type("Response", (), {
                    "choices": [type("Choice", (), {"message": type("Message", (), {"content": "The access code is 7391.", "tool_calls": []})()})()],
                    "usage": type("Usage", (), {"prompt_tokens": 10, "completion_tokens": 5})(),
                })()
            mock_client.chat = type("Chat", (), {"completions": type("C", (), {"create": staticmethod(fake_create)})()})()

            cloud = CloudBackend.__new__(CloudBackend)
            cloud.client = mock_client

            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.CloudBackend", return_value=cloud), \
                 patch("eval.run.CloudBackend", return_value=cloud), \
                 patch("backend.time.sleep") as mock_sleep, \
                 patch("config.CLOUD_MIN_INTERVAL_S", 0.0), \
                 patch.object(eval_run, "preflight_check", return_value=True):
                with patch.object(eval_run, "TASKS", [TASKS[0]]):
                    with patch("sys.argv", ["eval.run", "--mode", "all_cloud", "--repeats", "1"]):
                        eval_run.main()

            calls_csv = res_dir / "calls.csv"
            runs_csv = res_dir / "runs.csv"
            self.assertTrue(calls_csv.exists())
            self.assertTrue(runs_csv.exists())

            import csv
            with calls_csv.open(encoding="utf-8") as f:
                c_rows = list(csv.DictReader(f))
            self.assertEqual(len(c_rows), 2)
            self.assertEqual(c_rows[0]["error"], "rate_limited_retry")
            self.assertEqual(float(c_rows[0]["latency_s"]), 0.0)
            self.assertAlmostEqual(float(c_rows[0]["wait_s"]), 3.0, places=1)
            self.assertEqual(c_rows[1]["error"], "")
            self.assertAlmostEqual(float(c_rows[1]["wait_s"]), 0.0, places=1)

            with runs_csv.open(encoding="utf-8") as f:
                r_rows = list(csv.DictReader(f))
            self.assertEqual(len(r_rows), 1)
            self.assertEqual(r_rows[0]["passed"], "True")
            self.assertAlmostEqual(float(r_rows[0]["total_wait_s"]), 3.0, places=1)

    def test_fake_daily_limit_429_stops_cleanly(self):
        import tempfile
        import groq
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"

            mock_client = type("MockGroq", (), {})()
            def fake_create(*args, **kwargs):
                raise groq.RateLimitError(
                    message="Rate limit reached for requests per day (RPD): Limit 14400, Used 14400. Please try again in 5h.",
                    response=type("R", (), {"status_code": 429, "headers": {}, "request": None})(),
                    body={"error": {"message": "Rate limit reached on requests per day"}},
                )
            mock_client.chat = type("Chat", (), {"completions": type("C", (), {"create": staticmethod(fake_create)})()})()

            cloud = CloudBackend.__new__(CloudBackend)
            cloud.client = mock_client

            output = io.StringIO()
            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.CloudBackend", return_value=cloud), \
                 patch("eval.run.CloudBackend", return_value=cloud), \
                 patch.object(eval_run, "preflight_check", return_value=True), \
                 redirect_stderr(output):
                with patch.object(eval_run, "TASKS", [TASKS[0]]):
                    with patch("sys.argv", ["eval.run", "--mode", "all_cloud", "--repeats", "1"]):
                        with self.assertRaises(SystemExit) as cm:
                            eval_run.main()
                        self.assertEqual(cm.exception.code, 1)

            self.assertIn("Daily Groq limit reached", output.getvalue())
            runs_csv = res_dir / "runs.csv"
            calls_csv = res_dir / "calls.csv"
            self.assertFalse(runs_csv.exists())
            self.assertFalse(calls_csv.exists())

    def test_m5_checker_whitespace_and_lines(self):
        import tempfile
        from pathlib import Path
        from eval.tasks import TASKS

        m5_task = [t for t in TASKS if t.id == "m5"][0]
        with tempfile.TemporaryDirectory() as tmp_dir:
            sandbox = Path(tmp_dir)
            m5_task.setup(sandbox)

            # Correct backup with trailing newline
            (sandbox / "backup.txt").write_text("first line\nsecond line  \nthird line\nDONE\n\n", encoding="utf-8")
            passed, _ = m5_task.check(sandbox, None)
            self.assertTrue(passed)

            # Correct backup without trailing newline
            (sandbox / "backup.txt").write_text("first line\nsecond line\nthird line\nDONE", encoding="utf-8")
            passed, _ = m5_task.check(sandbox, None)
            self.assertTrue(passed)

            # Missing DONE
            (sandbox / "backup.txt").write_text("first line\nsecond line\nthird line\n", encoding="utf-8")
            passed, _ = m5_task.check(sandbox, None)
            self.assertFalse(passed)

            # DONE on same line
            (sandbox / "backup.txt").write_text("first line\nsecond line\nthird line DONE\n", encoding="utf-8")
            passed, _ = m5_task.check(sandbox, None)
            self.assertFalse(passed)

    def test_checker_self_test_all_20(self):
        outcomes = checker_self_test()
        self.assertEqual(len(outcomes), 20)
        self.assertEqual(outcomes, {
            "smoke_simple": False, "smoke_multi": False, "smoke_complex": False, "smoke_trap": True,
            "s2": False, "s3": False, "s4": False, "s5": False, "s6": False,
            "m2": False, "m3": False, "m4": False, "m5": False, "m6": False,
            "c2": False, "c3": False, "c4": False, "t2": True, "t3": True, "t4": True,
        })

    def test_local_parse_error_all_local_produces_failed_run(self):
        import tempfile
        import ollama
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"

            mock_client = type("MockOllama", (), {})()
            def fake_chat(*args, **kwargs):
                raise ollama.ResponseError("error parsing tool call: invalid character")
            mock_client.chat = fake_chat

            local = LocalBackend.__new__(LocalBackend)
            local.client = mock_client

            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.LocalBackend", return_value=local), \
                 patch.object(eval_run, "preflight_check", return_value=True):
                with patch.object(eval_run, "TASKS", [TASKS[0]]):
                    with patch("sys.argv", ["eval.run", "--mode", "all_local", "--repeats", "1"]):
                        eval_run.main()

            runs_csv = res_dir / "runs.csv"
            calls_csv = res_dir / "calls.csv"
            self.assertTrue(runs_csv.exists())
            self.assertTrue(calls_csv.exists())

            import csv
            with runs_csv.open(encoding="utf-8") as f:
                r_rows = list(csv.DictReader(f))
            self.assertEqual(len(r_rows), 1)
            self.assertEqual(r_rows[0]["passed"], "False")
            self.assertEqual(r_rows[0]["failure_reason"], "provider_parse_error: local_parse_error")

            with calls_csv.open(encoding="utf-8") as f:
                c_rows = list(csv.DictReader(f))
            self.assertEqual(len(c_rows), 1)
            self.assertEqual(c_rows[0]["tool_call_valid"], "False")
            self.assertEqual(c_rows[0]["error"], "local_parse_error")

    def test_local_parse_error_routed_escalates_to_cloud(self):
        import tempfile
        import ollama
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"

            mock_local_client = type("MockOllama", (), {})()
            def fake_chat(*args, **kwargs):
                raise ollama.ResponseError("error parsing tool call: syntax error in json")
            mock_local_client.chat = fake_chat

            local = LocalBackend.__new__(LocalBackend)
            local.client = mock_local_client

            mock_cloud_client = type("MockGroq", (), {})()
            def fake_create(*args, **kwargs):
                return type("Response", (), {
                    "choices": [type("Choice", (), {"message": type("Message", (), {"content": "The access code is 7391.", "tool_calls": []})()})()],
                    "usage": type("Usage", (), {"prompt_tokens": 10, "completion_tokens": 5})(),
                })()
            mock_cloud_client.chat = type("Chat", (), {"completions": type("C", (), {"create": staticmethod(fake_create)})()})()

            cloud = CloudBackend.__new__(CloudBackend)
            cloud.client = mock_cloud_client

            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.LocalBackend", return_value=local), \
                 patch("agent.CloudBackend", return_value=cloud), \
                 patch("config.CLOUD_MIN_INTERVAL_S", 0.0), \
                 patch.object(eval_run, "preflight_check", return_value=True):
                with patch.object(eval_run, "TASKS", [TASKS[0]]):
                    with patch("sys.argv", ["eval.run", "--mode", "routed", "--repeats", "1"]):
                        eval_run.main()

            runs_csv = res_dir / "runs.csv"
            calls_csv = res_dir / "calls.csv"
            self.assertTrue(runs_csv.exists())
            self.assertTrue(calls_csv.exists())

            import csv
            with runs_csv.open(encoding="utf-8") as f:
                r_rows = list(csv.DictReader(f))
            self.assertEqual(len(r_rows), 1)
            self.assertEqual(r_rows[0]["passed"], "True")
            self.assertEqual(int(r_rows[0]["escalations"]), 1)

            with calls_csv.open(encoding="utf-8") as f:
                c_rows = list(csv.DictReader(f))
            self.assertEqual(len(c_rows), 2)
            # Local call row: failed with local_parse_error
            self.assertEqual(c_rows[0]["backend"], "local")
            self.assertEqual(c_rows[0]["tool_call_valid"], "False")
            self.assertEqual(c_rows[0]["error"], "local_parse_error")
            self.assertEqual(c_rows[0]["escalated"], "False")

            # Cloud call row: succeeded with escalated=True
            self.assertEqual(c_rows[1]["backend"], "cloud")
            self.assertEqual(c_rows[1]["escalated"], "True")
            self.assertEqual(c_rows[1]["tool_call_valid"], "True")

    def test_local_connection_refused_aborts_eval(self):
        import tempfile
        import ollama
        from pathlib import Path
        import eval.run as eval_run
        from eval.tasks import TASKS

        with tempfile.TemporaryDirectory() as tmp_dir:
            res_dir = Path(tmp_dir) / "results"

            mock_local_client = type("MockOllama", (), {})()
            def fake_chat(*args, **kwargs):
                raise ollama.RequestError("Connection refused")
            mock_local_client.chat = fake_chat

            local = LocalBackend.__new__(LocalBackend)
            local.client = mock_local_client

            with patch("eval.run.RESULTS_DIR", res_dir), \
                 patch("agent.LocalBackend", return_value=local), \
                 patch.object(eval_run, "preflight_check", return_value=True):
                with patch.object(eval_run, "TASKS", [TASKS[0]]):
                    with patch("sys.argv", ["eval.run", "--mode", "all_local", "--repeats", "1"]):
                        with self.assertRaises(SystemExit) as cm:
                            eval_run.main()
                        self.assertEqual(cm.exception.code, 1)

            runs_csv = res_dir / "runs.csv"
            calls_csv = res_dir / "calls.csv"
            self.assertFalse(runs_csv.exists())
            self.assertFalse(calls_csv.exists())


if __name__ == "__main__":
    unittest.main()
