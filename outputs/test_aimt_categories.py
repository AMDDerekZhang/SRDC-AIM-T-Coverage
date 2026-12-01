import json
from pathlib import Path
import unittest

from aimt_categories import CATEGORY_NAMES, REVIEW_CATEGORY, annotate_row, category_coverage, classify_case, overview_unown, review_steps
from aimt_release_summary import release_groups


class CategoryAnalysisTests(unittest.TestCase):
    def test_overview_provisioning_uses_only_observed_steps(self):
        steps = [
            {"Name": "Prerequisite: provision the target", "Status": "Failed", "Defects": "PLAT-1"},
            {"Name": "Discover the provisioned target", "Status": "Failed", "Defects": "PLAT-2"},
            {"Name": "Create the provisioning package", "Status": "Passed"},
            {"Name": "Apply the provisioning package", "Status": "Failed", "Defects": "PLAT-3"},
        ]
        row = annotate_row({"id": 1, "caseId": 11, "name": "AIM-T Discover", "status": "Failed",
                            "defects": ["PLAT-1", "PLAT-2", "PLAT-3"], "stepReview": review_steps(steps, "result")})
        self.assertEqual(row["stepReview"]["provisioningSteps"], [3, 4])
        self.assertNotIn("overviewProvisioning", release_groups([row])[0])
        outcome = release_groups([row], include_provisioning=True)[0]["overviewProvisioning"]
        self.assertEqual((outcome["verdict"], outcome["passedChecks"], outcome["failedChecks"]), ("MIXED", 1, 1))
        self.assertEqual(outcome["failureIssues"], ["PLAT-3"])
        self.assertFalse(outcome["partialAssessment"])

    def test_overview_provisioning_distinguishes_unassessed_and_reviewed_rows(self):
        row = annotate_row({"id": 1, "caseId": 11, "name": "AIM-T Provisioning and Discovery", "status": "Passed"})
        def result():
            return release_groups([row], include_provisioning=True)[0]["overviewProvisioning"]
        self.assertEqual(result()["verdict"], "NOT ASSESSED")
        row["stepReview"] = review_steps([{"Name": "Discover target", "Status": "Passed"}], "result")
        self.assertEqual(result()["verdict"], "NO RESULT")
        row["stepReview"] = review_steps([{"Name": "Apply the provisioning package"}], "definition")
        self.assertEqual(result()["verdict"], "NOT ASSESSED")
        row["stepReview"] = {"source": "result", "stepCount": 2, "outcomes": ["Failed", "Passed"],
                             "stepScenarios": {"1": "Create the provisioning package"}, "stepIssues": {"1": ["PLAT-9"]}}
        outcome = result()
        self.assertEqual((outcome["verdict"], outcome["failureIssues"], outcome["partialAssessment"]), ("FAIL", ["PLAT-9"], True))

    def test_ownership_steps_match_atm_actions_and_keep_issue_scope(self):
        steps = [
            {"Description": "Prerequisite1 - Create the provisioning package",
             "Expectation": "Create the provisioning package successfully on host.", "Status": "Passed"},
            {"Description": "Prerequisite2 - Target system set up. Type AIM-TProvisioningApp.exe -i XXXX_oMt",
             "Expectation": "Set up the target system environment for AIM-T without any error.", "Status": "Passed"},
            {"Expectation": "The AMS installation and provision operation can be performed successfully.", "Status": "Passed"},
            {"Description": "Use default type provision package with KVM consent enabled", "Status": "Failed"},
            {"Description": "Change the Unprovision option in BIOS from disable to Enable, save and exit.",
             "Expectation": "This should clear the provisioning data.", "Status": "Failed", "Defects": "PLAT-12"},
            {"Name": "Unown the device", "Status": "Passed"},
            {"Expectation": "MPM should not boot when target is unprovisioned.", "Status": "Passed"},
            {"Description": "Run discovery on the unowned target", "Status": "Failed"},
        ]
        review = review_steps(steps, "result")
        self.assertEqual(review["provisioningSteps"], [1, 2, 3])
        self.assertEqual(review["unownSteps"], [5, 6])
        row = {"id": 1, "caseId": 5, "stepReview": review, "defects": ["PLAT-99"]}
        unown = overview_unown([row])
        self.assertEqual((unown["verdict"], unown["passedChecks"], unown["failedChecks"]), ("MIXED", 1, 1))
        self.assertEqual(unown["failureIssues"], ["PLAT-12"])
        self.assertEqual(unown["plannedCaseCount"], 0)

    def test_definition_only_ownership_steps_and_legacy_reviews(self):
        defined = review_steps([{"Name": "Unown", "Status": "Passed"}], "definition")
        planned = {"caseId": 1, "stepReview": defined}
        result = overview_unown([planned, planned])
        self.assertEqual((result["verdict"], result["passedChecks"], result["plannedCaseCount"]), ("NOT ASSESSED", 0, 1))
        executed = {"caseId": 1, "stepReview": review_steps([{"Name": "Unown", "Status": "Passed"}], "result")}
        self.assertEqual(overview_unown([planned, executed])["plannedCaseCount"], 0)
        legacy = {"caseId": 1, "stepReview": {"source": "result", "provisioningSteps": [1],
                  "stepCount": 1, "outcomes": ["Failed"]}}
        row = annotate_row(dict(legacy, id=1, name="AIM-T Setup"))
        self.assertEqual(release_groups([row], include_provisioning=True)[0]["overviewProvisioning"]["failedChecks"], 0)
        self.assertEqual(overview_unown([row])["failedChecks"], 0)

    def categories(self, name, **extra):
        return classify_case({"name": name, **extra})["categories"]

    def test_requested_taxonomy(self):
        self.assertEqual(CATEGORY_NAMES, ("Discover", "Enumerate", "Power control", "BIOS KVM", "OS KVM", "WinReKVM (Recovery)", "USB-R", "Tools"))
        for name, category in [
            ("AIM-T Discover Command Test", "Discover"),
            ("AIMT_OS_mode_Verify_BIOS_Inventory_data", "Enumerate"),
            ("AIM-T Power Control Test by DashCli", "Power control"),
            ("AIM-T BIOSKVM Test", "BIOS KVM"),
            ("AIM-T OSKVM Test", "OS KVM"),
            ("AIM-T 5.1 WinRE KVM - Windows Recovery and safe mode operation test", "WinReKVM (Recovery)"),
            ("AIM-T 6.0 USBR Test by Dashcli (WLAN only)", "USB-R"),
            ("AIM-T Power scheduler daily wake", "Power control"),
        ]:
            with self.subTest(name=name):
                self.assertEqual(self.categories(name), [category])

    def test_overlapping_kvm_transition(self):
        self.assertEqual(self.categories("AMD_Manageability_AIMT_WINREKVM_KVM transition:Recovery Screen -- BIOS mode -- Normal OS mode"), ["BIOS KVM", "OS KVM", "WinReKVM (Recovery)"])
        self.assertEqual(self.categories("AIM-T_KVM_BIOS_to_OS_Transition"), ["BIOS KVM", "OS KVM"])

    def test_inventory_and_power_context_do_not_invent_kvm_coverage(self):
        self.assertEqual(self.categories("AIMT_AMC_OS_mode_Verify_KVM Redirection_Inventory_data"), ["Enumerate", "Tools"])
        self.assertEqual(self.categories("AIMT_AMC_X86NRC_mode_Verify_BIOS_Inventory_data"), ["Enumerate", "Tools"])
        self.assertEqual(self.categories("AIMT_WINREKVM_Launching WinRE KVM from Hibernate S4"), ["WinReKVM (Recovery)"])
        self.assertEqual(self.categories("AIMT_WINREKVM_From the Recovery Screen check Boot to BIOS (UEFI firmware settings) from KVM viewer"), ["BIOS KVM", "WinReKVM (Recovery)"])
        self.assertEqual(self.categories("AIMT6_Sprite Border check for BIOS KVM initiated post RDW operation"), ["BIOS KVM"])
        self.assertEqual(self.categories("AIMT5_Cloud_Wakeup_Enumerate dash profile when target is in X86NRC state"), ["Enumerate"])
        self.assertEqual(self.categories("AIMT_AMS_Service_auto_start_after_system_reboot"), [REVIEW_CATEGORY])

    def test_outside_taxonomy_keeps_cases_visible(self):
        for title in ["AIM-T TCR Test", "AIM-T BIOS Update Test", "AIM-T Remote Disk Wipe when target in BIOS mode KVM", "AIM-T Enablement Verification", "AIM-T_KVM generic session"]:
            self.assertEqual(self.categories(title), [REVIEW_CATEGORY])

    def test_step_evidence_and_title_only_are_distinct_and_deduplicated(self):
        steps = [{"StepOrder": 1, "Description": "Use ADMP to discover the target.", "Expected": "Target is discovered."},
                 {"StepOrder": 0, "Description": "Prerequisite: enable OS KVM.", "Expected": "Platform ready."}]
        review = review_steps(steps, "result")
        self.assertEqual(review["matches"], {"Discover": [2], "Tools": [2]})
        self.assertEqual(review["tools"], {"ADMP": [2]})
        row = annotate_row({"caseId": 7, "name": "AIM-T Enumerate", "stepReview": review})
        self.assertIn("Title only: Enumerate", row["categoryBasis"])
        coverage = category_coverage([row, row, annotate_row({"caseId": 7, "name": "AIM-T Discover"})])
        counts = {c["category"]: (c["stepCases"], c["titleOnlyCases"]) for c in coverage["categoryCoverage"]}
        self.assertEqual(counts["Discover"], (1, 0))
        self.assertEqual(counts["Enumerate"], (0, 1))
        self.assertEqual(counts["Tools"], (1, 0))
        self.assertEqual(coverage["coverageTools"], ["ADMP"])
        self.assertEqual(coverage["uncategorizedCases"], 0)

    def test_release_verdict_uses_matching_step_outcomes_and_only_their_failure_tickets(self):
        steps = [{"StepOrder": 2, "Description": "Start OSKVM", "Status": "Failed", "Defects": "plat-22"},
                 {"StepOrder": 0, "Description": "Discover the target", "Status": "Passed", "Defects": "PLAT-11"},
                 {"StepOrder": 1, "Description": "Enumerate inventory", "Status": "Blocked"}]
        review = review_steps(steps, "result")
        row = annotate_row({"caseId": 7, "name": "AIM-T test", "stepReview": review, "status": "Failed",
                            "defects": ["PLAT-11", "PLAT-22", "PLAT-33"]})
        passed = annotate_row({"caseId": 8, "name": "AIM-T OSKVM", "status": "Passed", "defects": ["PLAT-44"]})
        title_only = annotate_row({"caseId": 9, "name": "AIM-T Power control", "status": "Failed", "defects": []})
        categories = {item["category"]: item for item in category_coverage([row, row, passed, title_only])["categoryCoverage"]}
        self.assertEqual(categories["Discover"]["verdict"], "PASS")
        self.assertEqual(categories["Discover"]["failureIssues"], [])
        self.assertEqual(categories["OS KVM"]["verdict"], "MIXED")
        self.assertEqual((categories["OS KVM"]["passedChecks"], categories["OS KVM"]["failedChecks"]), (1, 1))
        self.assertEqual(categories["OS KVM"]["failureScenarios"],
                         [{"label": "AIM-T test, step 3", "issues": ["PLAT-22"], "failedChecks": 1}])
        self.assertEqual(categories["OS KVM"]["failureIssues"], ["PLAT-22"])
        self.assertEqual(categories["Enumerate"]["verdict"], "BLOCKED")
        self.assertEqual(categories["Power control"]["verdict"], "FAIL")
        self.assertEqual(categories["Power control"]["failureIssues"], [])
        self.assertEqual(categories["USB-R"]["verdict"], "NO RESULT")

    def test_mixed_checks_within_a_run_keep_each_ticket_with_its_affected_condition(self):
        review = {"source": "result", "matches": {"OS KVM": [1, 2, 3, 4]},
                  "outcomes": ["Passed", "Failed", "Failed", "Defect"],
                  "stepScenarios": {"2": "OS KVM launch", "3": "OS KVM launch", "4": "Reconnect"},
                  "stepIssues": {"1": ["PLAT-10"], "2": ["PLAT-10", "PLAT-11"], "3": ["PLAT-10"]},
                  "issueScenarios": {"PLAT-10": "External monitor", "PLAT-99": "Unrelated condition"}}
        row = {"id": 100, "caseId": 7, "name": "OS KVM", "categories": ["OS KVM"], "stepReview": review}
        coverage = category_coverage([row, dict(row), {**row, "id": 101}])["categoryCoverage"]
        item = next(x for x in coverage if x["category"] == "OS KVM")
        self.assertEqual((item["verdict"], item["passedChecks"], item["failedChecks"]), ("MIXED", 2, 6))
        self.assertEqual(item["failureScenarios"], [
            {"label": "External monitor", "issues": ["PLAT-10"], "failedChecks": 4},
            {"label": "OS KVM launch", "issues": ["PLAT-11"], "failedChecks": 2},
            {"label": "Reconnect", "issues": [], "failedChecks": 2}])
        self.assertEqual(item["failureIssues"], ["PLAT-10", "PLAT-11"])

    def test_missing_step_outcomes_do_not_spread_a_whole_case_failure_across_categories(self):
        one = {"caseId": 1, "categories": ["BIOS KVM"], "status": "Defect", "defects": ["PLAT-99"]}
        several = {**one, "categories": ["Discover", "Tools"]}
        categories = {item["category"]: item for item in category_coverage([one, several])["categoryCoverage"]}
        self.assertEqual(categories["BIOS KVM"]["failureIssues"], ["PLAT-99"])
        self.assertEqual(categories["BIOS KVM"]["verdict"], "FAIL")
        self.assertEqual(categories["Discover"]["verdict"], "NO RESULT")
        self.assertEqual(categories["Tools"]["failureIssues"], [])

    def test_source_fields_and_outcome_preserved(self):
        row={"id": 12, "name": "AIM-T BIOSKVM Test", "status": "Failed", "categories": ["wrong"]}
        result=annotate_row(row)
        self.assertEqual(result["status"], "Failed")
        self.assertEqual(result["categories"], ["BIOS KVM"])
        self.assertEqual(row["categories"], ["wrong"])
        self.assertIsNot(row, result)

    def test_every_snapshot_row_has_nonempty_valid_category_and_basis(self):
        root=Path(__file__).parent
        for filename in ["aimt-test-cases-filter-data.json", "aimt-space9-execution-results-data.json"]:
            rows=json.loads((root/filename).read_text(encoding="utf-8"))
            for row in rows:
                result=classify_case(row)
                self.assertTrue(result["categories"])
                self.assertEqual(len(result["categories"]), len(set(result["categories"])))
                self.assertLessEqual(set(result["categories"]), set(CATEGORY_NAMES)|{REVIEW_CATEGORY})
                self.assertTrue(result["categoryBasis"])


if __name__ == "__main__":
    unittest.main()
