"""Read-only ATM snapshot refresh service for the local AIM-T dashboard.

Run: python outputs/atm_refresh_server.py
Credentials stay in this process: ATM_BEARER_TOKEN or HKCU\\Environment.
Only the two ATM search tools below are permitted. No third-party packages.
"""
from __future__ import annotations

import argparse
import collections
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import datetime as dt
from functools import lru_cache
from html import unescape
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib import error, request
from urllib.parse import urlsplit
import uuid

from aimt_chat_service import ChatError, ChatService
from aimt_categories import annotate_row, review_steps


ATM_URL = "https://mcp-platform.amd.com/mcp/atm"
APP_ID = "aimt-atm-refresh"
RESULTS_FILE = "aimt-space9-execution-results-data.json"
CASES_FILE = "aimt-test-cases-filter-data.json"
METADATA_FILE = "aimt-refresh-metadata.json"
HTML_FILE = "SRDC-AIMT-Coverage.html"
PROMOTED_FILES = (RESULTS_FILE, CASES_FILE, METADATA_FILE,
                  "aimt-space9-results-filter.html",
                  "aimt-space9-ai-explorer.fragment.html", HTML_FILE,
                  "aimt-case-category-analysis.json")
ALLOWED_TOOLS = frozenset(("search_test_results", "search_test_cases", "get_test_case_by_id"))
RELATED = re.compile(r"(?:^|[^a-z])aim[- _]?t(?=$|[^a-z])", re.I)
PAGE_SIZE = 100
SPACE_IDS = (9, 203)


class RefreshError(Exception):
    """A message that is safe to show in the browser (never upstream text)."""
    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status


def safe_diagnostic(exc):
    """Private stderr diagnostics: types/locations only, never values or source."""
    chain, seen = [], set()
    while exc is not None and id(exc) not in seen and len(chain) < 4:
        seen.add(id(exc))
        chain.append({"type": type(exc).__name__, "frames": [
            {"file": Path(frame.filename).name, "function": frame.name, "line": frame.lineno}
            for frame in traceback.extract_tb(exc.__traceback__)]})
        exc = exc.__cause__ or exc.__context__
    return {"event": "atm-refresh-error", "exceptions": chain}


def log_diagnostic(exc):
    try:
        print(json.dumps(safe_diagnostic(exc), ensure_ascii=True), file=sys.stderr, flush=True)
    except (OSError, ValueError):
        pass


def load_token():
    token = os.environ.get("ATM_BEARER_TOKEN", "").strip()
    if not token and os.name == "nt":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                token = str(winreg.QueryValueEx(key, "ATM_BEARER_TOKEN")[0]).strip()
        except (OSError, ImportError):
            pass
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    if not token or any(c.isspace() for c in token):
        raise RefreshError("Set ATM_BEARER_TOKEN in your user environment, then retry Refresh.", 401)
    return token


class NoRedirect(request.HTTPRedirectHandler):
    # Never forward the bearer token to a redirect destination.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ATMClient:
    def __init__(self, token, opener=None, timeout=90):
        self._token = token
        self._opener = opener or request.build_opener(NoRedirect())
        self.timeout = timeout
        self.session_id = None
        self.protocol = "2024-11-05"
        self._sequence = 0

    def fork(self):
        """New transport/session for one worker; no mutable MCP state is shared."""
        return ATMClient(self._token, timeout=self.timeout)

    @staticmethod
    def _decode(raw):
        try:
            return json.loads(raw)
        except (ValueError, UnicodeError, TypeError):
            raise RefreshError("ATM returned an invalid JSON response.") from None

    def _request(self, method, params=None, notification=False):
        for attempt in range(3):
            try:
                return self._request_once(method, params, notification)
            except RefreshError as exc:
                # Only transport failures are 503 here. Auth, schema, content,
                # pagination and source-count errors must never be hidden by retries.
                if exc.status != 503 or attempt == 2:
                    raise
                log_diagnostic(exc)
                time.sleep(0.5 * (attempt + 1))

    def _request_once(self, method, params=None, notification=False):
        body = {"jsonrpc": "2.0", "method": method}
        expected_id = None
        if not notification:
            self._sequence += 1
            expected_id = self._sequence
            body["id"] = expected_id
        if params is not None:
            body["params"] = params
        headers = {"Authorization": "Bearer " + self._token,
                   "Content-Type": "application/json",
                   "Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if method != "initialize":
            headers["MCP-Protocol-Version"] = self.protocol
        req = request.Request(ATM_URL, data=json.dumps(body).encode("utf-8"), headers=headers, method="POST")
        try:
            with self._opener.open(req, timeout=self.timeout) as response:
                session = response.headers.get("Mcp-Session-Id")
                if session:
                    if len(session) > 2048 or any(c in session for c in "\r\n"):
                        raise RefreshError("ATM returned an invalid session identifier.")
                    self.session_id = session
                if notification:
                    # A notification has no JSON-RPC response; 202 with no body is normal.
                    return None
                if "text/event-stream" in response.headers.get("Content-Type", "").lower():
                    data_lines, consumed, message = [], 0, None
                    for raw_line in response:
                        consumed += len(raw_line)
                        if consumed > 64 * 1024 * 1024:
                            raise RefreshError("ATM response exceeded the supported size.")
                        try:
                            line = raw_line.decode("utf-8").rstrip("\r\n")
                        except UnicodeError:
                            raise RefreshError("ATM returned invalid UTF-8 data.") from None
                        if line == "":
                            if data_lines:
                                candidate = self._decode("\n".join(data_lines))
                                if isinstance(candidate, dict) and candidate.get("id") == expected_id:
                                    message = candidate
                                    break
                                data_lines = []
                        elif line.startswith("data:"):
                            data_lines.append(line[5:].lstrip(" "))
                    if message is None and data_lines:
                        candidate = self._decode("\n".join(data_lines))
                        if isinstance(candidate, dict) and candidate.get("id") == expected_id:
                            message = candidate
                    if message is None:
                        raise RefreshError("ATM did not return a matching MCP response.")
                else:
                    raw = response.read(64 * 1024 * 1024 + 1)
                    if len(raw) > 64 * 1024 * 1024:
                        raise RefreshError("ATM response exceeded the supported size.")
                    message = self._decode(raw)
        except error.HTTPError as exc:
            if exc.code in (401, 403):
                raise RefreshError("ATM authentication failed (HTTP %s). Update ATM_BEARER_TOKEN and retry." % exc.code, exc.code) from None
            raise RefreshError("ATM request failed (HTTP %s). The previous snapshot is retained." % exc.code) from None
        except (error.URLError, TimeoutError, OSError, HTTPException):
            raise RefreshError("Cannot reach ATM. Check the corporate network connection and retry.", 503) from None
        if not isinstance(message, dict) or message.get("id") != expected_id:
            raise RefreshError("ATM returned an unexpected MCP response.")
        if message.get("error"):
            raise RefreshError("ATM rejected the read request. The previous snapshot is retained.")
        if "result" not in message:
            raise RefreshError("ATM returned an incomplete MCP response.")
        return message["result"]

    def initialize(self):
        result = self._request("initialize", {"protocolVersion": self.protocol, "capabilities": {},
                               "clientInfo": {"name": APP_ID, "version": "1.0"}})
        protocol = result.get("protocolVersion") if isinstance(result, dict) else None
        if not isinstance(protocol, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", protocol):
            raise RefreshError("ATM returned an invalid MCP protocol version.")
        self.protocol = protocol
        self._request("notifications/initialized", notification=True)

    def call_tool(self, name, arguments):
        if name not in ALLOWED_TOOLS:
            raise RefreshError("This service only supports read-only ATM searches.", 400)
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        if not isinstance(result, dict) or result.get("isError"):
            raise RefreshError("ATM could not complete the search. The previous snapshot is retained.")
        payload = result.get("structuredContent")
        if payload is None:
            content = result.get("content")
            if not isinstance(content, list):
                raise RefreshError("ATM returned an unexpected search payload.")
            texts = [item.get("text", "") for item in content
                     if isinstance(item, dict) and item.get("type") == "text"]
            if len(texts) != 1:
                raise RefreshError("ATM returned an unexpected search payload.")
            payload = self._decode(texts[0])
        if not isinstance(payload, dict):
            raise RefreshError("ATM returned an invalid search payload.")
        return payload


def integer(value, field, nullable=False):
    if value is None and nullable:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise RefreshError("ATM returned an invalid %s; the previous snapshot is retained." % field)
    return value


def identity(row, cases=False):
    result = integer(row.get("Id"), "record ID")
    if cases:
        return result, integer(row.get("VersionNumber"), "case version")
    return result


def flatten_case(row, parent=None, depth=0):
    if not isinstance(row, dict) or depth > 25:
        raise RefreshError("ATM returned an invalid test-case version tree.")
    merged = dict(row)
    # Version/revision/release/status belong to each version and are never inherited.
    if parent:
        for key in ("Id", "Name", "Type", "Tags", "Owner", "OwnerName"):
            if key not in merged or merged[key] is None:
                if key in parent:
                    merged[key] = parent[key]
    children = merged.pop("children", merged.pop("Children", []))
    if children is None:
        children = []
    if not isinstance(children, list):
        raise RefreshError("ATM returned invalid child versions.")
    identity(merged, True)
    yield merged
    for child in children:
        yield from flatten_case(child, merged, depth + 1)


def paged_search(client, tool, arguments, progress=lambda *_: None, page_size=PAGE_SIZE, retries=3):
    """Validate complete pages; recover repeated ATM page-boundary rows by retrying."""
    cases = tool == "search_test_cases"
    versions, bases = {}, {}
    expected_count = expected_base = None
    requests_made = 0
    for attempt in range(1, retries + 1):
        page, page_count = 1, 1
        while page <= page_count:
            args = copy.deepcopy(arguments)
            args.update(pageNumber=page, pageSize=page_size, sortColId="Id", sortDirection="asc")
            data = client.call_tool(tool, args)
            requests_made += 1
            count = integer(data.get("Count", data.get("TotalCount")), "search count")
            base_count = integer(data.get("BaseCount", count), "base count") if cases else count
            if base_count > count:
                raise RefreshError("ATM returned inconsistent case counts.")
            if expected_count is None:
                expected_count, expected_base = count, base_count
            elif (count, base_count) != (expected_count, expected_base):
                raise RefreshError("ATM records changed while paging. Retry Refresh to get a consistent snapshot.", 409)
            entities = data.get("Entities")
            if not isinstance(entities, list) or len(entities) > page_size:
                raise RefreshError("ATM returned an invalid search page.")
            page_count = max(1, math.ceil(base_count / page_size))
            # Avoid an unbounded refresh if an upstream response is corrupt.
            if page_count > 10000:
                raise RefreshError("ATM reported too many pages for this scoped search.")
            for row in entities:
                if not isinstance(row, dict):
                    raise RefreshError("ATM returned an invalid search row.")
                key = identity(row, cases)
                bases[key] = row
                for item in flatten_case(row) if cases else (row,):
                    versions[identity(item, cases)] = item
            if len(bases) > expected_base or len(versions) > expected_count:
                raise RefreshError("ATM returned more unique rows than its declared count. Retry Refresh.", 409)
            progress(page, page_count, attempt)
            page += 1
        if len(bases) == expected_base and len(versions) == expected_count:
            return list(versions.values()), {"declaredCount": expected_count, "baseCount": expected_base,
                                           "fetchedCount": len(versions), "pages": page_count,
                                           "requests": requests_made, "attempts": attempt}
    raise RefreshError("ATM pagination was incomplete after retries. The previous snapshot is retained.", 409)


def query_specs(space_id=9):
    specs = []
    for automated in (False, True):
        for tagged in (False, True):
            # ATM only includes DefectIds with includeSteps=true. Steps themselves
            # are discarded by project_result, but ticket links must stay current.
            filt = {"includeSteps": True}
            if automated:
                filt.update(testCaseType="AUTOMATED", manualOnly=False)
            if not tagged:
                filt["testCaseName"] = "AIM"
            args = {"spaceId": space_id, "timezone": "+0800", "filter": filt}
            if tagged:
                args["andTcTags"] = ["AIM-T"]
            specs.append(("results-%s-%s" % ("automated" if automated else "manual", "tag" if tagged else "name"),
                          "search_test_results", args, tagged))
    for automated in (False, True):
        for tagged in (False, True):
            filt = {"includeChildVersion": "true"}
            filt["tag" if tagged else "name"] = "AIM-T^^" if tagged else "AIM"
            if automated:
                filt.update(type="AUTOMATED", getManual=False)
            args = {"spaceId": space_id, "timezone": "+0800", "includeTags": True, "filter": filt}
            specs.append(("cases-%s-%s" % ("automated" if automated else "manual", "tag" if tagged else "name"),
                          "search_test_cases", args, tagged))
    return specs


def classify_tool(name):
    for pattern, label in [(r"amps|sccm", "AMPS (SCCM)"), (r"dashcli", "DashCli"),
                           (r"\bacms\b|_acms", "ACMS"), (r"\badmp\b|_admp", "ADMP"),
                           (r"\bamc\b|_amc", "AMC"), (r"\bams\b|_ams_", "AMS"), (r"^bios_qa", "BIOS QA")]:
        if re.search(pattern, name, re.I):
            return label
    return "Unspecified"


def classify_feature(name):
    for pattern, label in [
        (r"cloud.?wake", "Cloud wakeup"), (r"winre|recovery|safe.?mode", "WinRE and recovery KVM"),
        (r"disk.?wipe|diskwipe|\brdw\b", "Remote disk wipe"), (r"bios.?update|firmware|capsule", "Firmware and BIOS update"),
        (r"\bamf\b|_amf_|sprite.?border", "AMF display and KVM"), (r"kvm|vnc", "KVM"),
        (r"usbr|usb.?redirection", "USB redirection"), (r"tcr|text.?redirection|text.?direction", "Text redirection"),
        (r"provision|prerequisite|setup", "Provisioning and setup"),
        (r"inventory|enumerat|instances|instance |list.all|list.one|display.all|display.single", "Inventory and profiles"),
        (r"discover|credential|subscribe|unsubscribe|indication", "Discovery and authentication"),
        (r"power.?control|apply.power|_power_|dash.?wake|functionality.after|resume|reboot|hibernate|sleep|s0i3|soi3|_s4|_s5", "Power resume and stability"),
        (r"wireless|wlan|wifi|wi-fi|network|ssid|wpa", "Wireless and networking"),
        (r"power|boot|resume|reboot|hibernate|sleep|s0i3|soi3|s3|s4|s5|z.state|mpm|nrc", "Power resume and stability"),
        (r"install|service", "AMS service")]:
        if re.search(pattern, name, re.I):
            return label
    return "General AIM-T"


def text(value):
    return "" if value is None else str(value).strip()


def configuration_summary(value):
    if not value:
        return ""
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (ValueError, TypeError):
        return text(value)
    if not isinstance(parsed, dict):
        return text(value)
    aliases = {"Motherboard": "Board", "CPU": "CPU", "Operating System": "OS", "WLAN Modules": "WLAN"}
    # Keep every populated attribute: dropping NIC hid RTL8125BP from AI/search.
    ordered = list(aliases) + [key for key in parsed if key not in aliases]
    parts = [aliases.get(key, str(key)) + ": " + text(parsed[key])
             for key in ordered if text(parsed.get(key))]
    return " · ".join(parts)


@lru_cache(maxsize=1)
def reviewed_issue_scenarios():
    path = Path(__file__).with_name("aimt-issue-scenarios.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))["scenarios"]
    except FileNotFoundError:
        return {}


def failed_step_heading(step):
    """Keep a short ATM step title or a leading heading; leave instructions in ATM."""
    name = step.get("StepName") or step.get("Name") or ""
    match = re.match(r"\s*(?:<(?:p|div|span)\b[^>]*>\s*)*<(h[1-6]|strong|b)\b[^>]*>(.*?)</\1\s*>",
                     step.get("Description") or "", re.I | re.S)
    for candidate in (name, match[2] if match else ""):
        label = " ".join(unescape(re.sub(r"<[^>]+>", " ", candidate)).split()).strip(" :")
        if (3 <= len(label) <= 120 and not re.fullmatch(r"(?:test\s*)?step\s*[-#:]?\s*\d*|\d+|n/?a", label, re.I)
                and not re.search(r"https?://|[\\/@<>{}]|\b(?:password|username|token)\b", label, re.I)):
            return label
    return ""


def add_failure_context(review, steps, result_issues=()):
    scenarios = {}
    for position, step in enumerate(sorted(steps, key=lambda item: item.get("StepOrder") or 0), 1):
        if step.get("Status") in ("Failed", "Defect"):
            label = failed_step_heading(step)
            if label:
                scenarios[str(position)] = label
    if scenarios:
        review["stepScenarios"] = scenarios
    issues = set(result_issues)
    for position, keys in review.get("stepIssues", {}).items():
        if review["outcomes"][int(position) - 1] in ("Failed", "Defect"):
            issues.update(keys)
    if issues:
        known = reviewed_issue_scenarios()
        labels = {key: known[key] for key in sorted(issues) if key in known}
        if labels:
            review["issueScenarios"] = labels
    return review


def project_result(row):
    name = text(row.get("TestCaseName"))
    if not name:
        raise RefreshError("ATM returned a result with no test-case name.")
    defects = re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", json.dumps(row.get("DefectIds", ""), ensure_ascii=False))
    return {"id": identity(row), "caseId": integer(row.get("TestCaseId"), "test-case ID"),
            "name": name, "v": integer(row.get("TestVersionNumber", 0), "test version"),
            "r": integer(row.get("TestRevisionNumber"), "test revision", True),
            "status": text(row.get("Status")) or "Unknown", "project": text(row.get("Project")) or "Unspecified",
            "release": text(row.get("Release")) or "Unspecified", "label": text(row.get("ExecutionLabel")),
            "planId": integer(row.get("TestPlanId"), "plan ID", True),
            "planName": re.sub(r"^\d+\s*\|\s*", "", text(row.get("TestPlanName"))),
            "instance": text(row.get("TestPlanInstanceId")),
            "configurationId": integer(row.get("ConfigurationId"), "configuration ID", True),
            "configuration": configuration_summary(row.get("ConfigurationName")),
            "date": text(row.get("DateExecuted")), "tester": text(row.get("TesterDisplayName")) or text(row.get("TesterName")),
            "defects": list(dict.fromkeys(defects)),
            **({"stepReview": add_failure_context(review_steps(row["Steps"], "result"), row["Steps"],
                                                  defects if row.get("Status") in ("Failed", "Defect") else ())}
               if isinstance(row.get("Steps"), list) else {})}


def project_case(row):
    key = identity(row, True)
    name = text(row.get("Name"))
    if not name:
        raise RefreshError("ATM returned a definition with no test-case name.")
    return {"id": key[0], "name": name, "status": text(row.get("Status")) or "Unknown", "v": key[1],
            "r": integer(row.get("RevisionNumber"), "case revision", True),
            "released": integer(row.get("LatestReleaseRev"), "released revision", True),
            "tool": classify_tool(name), "feature": classify_feature(name)}


def search_queries(client, specs, progress, max_workers=4):
    """Run independent scoped searches with bounded, separate MCP sessions.

    Pagination within each query remains serial, with the same completeness checks.
    Older injected/test clients that do not implement fork keep the serial contract.
    """
    fractions = [0.0] * len(specs)
    completed = set()
    progress_lock = threading.Lock()
    workers = threading.local()
    cancelled = threading.Event()

    def report(index, message, fraction, done=False):
        # Serialize callbacks too: a slower callback must not overwrite newer status.
        with progress_lock:
            fractions[index] = max(fractions[index], fraction)
            if done:
                completed.add(index)
            progress("%s (%s/%s searches complete)" % (message, len(completed), len(specs)),
                     round(sum(fractions) * 80 / len(specs)))

    def search(index, worker_client):
        label, tool, args, _ = specs[index]
        if cancelled.is_set():
            raise RefreshError("Refresh stopped after an incomplete ATM search.")
        report(index, "Reading ATM: %s" % label, 0)
        def page_progress(page, total, attempt):
            if cancelled.is_set():
                raise RefreshError("Refresh stopped after an incomplete ATM search.")
            report(index, "Reading ATM: %s, page %s/%s%s" %
                   (label, page, total, " (retry %s)" % attempt if attempt > 1 else ""), page / total)
        value = paged_search(worker_client, tool, args, page_progress)
        report(index, "Read ATM: %s" % label, 1, done=True)
        return value

    fork = getattr(client, "fork", None)
    if not callable(fork):
        client.initialize()
        return [search(index, client) for index in range(len(specs))]

    def task(index):
        if cancelled.is_set():
            raise RefreshError("Refresh stopped after an incomplete ATM search.")
        if not hasattr(workers, "client"):
            workers.client = fork()
            workers.client.initialize()
        return search(index, workers.client)

    values = [None] * len(specs)
    # The executor waits for active requests on error, preventing a second refresh
    # from exceeding the concurrency bound while failed requests are still running.
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="atm-read") as executor:
        futures = {executor.submit(task, index): index for index in range(len(specs))}
        try:
            for future in as_completed(futures):
                values[futures[future]] = future.result()
        except BaseException:
            cancelled.set()
            for future in futures:
                future.cancel()
            raise
    return values


def fetch_snapshot(client, progress=lambda *_: None, space_ids=SPACE_IDS):
    results, definitions, diagnostics = {}, {}, {}
    specs = [("space-%s/%s" % (space_id, label), tool, args, tagged)
             for space_id in space_ids for label, tool, args, tagged in query_specs(space_id)]
    query_results = search_queries(client, specs, progress)
    # Merge in a fixed order, independent of request completion order.
    for (label, tool, args, tagged), (rows, diagnostic) in zip(specs, query_results):
        space_id = args["spaceId"]
        selected = 0
        for row in rows:
            name = text(row.get("Name" if tool == "search_test_cases" else "TestCaseName"))
            if tagged or RELATED.search(name):
                selected += 1
                if tool == "search_test_results":
                    projected = project_result(row)
                    if row.get("SpaceId") not in (None, 0, space_id):
                        raise RefreshError("ATM returned a result from an unexpected space. The previous snapshot is retained.")
                    projected["spaceId"] = space_id
                    if projected["id"] in results and results[projected["id"]]["spaceId"] != space_id:
                        raise RefreshError("ATM returned an ambiguous result ID across spaces. The previous snapshot is retained.")
                    results[projected["id"]] = projected
                else:
                    projected = project_case(row)
                    key = (projected["id"], projected["v"])
                    projected["spaceIds"] = sorted(set(definitions.get(key, {}).get("spaceIds", [])) | {space_id})
                    definitions[key] = projected
        diagnostic["selectedCount"] = selected
        diagnostics[label] = diagnostic
    if not results or not definitions:
        raise RefreshError("ATM returned an empty AIM-T dataset. The previous snapshot is retained; check ATM access.", 409)
    result_rows = [annotate_row(row) for row in sorted(results.values(), key=lambda row: row["id"], reverse=True)]
    definition_rows = [annotate_row(row) for row in sorted(definitions.values(), key=lambda row: (row["id"], row["v"]), reverse=True)]
    spaces = []
    for space_id in space_ids:
        scoped_results = [row for row in result_rows if row["spaceId"] == space_id]
        scoped_cases = [row for row in definition_rows if space_id in row["spaceIds"]]
        spaces.append({"spaceId": space_id, "resultCount": len(scoped_results),
                       "definitionVersionCount": len(scoped_cases), "caseCount": len({row["id"] for row in scoped_cases}),
                       "planCount": len({row["planId"] for row in scoped_results if row["planId"] is not None}),
                       "statuses": dict(collections.Counter(row["status"] for row in scoped_results))})
    metadata = {"schemaVersion": 2, "refreshedAt": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
                "spaceIds": list(space_ids), "spaces": spaces, "resultCount": len(result_rows), "definitionVersionCount": len(definition_rows),
                "caseCount": len({row["id"] for row in definition_rows}),
                "planCount": len({(row["spaceId"], row["planId"]) for row in result_rows if row["planId"] is not None}),
                "namedProjectCount": len({row["project"] for row in result_rows if row["project"] != "Unspecified"}),
                "unspecifiedProjectRecords": sum(row["project"] == "Unspecified" for row in result_rows),
                "statuses": dict(collections.Counter(row["status"] for row in result_rows)), "queries": diagnostics}
    return result_rows, definition_rows, metadata


def build_stage(stage):
    commands = [
        [sys.executable, str(stage / "build-aimt-results-filter.py"), "--results", str(stage / RESULTS_FILE),
         "--output", str(stage / "aimt-space9-results-filter.html")],
        [sys.executable, str(stage / "build-aimt-ai-explorer.py")],
        [sys.executable, str(stage / "build-aimt-standalone.py")]]
    for command in commands:
        try:
            subprocess.run(command, cwd=stage, capture_output=True, timeout=120, check=True)
        except (OSError, subprocess.SubprocessError):
            raise RefreshError("The dashboard could not be rebuilt. The previous snapshot is retained.", 500) from None
    for name in PROMOTED_FILES:
        if not (stage / name).is_file() or not (stage / name).stat().st_size:
            raise RefreshError("The dashboard build did not produce all required files.", 500)


def atomic_promote(stage, output_dir, snapshot_lock):
    """Readers see one complete HTML; all previous files can be rolled back."""
    backup_dir = stage / "previous-snapshot"
    backup_dir.mkdir()
    with snapshot_lock:
        existed, promoted = {}, []
        try:
            for name in PROMOTED_FILES:
                target = output_dir / name
                existed[name] = target.exists()
                if existed[name]:
                    shutil.copy2(target, backup_dir / name)
            for name in PROMOTED_FILES:
                os.replace(stage / name, output_dir / name)
                promoted.append(name)
        except OSError:
            rollback_failed = False
            for name in reversed(promoted):
                try:
                    if existed[name]:
                        os.replace(backup_dir / name, output_dir / name)
                    else:
                        (output_dir / name).unlink(missing_ok=True)
                except OSError:
                    rollback_failed = True
            if rollback_failed:
                raise RefreshError("Saving the dashboard failed and rollback needs attention. Close other programs using its files.", 500) from None
            raise RefreshError("Saving the dashboard failed. The previous snapshot was restored.", 500) from None


def review_snapshot_steps(client, results, definitions, progress):
    revisions = {}
    for row in [*definitions, *results]:
        if "caseId" in row and (row.get("stepReview", {}).get("stepCount") or row["r"] is None):
            continue
        key = (row.get("caseId", row["id"]), row["v"], row["r"])
        revisions.setdefault(key, set()).update(row.get("spaceIds") or [row.get("spaceId", 9)])
    local = threading.local()
    fork = getattr(client, "fork", None)

    def read(item):
        (case, version, revision), spaces = item
        if not hasattr(local, "client"):
            local.client = fork() if fork else client
            local.client.initialize()
        for space in sorted(spaces):
            args = {"spaceId": space, "id": case, "versionNo": version, "includeSteps": True, "includeTags": False}
            if revision is not None:
                args["revisionNo"] = revision
            try:
                detail = local.client.call_tool("get_test_case_by_id", args)
            except RefreshError as exc:
                if exc.status in (401, 403, 503):
                    raise
                continue
            if (detail.get("Id") == case and detail.get("VersionNumber") == version
                    and (revision is None or detail.get("RevisionNumber") == revision) and isinstance(detail.get("Steps"), list)):
                return review_steps(detail["Steps"], "definition")
        raise RefreshError(f"Could not read ATM case {case} version {version} revision {revision}. The previous snapshot is retained.")

    reviewed = {}
    with ThreadPoolExecutor(max_workers=4 if fork else 1) as executor:
        futures = {executor.submit(read, item): item[0] for item in revisions.items()}
        try:
            for index, future in enumerate(as_completed(futures), 1):
                reviewed[futures[future]] = future.result()
                if index % 20 == 0 or index == len(futures):
                    progress(f"Reviewed steps for {index}/{len(futures)} case revisions", 80 + 4 * index // len(futures))
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    for row in [*definitions, *results]:
        key = (row.get("caseId", row["id"]), row["v"], row["r"])
        if key in reviewed and not row.get("stepReview", {}).get("stepCount") and ("caseId" not in row or row["r"] is not None):
            row["stepReview"] = reviewed[key]
        if ("caseId" in row and row["status"] in ("Failed", "Defect") and row.get("defects")
                and not row.get("stepReview", {}).get("outcomes")):
            review = row.get("stepReview") or {"source": "result", "stepCount": 0}
            row["stepReview"] = add_failure_context(dict(review), [], row["defects"])
        row.update(annotate_row(row))


def refresh_snapshot(output_dir, client, snapshot_lock, progress=lambda *_: None, builder=build_stage):
    results, definitions, metadata = fetch_snapshot(client, progress)
    review_snapshot_steps(client, results, definitions, progress)
    return save_snapshot(output_dir, results, definitions, metadata, snapshot_lock, progress, builder)


def save_snapshot(output_dir, results, definitions, metadata, snapshot_lock, progress=lambda *_: None, builder=build_stage):
    progress("Building the refreshed dashboard", 85)
    # tempfile owns this explicitly scoped directory; no recursive cleanup of caller paths.
    with tempfile.TemporaryDirectory(prefix=".aimt-refresh-", dir=output_dir) as temporary:
        stage = Path(temporary).resolve()
        for pattern in ("build-aimt-*.py", "aimt_categories.py", "aimt_release_summary.py", "*.template.html", "*.css", "*.js"):
            for source in output_dir.glob(pattern):
                if source.is_file():
                    shutil.copy2(source, stage / source.name)
        for name, value in ((RESULTS_FILE, results), (CASES_FILE, definitions), (METADATA_FILE, metadata)):
            (stage / name).write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        builder(stage)
        # Validate even injected builders; promotion is all-or-nothing for expected files.
        if any(not (stage / name).is_file() for name in PROMOTED_FILES):
            raise RefreshError("The dashboard build is incomplete. The previous snapshot is retained.", 500)
        progress("Saving the refreshed dashboard", 95)
        atomic_promote(stage, output_dir, snapshot_lock)
    return metadata


def counts_from_metadata(metadata):
    keys = ("resultCount", "definitionVersionCount", "caseCount", "planCount", "namedProjectCount", "unspecifiedProjectRecords", "statuses", "spaceIds", "spaces")
    return {key: metadata[key] for key in keys if key in metadata}


class RefreshController:
    def __init__(self, output_dir, client_factory=None, token_loader=load_token, refresh=refresh_snapshot):
        self.output_dir = Path(output_dir).resolve()
        self.snapshot_lock = threading.RLock()
        self._lock = threading.Lock()
        self._thread = None
        self._client_factory = client_factory or ATMClient
        self._token_loader = token_loader
        self._refresh = refresh
        metadata = {}
        try:
            metadata = json.loads((self.output_dir / METADATA_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        self._status = {"state": "idle", "message": "Ready to refresh from ATM", "progress": 0,
                        "lastRefreshed": metadata.get("refreshedAt"), "counts": counts_from_metadata(metadata),
                        "error": None, "errorStatus": None, "jobId": None}

    def status(self):
        with self._lock:
            return copy.deepcopy(self._status)

    def start(self):
        with self._lock:
            if self._status["state"] == "refreshing":
                return copy.deepcopy(self._status)
            self._status.update(state="refreshing", message="Connecting to ATM", progress=0,
                                error=None, errorStatus=None, jobId=uuid.uuid4().hex)
            self._thread = threading.Thread(target=self._run, name="atm-read-only-refresh", daemon=True)
            self._thread.start()
            return copy.deepcopy(self._status)

    def _progress(self, message, progress):
        with self._lock:
            self._status.update(message=message, progress=progress)

    def _run(self):
        try:
            client = self._client_factory(self._token_loader())
            metadata = self._refresh(self.output_dir, client, self.snapshot_lock, self._progress)
            with self._lock:
                self._status.update(state="complete", message="Refreshed from ATM", progress=100,
                                    lastRefreshed=metadata["refreshedAt"], counts=counts_from_metadata(metadata),
                                    error=None, errorStatus=None)
        except Exception as exc:
            log_diagnostic(exc)
            safe_error = str(exc) if isinstance(exc, RefreshError) else "Refresh failed. The previous snapshot is retained."
            with self._lock:
                self._status.update(state="error", message=safe_error, error=safe_error,
                                    errorStatus=exc.status if isinstance(exc, RefreshError) else 500)


def make_handler(controller, port, chat_service=None):
    hosts = {"127.0.0.1:%s" % port, "localhost:%s" % port}
    origins = {"http://" + host for host in hosts}
    chat_service = chat_service or ChatService(controller.output_dir, controller.snapshot_lock)

    class Handler(BaseHTTPRequestHandler):
        server_version = "AIMTRefresh/1.0"

        def log_message(self, format, *args):
            # No request headers, query strings, upstream text, or credentials in logs.
            pass

        def _send(self, status, body, mime="application/json; charset=utf-8"):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)

        def _host_ok(self):
            if len(self.headers.get_all("Host", [])) != 1 or self.headers.get("Host", "") not in hosts:
                self._send(403, {"error": "Use the local dashboard address."})
                return False
            # Browser private-network requests and cross-origin GETs are not needed.
            origin = self.headers.get("Origin")
            if origin is not None and (len(self.headers.get_all("Origin", [])) != 1 or
                                       origin != "http://" + self.headers["Host"]):
                self._send(403, {"error": "Cross-origin requests are not allowed."})
                return False
            return True

        def do_GET(self):
            if not self._host_ok():
                return
            path = urlsplit(self.path).path
            if path == "/health":
                self._send(200, {"app": APP_ID, "port": port, "state": controller.status()["state"]})
            elif path == "/api/status":
                self._send(200, controller.status())
            elif path == "/":
                try:
                    with controller.snapshot_lock:
                        content = (controller.output_dir / HTML_FILE).read_bytes()
                    self._send(200, content, "text/html; charset=utf-8")
                except OSError:
                    self._send(503, {"error": "The dashboard snapshot is not available."})
            else:
                self._send(404, {"error": "Not found"})

        def do_POST(self):
            if not self._host_ok():
                return
            if self.path not in {"/api/refresh", "/api/chat"}:
                self._send(404, {"error": "Not found"})
                return
            if self.headers.get("Origin") not in origins:
                self._send(403, {"error": "Refresh must be requested from the local dashboard."})
                return
            if self.headers.get("X-Requested-With") != "AIM-TCoverage":
                self._send(403, {"error": "Missing dashboard request header."})
                return
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                self._send(415, {"error": "Refresh requires application/json."})
                return
            if self.headers.get("Transfer-Encoding"):
                self._send(400, {"error": "Unsupported request encoding."})
                return
            try:
                if len(self.headers.get_all("Content-Length", [])) != 1:
                    raise ValueError()
                length = int(self.headers.get("Content-Length", "-1"))
                if not 0 < length <= (100 * 1024 if self.path == "/api/chat" else 4096):
                    raise ValueError()
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict) or (self.path == "/api/refresh" and payload):
                    raise ValueError()
            except (ValueError, UnicodeError):
                message = "Send a valid chat JSON object of at most 100 KiB." if self.path == "/api/chat" else "Send an empty JSON object to refresh."
                self._send(400, {"error": message})
                return
            if self.path == "/api/chat":
                try:
                    self._send(200, chat_service.ask(payload))
                except ChatError as exc:
                    self._send(exc.status, {"error": str(exc), "message": str(exc)})
                except Exception:
                    self._send(500, {"error": "The AI answer could not be prepared. Please retry."})
                return
            self._send(202, controller.start())

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8779)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    controller = RefreshController(Path(__file__).resolve().parent)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(controller, args.port))
    server.daemon_threads = True
    print("AIM-T dashboard: http://127.0.0.1:%s/" % args.port, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
