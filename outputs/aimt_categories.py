"""Classify AIM-T case intent from ATM step evidence and label title-only fallbacks."""

from collections import Counter
from html import unescape
import json
import re

CATEGORY_NAMES = (
    "Discover", "Enumerate", "Power control", "BIOS KVM", "OS KVM",
    "WinReKVM (Recovery)", "USB-R", "Tools",
)
REVIEW_CATEGORY = "Needs review"

TOOL_PATTERNS = {
    "AMC": r"\bamc\b|\bamd manag(?:ement|eability) console\b",
    "ADMP": r"\badmp\b|\bamd device manag(?:ement|er) portal\b",
    "SCCM": r"\b(?:sccm|amps)\b|\bconfiguration manager console\b|\bsystem cent(?:er|re) configuration manager\b",
}


def named_tools(text):
    return [name for name, pattern in TOOL_PATTERNS.items() if re.search(pattern, text)]


def step_text(value):
    text = re.sub(r"<(?:script|style)\b[^>]*>.*?</(?:script|style)>", " ", str(value or ""), flags=re.I | re.S)
    text = unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"https?://\S+|\\\\\S+", " ", text, flags=re.I)
    return re.sub(r"[\s_\u2010-\u2014-]+", " ", text.casefold()).strip()


PROVISIONING_ACTION = re.compile(
    r"\b(?:reprovision|provision|take ownership of) (?:the |a )?(?:aim t |target |client |host )?"
    r"(?:system|device|platform|machine|sut|target|client)\b|"
    r"\b(?:create|generate|apply|run|install|deploy|import|validate|verify|check)(?:d|s)? "
    r"(?:the |a |an )?(?:(?:aim t|default type|ma type|wireless|wifi|wi fi|cloud) )?(?:provision|provisioning) (?:package|profile|status)\b|"
    r"\b(?:verify|confirm|check) (?:that )?(?:the )?(?:target|device|system|sut) "
    r"(?:is|was|gets) (?:successfully )?(?:re)?provisioned\b"
)
PROVISIONING_COMMAND = re.compile(r"\baim ?t ?provisioningapp(?:\.exe)?\s+i\s+\S")
UNOWN_ACTION = re.compile(
    r"\b(?:un ?own|un ?provision|deprovision) (?:the |a )?(?:aim t |target |client )?"
    r"(?:system|device|platform|machine|sut|target|client)\b|"
    r"\b(?:click|select|invoke|run|perform|execute|choose|enable|change|set) (?:the |an? )?"
    r"(?:aim t )?(?:un ?own|un ?provision|deprovision)(?:ing)?\b|"
    r"\b(?:clear|remove|release) (?:the )?(?:(?:aim t |device )?ownership|provision(?:ed|ing) data)\b|"
    r"\b(?:reset|restore|return) (?:the )?(?:aim t|manageability|management controller) "
    r"(?:settings? )?to (?:the )?(?:factory defaults?|unowned state)\b"
)
OWNERSHIP_EXPECTATIONS = {
    "Provisioning": re.compile(
        r"\b(?:provision(?:ing)? (?:operation|configuration)|(?:re)?provisioning) "
        r"(?:(?:is|was|should be|can be|can be performed|completed?|completes?) )*success(?:ful(?:ly)?)?\b|"
        r"\b(?:provision|provisioning) package (?:is |was |should be )?(?:created|applied|installed|deployed) successfully\b"
    ),
    "Unown": re.compile(
        r"(?:^|[.!;:]\s*)(?:the )?(?:aim t |target )?(?:device|system|target|sut|platform) "
        r"(?:is|was|becomes?|gets?|should (?:be|become)|returns? to) "
        r"(?:successfully )?(?:unowned|unprovisioned|deprovisioned)(?: state)?\b|"
        r"\b(?:provision(?:ed|ing) data|ownership) (?:is |was |should be )?(?:cleared|removed|released)\b|"
        r"\b(?:unown|unprovision|deprovision)(?:ing)? (?:is |was |completed )?success(?:ful(?:ly)?)?\b"
    ),
}


def review_steps(steps, source):
    """Retain only matching step positions and tool names, never raw ATM instructions."""
    evidence, tools, provisioning, unown = {}, {}, [], []
    ordered = sorted(steps, key=lambda step: step.get("StepOrder") or 0)
    for number, step in enumerate(ordered, 1):
        action = step_text(" ".join(str(step.get(field) or "") for field in ("Name", "StepName", "Description")))
        expected = step_text(step.get("Expectation") or step.get("Expected"))
        # Common applicability and provisioning instructions list possible features.
        # An explicit check in the expectation still counts in a setup step.
        setup = re.search(r"before the test.{0,35}confirm with project lead|prerequisite|environment and applicability", action)
        text = expected if setup else action + " " + expected
        # A setup step may actually run the installer; a package setting used
        # later by a KVM check or a prerequisite state alone is not a test of it.
        if (PROVISIONING_ACTION.search(text) or PROVISIONING_COMMAND.search(action)
                or OWNERSHIP_EXPECTATIONS["Provisioning"].search(expected)):
            provisioning.append(number)
        name = step_text(step.get("StepName") or step.get("Name"))
        if (UNOWN_ACTION.search(text) or OWNERSHIP_EXPECTATIONS["Unown"].search(expected)
                or re.fullmatch(r"(?:aim t )?(?:un ?own|un ?provision|deprovision)(?: test)?", name or action)):
            unown.append(number)
        text = re.sub(r"(?:similar (?:as|to)|rather than|unlike) (?:standard )?(?:bios|os)\s*kvm\b", " ", text)
        hits = []
        if re.search(r"\b(?:re)?discover(?:ed|y|ing|info|able|s)?\b", text):
            hits.append("Discover")
        if re.search(r"\benumerat(?:e|es|ed|ing|ion)\b|\benum(?:instances|instance|erate)?\b|\binventor(?:y|ies)\b|\b(?:list|display) (?:all|one|single) (?:instance|profile|device)|\b(?:instance|profile)s? (?:list|show)\b", text):
            hits.append("Enumerate")
        power_action = re.search(r"\bpower\s*(?:control|cycle|status|state|on|off|reset|schedul\w*)\b|\bpower\s+[0-9]+\b|\b(?:remote|remotely|dash|force) (?:shutdown|reboot|restart|wake)\b|\b(?:wake|shutdown|reboot) schedul\w*\b", text)
        power_check = re.search(r"\b(?:s[0o]i3|s3|s4|s5|z\d+|reboot) (?:enter|entry|exit|resume|wake|cycles?)\b|\bmpm\b.{0,30}\bboot\b.{0,25}\b(?:s[345]|dc mode)\b|\bshutdown by long power button", text)
        if power_action or power_check:
            hits.append("Power control")
        viewer = re.search(r"\b(?:kvm|vnc|viewer)\b", text)
        # Avoid using the 'os kvm' substring of 'bios kvm', and distinguish
        # an inventory of KVM-redirection instances from a viewer session.
        if re.search(r"\b(?:bios\s*kvm|sta(?:rt|r)kvm)\b|\b(?:enter|view|display|show)\w* (?:the )?bios (?:page|screen|menu)", text) and (viewer or "kvm" in text):
            hits.append("BIOS KVM")
        if re.search(r"\b(?:os\s*kvm|sta(?:rt|r)oskvm)\b", text) or (viewer and re.search(r"\b(?:os|windows) (?:desktop|lock screen|screen (?:on|in) (?:the )?viewer)\b|\b(?:with|launch in|launch with|in) (?:dwb|amf)(?: mode)?\b", text)):
            hits.append("OS KVM")
        if re.search(r"\b(?:win\s*re\s*kvm|recovery kvm)\b", text) or (viewer and re.search(r"\bwin\s*re\b|\b(?:windows recovery|recovery (?:mode|screen|page|environment)|safe (?:mode|boot))\b", text)):
            hits.append("WinReKVM (Recovery)")
        if re.search(r"\b(?:bios|os|start|stop)?usb\s*r\b|\busb\s*redirect\w*\b|\b(?:start|stop)usbredirection\b", text):
            hits.append("USB-R")
        for tool in named_tools(text):
            pattern = TOOL_PATTERNS[tool]
            action_words = r"\b(?:open|launch|start|run|use|using|via|through|from|log\s*in(?:to)?|verify|check|select|click|install|connect|host|console|portal)\b"
            if re.search(action_words + r".{0,70}(?:" + pattern + r")|(?:" + pattern + r").{0,50}" + action_words, text):
                tools.setdefault(tool, []).append(number)
                if "Tools" not in hits:
                    hits.append("Tools")
        for category in hits:
            evidence.setdefault(category, []).append(number)
    review = {"source": source, "stepCount": len(steps), "matches": evidence, "tools": tools,
              "provisioningSteps": provisioning, "unownSteps": unown}
    if source == "result":
        review["outcomes"] = [step.get("Status") or "Unknown" for step in ordered]
        review["stepIssues"] = {str(i): linked_issue_ids(step["Defects"])
                                for i, step in enumerate(ordered, 1) if step.get("Defects")}
    return review


def classify_case(row):
    review = row.get("stepReview") or {}
    matches = review.get("matches", {})
    categories = [name for name in CATEGORY_NAMES if matches.get(name)]
    inferred = classify_title(row)
    if categories:
        details = "; ".join(name + " " + ", ".join(map(str, matches[name])) for name in categories)
        title_only = [name for name in inferred["categories"] if name in CATEGORY_NAMES and name not in categories]
        basis = f"ATM {review['source']} steps ({review['stepCount']} inspected). Matching steps: {details}."
        if title_only:
            basis += " Title only: " + ", ".join(title_only) + "."
        return {"categories": [c for c in CATEGORY_NAMES if c in categories or c in title_only], "categoryBasis": basis}
    if review:
        inferred["categoryBasis"] = f"ATM {review['source']} steps ({review['stepCount']} inspected) contain no specific category check. " + inferred["categoryBasis"]
    return inferred


def _title(row):
    return str(row.get("name") or row.get("Name") or "").strip()


def classify_title(row):
    title = _title(row)
    text = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
    if not text:
        return {"categories": [REVIEW_CATEGORY], "categoryBasis": "No case title is available for classification."}

    # These are separate features, even when a title mentions OS, BIOS, power,
    # or KVM as the environment in which the operation is performed.
    outside = (
        (r"\b(?:disk\s*wipe|diskwipe|remote disk wipe)\b", "Remote disk wipe"),
        (r"\b(?:tcr|text redirection|text direction)\b", "Text redirection"),
        (r"\b(?:bios update|(?<!uefi )firmware|capsule|bios flashing)\b", "Firmware/BIOS update"),
        (r"\bams (?:installation|uninstallation|service auto start)\b", "AMS service lifecycle"),
    )
    tools = named_tools(text)
    for pattern, feature in outside:
        if re.search(pattern, text):
            if tools:
                return {"categories": ["Tools"], "categoryBasis": "Title identifies " + ", ".join(tools) + "."}
            return {"categories": [REVIEW_CATEGORY],
                    "categoryBasis": feature + " is outside the eight requested categories; incidental environment words do not establish KVM coverage."}

    found = {"Tools": "title identifies " + ", ".join(tools)} if tools else {}
    if re.search(r"\bdiscover(?:y|info|ed|ing)?\b", text):
        found["Discover"] = "title explicitly identifies discovery"

    inventory = bool(re.search(r"\b(?:enumerat(?:e|es|ed|ing|ion)|inventory)\b|\b(?:list|display) (?:all|one|single)\b|\bbattery info\b", text))
    if inventory:
        found["Enumerate"] = "title checks enumeration, inventory, or listed/displayed management instances"

    scheduler = bool(re.search(r"\b(?:power|wake(?:up)?|shutdown|reboot) schedul\w*\b|\bschedul\w* .*\b(?:power|wake|wakeup|shutdown|reboot)\b|\brtc (?:alarm|wake)\b", text))
    if scheduler:
        found["Power control"] = "title explicitly tests scheduled power/wake operations"

    recovery = bool(re.search(r"\bwin\s*re(?:\s*kvm)?\b|\bwinrekvm\b|\brecovery (?:screen|kvm)\b|\bsafe (?:mode|boot)\b|\bwindows recovery\b", text))
    if recovery:
        found["WinReKVM (Recovery)"] = "title explicitly identifies Windows recovery or safe-mode KVM"
    if re.search(r"\busbr\b|\busb (?:redirection|redirect)\b", text):
        found["USB-R"] = "title explicitly identifies USB redirection"

    # Inventory of a KVM-redirection instance is enumeration, not a KVM launch.
    if not inventory:
        kvm_context = bool(re.search(r"kvm|\bvnc\b|\bamf\b|\bsprite border\b", text))
        transition = bool(kvm_context and re.search(r"\bbios (?:to )?os\b|\bbios mode (?:normal )?os mode\b", text))
        bios = bool(re.search(r"\bbioskvm\b|\bbios kvm\b|\b(?:startkvm|starkvm)\b", text)
                    or (kvm_context and re.search(r"\bbios\b|\bbda\b", text)))
        os_kvm = bool(re.search(r"\boskvm\b|\bos kvm\b|\b(?:startoskvm|staroskvm)\b", text)
                      or (kvm_context and re.search(r"\bos (?:mode|screen|by f1)\b|\b(?:dwb|amf)\b|\block\s*screen\b|\blocked\b|\blogging off\b|\b(?:no s0i3|enter sleep|enter s0i3)\b", text)))
        if bios or transition:
            found["BIOS KVM"] = "title identifies BIOS KVM/VNC or a BIOS-to-OS KVM transition"
        if os_kvm or transition:
            found["OS KVM"] = "title identifies OS KVM/VNC, AMF/DWB display transport, or a BIOS-to-OS KVM transition"

    # A sleep/shutdown used to enter a KVM scenario is not a separate power test.
    if (not inventory and not scheduler and not recovery and not re.search(r"kvm|\bvnc\b|\bamf\b", text)
            and not any(c in found for c in ("BIOS KVM", "OS KVM", "USB-R"))):
        if re.search(r"\bpower (?:control|state|status|on|off|shutdown|sleep|hibernate|cycle|supported|available|reset)\b|\b(?:shutdown|reboot(?:er)?|warmboot|resume|wakeup|wakes?|powerbutton|cycling)\b|\b(?:s0i3|soi3|s3|s4|s5|z\s*state|z\d+)\b.*\b(?:entry|cycle|boot|enabled)\b|\bmpm\b.*\b(?:boot|idle|low power)\b|\b(?:boot|entry)\b.*\bx86\b", text):
            found["Power control"] = "title tests power-state control, wake/resume, or power-transition stability"

    categories = [category for category in CATEGORY_NAMES if category in found]
    if categories:
        return {"categories": categories,
                "categoryBasis": "Title-based classification: " + "; ".join(found[c] for c in categories) + "."}
    return {"categories": [REVIEW_CATEGORY],
            "categoryBasis": "The title does not establish one of the eight requested functions. No category assigned."}


def annotate_row(row):
    """Return a copy with derived categories; keep the source row unchanged."""
    return {**row, **classify_case(row)}


FAILURE_STATUSES = {"Failed", "Defect"}
VERDICT_ORDER = (("Failed", "FAIL"), ("Defect", "FAIL"), ("Passed", "PASS"), ("Blocked", "BLOCKED"),
                 ("Pending", "PENDING"), ("Not Started", "NOT STARTED"), ("Cancelled", "CANCELLED"),
                 ("NotApplicable", "N/A"))


def step_observations(review, positions):
    outcomes = review.get("outcomes", []) if review.get("source") == "result" else []
    for position in dict.fromkeys(positions):
        if 1 <= position <= len(outcomes) and outcomes[position - 1] not in ("Unknown", "", None):
            yield position, outcomes[position - 1], review.get("stepIssues", {}).get(str(position), [])


def category_observations(row, category):
    review = row.get("stepReview") or {}
    observations = list(step_observations(review, review.get("matches", {}).get(category, [])))
    yield from observations
    if not observations and row["categories"] == [category]:
        yield None, row.get("status"), linked_issue_ids(row.get("defects"))


def failure_scenarios(row, position, issues):
    """Associate each ticket with its verified condition, or the recorded failing step."""
    review = row.get("stepReview") or {}
    default_label = _title(row) or f"Case {row['caseId']}"
    if position is not None:
        default_label = review.get("stepScenarios", {}).get(str(position)) or f"{default_label}, step {position}"
    if not issues:
        yield default_label, ()
        return
    by_label = {}
    for issue in sorted(set(issues)):
        label = review.get("issueScenarios", {}).get(issue) or default_label
        by_label.setdefault(label, []).append(issue)
    for label, keys in by_label.items():
        yield label, tuple(keys)


def category_outcome(name, counts, failures):
    passed = counts["Passed"]
    failed = sum(counts[status] for status in FAILURE_STATUSES)
    verdict = ("MIXED" if passed and failed else
               next((label for status, label in VERDICT_ORDER if counts[status]), "NO RESULT"))
    scenarios = [{"label": label, "issues": list(keys), "failedChecks": total}
                 for (label, keys), total in sorted(failures.items())]
    return {"category": name, "verdict": verdict, "passedChecks": passed, "failedChecks": failed,
            "failureScenarios": scenarios, "failureIssues": sorted({key for _, keys in failures for key in keys})}


def ownership_outcome(rows, category, position_field, action_pattern):
    """Use recorded execution-step outcomes; older snapshots retained only selected step headings."""
    counts, failures = Counter(), Counter()
    matching_cases, observed_cases = set(), set()
    incomplete = False
    for row in rows:
        review = row.get("stepReview") or {}
        # The earlier provisioning-only classifier combined provisioning and
        # unprovisioning. Its positions cannot distinguish the two operations.
        positions = review.get(position_field) if "unownSteps" in review else None
        if positions is None:
            positions = [int(pos) for pos, label in review.get("stepScenarios", {}).items()
                         if pos.isdecimal() and action_pattern.search(step_text(label))]
            incomplete = True
        if review.get("source") != "result" or not review.get("stepCount"):
            incomplete = True
        if positions:
            matching_cases.add(row["caseId"])
        for position, status, issues in step_observations(review, positions):
            observed_cases.add(row["caseId"])
            counts[status] += 1
            if status in FAILURE_STATUSES:
                failures.update(failure_scenarios(row, position, issues))
    outcome = category_outcome(category, counts, failures)
    if incomplete and not counts:
        outcome["verdict"] = "NOT ASSESSED"
    outcome["partialAssessment"] = incomplete
    outcome["plannedCaseCount"] = len(matching_cases - observed_cases)
    return outcome


def overview_provisioning(rows):
    return ownership_outcome(rows, "Provisioning", "provisioningSteps", PROVISIONING_ACTION)


def overview_unown(rows):
    return ownership_outcome(rows, "Unown", "unownSteps", UNOWN_ACTION)


def category_coverage(rows, *, include_ownership=False):
    """Summarize category evidence and outcomes within one space/project/release."""
    backed = {name: set() for name in CATEGORY_NAMES}
    inferred = {name: set() for name in CATEGORY_NAMES}
    statuses = {name: Counter() for name in CATEGORY_NAMES}
    failures = {name: Counter() for name in CATEGORY_NAMES}
    cases, tools, seen_runs = set(), set(), set()
    for row in rows:
        run = (row.get("spaceId") or 9, row.get("id", id(row)))
        if run in seen_runs:
            continue
        seen_runs.add(run)
        case = row["caseId"]
        cases.add(case)
        review = row.get("stepReview") or {}
        for name in dict.fromkeys(row["categories"]):
            if name not in backed:
                continue
            (backed if review.get("matches", {}).get(name) else inferred)[name].add(case)
            for position, status, issues in category_observations(row, name):
                statuses[name][status] += 1
                if status in FAILURE_STATUSES:
                    failures[name].update(failure_scenarios(row, position, issues))
            if name == "Tools":
                tools.update(review.get("tools") or named_tools(step_text(_title(row))))
    assigned = set().union(*backed.values(), *inferred.values())
    if include_ownership:
        for row in rows:
            review = row.get("stepReview") or {}
            if review.get("provisioningSteps") or review.get("unownSteps"):
                assigned.add(row["caseId"])
    coverage = []
    for name in CATEGORY_NAMES:
        coverage.append({**category_outcome(name, statuses[name], failures[name]), "stepCases": len(backed[name]),
                         "titleOnlyCases": len(inferred[name] - backed[name])})
    return {"categoryCoverage": coverage, "coverageTools": sorted(tools), "uncategorizedCases": len(cases - assigned)}


def linked_issue_ids(value):
    """Return only distinct ticket keys actually present in recorded defects."""
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (ValueError, TypeError):
            decoded = value
        value = decoded
    values = value if isinstance(value, (list, tuple)) else [value]
    keys = set()
    for item in values:
        if isinstance(item, str):
            keys.update(match.upper() for match in re.findall(r"\b[A-Z][A-Z0-9]+-\d+\b", item, re.I))
    return sorted(keys)


def summarize_category_results(results):
    """Summarize the supplied execution scope, including historical outcomes.

    Case IDs are global catalogue identities, even when they occur in both
    spaces. Passed and failed case sets may overlap across configurations,
    plans, or history; neither count is a latest-result disposition. Issue
    references come from every supplied status and imply no current Jira state.
    """
    category_names = (*CATEGORY_NAMES, REVIEW_CATEGORY)
    grouped = {name: {} for name in category_names}
    for index, row in enumerate(results):
        supplied = row.get("categories")
        categories = [name for name in category_names if isinstance(supplied, list) and name in supplied]
        if not categories:
            categories = classify_case(row)["categories"]
        # Duplicate rows in the supplied scope must not multiply executions.
        identity = (row.get("spaceId") or 9, row.get("id", ("missing", index)))
        for name in categories:
            grouped[name].setdefault(identity, row)

    summaries = []
    for category, indexed_rows in grouped.items():
        rows = list(indexed_rows.values())
        passed = {row.get("caseId") for row in rows if row.get("status") == "Passed"}
        failed = {row.get("caseId") for row in rows if row.get("status") == "Failed"}
        issues = {}
        missing = set()
        for row in rows:
            keys = linked_issue_ids(row.get("defects"))
            if row.get("status") in {"Failed", "Blocked", "Defect"} and not keys:
                missing.add(row.get("caseId"))
            for key in keys:
                issue = issues.setdefault(key, {"results": set(), "caseIds": set(), "resultIds": set()})
                issue["results"].add((row.get("spaceId") or 9, row.get("id")))
                issue["resultIds"].add(row.get("id"))
                issue["caseIds"].add(row.get("caseId"))
        summaries.append({
            "category": category, "resultCount": len(rows),
            "resultCaseCount": len({row.get("caseId") for row in rows}),
            "passedCaseCount": len(passed), "failedCaseCount": len(failed),
            "bothCaseCount": len(passed & failed),
            "passedResultCount": sum(row.get("status") == "Passed" for row in rows),
            "failedResultCount": sum(row.get("status") == "Failed" for row in rows),
            "issues": [{"id": key, "resultCount": len(value["results"]),
                        "caseCount": len(value["caseIds"]),
                        "resultIds": sorted(value["resultIds"], key=str),
                        "caseIds": sorted(value["caseIds"], key=str)}
                       for key, value in sorted(issues.items())],
            "issueCount": len(issues), "missingIssueExceptionCaseCount": len(missing),
        })
    return summaries
