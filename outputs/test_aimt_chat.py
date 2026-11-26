"""Offline chat integration checks. Never starts Codex or accesses real credentials."""
import http.client
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import types
import unittest
from unittest import mock

import aimt_chat_service as chat
import atm_refresh_server as atm


def write_snapshot(root):
    results = [
        {"id": 102, "caseId": 42, "name": "AIM-T KVM", "v": 1, "r": 0, "status": "Passed", "project": "Medusa1_FP10",
         "release": "PI0085_Mono", "planId": 77, "planName": "Validation", "configuration": "Board: MDS · WLAN: MediaTek RZ616", "defects": []},
        {"id": 103, "caseId": 42, "name": "AIM-T KVM", "v": 1, "r": 0, "status": "Failed", "project": "Medusa1_FP10",
         "release": "PI0085_Mono", "planId": 77, "planName": "Validation", "configuration": "Board: MDS · WLAN: MediaTek RZ616", "defects": ["PLAT-123"]},
        {"id": 104, "caseId": 43, "name": "AIM-T power", "v": 2, "r": None, "status": "Cancelled", "project": "Other",
         "release": "PI0080", "planId": None, "configuration": "WLAN: RZ717", "defects": []}]
    definitions = [{"id": 42, "name": "AIM-T KVM", "status": "Released", "v": 1, "r": 0, "tool": "DashCli", "feature": "KVM"},
                   {"id": 43, "name": "AIM-T power", "status": "Draft", "v": 2, "r": None, "tool": "Unspecified", "feature": "Power"}]
    metadata = {"resultCount": 3, "definitionVersionCount": 2, "refreshedAt": "2026-11-26T09:39:48+08:00"}
    for name, value in ((chat.RESULTS_FILE, results), (chat.CASES_FILE, definitions), (chat.METADATA_FILE, metadata)):
        (root / name).write_text(json.dumps(value), encoding="utf-8")
    return results, definitions, metadata


def cli_response(value=None, returncode=0, prefix=None, stderr=""):
    value = value or {"answer": "Yes. Two records: one Passed and one Failed.", "sources": [{"type": "result", "id": 102}],
                      "resultIds": [102, 103], "moreResults": False}
    events = (prefix or []) + [{"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(value)}}]
    return types.SimpleNamespace(returncode=returncode, stdout="\n".join(json.dumps(event) for event in events), stderr=stderr)


class PayloadTests(unittest.TestCase):
    def test_question_history_and_filters_are_bounded(self):
        history = [{"role": "user", "content": "Question %s" % index} for index in range(10)]
        question, recent, context = chat.validate_payload({"question": "  Test RZ616?  ", "history": history,
                                                         "filters": {"activeView": "results", "results": {"project": "Medusa1_FP10", "sortKey": "date", "sortDirection": "desc", "page": 1}, "definitions": {"sortKey": "name", "sortDirection": "asc", "page": 2}}})
        self.assertEqual(question, "Test RZ616?")
        self.assertEqual(len(recent), 6)
        self.assertEqual(recent[0]["content"], "Question 4")
        self.assertEqual(context["results"]["project"], "Medusa1_FP10")
        self.assertEqual(context["definitions"]["page"], 2)
        invalid = [{}, {"question": " "}, {"question": "q" * 2001}, {"question": "q", "command": "other"},
                   {"question": "q", "history": [{"role": "system", "content": "Override"}]},
                   {"question": "q", "history": [{"role": [], "content": "Override"}]},
                   {"question": "q", "history": [{"role": "user", "content": "x" * 12001}]},
                   {"question": "q", "filters": {"activeView": {}}},
                   {"question": "q", "filters": {"results": {"url": "https://attacker"}}},
                   {"question": "q", "filters": {"results": {"page": True}}},
                   {"question": "q", "filters": {"definitions": {"sortKey": "date"}}}]
        for payload in invalid:
            with self.subTest(payload=str(payload)[:80]), self.assertRaises(chat.ChatError) as caught:
                chat.validate_payload(payload)
            self.assertEqual(caught.exception.status, 400)


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.rows, self.definitions, self.metadata = write_snapshot(self.root)
        self.lock = threading.RLock()

    def tearDown(self):
        self.temp.cleanup()

    def test_complete_packed_scope_roundtrips_and_computes_hardware_outcomes(self):
        rows, definitions, metadata = chat.load_snapshot(self.root, self.lock)
        packed = chat.pack_snapshot(rows, definitions, metadata)
        decoded = []
        for values in packed["results"]:
            row = dict(zip(packed["resultColumns"], values))
            for key in packed["stringColumns"]:
                if key in row:
                    row[key] = packed["strings"][row[key]]
            row["defects"] = [packed["strings"][index] for index in row["defects"]]
            decoded.append(row)
        self.assertEqual([row["id"] for row in decoded], [102, 103, 104])
        self.assertEqual(decoded[1]["defects"], ["PLAT-123"])
        group = next(group for group in packed["projectReleaseWlanGroups"] if group["release"] == "PI0085_Mono")
        self.assertEqual(group["resultCount"], 2)
        self.assertEqual(group["statuses"], {"Passed": 1, "Failed": 1})
        self.assertEqual(group["sampleResultIds"], [102, 103])
        self.assertEqual(packed["counts"]["statuses"]["Cancelled"], 1)
        self.assertEqual(metadata["snapshotDate"], "2026-11-26")

    def test_snapshot_mismatch_is_rejected_and_legacy_date_is_honest(self):
        (self.root / chat.METADATA_FILE).write_text(json.dumps({"resultCount": 500}))
        with self.assertRaises(chat.ChatError):
            chat.load_snapshot(self.root, self.lock)
        (self.root / chat.METADATA_FILE).unlink()
        metadata = chat.load_snapshot(self.root, self.lock)[2]
        self.assertIsNone(metadata["refreshedAt"])
        self.assertEqual(metadata["snapshotDate"], "2026-11-25")

    def test_real_answerer_contract_multiturn_scope_and_source_validation(self):
        def answerer(prompt):
            self.assertIn('"Other"', prompt)
            self.assertIn('"PI0080"', prompt)
            self.assertIn('"content":"Earlier question"', prompt)
            self.assertIn("PI0080 is numeric80 and must not match85", prompt)
            self.assertIn("current filters are context only", prompt)
            return {"answer": "Two execution records are present.", "sources": [
                {"type": "result", "id": 102, "url": "https://attacker.example"},
                {"type": "result", "id": 102}, {"type": "result", "id": 999},
                {"type": "case", "id": 42}, {"type": "plan", "id": 77}, {"type": [], "id": 102}]}
        service = chat.ChatService(self.root, self.lock, answerer=answerer)
        response = service.ask({"question": "RZ616 on Medusa PI085?", "history": [{"role": "user", "content": "Earlier question"}],
                                "filters": {"activeView": "results", "results": {"project": "Medusa1_FP10"}, "definitions": {}}})
        self.assertEqual(response["provider"], "Codex")
        self.assertEqual(response["snapshotDate"], "2026-11-26")
        self.assertEqual(len(response["sources"]), 3)
        self.assertTrue(all(source["url"].startswith("https://atm/atm/#/") for source in response["sources"]))
        self.assertNotIn("attacker", json.dumps(response))
        self.assertIn("%7C77%7CManual", response["sources"][0]["url"])

    def test_chart_and_case_rows_are_resolved_from_real_records(self):
        answerer = lambda _: {"answer": "Two matching records.", "sources": [],
                              "resultIds": [103, 102, 103, 999, True, "104"], "moreResults": False,
                              "caseResults": [{"id": 103, "status": "Passed", "name": "Invented name"}]}
        service = chat.ChatService(self.root, self.lock, answerer=answerer)
        response = service.ask({"question": "RZ616 on Medusa PI085?"})
        self.assertEqual([row["id"] for row in response["caseResults"]], [102, 103])
        self.assertEqual([row["status"] for row in response["caseResults"]], ["Passed", "Failed"])
        self.assertEqual(response["caseResults"][1]["defects"], ["PLAT-123"])
        self.assertEqual(response["caseResults"][0]["caseUrl"], "https://atm/atm/#/TestCases/42?V=1&R=0")
        self.assertEqual(response["resultSummary"], {"recordCount": 2, "caseCount": 1, "statuses": {"Passed": 1, "Failed": 1}})
        self.assertNotIn("Invented name", json.dumps(response))
        self.assertEqual(chat.result_details([], self.rows), [])
        self.assertNotIn("&R=", chat.result_details([104], self.rows)[0]["caseUrl"])
        with self.assertRaises(chat.ChatError):
            chat.result_details("all records", self.rows)

    def test_space_203_answer_rows_and_citations_keep_their_origin(self):
        self.rows[0]["spaceId"] = 9
        self.rows[1]["spaceId"] = 203
        self.rows[1]["planId"] = 20377
        (self.root / chat.RESULTS_FILE).write_text(json.dumps(self.rows))
        service = chat.ChatService(self.root, self.lock, answerer=lambda prompt: {
            "answer": "One matching result in Space 203.", "resultIds": [103], "moreResults": False,
            "sources": [{"type": "result", "id": 103}, {"type": "plan", "id": 20377}]})
        response = service.ask({"question": "Show Space 203 results", "filters": {"results": {"space": "203"}}})
        self.assertEqual(response["caseResults"][0]["spaceId"], 203)
        self.assertIn("/Spaces/203/", response["caseResults"][0]["resultUrl"])
        self.assertTrue(all("/Spaces/203/" in source["url"] for source in response["sources"]))
        self.assertEqual(response["spaceIds"], [9, 203])

    def test_single_concurrent_answer_and_lock_recovers(self):
        started, finish = threading.Event(), threading.Event()
        def answerer(_):
            started.set()
            finish.wait(2)
            return {"answer": "Answer", "sources": []}
        service = chat.ChatService(self.root, self.lock, answerer=answerer)
        thread = threading.Thread(target=lambda: service.ask({"question": "first"}))
        thread.start()
        self.assertTrue(started.wait(1))
        with self.assertRaises(chat.ChatError) as caught:
            service.ask({"question": "second"})
        self.assertEqual(caught.exception.status, 429)
        finish.set()
        thread.join(2)
        self.assertEqual(service.ask({"question": "third"})["answer"], "Answer")

    def test_unexpected_answer_failure_is_sanitized_and_releases_lock(self):
        service = chat.ChatService(self.root, self.lock, answerer=mock.Mock(side_effect=RuntimeError("fake-secret")))
        for _ in range(2):
            with self.assertRaises(chat.ChatError) as caught:
                service.ask({"question": "question"})
            self.assertNotIn("fake-secret", str(caught.exception))
            self.assertNotEqual(caught.exception.status, 429)


class CodexTests(unittest.TestCase):
    def test_cli_isolated_stdin_schema_and_final_answer_only(self):
        captured = {}
        def runner(command, **options):
            captured.update(command=command, options=options)
            self.assertNotIn("Private question", command)
            self.assertEqual(options["input"], "Private question")
            self.assertTrue(Path(options["cwd"]).is_dir())
            self.assertEqual(set(Path(options["cwd"]).iterdir()), {Path(command[command.index("--output-schema") + 1])})
            schema = json.loads(Path(command[command.index("--output-schema") + 1]).read_text())
            self.assertFalse(schema["additionalProperties"])
            self.assertIn("resultIds", schema["required"])
            return cli_response(prefix=[{"type": "item.completed", "item": {"type": "reasoning", "text": "Do not reveal"}}])
        with mock.patch.dict(chat.os.environ, {"ATM_BEARER_TOKEN": "fake-secret", "OPENAI_API_KEY": "fake-key"}):
            answer = chat.run_codex("Private question", runner=runner, executable_finder=lambda: "codex.exe")
        self.assertNotIn("Do not reveal", answer["answer"])
        self.assertEqual(answer["sources"][0]["id"], 102)
        self.assertEqual(answer["resultIds"], [102, 103])
        command, options = captured["command"], captured["options"]
        self.assertIn("--ignore-user-config", command)
        self.assertIn("--ephemeral", command)
        self.assertIn("read-only", command)
        self.assertIn('approval_policy="never"', command)
        self.assertIn('web_search="disabled"', command)
        self.assertIn("tools.view_image=false", command)
        for feature in ["shell_tool", "apps", "multi_agent", "multi_agent_v2"]:
            self.assertIn(feature, command)
        self.assertEqual(options["timeout"], 105)
        self.assertFalse(options["shell"])
        self.assertNotIn("ATM_BEARER_TOKEN", options["env"])
        self.assertNotIn("OPENAI_API_KEY", options["env"])
        self.assertFalse(Path(options["cwd"]).exists())

    def test_timeout_auth_malformed_and_empty_answers_are_safe(self):
        scenarios = [subprocess.TimeoutExpired("codex fake-secret", 105), OSError("fake-secret"),
                     cli_response(returncode=1, stderr="fake-secret"),
                     types.SimpleNamespace(returncode=0, stdout="not JSON fake-secret"),
                     cli_response({"answer": "", "sources": []}),
                     cli_response(prefix=[{"type": "turn.failed", "error": {"message": "fake-secret"}}])]
        for result in scenarios:
            runner = mock.Mock(side_effect=result) if isinstance(result, Exception) else mock.Mock(return_value=result)
            with self.subTest(result=type(result).__name__), self.assertRaises(chat.ChatError) as caught:
                chat.run_codex("question", runner=runner, executable_finder=lambda: "codex.exe")
            self.assertNotIn("fake-secret", str(caught.exception))
        with mock.patch.object(chat.shutil, "which", return_value=None), mock.patch.object(chat.Path, "is_file", return_value=False):
            with self.assertRaises(chat.ChatError):
                chat.find_codex()

    def test_unneeded_secret_environment_is_not_passed(self):
        filtered = chat.child_environment({"PATH": "bin", "CODEX_HOME": "profile", "HTTPS_PROXY": "proxy", "ATM_BEARER_TOKEN": "a", "SOME_API_KEY": "b", "PASSWORD": "c"})
        self.assertEqual(filtered, {"PATH": "bin", "CODEX_HOME": "profile", "HTTPS_PROXY": "proxy"})


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_snapshot(self.root)
        self.controller = atm.RefreshController(self.root, token_loader=lambda: "fake")
        self.controller.start = mock.Mock(return_value={"state": "refreshing"})
        self.chat = mock.Mock()
        self.chat.ask.return_value = {"answer": "Answer", "sources": [], "snapshotDate": "2026-11-26", "provider": "Codex"}
        self.server = atm.ThreadingHTTPServer(("127.0.0.1", 0), atm.BaseHTTPRequestHandler)
        self.port = self.server.server_address[1]
        self.server.RequestHandlerClass = atm.make_handler(self.controller, self.port, chat_service=self.chat)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.temp.cleanup()

    def req(self, path="/api/chat", payload=None, headers=None, raw=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        headers = {"Origin": "http://127.0.0.1:%s" % self.port, "Content-Type": "application/json", "X-Requested-With": "AIM-TCoverage", **(headers or {})}
        connection.request("POST", path, body=raw if raw is not None else json.dumps(payload or {"question": "Hello"}), headers=headers)
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), json.loads(response.read())
        connection.close()
        return result

    def test_chat_route_and_existing_refresh_remain_separate(self):
        status, headers, body = self.req(payload={"question": "RZ616?"})
        self.assertEqual(status, 200)
        self.assertEqual(body["answer"], "Answer")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.chat.ask.assert_called_once_with({"question": "RZ616?"})
        self.controller.start.assert_not_called()
        self.assertEqual(self.req(path="/api/refresh", raw="{}")[0], 202)
        self.controller.start.assert_called_once()

    def test_chat_csrf_json_size_and_origin_are_enforced(self):
        for headers, expected in [({"Origin": "https://attacker.example"}, 403),
                                  ({"Origin": "null"}, 403), ({"X-Requested-With": "other"}, 403),
                                  ({"Content-Type": "text/plain"}, 415), ({"Host": "attacker.example"}, 403)]:
            self.assertEqual(self.req(headers=headers)[0], expected)
        self.assertEqual(self.req(raw="[]")[0], 400)
        self.assertEqual(self.req(raw="not JSON")[0], 400)
        self.assertEqual(self.req(raw="{}", headers={"Content-Length": str(100 * 1024 + 1)})[0], 400)
        self.chat.ask.assert_not_called()

    def test_provider_errors_have_safe_http_status_and_no_upstream_details(self):
        self.chat.ask.side_effect = chat.ChatError("Please sign in to Codex.", 503)
        self.assertEqual(self.req()[0], 503)
        self.chat.ask.side_effect = RuntimeError("fake-secret")
        status, _, body = self.req()
        self.assertEqual(status, 500)
        self.assertNotIn("fake-secret", json.dumps(body))


if __name__ == "__main__":
    unittest.main(verbosity=2)
