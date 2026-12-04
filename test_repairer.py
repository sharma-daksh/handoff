
from pathlib import Path

from backend.agents.reviewer import review_project
from backend.agents.repairer import repair_project


if __name__ == "__main__":

    project_path = input(
        "Enter the generated project path: "
    ).strip().strip('"')

    # Create a backup before testing repairs
    main_file = Path(project_path) / "app" / "main.py"
    backup_file = main_file.with_suffix(".py.backup")

    backup_file.write_text(
        main_file.read_text(encoding="utf-8"),
        encoding="utf-8"
    )

    print("\n[TEST] Backup created:", backup_file)

    print("\n========== INITIAL REVIEW ==========")

    report = review_project(project_path)

    # Only test the main.py repair
    report.issues = [
        issue for issue in report.issues
        if issue.file.replace("\\", "/") == "app/main.py"
    ]

    print("\n========== SINGLE FILE REPAIR ==========")

    result = repair_project(project_path, report)

    print("\n========== TEST RESULT ==========")
    print(result)
