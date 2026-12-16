"""Usage: python -m tools.session_insights [--diagnostics]. Local, no network."""
import argparse
import json
from pathlib import Path
from src.ui.insights import diagnostics, recent_insights
from src.ui.session_policy import claude_dir


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnostics", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    projects = claude_dir("projects")
    data = diagnostics(root, projects) if args.diagnostics else recent_insights(projects)
    print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
