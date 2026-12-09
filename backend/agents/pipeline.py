
import json
import zipfile

from pathlib import Path

from backend.agents.planner import create_plan
from backend.agents.architect import design_architecture
from backend.agents.developer import generate_project, resume_project
from backend.agents.review_repair import review_and_repair
from backend.agents.requirement_guard import check_requirement


def serialize_report(report):
    if hasattr(report, "model_dump"):
        return report.model_dump(mode="json")
    return report


def find_saved_project(output_root: Path, project_name: str):
    """Find a partially generated project after a Developer failure."""

    for candidate in sorted(
        output_root.iterdir(),
        key=lambda path: path.stat().st_mtime,
        reverse=True
    ):
        state_file = candidate / "handoff_state.json"

        if not candidate.is_dir() or not state_file.is_file():
            continue

        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))

            if (
                state.get("project_name") == project_name
                and state.get("status") == "failed"
            ):
                return candidate

        except (OSError, json.JSONDecodeError):
            continue

    return None


def create_delivery_archive(project_dir: Path) -> Path:
    """Package the finished project without secrets or local runtime data."""

    archive_path = project_dir.parent / f"{project_dir.name}.zip"

    excluded_parts = {
        ".venv",
        "venv",
        "__pycache__",
        ".git",
        "node_modules",
        ".handoff_rejected"
    }

    excluded_names = {
        ".env",
        "handoff_state.json",
        "handoff_state.json.tmp"
    }

    with zipfile.ZipFile(
        archive_path,
        "w",
        compression=zipfile.ZIP_DEFLATED
    ) as archive:

        for file_path in project_dir.rglob("*"):

            if not file_path.is_file():
                continue

            relative = file_path.relative_to(project_dir)

            if any(part in excluded_parts for part in relative.parts):
                continue

            if file_path.name in excluded_names:
                continue

            if file_path.suffix in {".pyc", ".db", ".sqlite", ".sqlite3"}:
                continue

            archive.write(
                file_path,
                arcname=str(Path(project_dir.name) / relative)
            )

    return archive_path



def run_pipeline(
    requirement: str,
    output_root: str = "generated_projects",
    max_repair_rounds: int = 2,
    progress_callback=None
) -> dict:
    """
    Run the complete HANDOFF software engineering pipeline.

    Planner -> Architect -> Developer -> Reviewer/Repairer
    -> Tester -> Delivery
    """

    def notify(stage: str, message: str):
        """Send progress to an optional frontend callback."""

        if progress_callback is not None:
            try:
                progress_callback(stage, message)
            except Exception as exc:
                print(f"[HANDOFF] Progress notification failed: {exc}")

    if not requirement or not requirement.strip():
        raise ValueError("Software requirements cannot be empty.")

    if max_repair_rounds < 0:
        raise ValueError("max_repair_rounds cannot be negative.")

    check = check_requirement(requirement)

    if check["verdict"] == "rejected":
        raise ValueError(
            "Requirement not accepted: " + " ".join(check["problems"])
        )

    for warning in check["warnings"]:
        print(f"[HANDOFF] Requirement warning: {warning}")

    root = Path(output_root).resolve()
    root.mkdir(parents=True, exist_ok=True)

    project_dir = None

    try:
        # Stage 1: Planning
        print("\n========== PLANNER ==========")
        notify("planning", "Understanding requirements and creating development plan.")

        plan = create_plan(requirement)

        print(f"[HANDOFF] Plan created: {len(plan.tasks)} tasks.")

        # Stage 2: Architecture
        print("\n========== ARCHITECT ==========")
        notify("architecting", "Designing project architecture and modules.")

        architecture = design_architecture(plan)

        print(
            "[HANDOFF] Architecture created: "
            f"{len(architecture.file_structure)} modules."
        )

        # Stage 3: Development
        print("\n========== DEVELOPER ==========")
        notify("building", "Generating application modules.")

        try:
            project_dir, generated_files = generate_project(
                plan,
                architecture,
                output_root=str(root),
                max_attempts=1
            )

        except Exception as exc:
            print(f"\n[HANDOFF] Developer error: {exc}")
            project_dir = find_saved_project(
                root,
                architecture.project_name
            )

            if project_dir is None:
                notify("failed", "Code generation failed. No resumable project found.")

                return {
                    "status": "GENERATION_FAILED",
                    "project_path": None,
                    "error": str(exc),
                    "resume_available": False
                }

            print(
                "\n[HANDOFF] Generation interrupted. "
                "Attempting automatic resume..."
            )

            notify("building", "Generation interrupted. Resuming from saved progress.")

            try:
                project_dir, generated_files = resume_project(
                    str(project_dir),
                    max_attempts=2
                )
            except Exception as resume_exc:
                notify("failed", "Automatic generation recovery failed.")

                return {
                    "status": "GENERATION_FAILED",
                    "project_path": str(project_dir),
                    "error": str(resume_exc),
                    "resume_available": True
                }


        # Stage 4: Complete quality workflow
        print("\n========== QUALITY WORKFLOW ==========")
        notify(
            "reviewing",
            "Reviewing, validating, testing and repairing generated code."
        )

        review_result = review_and_repair(
            str(project_dir),
            max_rounds=max_repair_rounds
        )

        review_report = review_result["report"]
        test_report = review_result["test_report"]

        # Stricter quality gate: functional tests must have been
        # generated AND executed successfully.
        functional_ok = False
        if test_report is not None:
            # Accept both the Pydantic model and a plain dict
            results = getattr(test_report, "results", None)
            if results is None and isinstance(test_report, dict):
                results = test_report.get("results", [])
            status = getattr(test_report, "status", None) or (
                test_report.get("status") if isinstance(test_report, dict) else ""
            )

            has_functional_run = any(
                (getattr(r, "name", None) or (r.get("name") if isinstance(r, dict) else ""))
                == "Generated unittest suite"
                and (getattr(r, "status", None) or (r.get("status") if isinstance(r, dict) else ""))
                == "PASSED"
                for r in (results or [])
            )
            functional_ok = (
                str(status).upper() in {"PASSED", "PASSED_WITH_WARNINGS"}
                and has_functional_run
            )

        if not review_result["success"] or not functional_ok:
            reason = "Project did not pass the complete quality gate."
            if not functional_ok:
                reason = (
                    "Quality gate failed: functional tests were not "
                    "generated or did not pass."
                )
            notify("failed", reason)

            return {
                "status": "QUALITY_GATE_FAILED",
                "project_path": str(project_dir),
                "review": serialize_report(review_report),
                "validation": review_result["validation"],
                "tests": serialize_report(test_report),
                "repair_history": review_result["repair_history"],
                "archive_path": None,
                "reason": reason,
            }

        # Stage 5: Quality gate passed
        print("\n========== QUALITY GATE PASSED ==========")
        notify("testing", "All required quality checks passed.")

        # Stage 6: Delivery
        print("\n========== DELIVERY ==========")
        notify("packaging", "Preparing final project report and ZIP archive.")

        delivery_report = {
            "project_name": architecture.project_name,
            "status": "DELIVERED",
            "generated_files": generated_files,
            "review": serialize_report(review_report),
            "tests": serialize_report(test_report),
            "repair_history": review_result["repair_history"]
        }

        report_path = project_dir / "HANDOFF_REPORT.json"

        report_path.write_text(
            json.dumps(
                delivery_report,
                indent=2,
                ensure_ascii=False
            ),
            encoding="utf-8"
        )

        archive_path = create_delivery_archive(project_dir)

        print("\n" + "=" * 55)
        print("HANDOFF — PROJECT DELIVERY COMPLETE")
        print("=" * 55)

        print(f"Project: {project_dir}")
        print(f"Archive: {archive_path}")
        print(f"Review: {review_report.status}")
        print(f"Tests: {test_report.status}")

        notify("completed", "Project successfully reviewed, tested and packaged.")

        return {
            "status": "DELIVERED",
            "project_path": str(project_dir),
            "archive_path": str(archive_path),
            "review": serialize_report(review_report),
            "tests": serialize_report(test_report),
            "repair_history": review_result["repair_history"]
        }

    except Exception as exc:
        print(f"\n[HANDOFF] Pipeline failed: {exc}")

        notify("failed", str(exc))

        return {
            "status": "FAILED",
            "project_path": str(project_dir) if project_dir else None,
            "error": str(exc),
            "archive_path": None
        }
