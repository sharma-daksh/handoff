
from backend.agents.planner import create_plan
from backend.agents.architect import design_architecture


def main():
    print("\nDescribe the software you want HANDOFF to build.")
    print("Press ENTER on an empty line when finished.\n")

    lines = []

    while True:
        line = input()

        if not line.strip():
            break

        lines.append(line)

    requirement = "\n".join(lines)

    if not requirement:
        print("[ERROR] No requirements provided.")
        return

    try:
        # Stage 1: Planning
        plan = create_plan(requirement)

        print("\n[HANDOFF] Development plan generated.")

        # Stage 2: Architecture
        architecture = design_architecture(plan)

        print("\n" + "=" * 55)
        print("HANDOFF — SOFTWARE ARCHITECTURE")
        print("=" * 55)

        print(architecture.model_dump_json(indent=2))

    except Exception as exc:
        print(f"\n[ERROR] {exc}")


if __name__ == "__main__":
    main()
