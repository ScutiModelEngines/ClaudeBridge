"""Session policy shared by native terminal and web stream adapters."""
from src.request_map import PARALLEL_TOOL_HINT
from src.ui.project import project_context, project_hint

DEFAULT_COMPACT = 85
COMPACT_THRESHOLDS = (0, *range(30, 101, 5))
# Claude Code's own execution deadline, with per-server overrides in the catalog.
RUNTIME_DEFAULTS = {"MCP_TOOL_TIMEOUT": "300000"}

# The task list of the Tasks block; cli.bat adds the same ask in its quiet view.
TASK_HINT = ("For every request that needs more than one tool call, create the tasks first, mark each one in "
              "progress when you start it and completed as soon as it is done. Before your final answer, "
              "check for tasks you finished that are still pending or in progress, including from earlier turns. "
              "Use TaskUpdate (or TodoWrite if that is the task tool available) to mark them completed. "
              "When a request depends on delegated work, wait for its result using the available tool before ending the turn. "
              "If you cannot retrieve the result, report that work as pending.")


# FreeRouter only: its providers are slow on a single long stream, so parallel subagents win time.
SUBAGENT_HINT = ("When using FreeRouter, summoning subagents is highly recommended for big tasks to make them faster, "
                 "especially if needed. If the task is small and does not need them, do not summon subagents.")


LIFECYCLE_HINT = ("Never restart or stop ClaudeBridge from a tool call: it ends this session mid-task. "
                  "If the bridge must restart, tell the user to use the Restart bridge button in the web UI.")

# Web chat only: a terminal cannot draw these.
SHOW_HINT = ("This chat can show pictures and small pages. When a chart, diagram, drawing or interactive page helps or is "
             "asked for, put it in the answer as a fenced code block with the info string `svg artifact <title>` or "
             "`html artifact <title>`: self-contained, with inline CSS and JavaScript and no network access, on a white page. "
             "To show an image, audio, video or HTML file that is in the working directory, write "
             "![title](<relative/path>) in the answer. Use a normal code block for code the user should only read.")


def session_prompt(cwd: str, project: dict | None = None, provider: str | None = None) -> str:
    hint = f"{SUBAGENT_HINT} " if provider == "freemodels" else ""
    return (f"{PARALLEL_TOOL_HINT} {hint}{TASK_HINT} {LIFECYCLE_HINT} "
            f"{project_hint(cwd, project if project is not None else project_context(cwd))}")


def compact_due(threshold: int, percent: float, now: float, last_compact: float | None,
                *, busy: bool = False) -> bool:
    return bool(not busy and threshold and percent >= threshold and
                (last_compact is None or now - last_compact > 60))
