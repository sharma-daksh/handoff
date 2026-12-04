
from backend.agents.pipeline import run_pipeline


def main():
    print("\n" + "=" * 55)
    print("HANDOFF — AUTONOMOUS SOFTWARE ENGINEERING")
    print("=" * 55)

    print("\nDescribe the software you want HANDOFF to build.")
    print("Press ENTER on an empty line when finished.\n")

    lines = []

    while True:
        line = input()

        if not line.strip():
            break

        lines.append(line)

    requirement = "\n".join(lines)

    if not requirement.strip():
        print("[ERROR] No requirements provided.")
        return

    result = run_pipeline(
        requirement,
        max_repair_rounds=2
    )

    print("\nFinal HANDOFF status:", result["status"])

    if result.get("project_path"):
        print("Project:", result["project_path"])

    if result.get("archive_path"):
        print("Download package:", result["archive_path"])

    if result.get("resume_available"):
        print("\nGeneration can be resumed using:")
        print("python .\\test_resume_developer.py")


if __name__ == "__main__":
    main()
