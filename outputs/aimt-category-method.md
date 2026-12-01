# AIM-T category coverage

The dashboard classifies Discover, Enumerate, Power control, BIOS KVM, OS KVM, WinReKVM (Recovery), USB-R and Tools. Tools includes AMC, ADMP and SCCM, including the AMPS integration. Scheduled power operations belong to Power control.

## Evidence

The step analysis reads each ATM step's name, action, and expected outcome. It matches function names, commands, and outcome descriptions and records the matching one-based step positions for each category. It evaluates checks in setup expectations while discounting generic prerequisites. A case can exercise more than one function. Explicit case-title labels are retained separately when the steps do not substantiate them.

In the 26 November 2026 result snapshot, the review covered 570 distinct catalogue cases and all 573 catalogue version entries. Including exact revisions referenced by execution results, the review inspected 1,207 steps across 657 definition revisions. For 240 results with no recorded revision number, it inspected a further 1,125 steps from the individual ATM result records. These counts include repeated instructions across revisions and runs.

The analysis JSON records the source, number of steps inspected, matching positions for each category, and identified management tools in each row's `stepReview`. Definition evidence can be located by case ID, version, and revision. Result evidence can be located by result ID. The dashboard retains the category evidence and step references. ATM holds the full instructions.

The project summary also tracks Provisioning and Unown. It reads the actions and expected outcomes for each step, including provisioning-package creation or installation, taking ownership, explicit unprovisioning, and clearing provisioned data. A prerequisite that merely calls for an already-provisioned system does not establish a check. Each function uses the outcomes and tickets from its matching execution steps. A matching case definition without a recorded step outcome provides planned coverage. The case links below the summary identify matching versions, revisions, and step positions across the catalogue.

## Reading a release row

Each category shows an outcome across recorded runs in that space, project and release. MIXED means that some checks passed and others failed. PASS means at least one check passed with no recorded failures. FAIL means a failure was recorded with no passing checks. Failed and Defect both count as failures. Each matching result step counts once per run and category. A retry is a separate run. Skipped and pending checks are excluded from the pass and fail counts.

Tickets appear under the conditions reported for their own failed checks. The dashboard uses reviewed Jira conditions from `aimt-issue-scenarios.json` where available, followed by the recorded ATM step heading or the case name and step number as a fallback. Several tickets can describe the same failed check. The category total counts that check once.

When a case has exactly one assigned category and its matching steps have no recorded outcome, the case result supplies the outcome and any failure tickets. Multi-category runs require matching step outcomes to attribute a verdict. When only other statuses are available, the table shows BLOCKED, PENDING, NOT STARTED, CANCELLED or N/A in that order of precedence. NO RESULT means the snapshot has no attributable outcome. The analysis retains the step-backed and title-only case counts. Refresh reads current definitions and result steps and rebuilds the evidence together with the snapshot.
