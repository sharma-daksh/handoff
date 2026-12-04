
from pathlib import Path

from backend.agents.reviewer import (
    review_project,
    ReviewIssue,
    ReviewReport,
)
from backend.agents.repairer import repair_project
from backend.agents.validator import validate_project
from backend.agents.tester import run_project_tests


def run_checks(root: Path):
    """Run AI review, static validation and project tests."""

    review = review_project(str(root))
    validation = validate_project(str(root))
    test_report = run_project_tests(str(root))

    combined_issues = []
    seen = set()

    def add_issue(issue):
        key = (issue.file, issue.issue)

        if key not in seen:
            combined_issues.append(issue)
            seen.add(key)

    # AI Reviewer findings.
    for issue in review.issues:
        add_issue(issue)

    # Static Validator findings.
    for item in validation["issues"]:
        add_issue(
            ReviewIssue(
                severity=item["severity"],
                file=item["file"],
                issue=item["issue"],
                recommendation=item["recommendation"],
            )
        )

    # Tester failures become Repairer findings.
    for result in test_report.results:
        if result.status != "FAILED":
            continue

        add_issue(
            ReviewIssue(
                severity="CRITICAL",
                file=result.file or "project",
                issue=f"Test failed: {result.name}. {result.details}",
                recommendation=(
                    "Investigate the failing check and correct the "
                    "underlying implementation. Rerun the project tests."
                ),
            )
        )

    # A failed report without individual failure details must
    # still prevent approval.
    if test_report.status.upper() != "PASSED" and not any(
        result.status == "FAILED"
        for result in test_report.results
    ):
        add_issue(
            ReviewIssue(
                severity="CRITICAL",
                file="project",
                issue="Project test report did not pass.",
                recommendation="Investigate the Tester report and resolve the failure.",
            )
        )

    approved = (
        review.status.upper() == "APPROVED"
        and validation["status"] == "PASSED"
        and test_report.status.upper() == "PASSED"
        and not combined_issues
    )

    report = ReviewReport(
        status="APPROVED" if approved else "REJECTED",
        summary=(
            "AI review, static validation and project tests passed."
            if approved
            else (
                f"AI review: {review.status}. "
                f"Validation: {validation['status']}. "
                f"Tests: {test_report.status}. "
                f"Total issues: {len(combined_issues)}."
            )
        ),
        issues=combined_issues,
    )

    return report, validation, test_report


def review_and_repair(
    project_path: str,
    max_rounds: int = 2
) -> dict:
    """
    Review, validate, test and repair a project.

    All three quality checks must pass before approval.
    Repair attempts are bounded by max_rounds.
    """

    root = Path(project_path).resolve()

    if not root.is_dir():
        raise FileNotFoundError(f"Project not found: {root}")

    if max_rounds < 0:
        raise ValueError("max_rounds cannot be negative.")

    repair_history = []

    print("\n[HANDOFF] Starting complete quality workflow...")

    report, validation, test_report = run_checks(root)

    for round_number in range(1, max_rounds + 1):

        if report.status.upper() == "APPROVED":
            print("\n[HANDOFF] All quality checks passed.")
            break

        if not report.issues:
            print("\n[HANDOFF] No repairable issues were reported.")
            break

        print(
            f"\n[HANDOFF] Repair round {round_number}/{max_rounds}"
        )

        repair_result = repair_project(str(root), report)

        repaired_files = repair_result.get("repaired_files", [])
        failed_files = repair_result.get("failed_files", [])

        repair_history.append({
            "round": round_number,
            "issues_before": len(report.issues),
            "repaired_files": repaired_files,
            "failed_files": failed_files,
        })

        if not repaired_files:
            print("[HANDOFF] No files were repaired. Stopping.")
            break

        # Run all three checks again after every repair.
        report, validation, test_report = run_checks(root)

    approved = report.status.upper() == "APPROVED"

    print("\n" + "=" * 50)
    print("HANDOFF - QUALITY WORKFLOW SUMMARY")
    print("=" * 50)
    print(f"AI + static + test approval: {approved}")
    print(f"Validation: {validation['status']}")
    print(f"Tests: {test_report.status}")
    print(f"Tests passed: {test_report.passed}")
    print(f"Tests failed: {test_report.failed}")
    print(f"Tests skipped: {test_report.skipped}")
    print(f"Unverified Planner criteria: {len(test_report.unverified_criteria)}")
    print(f"Repair rounds: {len(repair_history)}")
    print(f"Remaining issues: {len(report.issues)}")

    return {
        "success": approved,
        "project_path": str(root),
        "report": report,
        "validation": validation,
        "test_report": test_report,
        "repair_history": repair_history,
        "rounds_used": len(repair_history),
    }
