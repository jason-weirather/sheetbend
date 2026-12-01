"""Run a portable task using a configured source; never execute a returned plan.

From the repository root, after installing sheetbend[llm]:
    python examples/system-one-program.py --source studio --model EXACT_MODEL_ID

Use --reasoning off only when the selected model declares a compatible control.
Task paths default relative to this script, not the current working directory.
"""

import argparse
import json
from pathlib import Path

from sheetbend import Registry, load_task
from sheetbend.errors import SheetbendError


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--model", default=None)
    parser.add_argument("--config-path", type=Path, default=None)
    parser.add_argument("--task-file", type=Path, default=(
        Path(__file__).resolve().parent / "system-one" / "all-six.task.json"
    ))
    parser.add_argument("--implementation", choices=("native", "json_schema"),
                        default="json_schema")
    parser.add_argument("--reasoning", choices=("provider", "off", "on", "low", "medium", "high"),
                        default=None)
    parser.add_argument("--allow-external", action="store_true")
    args = parser.parse_args()

    try:
        task = load_task(args.task_file)  # Offline validation, including embedded output schemas.
        scopes = ("local", "institutional", "external") if args.allow_external else (
            "local", "institutional"
        )
        source = Registry.from_file(args.config_path).source(args.source, allowed_scopes=scopes)
        result = source.system_one(
            task, model=args.model, implementation=args.implementation,
            reasoning=args.reasoning, application="system-one-example", tool="interpret-request",
        )
    except SheetbendError as exc:
        parser.exit(1, f"System One task failed: {exc}\n")

    # These are model-produced data. Application-specific validation belongs here.
    # In particular, a returned pipeline does not authorize shell execution.
    print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
