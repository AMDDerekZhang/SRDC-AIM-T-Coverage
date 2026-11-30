"""Offline regression tests; never contacts ATM or reads a real credential."""
import copy
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
from urllib import error

import atm_refresh_server as atm


def result(record_id=1, name="AIM-T KVM", **changes):
    row = {"Id": record_id, "TestCaseId": 42, "TestCaseName": name,
           "TestVersionNumber": 0, "Status": "Cancelled", "Project": " Medusa ",
           "TestPlanId": 100, "TestPlanName": "100 | Commercial_AIM-T"}
    row.update(changes)
    return row


def case(record_id=42, name="AIM-T KVM", **changes):
    row = {"Id": record_id, "Name": name, "Status": "Draft", "VersionNumber": 0,
           "RevisionNumber": 3, "children": []}
    row.update(changes)
    return row


def payload(rows, count=None, bases=None):
    data = {"Count": len(rows) if count is None else count, "Entities": rows}
    if bases is not None:
        data["BaseCount"] = bases
    return data


class FixtureClient:
    def __init__(self):
        self.calls = []
        self.initialized = False

    def initialize(self):
        self.initialized = True

    def call_tool(self, tool, args):
        self.calls.append((tool, copy.deepcopy(args)))
        if tool == "get_test_case_by_id":
            return {"Id": args["id"], "VersionNumber": args["versionNo"], "RevisionNumber": args.get("revisionNo", 0),
                    "Steps": [{"StepOrder": 0, "Description": "Discover the target", "Expectation": "Target discovered."}]}
        if args.get("spaceId") == 203:
            return payload([], bases=0) if tool == "search_test_cases" else payload([])
        filt = args["filter"]
        if filt.get("testCaseType") == "AUTOMATED" or filt.get("type") == "AUTOMATED":
            return payload([], bases=0) if tool == "search_test_cases" else payload([])
        if tool == "search_test_results":
            if args.get("andTcTags"):
                return payload([result(3, "Tagged firmware check", Project=None, TestPlanId=None)])
            return payload([result(), result(2, "SpaceClaim unrelated"),
                            result(4, "AIM T historical", Status="Source", Project="Other", TestPlanId=101)])
        if filt.get("tag"):
            return payload([case(43, "Tagged firmware check")], bases=1)
        return payload([case(children=[{"VersionNumber": 1, "RevisionNumber": 0, "Status": "Released"}]),
                        case(99, "Reclaims unrelated")], count=3, bases=2)


class Response(io.BytesIO):
    def __init__(self, body, mime="application/json", **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        super().__init__(body)
        self.headers = {"Content-Type": mime, **headers}


class QueueOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, req, **kwargs):
        self.requests.append(req)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


class MCPTests(unittest.TestCase):
    def test_incomplete_read_retries_only_failed_request_and_redacts_diagnostics(self):
        class BrokenResponse(Response):
            def read(self, *args):
                raise http.client.IncompleteRead(b"private-fake-test-token", 123)
        opener = QueueOpener([BrokenResponse(b""),
            Response({"id": 2, "result": {"structuredContent": payload([])}})])
        client = atm.ATMClient("fake-test-token", opener)
        diagnostics = io.StringIO()
        with mock.patch.object(atm.time, "sleep") as sleep, mock.patch.object(atm.sys, "stderr", diagnostics):
            self.assertEqual(client.call_tool("search_test_results", {}), payload([]))
        self.assertEqual(len(opener.requests), 2)
        sleep.assert_called_once_with(0.5)
        logged = diagnostics.getvalue()
        self.assertIn("IncompleteRead", logged)
        self.assertNotIn("private-fake-test-token", logged)
        self.assertNotIn("Authorization", logged)
        self.assertNotIn("partial", logged)

    def test_transport_retries_are_bounded_and_nontransport_errors_are_not_retried(self):
        failures = [http.client.IncompleteRead(b"secret", 10) for _ in range(3)]
        opener = QueueOpener(failures)
        client = atm.ATMClient("fake", opener)
        with mock.patch.object(atm.time, "sleep") as sleep, mock.patch.object(atm.sys, "stderr", io.StringIO()):
            with self.assertRaises(atm.RefreshError) as caught:
                client.call_tool("search_test_results", {})
        self.assertEqual(caught.exception.status, 503)
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [0.5, 1.0])
        malformed = QueueOpener([Response(b"not-json")])
        with mock.patch.object(atm.time, "sleep") as sleep:
            with self.assertRaises(atm.RefreshError):
                atm.ATMClient("fake", malformed).call_tool("search_test_results", {})
        self.assertEqual(len(malformed.requests), 1)
        sleep.assert_not_called()

    def test_fork_has_independent_transport_session_and_sequence(self):
        client = atm.ATMClient("fake-test-token", QueueOpener([]), timeout=15)
        client.session_id = "parent-session"
        client._sequence = 19
        child = client.fork()
        self.assertIsNot(child, client)
        self.assertIsNot(child._opener, client._opener)
        self.assertIsNone(child.session_id)
        self.assertEqual(child._sequence, 0)
        self.assertEqual(child.timeout, 15)

    def test_initialize_sse_utf8_session_and_read_only_tool(self):
        data = payload([result(name="AIM-T 测试")])
        sse = ("event: message\ndata: " + json.dumps({"jsonrpc": "2.0", "method": "notifications/progress"}) +
               "\n\nevent: message\ndata: " + json.dumps({"jsonrpc": "2.0", "id": 2,
               "result": {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]}}, ensure_ascii=False) + "\n\n").encode()
        opener = QueueOpener([
            Response({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-03-26"}}, **{"Mcp-Session-Id": "test-session"}),
            Response(b""), Response(sse, "text/event-stream; charset=utf-8")])
        client = atm.ATMClient("fake-test-token", opener)
        client.initialize()
        self.assertEqual(client.call_tool("search_test_results", {"spaceId": 9}), data)
        self.assertEqual(opener.requests[2].get_header("Mcp-session-id"), "test-session")
        self.assertEqual(opener.requests[2].get_header("Mcp-protocol-version"), "2025-03-26")
        self.assertIsNone(opener.requests[2].get_header("X-api-key"))
        self.assertEqual(json.loads(opener.requests[1].data)["method"], "notifications/initialized")
        self.assertNotIn("id", json.loads(opener.requests[1].data))
        with self.assertRaises(atm.RefreshError):
            client.call_tool("update_test_case", {})
        self.assertEqual(len(opener.requests), 3)

    def test_http_auth_error_is_sanitized(self):
        exc = error.HTTPError(atm.ATM_URL, 401, "private-fake-test-token", {}, io.BytesIO(b"private-fake-test-token"))
        client = atm.ATMClient("fake-test-token", QueueOpener([exc]))
        with self.assertRaises(atm.RefreshError) as caught:
            client.initialize()
        self.assertEqual(caught.exception.status, 401)
        self.assertIn("HTTP 401", str(caught.exception))
        self.assertNotIn("private", str(caught.exception))
        self.assertNotIn("fake-test-token", str(caught.exception))

    def test_structured_payload_and_tool_error(self):
        client = atm.ATMClient("fake", QueueOpener([
            Response({"id": 1, "result": {"structuredContent": payload([])}}),
            Response({"id": 2, "result": {"isError": True, "content": [{"type": "text", "text": "secret"}]}})]))
        self.assertEqual(client.call_tool("search_test_cases", {}), payload([]))
        with self.assertRaises(atm.RefreshError) as caught:
            client.call_tool("search_test_cases", {})
        self.assertNotIn("secret", str(caught.exception))

    def test_token_loader_never_needs_api_key_and_rejects_header_injection(self):
        with mock.patch.dict(atm.os.environ, {"ATM_BEARER_TOKEN": " Bearer fake-test-token "}, clear=True):
            self.assertEqual(atm.load_token(), "fake-test-token")
        with mock.patch.dict(atm.os.environ, {"ATM_BEARER_TOKEN": "fake\r\nInjected: bad"}, clear=True):
            with self.assertRaises(atm.RefreshError):
                atm.load_token()


class PaginationTests(unittest.TestCase):
    def test_boundary_duplicates_retry_until_exact_declared_count(self):
        class Client:
            def __init__(self):
                self.calls = 0
            def call_tool(self, tool, args):
                self.calls += 1
                rows = {1: [result(1), result(2)], 2: [result(2), result(3)],
                        3: [result(1), result(2)], 4: [result(3), result(4)]}[self.calls]
                self.last_args = args
                return payload(rows, 4)
        client = Client()
        rows, diagnostic = atm.paged_search(client, "search_test_results", {"spaceId": 9}, page_size=2)
        self.assertEqual({row["Id"] for row in rows}, {1, 2, 3, 4})
        self.assertEqual(diagnostic["attempts"], 2)
        self.assertEqual(diagnostic["requests"], 4)
        self.assertEqual(client.last_args["sortColId"], "Id")
        self.assertEqual(client.last_args["sortDirection"], "asc")

    def test_incomplete_and_count_changing_abort(self):
        class Incomplete:
            def call_tool(self, *args):
                return payload([result(1)], 2)
        with self.assertRaisesRegex(atm.RefreshError, "incomplete"):
            atm.paged_search(Incomplete(), "search_test_results", {}, page_size=1, retries=2)
        class Changing:
            def __init__(self): self.n = 0
            def call_tool(self, *args):
                self.n += 1
                return payload([result(self.n)], 2 if self.n == 1 else 3)
        with self.assertRaisesRegex(atm.RefreshError, "changed while paging"):
            atm.paged_search(Changing(), "search_test_results", {}, page_size=1)

    def test_more_rows_than_count_aborts(self):
        class Client:
            def call_tool(self, *args): return payload([result(1), result(2)], 1)
        with self.assertRaisesRegex(atm.RefreshError, "more unique rows"):
            atm.paged_search(Client(), "search_test_results", {})

    def test_base_count_pagination_and_child_inheritance(self):
        parent = case(Status="Released", LatestReleaseRev=7, children=[
            {"VersionNumber": 1, "RevisionNumber": 0, "children": [{"VersionNumber": 2, "Status": "Draft"}]}])
        class Client:
            def __init__(self): self.pages = []
            def call_tool(self, tool, args):
                self.pages.append(args["pageNumber"])
                return payload([parent], 3, 1)
        client = Client()
        rows, diagnostic = atm.paged_search(client, "search_test_cases", {}, page_size=1)
        self.assertEqual(client.pages, [1])
        self.assertEqual(len(rows), 3)
        self.assertEqual(diagnostic["baseCount"], 1)
        self.assertEqual(rows[1]["Name"], "AIM-T KVM")
        self.assertNotIn("Status", rows[1])
        self.assertNotIn("LatestReleaseRev", rows[1])
        self.assertNotIn("RevisionNumber", rows[2])
        self.assertEqual(atm.project_case(rows[1])["status"], "Unknown")
        self.assertIsNone(atm.project_case(rows[2])["r"])

    def test_missing_child_version_and_incomplete_child_count_abort(self):
        with self.assertRaises(atm.RefreshError):
            list(atm.flatten_case(case(children=[{"RevisionNumber": 1}])))
        class Client:
            def call_tool(self, *args): return payload([case()], 2, 1)
        with self.assertRaisesRegex(atm.RefreshError, "incomplete"):
            atm.paged_search(Client(), "search_test_cases", {}, retries=1)


class SnapshotTests(unittest.TestCase):
    def test_failed_scenarios_keep_only_failed_step_headings_and_attached_issue_context(self):
        steps = [{"StepOrder": 0, "StepName": "Step 1", "Status": "Passed", "Defects": "PLAT-111",
                  "Description": "<p><strong>Internal display</strong></p>"},
                 {"StepOrder": 1, "StepName": "Step 2", "Status": "Failed", "Defects": "PLAT-222",
                  "Description": "<p><strong>4K OS KVM over WLAN</strong></p><p>private test instruction</p>"},
                 {"StepOrder": 2, "StepName": "Step 3", "Status": "Failed", "Description": "<p>private test instruction</p>"}]
        with mock.patch.object(atm, "reviewed_issue_scenarios", return_value={"PLAT-222": "External monitor is primary"}):
            review = atm.project_result(result(Status="Failed", Steps=steps))["stepReview"]
        self.assertEqual(review["stepScenarios"], {"2": "4K OS KVM over WLAN"})
        self.assertEqual(review["issueScenarios"], {"PLAT-222": "External monitor is primary"})
        self.assertNotIn("private test instruction", json.dumps(review))

    def test_parallel_sessions_are_bounded_independent_and_progress_never_regresses(self):
        guard = threading.Lock()
        barrier = threading.Barrier(4, timeout=3)
        shared = {"clients": [], "active": 0, "peak": 0}
        class Worker(FixtureClient):
            def __init__(self):
                super().__init__()
                self.first = True
            def call_tool(self, tool, args):
                self.assert_initialized = self.initialized
                with guard:
                    shared["active"] += 1
                    shared["peak"] = max(shared["peak"], shared["active"])
                try:
                    if self.first:
                        self.first = False
                        barrier.wait()
                    return super().call_tool(tool, args)
                finally:
                    with guard:
                        shared["active"] -= 1
        class ForkingClient:
            def fork(self):
                worker = Worker()
                with guard:
                    shared["clients"].append(worker)
                return worker
            def initialize(self):
                raise AssertionError("The parent client must never initialize a shared session")
        updates = []
        results, definitions, metadata = atm.fetch_snapshot(ForkingClient(), lambda message, value: updates.append(value))
        self.assertEqual(shared["peak"], 4)
        self.assertEqual(len(shared["clients"]), 4)
        self.assertTrue(all(worker.initialized and worker.assert_initialized for worker in shared["clients"]))
        self.assertEqual(sum(len(worker.calls) for worker in shared["clients"]), 16)
        self.assertEqual(updates, sorted(updates))
        self.assertEqual(updates[-1], 80)
        self.assertEqual(len(results), 3)
        self.assertEqual(len(definitions), 3)
        self.assertEqual(len(metadata["queries"]), 16)

    def test_parallel_failure_aborts_whole_snapshot(self):
        class BrokenWorker(FixtureClient):
            def call_tool(self, tool, args):
                if args["filter"].get("name"):
                    raise atm.RefreshError("ATM request failed", 502)
                return super().call_tool(tool, args)
        class ForkingClient:
            def fork(self): return BrokenWorker()
        with self.assertRaisesRegex(atm.RefreshError, "ATM request failed"):
            atm.fetch_snapshot(ForkingClient())

    def test_both_spaces_queries_tag_union_historical_status_and_counts(self):
        client = FixtureClient()
        results, definitions, metadata = atm.fetch_snapshot(client)
        self.assertTrue(client.initialized)
        self.assertEqual(len(client.calls), 16)
        self.assertEqual({row["id"] for row in results}, {1, 3, 4})
        self.assertEqual({(row["id"], row["v"]) for row in definitions}, {(42, 0), (42, 1), (43, 0)})
        self.assertEqual(metadata["statuses"], {"Cancelled": 2, "Source": 1})
        self.assertEqual(metadata["caseCount"], 2)
        self.assertEqual(metadata["definitionVersionCount"], 3)
        self.assertEqual(metadata["planCount"], 2)
        self.assertEqual(metadata["namedProjectCount"], 2)
        self.assertEqual(metadata["unspecifiedProjectRecords"], 1)
        self.assertTrue(metadata["refreshedAt"].endswith("+08:00"))
        for tool, args in client.calls:
            self.assertIn(args["spaceId"], (9, 203))
            self.assertEqual(args["pageSize"], 100)
            self.assertFalse(set(args["filter"]) & {"project", "release", "testPlanId", "dateExecuted", "dateModified"})
            if tool == "search_test_results":
                self.assertIs(args["filter"]["includeSteps"], True)
        automated = [args for tool, args in client.calls if args["filter"].get("testCaseType") == "AUTOMATED"]
        self.assertEqual(len(automated), 4)
        self.assertTrue(all(args["filter"]["manualOnly"] is False for args in automated))

    def test_two_spaces_preserve_result_origins_and_share_case_catalog(self):
        class TwoSpaces(FixtureClient):
            def call_tool(self, tool, args):
                scoped = copy.deepcopy(args)
                scoped["spaceId"] = 9
                data = super().call_tool(tool, scoped)
                if args["spaceId"] == 203 and tool == "search_test_results":
                    for row in data["Entities"]:
                        row["Id"] += 100
                        row["SpaceId"] = 203
                return data
        results, definitions, metadata = atm.fetch_snapshot(TwoSpaces())
        self.assertEqual(metadata["spaceIds"], [9, 203])
        self.assertEqual(len(results), 6)
        self.assertEqual(len(definitions), 3)
        self.assertTrue(all(row["spaceIds"] == [9, 203] for row in definitions))
        self.assertEqual({space["spaceId"]: space["resultCount"] for space in metadata["spaces"]}, {9: 3, 203: 3})
        self.assertEqual(metadata["planCount"], 4)
        self.assertEqual(len(metadata["queries"]), 16)
        self.assertEqual({row["spaceId"] for row in results}, {9, 203})

    def test_projection_preserves_nullable_revision_configuration_and_defects(self):
        row = result(TestRevisionNumber=None, Project=" ", Release=None,
                     ConfigurationName=json.dumps({"Motherboard": "Board1", "CPU": "CPU1", "Operating System": "Windows", "WLAN Modules": "RZ616"}),
                     DefectIds='PLAT-123 PLAT-123 TEST-2', JiraTicketRefs='IGNORE-9', DateExecuted='2026-01-01T03:04:05')
        projected = atm.project_result(row)
        self.assertIsNone(projected["r"])
        self.assertEqual(projected["project"], "Unspecified")
        self.assertEqual(projected["release"], "Unspecified")
        self.assertEqual(projected["configuration"], "Board: Board1 · CPU: CPU1 · OS: Windows · WLAN: RZ616")
        self.assertEqual(projected["defects"], ["PLAT-123", "TEST-2"])
        self.assertEqual(projected["date"], row["DateExecuted"])
        self.assertEqual(projected["planName"], "Commercial_AIM-T")
        self.assertEqual(atm.configuration_summary('{"a":"1","b":"2","c":"3","d":"4"}'), 'a: 1 · b: 2 · c: 3 · d: 4')
        self.assertEqual(atm.configuration_summary("raw configuration"), "raw configuration")
        self.assertEqual(atm.classify_feature("AIM-T USBR Test by DashCli (WLAN only)"), "USB redirection")
        self.assertEqual(atm.classify_tool("AIM-T test by ACMS"), "ACMS")

    def test_configuration_keeps_wired_nic_and_all_other_attributes(self):
        raw = {"Motherboard": "Medusa", "CPU": "MDS1", "Operating System": "Windows",
               "WLAN Modules": "RZ616", "NIC": "Realtek RTL8125BP", "Memory": "64G", "SiteLocation": "Shanghai"}
        projected = atm.project_result(result(ConfigurationName=json.dumps(raw)))
        for value in raw.values():
            self.assertIn(value, projected["configuration"])
        self.assertIn("NIC: Realtek RTL8125BP", projected["configuration"])

    def test_empty_whole_snapshot_rejected(self):
        class Empty(FixtureClient):
            def call_tool(self, tool, args): return payload([], bases=0)
        with self.assertRaisesRegex(atm.RefreshError, "empty AIM-T"):
            atm.fetch_snapshot(Empty())

    @staticmethod
    def builder(stage):
        for name in atm.PROMOTED_FILES[3:]:
            (stage / name).write_text("fresh-" + name)

    def test_stage_success_promotes_all_and_cleans_temporary_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in atm.PROMOTED_FILES:
                (root / name).write_text("previous")
            metadata = atm.refresh_snapshot(root, FixtureClient(), threading.RLock(), builder=self.builder)
            self.assertEqual(json.loads((root / atm.METADATA_FILE).read_text()), metadata)
            self.assertTrue((root / atm.HTML_FILE).read_text().startswith("fresh-"))
            self.assertFalse(list(root.glob(".aimt-refresh-*")))

    def test_refresh_preserves_classifier_source_and_promotes_category_analysis(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "aimt_categories.py").write_text("# Classification rules fixture\n")
            observed = []
            def builder(stage):
                observed.append((stage / "aimt_categories.py").read_text())
                rows = json.loads((stage / atm.RESULTS_FILE).read_text())
                cases = json.loads((stage / atm.CASES_FILE).read_text())
                self.assertTrue(all(row["categories"] and row["categoryBasis"] for row in rows + cases))
                self.builder(stage)
            atm.refresh_snapshot(root, FixtureClient(), threading.RLock(), builder=builder)
            self.assertEqual(observed, ["# Classification rules fixture\n"])
            self.assertTrue((root / "aimt-case-category-analysis.json").read_text().startswith("fresh-"))

    def test_build_failure_preserves_every_previous_file(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in atm.PROMOTED_FILES:
                (root / name).write_text("previous-" + name)
            before = {name: (root / name).read_bytes() for name in atm.PROMOTED_FILES}
            def failed_builder(stage):
                (stage / atm.HTML_FILE).write_text("partial-new-html")
                raise atm.RefreshError("Build failed", 500)
            with self.assertRaises(atm.RefreshError):
                atm.refresh_snapshot(root, FixtureClient(), threading.RLock(), builder=failed_builder)
            self.assertEqual(before, {name: (root / name).read_bytes() for name in atm.PROMOTED_FILES})
            self.assertFalse(list(root.glob(".aimt-refresh-*")))

    def test_mid_promotion_failure_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in atm.PROMOTED_FILES:
                (root / name).write_text("previous-" + name)
            before = {name: (root / name).read_bytes() for name in atm.PROMOTED_FILES}
            original_replace = atm.os.replace
            calls = 0
            def fail_third(source, target):
                nonlocal calls
                calls += 1
                if calls == 3:
                    raise PermissionError("simulated locked file")
                return original_replace(source, target)
            with mock.patch.object(atm.os, "replace", side_effect=fail_third):
                with self.assertRaisesRegex(atm.RefreshError, "restored"):
                    atm.refresh_snapshot(root, FixtureClient(), threading.RLock(), builder=self.builder)
            self.assertEqual(before, {name: (root / name).read_bytes() for name in atm.PROMOTED_FILES})

    def test_search_failure_never_reaches_build_or_mutates_snapshot(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / atm.HTML_FILE).write_text("old-html")
            class Failed(FixtureClient):
                def call_tool(self, *args): raise atm.RefreshError("Authentication failed", 401)
            builder = mock.Mock()
            with self.assertRaises(atm.RefreshError):
                atm.refresh_snapshot(root, Failed(), threading.RLock(), builder=builder)
            builder.assert_not_called()
            self.assertEqual((root / atm.HTML_FILE).read_text(), "old-html")


class ControllerTests(unittest.TestCase):
    def test_singleflight_and_error_keeps_last_success_metadata(self):
        with tempfile.TemporaryDirectory() as folder:
            started, release = threading.Event(), threading.Event()
            invocations = []
            def refresh(root, client, lock, progress):
                invocations.append(1)
                started.set()
                release.wait(2)
                return {"refreshedAt": "2026-11-26T12:00:00+08:00", "resultCount": 3}
            controller = atm.RefreshController(folder, client_factory=lambda _: object(), token_loader=lambda: "fake", refresh=refresh)
            first = controller.start()
            self.assertTrue(started.wait(2))
            second = controller.start()
            self.assertEqual(first["jobId"], second["jobId"])
            self.assertEqual(len(invocations), 1)
            release.set()
            controller._thread.join(2)
            self.assertEqual(controller.status()["state"], "complete")
            def failed(*args): raise atm.RefreshError("ATM authentication failed (HTTP 401).", 401)
            controller._refresh = failed
            controller.start()
            controller._thread.join(2)
            status = controller.status()
            self.assertEqual(status["state"], "error")
            self.assertEqual(status["errorStatus"], 401)
            self.assertEqual(status["lastRefreshed"], "2026-11-26T12:00:00+08:00")
            self.assertEqual(status["counts"]["resultCount"], 3)

    def test_unexpected_failure_is_sanitized(self):
        with tempfile.TemporaryDirectory() as folder:
            def failed(): raise RuntimeError("fake-secret-must-not-be-visible")
            controller = atm.RefreshController(folder, token_loader=failed)
            diagnostics = io.StringIO()
            with mock.patch.object(atm.sys, "stderr", diagnostics):
                controller.start()
                controller._thread.join(2)
            self.assertNotIn("fake-secret", json.dumps(controller.status()))
            self.assertNotIn("fake-secret", diagnostics.getvalue())
            self.assertIn("RuntimeError", diagnostics.getvalue())
            self.assertEqual(controller.status()["state"], "error")


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        (root / atm.HTML_FILE).write_text("<!doctype html><title>Current snapshot</title>")
        self.controller = atm.RefreshController(root, token_loader=lambda: "fake")
        self.controller.start = mock.Mock(return_value={"state": "refreshing", "jobId": "test-job"})
        self.server = atm.ThreadingHTTPServer(("127.0.0.1", 0), atm.BaseHTTPRequestHandler)
        self.port = self.server.server_address[1]
        self.server.RequestHandlerClass = atm.make_handler(self.controller, self.port)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.temporary.cleanup()

    def req(self, method="GET", path="/api/status", headers=None, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        status, headers, data = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return status, headers, data

    def refresh_headers(self):
        return {"Origin": "http://127.0.0.1:%s" % self.port, "Content-Type": "application/json", "X-Requested-With": "AIM-TCoverage"}

    def test_routes_health_no_generic_file_serve_or_cors(self):
        status, headers, data = self.req(path="/")
        self.assertEqual(status, 200)
        self.assertIn(b"Current snapshot", data)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Access-Control-Allow-Origin", headers)
        self.assertEqual(json.loads(self.req(path="/health")[2])["app"], atm.APP_ID)
        for path in ("/atm_refresh_server.py", "/../atm_refresh_server.py", "/api/../", "/%2e%2e/server.json"):
            self.assertEqual(self.req(path=path)[0], 404)
        self.assertEqual(self.req(path="/?refresh=1")[0], 200)
        self.controller.start.assert_not_called()

    def test_host_origin_content_type_and_custom_header_validation(self):
        self.assertEqual(self.req(headers={"Host": "attacker.example"})[0], 403)
        self.assertEqual(self.req("POST", "/api/refresh", body="{}")[0], 403)
        headers = self.refresh_headers()
        headers["Origin"] = "https://attacker.example"
        self.assertEqual(self.req("POST", "/api/refresh", headers, "{}")[0], 403)
        headers = self.refresh_headers()
        del headers["X-Requested-With"]
        self.assertEqual(self.req("POST", "/api/refresh", headers, "{}")[0], 403)
        headers = self.refresh_headers()
        headers["Content-Type"] = "text/plain"
        self.assertEqual(self.req("POST", "/api/refresh", headers, "{}")[0], 415)
        self.controller.start.assert_not_called()
        self.assertEqual(self.req("POST", "/api/refresh", self.refresh_headers(), "{}")[0], 202)
        self.controller.start.assert_called_once()

    def test_payload_cannot_supply_credentials_or_change_scope(self):
        for body in ('{"token":"fake"}', '{"spaceId":10}', '[]', 'invalid', ''):
            self.assertEqual(self.req("POST", "/api/refresh", self.refresh_headers(), body)[0], 400)
        self.controller.start.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
