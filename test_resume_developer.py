from pathlib import Path
from backend.agents.developer import resume_project


def main():
    print("\nHANDOFF — RESUME PROJECT GENERATION\n")

    project_path = input(
        "Enter the existing project directory: "
    ).strip().strip('"')

    if not project_path:
        print("[ERROR] Project path is required.")
        return

    try:
        project_dir, files = resume_project(
            project_path,
            max_attempts=2
        )

        print("\n" + "=" * 55)
        print("HANDOFF — PROJECT GENERATION COMPLETE")
        print("=" * 55)

        print(f"\nProject location: {project_dir}")
        print("\nGenerated files:")

        for file in files:
            print(f"  - {file}")

    except Exception as exc:
        print(f"\n[ERROR] Resume failed: {exc}")


if __name__ == "__main__":
    main()