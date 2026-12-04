import ast
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from langchain_ollama import ChatOllama
from pydantic import BaseModel, Field

load_dotenv()

MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b")


class ReviewIssue(BaseModel):
    severity: str
    file: str
    issue: str
    recommendation: str


class ReviewReport(BaseModel):
    status: str
    summary: str
    issues: list[ReviewIssue] = Field(default_factory=list)


EXPECTED_FILES = [
    "app/database.py",
    "app/models.py",
    "app/schemas.py",
    "app/crud.py",
    "app/security.py",
    "app/routes.py",
    "app/main.py",
]


def deterministic_review(project_path: str) -> list[ReviewIssue]:
    """Run reliable static checks without an LLM."""

    root = Path(project_path)
    issues = []

    # 1. Required files
    for file_path in EXPECTED_FILES:
        if not (root / file_path).exists():
            issues.append(
                ReviewIssue(
                    severity="CRITICAL",
                    file=file_path,
                    issue=f"Required file is missing: {file_path}",
                    recommendation=f"Generate the missing file: {file_path}",
                )
            )

    python_files = list((root / "app").glob("*.py"))

    # 2. Syntax checks
    for file_path in python_files:
        try:
            source = file_path.read_text(encoding="utf-8-sig")
            ast.parse(source)
        except SyntaxError as exc:
            issues.append(
                ReviewIssue(
                    severity="CRITICAL",
                    file=str(file_path.relative_to(root)),
                    issue=f"Syntax error at line {exc.lineno}: {exc.msg}",
                    recommendation="Fix the Python syntax error.",
                )
            )
            continue
        except Exception as exc:
            issues.append(
                ReviewIssue(
                    severity="HIGH",
                    file=str(file_path.relative_to(root)),
                    issue=f"Could not read file: {exc}",
                    recommendation="Check the file contents and encoding.",
                )
            )
            continue

    # 3. Internal import checks
    app_modules = {
        file.stem for file in python_files
    }

    for file_path in python_files:
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue

        relative_file = str(file_path.relative_to(root))

        for node in ast.walk(tree):
            # Example: from app import crud
            if isinstance(node, ast.ImportFrom):
                if node.module == "app":
                    for alias in node.names:
                        module_name = alias.name

                        if (
                            module_name not in app_modules
                            and not (root / "app" / f"{module_name}.py").exists()
                        ):
                            issues.append(
                                ReviewIssue(
                                    severity="CRITICAL",
                                    file=relative_file,
                                    issue=f"Imports nonexistent module: app.{module_name}",
                                    recommendation=(
                                        f"Create app/{module_name}.py or "
                                        "correct the import."
                                    ),
                                )
                            )

                # Example: from app.crud import create_user
                elif node.module and node.module.startswith("app."):
                    module_name = node.module.split(".")[-1]

                    if (
                        module_name not in app_modules
                        and not (root / "app" / f"{module_name}.py").exists()
                    ):
                        issues.append(
                            ReviewIssue(
                                severity="CRITICAL",
                                file=relative_file,
                                issue=f"Imports nonexistent module: {node.module}",
                                recommendation="Create the module or correct the import.",
                            )
                        )

            # Example: import app.crud
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith("app."):
                        module_name = alias.name.split(".")[-1]

                        if (
                            module_name not in app_modules
                            and not (root / "app" / f"{module_name}.py").exists()
                        ):
                            issues.append(
                                ReviewIssue(
                                    severity="CRITICAL",
                                    file=relative_file,
                                    issue=f"Imports nonexistent module: {alias.name}",
                                    recommendation="Create the module or correct the import.",
                                )
                            )

    # 4. Duplicate FastAPI routes
    route_map = {}

    for file_path in python_files:
        try:
            tree = ast.parse(file_path.read_text(encoding="utf-8-sig"))
        except Exception:
            continue

        relative_file = str(file_path.relative_to(root))

        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute):
                    method = node.func.attr.upper()

                    if method in {
                        "GET", "POST", "PUT", "PATCH", "DELETE"
                    }:
                        if node.args and isinstance(node.args[0], ast.Constant):
                            route_path = node.args[0].value

                            if isinstance(route_path, str):
                                route_key = (method, route_path)

                                if route_key in route_map:
                                    issues.append(
                                        ReviewIssue(
                                            severity="HIGH",
                                            file=relative_file,
                                            issue=(
                                                f"Duplicate endpoint: "
                                                f"{method} {route_path} "
                                                f"(also in {route_map[route_key]})"
                                            ),
                                            recommendation=(
                                                "Keep the endpoint in one module "
                                                "and remove the duplicate."
                                            ),
                                        )
                                    )
                                else:
                                    route_map[route_key] = relative_file

    # 5. Architecture file responsibilities
    if (root / "app" / "main.py").exists():
        try:
            main_source = (root / "app" / "main.py").read_text(
                encoding="utf-8-sig"
            )

            if "@router." in main_source or "@app." in main_source:
                issues.append(
                    ReviewIssue(
                        severity="HIGH",
                        file="app/main.py",
                        issue="main.py appears to define API endpoints.",
                        recommendation=(
                            "Move API endpoints into routes.py. "
                            "main.py should initialize the application "
                            "and register routers."
                        ),
                    )
                )
        except Exception:
            pass

    # 6. Deprecated Pydantic configuration
    schemas_file = root / "app" / "schemas.py"

    if schemas_file.exists():
        schemas_source = schemas_file.read_text(
            encoding="utf-8-sig",
            errors="ignore",
        )

        if "orm_mode" in schemas_source:
            issues.append(
                ReviewIssue(
                    severity="MEDIUM",
                    file="app/schemas.py",
                    issue="Deprecated Pydantic v1 setting 'orm_mode' detected.",
                    recommendation="Replace orm_mode=True with from_attributes=True.",
                )
            )

    return issues


def ai_review(project_path: str, deterministic_issues: list[ReviewIssue]):
    """Ask the LLM to review code for deeper issues."""

    root = Path(project_path)
    code_context = []

    for file_path in EXPECTED_FILES:
        full_path = root / file_path

        if full_path.exists():
            content = full_path.read_text(
                encoding="utf-8-sig",
                errors="ignore",
            )

            code_context.append(
                f"\n\n===== {file_path} =====\n{content[:6000]}"
            )

    code = "\n".join(code_context)

    known_issues = [
        issue.model_dump() for issue in deterministic_issues
    ]

    prompt = f"""
You are the senior code reviewer for HANDOFF, an autonomous software
engineering system.

Review this generated software project.

Inspect all provided modules together before reporting an issue.
Check whether functionality is implemented in another module before
claiming it is missing.

Focus on:
- Actual logic bugs
- Security vulnerabilities
- Authentication and authorization failures
- Incorrect database operations
- Broken module interfaces
- Missing requested functionality
- Data integrity and validation problems
- Inconsistent database relationships

IMPORTANT FALSE-POSITIVE RULES:

1. Returning an empty list when no records exist is valid API behavior.
2. Do not report missing stock validation if CRUD already checks stock.
3. Do not report missing cart-item validation if CRUD returns a failure
   and the route handles it with an appropriate HTTP error.
4. FastAPI Depends(get_current_user) is valid authentication enforcement.
5. Do not demand additional authorization roles unless requested.
6. Do not report a missing check merely because it is not in the route
   when the check is implemented in CRUD or security.
7. Do not recommend duplicating checks already performed elsewhere.
8. Do not report speculative improvements as bugs.

Only report demonstrable problems supported by the supplied source code.
For each issue, identify the affected file and function.
If uncertain, do not report it.

Severity must be one of:
CRITICAL, HIGH, MEDIUM, LOW.

Return ONLY valid JSON in this format:

{{
    "summary": "Short review summary",
    "issues": [
        {{
            "severity": "HIGH",
            "file": "app/routes.py",
            "issue": "Description of the problem",
            "recommendation": "How to fix it"
        }}
    ]
}}

Deterministic findings already detected:
{json.dumps(known_issues, indent=2)}

PROJECT CODE:
{code}
"""

    llm = ChatOllama(
        model=MODEL,
        temperature=0,
    )

    response = llm.invoke(prompt)
    content = response.content

    if isinstance(content, list):
        content = "".join(
            item.get("text", "") if isinstance(item, dict) else str(item)
            for item in content
        )

    content = re.sub(
        r"<think>.*?</think>",
        "",
        content,
        flags=re.DOTALL,
    ).strip()

    content = re.sub(r"```(?:json)?", "", content).replace("```", "").strip()

    try:
        data = json.loads(content)
        return data

    except Exception as exc:
        print(f"[Reviewer] AI response parsing failed: {exc}")

        return {
            "summary": "AI review could not be parsed.",
            "issues": [],
        }


def review_project(project_path: str) -> ReviewReport:
    """Perform deterministic checks and AI code review."""

    root = Path(project_path)

    if not root.exists():
        raise FileNotFoundError(f"Project not found: {root}")

    print("\n[Reviewer] Running deterministic checks...")

    issues = deterministic_review(str(root))

    print(f"[Reviewer] Found {len(issues)} deterministic issues.")

    print("\n[Reviewer] Running AI code review...")

    ai_result = ai_review(str(root), issues)

        # Add AI findings while avoiding duplicate findings
    deterministic_text = " ".join(
        issue.issue.lower() for issue in issues
    )

    for item in ai_result.get("issues", []):
        try:
            new_issue = ReviewIssue(**item)

            ai_text = new_issue.issue.lower()

            # Ignore AI findings that repeat deterministic route checks
            if (
                "duplicate" in deterministic_text
                and any(word in ai_text for word in [
                    "duplicate",
                    "duplicated",
                    "endpoint",
                    "route",
                ])
            ):
                continue

            # Ignore repeated missing CRUD module findings
            if (
                "app.crud" in deterministic_text
                and "crud" in ai_text
            ):
                continue

            # Ignore AI findings that repeat main.py route violations
            if (
                "main.py" in deterministic_text
                and any(word in ai_text for word in [
                    "route",
                    "endpoint",
                    "api",
                ])
                and "main.py" in new_issue.file.lower()
            ):
                continue

            # Exact duplicate check
            duplicate = any(
                existing.severity.upper() == new_issue.severity.upper()
                and existing.file.replace("\\", "/").lower()
                == new_issue.file.replace("\\", "/").lower()
                and existing.issue.strip().lower()
                == new_issue.issue.strip().lower()
                for existing in issues
            )

            if not duplicate:
                issues.append(new_issue)

        except Exception:
            continue

    # Final deduplication pass
    unique_issues = []
    seen_issues = set()

    for issue in issues:
        key = (
            issue.severity.strip().upper(),
            issue.file.replace("\\", "/").strip().lower(),
            issue.issue.strip().lower(),
        )

        if key not in seen_issues:
            seen_issues.add(key)
            unique_issues.append(issue)

    issues = unique_issues
    critical_count = sum(
        issue.severity.upper() == "CRITICAL"
        for issue in issues
    )

    high_count = sum(
        issue.severity.upper() == "HIGH"
        for issue in issues
    )

    if critical_count > 0 or high_count > 0:
        status = "REJECTED"
    else:
        status = "APPROVED"

    summary = ai_result.get(
        "summary",
        "Review completed.",
    )

    report = ReviewReport(
        status=status,
        summary=summary,
        issues=issues,
    )

    print("\n[Reviewer] Review complete.")
    print(f"[Reviewer] Status: {report.status}")
    print(f"[Reviewer] Issues: {len(report.issues)}")

    return report