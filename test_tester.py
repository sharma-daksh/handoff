from backend.agents.tester import run_project_tests


def main():
    project_path = input(
        "Enter generated project path: "
    ).strip().strip('"')

    if not project_path:
        print("[ERROR] Project path is required.")
        return

    try:
        report = run_project_tests(project_path)

        if report.failed:
            print("\n[HANDOFF] Some tests failed.")
        else:
            print("\n[HANDOFF] All executed checks passed.")

    except Exception as exc:
        print(f"\n[ERROR] Tester failed: {exc}")


if __name__ == "__main__":
    main()