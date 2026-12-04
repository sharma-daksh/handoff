import ast
from pathlib import Path, PurePosixPath

from backend.agents.planner import llm


# --------------------------------------------------
# 1. SAFE PATH VALIDATION
# --------------------------------------------------

def safe_relative_path(raw_path: str) -> Path:
    normalized = raw_path.replace("\\", "/")
    candidate = PurePosixPath(normalized)

    if (
        candidate.is_absolute()
        or ".." in candidate.parts
        or not candidate.parts
        or ":" in normalized
    ):
        raise ValueError(f"Unsafe project path: {raw_path}")

    return Path(*candidate.parts)


# --------------------------------------------------
# 2. CLEAN AI-GENERATED CODE
# --------------------------------------------------

def clean_generated_content(content: str) -> str:
    content = content.strip()

    if "<think>" in content:
        import re
        content = re.sub(
            r"<think>.*?</think>",
            "",
            content,
            flags=re.DOTALL
        ).strip()

    if content.startswith("```"):
        lines = content.splitlines()

        if lines and lines[0].startswith("```"):
            lines = lines[1:]

        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]

        content = "\n".join(lines)

    return content.strip() + "\n"


# --------------------------------------------------
# 3. READ PROJECT CONTEXT
# --------------------------------------------------

def get_project_context(root: Path) -> str:
    context = []

    app_dir = root / "app"

    if not app_dir.exists():
        return "No app directory found."

    for file_path in sorted(app_dir.glob("*.py")):
        try:
            code = file_path.read_text(encoding="utf-8")

            context.append(
                f"\n--- FILE: {file_path.relative_to(root)} ---\n"
                f"{code[:12000]}"
            )

        except Exception as exc:
            print(f"[Repairer] Could not read {file_path}: {exc}")

    return "\n".join(context)



def generate_repair(
    file_name: str,
    original_code: str,
    issues: list,
    project_context: str
) -> str:

    issue_details = "\n".join(
        f"- {issue.severity}: {issue.issue}\n"
        f"  Recommendation: {issue.recommendation}"
        for issue in issues
    )

    prompt = f"""
You are HANDOFF's Python code repair agent.

Repair the following file using the review findings.

FILE: {file_name}

REVIEW FINDINGS:
{issue_details}

CURRENT FILE:
{original_code[:7000]}

PROJECT CONTEXT:
{project_context[:3000]}

RULES:
- Return the complete corrected Python file.
- Fix the listed issues.
- Preserve existing required functionality.
- Use correct imports and existing project modules.
- Do not invent unavailable functions.
- Do not include explanations.
- Do not use Markdown code fences.
- Return Python code only.
"""

    print(f"[Repairer] Generating repair for {file_name}...")

    response = llm.invoke(prompt)

    repaired_code = clean_generated_content(response.content)

    if not repaired_code.strip():
        raise ValueError("AI returned an empty repair.")

    return repaired_code



# --------------------------------------------------
# 5. REPAIR PROJECT
# --------------------------------------------------

def repair_project(project_path: str, report) -> dict:
    root = Path(project_path).resolve()

    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Project not found: {root}")

    if not report.issues:
        print("[Repairer] No issues found. Nothing to repair.")

        return {
            "success": True,
            "repaired_files": [],
            "failed_files": [],
        }

    print("\n[Repairer] Starting project repair...")


    # Group review issues by normalized file path
    grouped_issues = {}

    for issue in report.issues:
        normalized_path = issue.file.replace("\\", "/").strip()
        grouped_issues.setdefault(normalized_path, []).append(issue)


    project_context = get_project_context(root)

    repaired_files = []
    failed_files = []

    for file_name, file_issues in grouped_issues.items():

        try:
            relative_path = safe_relative_path(file_name)
            target_path = (root / relative_path).resolve()

            # Prevent writing outside the project directory
            if not target_path.is_relative_to(root):
                raise ValueError("Target file is outside the project.")

            # Only repair existing Python files
            if target_path.suffix != ".py":
                raise ValueError("Repairer only supports Python files.")

            if not target_path.is_file():
                raise FileNotFoundError(
                    f"Target file does not exist: {file_name}"
                )

            original_code = target_path.read_text(encoding="utf-8")

            try:
                repaired_code = generate_repair(
                    file_name=file_name,
                    original_code=original_code,
                    issues=file_issues,
                    project_context=project_context,
                )

                # Validate generated Python before saving
                ast.parse(repaired_code)

                target_path.write_text(
                    repaired_code,
                    encoding="utf-8"
                )

                repaired_files.append(file_name)

                print(f"[Repairer] Repaired: {file_name}")

            except Exception as exc:
                failed_files.append(file_name)

                print(
                    f"[Repairer] Failed to repair {file_name}: {exc}"
                )

                continue


        except Exception as exc:
            failed_files.append(file_name)

            print(
                f"[Repairer] Failed to repair {file_name}: {exc}"
            )

    success = len(failed_files) == 0

    print("\n[Repairer] Repair process completed.")
    print(f"[Repairer] Repaired files: {len(repaired_files)}")
    print(f"[Repairer] Failed files: {len(failed_files)}")

    return {
        "success": success,
        "repaired_files": repaired_files,
        "failed_files": failed_files,
    }