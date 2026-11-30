import copy
import unittest

from aimt_categories import linked_issue_ids, summarize_category_results


class CategoryResultSummaryTests(unittest.TestCase):
    def setUp(self):
        def row(identity, case, status, defects, categories=None, space=9):
            return {"id": identity, "caseId": case, "status": status,
                    "categories": categories or ["Discover"], "defects": defects,
                    "spaceId": space, "name": "AIM-T Discover BAD-999"}
        self.rows = [
            row(1, 10, "Passed", ["SWDEV-1"]),
            row(2, 10, "Failed", ["SWDEV-1", "SWDEV-1"]),
            row(3, 10, "Passed", []),
            row(4, 11, "Failed", '["PLAT-2", "SWDEV-1"]', ["Discover", "OS KVM"]),
            row(5, 11, "Blocked", []),
            row(6, 12, "Passed", ["SEC-3"]),
            row(7, 13, "Pending", ["SWDEV-1"], ["OS KVM"]),
            row(8, 10, "Failed", ["SWDEV-1"], space=203),
        ]

    def groups(self, rows=None):
        return {item["category"]: item for item in summarize_category_results(self.rows if rows is None else rows)}

    def test_distinct_cases_and_historical_outcome_overlap(self):
        result = self.groups()["Discover"]
        self.assertEqual(result["resultCount"], 7)
        self.assertEqual(result["resultCaseCount"], 3)
        self.assertEqual(result["passedResultCount"], 3)
        self.assertEqual(result["failedResultCount"], 3)
        self.assertEqual(result["passedCaseCount"], 2)
        self.assertEqual(result["failedCaseCount"], 2)
        self.assertEqual(result["bothCaseCount"], 1)
        self.assertEqual(result["missingIssueExceptionCaseCount"], 1)

    def test_issue_list_deduplicates_and_keeps_all_statuses(self):
        result = self.groups()["Discover"]
        self.assertEqual(result["issueCount"], 3)
        issues = {item["id"]: item for item in result["issues"]}
        self.assertEqual(issues["SWDEV-1"], {"id": "SWDEV-1", "resultCount": 4, "caseCount": 2,
                                            "resultIds": [1, 2, 4, 8], "caseIds": [10, 11]})
        self.assertIn("SEC-3", issues, "A link on a passed record is still recorded issue evidence")
        self.assertNotIn("BAD-999", issues, "Case title text must not become an issue reference")
        os_issues = {item["id"]: item for item in self.groups()["OS KVM"]["issues"]}
        self.assertEqual(os_issues["SWDEV-1"]["caseCount"], 2)

    def test_duplicate_rows_and_overlapping_categories_do_not_multiply_counts(self):
        before = copy.deepcopy(self.rows)
        baseline = self.groups()
        duplicate = self.groups([*self.rows, self.rows[0], {**self.rows[3], "categories": ["OS KVM", "Discover", "Discover"]}])
        self.assertEqual(duplicate, baseline)
        self.assertEqual(self.rows, before, "Summaries leave source records unchanged")

    def test_only_supplied_filtered_scope_contributes(self):
        result = self.groups([row for row in self.rows if row["status"] == "Passed"])["Discover"]
        self.assertEqual(result["passedCaseCount"], 2)
        self.assertEqual(result["failedCaseCount"], 0)
        self.assertEqual(result["bothCaseCount"], 0)
        self.assertEqual(result["issueCount"], 2)
        self.assertEqual(result["missingIssueExceptionCaseCount"], 0)
        empty = self.groups([])["Tools"]
        self.assertEqual(empty["resultCount"], 0)
        self.assertEqual(empty["passedCaseCount"], 0)
        self.assertEqual(empty["failedCaseCount"], 0)
        self.assertEqual(empty["issues"], [])

    def test_defect_input_formats_and_category_fallback(self):
        self.assertEqual(linked_issue_ids('["swdev-1", "PLAT-2", "SWDEV-1"]'), ["PLAT-2", "SWDEV-1"])
        self.assertEqual(linked_issue_ids("PLAT-2, SWDEV-1"), ["PLAT-2", "SWDEV-1"])
        self.assertEqual(linked_issue_ids(None), [])
        self.assertEqual(linked_issue_ids([{"url": "SWDEV-1"}, 3]), [])
        rows = [{"id": 1, "caseId": 5, "name": "AIM-T BIOSKVM Test", "status": "Failed", "defects": []}]
        result = self.groups(rows)["BIOS KVM"]
        self.assertEqual(result["failedCaseCount"], 1)
        self.assertEqual(result["missingIssueExceptionCaseCount"], 1)


if __name__ == "__main__":
    unittest.main()
