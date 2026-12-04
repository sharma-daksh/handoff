from backend.agents.reviewer import review_project


if __name__ == "__main__":
    project_path = input(
        "Enter the generated project path: "
    ).strip().strip('"')

    report = review_project(project_path)

    print("\n" + "=" * 55)
    print("HANDOFF — CODE REVIEW REPORT")
    print("=" * 55)

    print(f"\nStatus: {report.status}")
    print(f"\nSummary: {report.summary}")

    if not report.issues:
        print("\nNo issues found.")

    for index, issue in enumerate(report.issues, start=1):
        print(f"\n{index}. [{issue.severity}]")
        print(f"File: {issue.file}")
        print(f"Issue: {issue.issue}")
        print(f"Fix: {issue.recommendation}")

    print("\n" + "=" * 55)