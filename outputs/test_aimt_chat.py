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

    def test_wired_nic_evidence_survives_prompt_and_separates_same_wlan(self):
        rows = [{**row, "configuration": "Board: MDS \u00b7 WLAN: RZ616 \u00b7 NIC: Realtek RTL" + nic}
                for row, nic in zip(self.rows[:2], ["8125BP", "8111"])]
        packed = chat.pack_snapshot(rows, self.definitions, self.metadata)
        groups = packed["projectReleaseWlanGroups"]
        self.assertEqual(len(groups), 2)
        nic_group = next(g for g in groups if "8125BP" in g["configuration"])
        self.assertEqual(nic_group["sampleResultIds"], [102])
        self.assertEqual(nic_group["statuses"], {"Passed": 1})
        prompt = chat.build_prompt("8125 results in Medusa PI085?", [], {}, packed)
        self.assertIn("NIC: Realtek RTL8125BP", prompt)
        self.assertIn("8125 to a model", prompt)
        self.assertIn("Do not equate 8125 with 8126", prompt)

    def test_categories_are_grounded_in_names_and_survive_ai_snapshot_packing(self):
        self.rows[0]["name"] = "AIM-T Discover"
        self.rows[0]["categories"] = ["Invented category"]
        (self.root / chat.RESULTS_FILE).write_text(json.dumps(self.rows), encoding="utf-8")
        rows, definitions, metadata = chat.load_snapshot(self.root, self.lock)
        self.assertEqual(rows[0]["categories"], ["Discover"])
        self.assertTrue(all(row["categories"] and row["categoryBasis"] for row in rows + definitions))
        packed = chat.pack_snapshot(rows, definitions, metadata)
        self.assertIn("categories", packed["listOfStringIndexesColumns"])
        index = packed["resultColumns"].index("categories")
        self.assertEqual([packed["strings"][value] for value in packed["results"][0][index]], ["Discover"])
        self.assertIn("categoryBasis", packed["definitionColumns"])
        group = next(group for group in packed["categoryGroups"] if group["category"] == "Discover")
        self.assertEqual(group["resultCount"], 1)
        prompt = chat.build_prompt("Show Discover coverage", [], {}, packed)
        self.assertIn("Category groups can overlap", prompt)
        detail = chat.result_details([102], rows)[0]
        self.assertEqual(detail["categories"], ["Discover"])
        self.assertEqual(detail["categoryBasis"], rows[0]["categoryBasis"])

    def test_category_outcome_and_issue_groups_reach_ai_with_explicit_semantics(self):
        results = [{**row, "name": "AIM-T Discover"} for row in self.rows[:2]]
        definitions = [{**self.definitions[0], "name": "AIM-T Discover"}]
        packed = chat.pack_snapshot(results, definitions, {"spaceIds": [9]})
        group = next(item for item in packed["categoryGroups"] if item["category"] == "Discover")
        self.assertEqual(group["caseCount"], 1)
        self.assertEqual(group["resultCaseCount"], 1)
        self.assertEqual(group["passedCaseCount"], 1)
        self.assertEqual(group["failedCaseCount"], 1)
        self.assertEqual(group["bothCaseCount"], 1)
        self.assertEqual(group["issues"], [{"id": "PLAT-123", "resultCount": 1, "caseCount": 1,
                                          "resultIds": [103], "caseIds": [42]}])
        prompt = chat.build_prompt("Show filtered Discover results", [], {}, packed)
        self.assertIn("These are not latest-run dispositions", prompt)
        self.assertIn("no verified current issue status or title", prompt)
        self.assertIn("user-requested filtered scope", prompt)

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
            self.assertNotIn('"Other"', prompt)
            self.assertNotIn('"PI0080"', prompt)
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

    def test_release_breakdown_uses_complete_scoped_groups_even_with_partial_detail(self):
        rows = [{**self.rows[0], "id": i, "release": "PI1000_MCM", "planId": 320335, "planName": "Commercial_AIM-T"} for i in range(1, 202)]
        rows[1]["defects"] = ["swdev-610478"]
        rows[-1].update(planId=318319, planName="LessonLearn", defects=["SWDEV-610478 and PLAT-216624"])
        rows += [{**self.rows[1], "id": 202, "release": "PI1000_Mono", "planId": None, "defects": ["PLAT-123"]},
                 {**self.rows[0], "id": 203, "spaceId": 203, "project": "Medusa2_FP10_A0", "release": "PI1000",
                  "planId": 318319, "planName": "Space 203 plan"},
                 {**self.rows[2], "id": 204, "release": "PI100", "defects": ["PLAT-999"]}]
        for row in rows:
            row["name"] = "AIM-T Discover"
        (self.root / chat.RESULTS_FILE).write_text(json.dumps(rows))
        (self.root / chat.METADATA_FILE).write_text(json.dumps({**self.metadata, "resultCount": len(rows)}))
        def answerer(prompt):
            snapshot = json.loads(prompt.split("COMPLETE COVERAGE SNAPSHOT JSON:\n")[1].split("\nCURRENT QUESTION JSON:")[0])
            groups = snapshot["releaseGroups"]
            self.assertEqual(len(groups), 3)
            return {"answer": "203 records.", "sources": [], "resultIds": [1], "moreResults": True,
                    "summaryGroupIds": [3, 2, 1, 3, 99, False, "1"]}
        response = chat.ChatService(self.root, self.lock, answerer).ask({"question": "Tell me the result for Medusa PI100/PI1000"})
        self.assertEqual(len(response["caseResults"]), 1)
        self.assertEqual([(g["spaceId"], g["project"], g["release"], g["resultCount"], g["statuses"])
                          for g in response["releaseBreakdown"]],
                         [(9, "Medusa1_FP10", "PI1000_MCM", 201, {"Passed": 201}),
                          (9, "Medusa1_FP10", "PI1000_Mono", 1, {"Failed": 1}),
                          (203, "Medusa2_FP10_A0", "PI1000", 1, {"Passed": 1})])
        plans = [group["plans"] for group in response["releaseBreakdown"]]
        discovery = [next(item for item in group["categoryCoverage"] if item["category"] == "Discover")
                     for group in response["releaseBreakdown"]]
        self.assertEqual([(item["verdict"], item["failureIssues"]) for item in discovery],
                         [("PASS", []), ("FAIL", ["PLAT-123"]), ("PASS", [])])
        self.assertEqual([group["issues"] for group in response["releaseBreakdown"]],
                         [["PLAT-216624", "SWDEV-610478"], ["PLAT-123"], []])
        self.assertEqual([[(plan["id"], plan["name"]) for plan in group] for group in plans],
                         [[(318319, "LessonLearn"), (320335, "Commercial_AIM-T")], [], [(318319, "Space 203 plan")]])
        for space, group in zip([9, 9, 203], plans):
            for plan in group:
                self.assertEqual(plan["url"], f"https://atm/atm/#/Spaces/{space}/CoverageMapTestPlan/browse/(list:folder//detail:testPlan%7C{plan['id']}%7CManual)")

    def test_release_scope_blocks_other_release_sources_and_result_rows(self):
        self.rows += [{**self.rows[0], "id": 105, "release": "PI1000_Mono"},
                      {**self.rows[0], "id": 106, "release": "PI1001_Mono"}]
        (self.root / chat.RESULTS_FILE).write_text(json.dumps(self.rows))
        self.metadata["resultCount"] = len(self.rows)
        (self.root / chat.METADATA_FILE).write_text(json.dumps(self.metadata))
        def answerer(prompt):
            self.assertIn('"resolvedReleases":["PI1000_Mono"]', prompt)
            self.assertNotIn('"PI0085_Mono"', prompt)
            self.assertNotIn('"PI0080"', prompt)
            self.assertNotIn('"PI1001_Mono"', prompt)
            return {"answer": "PI1000_Mono result.", "sources": [
                {"type": "result", "id": 102}, {"type": "result", "id": 104},
                {"type": "result", "id": 105}], "resultIds": [102, 104, 105, 106]}
        response = chat.ChatService(self.root, self.lock, answerer=answerer).ask({"question": "8125 on Medusa PI100?"})
        self.assertEqual([r["id"] for r in response["caseResults"]], [105])
        self.assertEqual([r["id"] for r in response["sources"]], [105])

    def test_release_scope_exact_suffix_and_empty_scope(self):
        rows = [{"id": i, "release": release} for i, release in enumerate([
            "PI0080_Mono", "PI0085_Mono", "PI0085_MCM", "PI0100_Mono", "PI1000_Mono", "PI1001_Mono"])]
        self.assertEqual([r["id"] for r in chat.scope_release("PI085_Mono", rows)[0]], [1])
        self.assertEqual([r["id"] for r in chat.scope_release("PI100", rows)[0]], [3])
        self.assertEqual(chat.scope_release("PI099", rows)[0], [])
        self.assertEqual(chat.scope_release("PI085 and PI080", rows)[0], rows[:3])
        self.assertIsNone(chat.scope_release("All releases", rows)[1])

    def test_medusa_pi100_excludes_other_projects_before_resolving_release(self):
        specifications = [
            (201, 51, 301, "Medusa1_FP10", "PI1000_Mono", "Passed"),
            (202, 52, 206883, "GPT_HP_Cashmere", "PI100", "Blocked"),
            (203, 53, 207977, "HP_Cashmere_GPT_FP8", "PI100", "Blocked"),
            (204, 54, 304, "Other", "PI1000_Mono", "Passed"),
            (205, 55, 305, "Medusa1_FP10", "PI0080_Mono", "Passed")]
        self.rows = [{**self.rows[0], "id": result_id, "caseId": case_id, "planId": plan_id,
                      "project": project, "release": release, "status": status,
                      "configuration": "WLAN: MediaTek RZ616"}
                     for result_id, case_id, plan_id, project, release, status in specifications]
        self.definitions = [{**self.definitions[0], "id": row["caseId"]} for row in self.rows]
        self.metadata.update(resultCount=len(self.rows), definitionVersionCount=len(self.definitions))
        for name, value in ((chat.RESULTS_FILE, self.rows), (chat.CASES_FILE, self.definitions),
                            (chat.METADATA_FILE, self.metadata)):
            (self.root / name).write_text(json.dumps(value), encoding="utf-8")

        def answerer(prompt):
            snapshot = json.loads(prompt.split("\nCOMPLETE COVERAGE SNAPSHOT JSON:\n", 1)[1]
                                  .split("\nCURRENT QUESTION JSON:\n", 1)[0])
            self.assertEqual(snapshot["enforcedProjectScope"]["resolvedProjects"], ["Medusa1_FP10"])
            self.assertEqual(snapshot["enforcedReleaseScope"]["resolvedReleases"], ["PI1000_Mono"])
            self.assertEqual(snapshot["counts"]["resultCount"], 1)
            id_column = snapshot["resultColumns"].index("id")
            self.assertEqual([row[id_column] for row in snapshot["results"]], [201])
            self.assertEqual([row[0] for row in snapshot["definitions"]], [51])
            self.assertNotIn("GPT_HP_Cashmere", snapshot["strings"])
            self.assertNotIn("HP_Cashmere_GPT_FP8", snapshot["strings"])
            self.assertNotIn("PI0080_Mono", snapshot["strings"])
            self.assertNotIn("PI100", snapshot["strings"])
            # A model attempting to cite excluded evidence cannot reintroduce it.
            return {"answer": "Medusa1_FP10 PI1000_Mono has matching RZ616 execution evidence.",
                    "resultIds": [row["id"] for row in self.rows],
                    "sources": [{"type": kind, "id": row[field]}
                                for row in self.rows
                                for kind, field in (("result", "id"), ("plan", "planId"), ("case", "caseId"))]}

        response = chat.ChatService(self.root, self.lock, answerer=answerer).ask({
            "question": "Tell me whether we have tested RZ616 on Medusa PI100",
            "filters": {"results": {"project": "GPT_HP_Cashmere", "release": "PI100"}}})
        self.assertEqual([row["id"] for row in response["caseResults"]], [201])
        self.assertEqual({(source["type"], source["id"]) for source in response["sources"]},
                         {("result", 201), ("plan", 301), ("case", 51)})
        self.assertEqual(response["resultSummary"], {"recordCount": 1, "caseCount": 1, "statuses": {"Passed": 1}})

    def test_project_aliases_use_family_generation_specificity_and_boundaries(self):
        labels = ["Medusa1_FP10", "Medusa1_FP10_B0", "Medusa2_FP10_A0", "Medusa_AM5_B0",
                  "Medusa10_FP10", "HP_mancala_MDS_Bphase", "Other"]
        rows = [{"id": index, "project": label} for index, label in enumerate(labels)]
        cases = [
            ("Medusa PI100", labels[:5]),
            ("Medusa 1 PI100", labels[:2]),
            ("MEDUSA-1 PI100", labels[:2]),
            ("Medusa2 PI100", [labels[2]]),
            ("Medusa1_FP10 PI100", [labels[0]]),
            ("Medusa 1 FP10 B0 PI100", [labels[1]]),
            ("Medusa10 PI100", [labels[4]]),
            ("Medusa_AM5_B0 PI100", [labels[3]])]
        for question, expected in cases:
            with self.subTest(question=question):
                selected, scope = chat.scope_projects(question, rows)
                self.assertEqual([row["project"] for row in selected], expected)
                self.assertEqual(scope["resolvedProjects"], sorted(expected))
        for question in ("NotMedusa PI100", "NotMedusa1 PI100", "Medusa100 PI100", "All projects PI100"):
            with self.subTest(question=question):
                selected, scope = chat.scope_projects(question, rows)
                self.assertIsNone(scope)
                self.assertEqual(selected, rows)

    def test_release_shorthand_is_resolved_separately_for_each_requested_project(self):
        rows = [{"id": index, "project": project, "release": release} for index, (project, release) in enumerate([
            ("Medusa1_FP10", "PI1000_Mono"), ("Medusa1_FP10", "PI0080_Mono"),
            ("GPT_HP_Cashmere", "PI100"), ("GPT_HP_Cashmere", "PI1000_Mono"),
            ("Other", "PI100")])]
        question = "Compare Medusa1 and GPT_HP_Cashmere PI100"
        selected, project_scope = chat.scope_projects(question, rows)
        selected, release_scope = chat.scope_release(question, selected)
        self.assertEqual(project_scope["resolvedProjects"], ["GPT_HP_Cashmere", "Medusa1_FP10"])
        self.assertEqual([row["id"] for row in selected], [0, 2])
        self.assertEqual(release_scope["resolvedReleases"], ["PI100", "PI1000_Mono"])

    def test_source_evidence_wording_does_not_select_source_project(self):
        rows = [{"project": name} for name in ("Medusa1_FP10", "Source", "Development", "RecycleBin")]
        selected, scope = chat.scope_projects("Show source evidence for RZ616 on Medusa PI100", rows)
        self.assertEqual(selected, rows[:1])
        self.assertEqual(scope["resolvedProjects"], ["Medusa1_FP10"])
        for question in ('Source project PI100', 'project Source PI100', '"Source" PI100'):
            with self.subTest(question=question):
                self.assertEqual(chat.scope_projects(question, rows)[0], rows[1:2])
        self.assertIsNone(chat.scope_projects("Show source evidence", rows)[1])

    def test_no_hardware_results_returns_only_scoped_plans_for_manual_checking(self):
        self.rows = [{**self.rows[0], "id": record_id, "planId": plan_id,
                      "project": project, "release": release} for record_id, plan_id, project, release in [
            (201, 301, "Medusa1_FP10", "PI1000_Mono"),
            (202, 302, "Medusa1_FP10", "PI1000_MCM"),
            (203, 301, "Medusa1_FP10", "PI1000_Mono"),
            (204, 206883, "GPT_HP_Cashmere", "PI100"),
            (205, 305, "Medusa1_FP10", "PI0080_Mono")]]
        self.metadata["resultCount"] = len(self.rows)
        (self.root / chat.RESULTS_FILE).write_text(json.dumps(self.rows))
        (self.root / chat.METADATA_FILE).write_text(json.dumps(self.metadata))
        answerer = lambda _: {"answer": "No matching RTL8111 execution records in this snapshot.",
                             "resultIds": [], "sources": [{"type": "plan", "id": 301}], "moreResults": False}
        service = chat.ChatService(self.root, self.lock, answerer=answerer)
        response = service.ask({"question": "8111 related results on Medusa PI100"})
        self.assertEqual(response["caseResults"], [])
        self.assertEqual(response["resultSummary"]["recordCount"], 0)
        self.assertEqual(response["sources"], [])
        self.assertEqual([source["id"] for source in response["manualCheckPlans"]], [301, 302])
        for source in response["manualCheckPlans"]:
            self.assertIn("Medusa1_FP10", source["label"])
            self.assertIn("PI1000_", source["label"])
            self.assertIn("%%7C%s%%7CManual" % source["id"], source["url"])
        # No fallback to another release and no unsolicited global plan list.
        self.assertEqual(service.ask({"question": "8111 on Medusa PI099"})["manualCheckPlans"], [])
        self.assertEqual(service.ask({"question": "8111 results"})["manualCheckPlans"], [])
        service.answerer = lambda _: {"answer": "Matching result.", "resultIds": [201],
                                     "sources": [{"type": "result", "id": 201}]}
        self.assertEqual(service.ask({"question": "RZ616 on Medusa PI100"})["manualCheckPlans"], [])

    def test_wired_family_lookup_uses_scoped_result_nics(self):
        base = {**self.rows[0], "spaceId": 203, "project": "Medusa2_FP10_A0", "release": "PI1000",
                "planId": 323473, "configuration": "Board: Hickory Rev B · NIC: Realtek RTL8111EPP"}
        rows = [{**base, "id": 10288716}, {**base, "id": 10288721},
                {**base, "id": 3, "release": "PI0080"},
                {**base, "id": 4, "project": "Other"},
                {**base, "id": 5, "configuration": "Board: RTL8111EPP · NIC: Realtek RTL81110"},
                {**base, "id": 6, "configuration": "NIC: Realtek RTL8125BP"}]
        (self.root / chat.RESULTS_FILE).write_text(json.dumps(rows))
        (self.root / chat.METADATA_FILE).write_text(json.dumps({**self.metadata, "resultCount": len(rows)}))
        answerer = mock.Mock(return_value={"answer": "General question", "resultIds": [], "sources": []})
        service = chat.ChatService(self.root, self.lock, answerer=answerer)
        for model in ("8111", "RTL8111", "RTL8111EPP"):
            response = service.ask({"question": f"show {model} related results on Medusa PI100"})
            self.assertEqual(response["provider"], "ATM snapshot")
            self.assertIn("RTL8111EPP", response["answer"])
            self.assertEqual(response["resultSummary"]["statuses"], {"Passed": 2})
            self.assertEqual({r["id"] for r in response["caseResults"]}, {10288716, 10288721})
            self.assertEqual({r["id"] for r in response["sources"]}, {10288716, 10288721})
            self.assertTrue(all("/Spaces/203/" in r["url"] and "323473" in r["url"] for r in response["sources"]))
            self.assertEqual(response["manualCheckPlans"], [])
        answerer.assert_not_called()
        for question in ("Why did 8111 fail on Medusa PI100?", "Compare 8111 and 8125 on Medusa PI100"):
            self.assertEqual(service.ask({"question": question})["provider"], "Codex")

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
