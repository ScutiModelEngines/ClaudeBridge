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


LIFECYCLE_HINT = ("Never restart or stop ClaudeBridge from a tool call: it ends this session mid-task. "
                  "If the bridge must restart, tell the user to use the Restart bridge button in the web UI.")


def session_prompt(cwd: str, project: dict | None = None, provider: str | None = None) -> str:
    prompt = (f"{PARALLEL_TOOL_HINT} {TASK_HINT} {LIFECYCLE_HINT} "
              f"{project_hint(cwd, project if project is not None else project_context(cwd))}")
    if provider in ("omniroute", "freellmapi"):
        prompt += " Minimize repeated context sent to the router. Search before reading and avoid repeated reads unless the file may have changed."
    return prompt


def compact_due(threshold: int, percent: float, now: float, last_compact: float | None,
                *, busy: bool = False) -> bool:
    return bool(not busy and threshold and percent >= threshold and
                (last_compact is None or now - last_compact > 60))
