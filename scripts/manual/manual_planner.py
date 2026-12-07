from backend.agents.planner import create_plan


def main():
    print("\nDescribe the software you want HANDOFF to build.")
    print("Enter your complete requirements.")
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
        plan = create_plan(requirement)

        print("\n" + "=" * 55)
        print("HANDOFF — DEVELOPMENT PLAN")
        print("=" * 55)

        print(plan.model_dump_json(indent=2))

    except Exception as exc:
        print(f"\n[ERROR] {exc}")


if __name__ == "__main__":
    main()