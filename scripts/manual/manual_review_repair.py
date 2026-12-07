
from backend.agents.review_repair import review_and_repair


def main():

    print("\nHANDOFF — AUTOMATED REVIEW AND REPAIR")

    project_path = input(
        "\nEnter the generated project path: "
    ).strip().strip('"')

    if not project_path:
        print("[ERROR] Project path is required.")
        return

    try:
        result = review_and_repair(
            project_path,
            max_rounds=2
        )

        report = result["report"]

        print("\nFinal status:", report.status)
        print("\nSummary:", report.summary)

        if report.issues:
            print("\nRemaining issues:")

            for issue in report.issues:
                print(
                    f"\n[{issue.severity}] "
                    f"{issue.file}: {issue.issue}"
                )
                print("Recommendation:", issue.recommendation)

        else:
            print("\nNo remaining review issues.")

    except Exception as exc:
        print(f"\n[ERROR] Workflow failed: {exc}")


if __name__ == "__main__":
    main()
