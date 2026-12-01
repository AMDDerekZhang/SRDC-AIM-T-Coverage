"""Release-level execution summaries shared by Overall Coverage and AI chat."""

from collections import Counter, defaultdict

from aimt_categories import category_coverage, linked_issue_ids, overview_provisioning, overview_unown


def release_group_key(row):
    return (row.get("spaceId") or 9, row.get("project") or "Unspecified", row.get("release") or "Unspecified")


def release_groups(results, *, include_provisioning=False):
    """Group category-annotated executions by their actual ATM space, project and release."""
    by_release = defaultdict(list)
    for row in results:
        by_release[release_group_key(row)].append(row)
    return [
        {"groupId": group_id, "spaceId": space, "project": project, "release": release,
         "resultCount": len(rows), "statuses": dict(Counter(row.get("status") or "Unknown" for row in rows)),
         **category_coverage(rows, include_ownership=include_provisioning),
         **({"overviewProvisioning": overview_provisioning(rows), "overviewUnown": overview_unown(rows)}
            if include_provisioning else {})}
        for group_id, ((space, project, release), rows) in enumerate(sorted(by_release.items()), 1)
    ]


def plan_url(row):
    return "https://atm/atm/#/Spaces/%s/CoverageMapTestPlan/browse/(list:folder//detail:testPlan%%7C%s%%7CManual)" % (row.get("spaceId") or 9, row["planId"])


def release_breakdown(groups, results):
    """Attach ATM plans and Jira keys from the executions in each selected group."""
    if not groups:
        return []
    plans_by_group = {release_group_key(group): {} for group in groups}
    issues_by_group = defaultdict(set)
    for row in results:
        scope = release_group_key(row)
        plans = plans_by_group.get(scope)
        if plans is None:
            continue
        issues_by_group[scope].update(linked_issue_ids(row.get("defects")))
        plan_id = row.get("planId")
        if type(plan_id) is not int or plan_id <= 0:
            continue
        name = row.get("planName") or ""
        if plan_id not in plans or (name and not plans[plan_id]["name"]):
            plans[plan_id] = {"id": plan_id, "name": name, "url": plan_url(row)}
    breakdown = []
    for group in groups:
        scope = release_group_key(group)
        plans = plans_by_group[scope]
        breakdown.append({**group, "plans": [plans[plan_id] for plan_id in sorted(plans)],
                          "issues": sorted(issues_by_group[scope])})
    return breakdown
