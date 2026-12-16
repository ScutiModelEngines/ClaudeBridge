"""Project metadata without opening instructions, Git internals or secrets."""
from pathlib import Path


def project_context(cwd: str) -> dict:
    folder = Path(cwd).resolve()
    ancestry = (folder, *folder.parents)
    git = next((str(p) for p in ancestry if (p / ".git").exists()), None)
    instructions = [str(p / name) for p in reversed(ancestry)
                    for name in ("AGENTS.md", "CLAUDE.md") if (p / name).is_file()]
    root = git or next((str(p) for p in ancestry if (p / "AGENTS.md").is_file()), str(folder))
    markers = ("pyproject.toml", "uv.lock", "requirements.txt", "package.json", "pnpm-lock.yaml",
               "yarn.lock", "package-lock.json", "Cargo.toml", "go.mod", "tests", "Makefile")
    profile = [name for name in markers if (Path(root) / name).exists()]
    return {"root": root, "git_root": git, "instructions": instructions, "markers": profile}


def project_hint(cwd: str, project: dict) -> str:
    root = project.get("git_root")
    boundary = (f"Git repository: {root}." if root else
                "This folder is not inside a Git repository. For Git operations, select the intended repository explicitly; use git -C with its absolute path.")
    return f"Session working directory: {cwd}. {boundary} Read the applicable AGENTS.md before changing project files. Use explicit project paths for shell and file operations. Project markers: {', '.join(project.get('markers', [])) or 'none detected'}. Preserve current task state, constraints, decisions and confirmed edits during compaction. Read only relevant file ranges; batch independent read-only tools, not overlapping writes. On timeout, narrow the operation and inspect partial results before retrying. If permission is denied, ask rather than bypass it; if input is invalid, check the tool schema; if a router reports quota exhaustion, report the provider/combo without selecting its underlying model. Do not assume unsupported model capabilities."
