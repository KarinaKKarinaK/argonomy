"""Compare saved viewer runs with and without lessons.

Reads the run records the RUA viewer writes (one folder per run, with metadata.json) and prints
turns, seconds and tokens, grouped by whether the run was given lessons. Standard library only.

    python3 scripts/compare_runs.py                       # reads rua-checkout/.agent-runs
    python3 scripts/compare_runs.py path/to/.agent-runs   # another runs folder
    python3 scripts/compare_runs.py --task "watch"        # only tasks containing this text
    python3 scripts/compare_runs.py --markdown            # a table to paste into the README
    python3 scripts/compare_runs.py --self-check          # test the arithmetic on made-up runs
"""
import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path

DEFAULT_RUNS = Path(__file__).resolve().parent.parent / "rua-checkout" / ".agent-runs"


def load_runs(folder):
    """One dict per run that has ended and has usage figures. Unreadable records are skipped."""
    runs = []
    for path in sorted(Path(folder).glob("*/metadata.json")):
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        phase, usage = record.get("phase") or {}, record.get("usage")
        if phase.get("state") != "ended" or not usage:
            continue
        started, ended = phase.get("startedAt"), phase.get("endedAt")
        memory = record.get("memory") or {}
        runs.append({
            "id": record.get("id", path.parent.name),
            "task": (record.get("request") or {}).get("task", ""),
            "outcome": (phase.get("outcome") or {}).get("kind", "unknown"),
            "turns": usage.get("turns", 0),
            "seconds": (ended - started) / 1000 if started is not None and ended is not None else None,
            "input_tokens": usage.get("input_tokens", 0),
            "cached_input_tokens": usage.get("cached_input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            # Runs from before the memory figures existed count as having no lessons.
            "lessons_used": memory.get("lessonsUsed", 0),
            "operator_messages": memory.get("operatorMessages", 0),
            "created": record.get("createdAt", 0),
        })
    return sorted(runs, key=lambda run: run["created"])


def summarise(runs):
    """Averages for one group of runs. None for a figure no run in the group has."""
    def mean(key):
        values = [run[key] for run in runs if run[key] is not None]
        return statistics.fmean(values) if values else None

    return {
        "runs": len(runs),
        "completed": sum(run["outcome"] == "completed" for run in runs),
        "turns": mean("turns"),
        "seconds": mean("seconds"),
        "input_tokens": mean("input_tokens"),
        "cached_input_tokens": mean("cached_input_tokens"),
        "output_tokens": mean("output_tokens"),
    }


def compare(runs):
    with_lessons = [run for run in runs if run["lessons_used"] > 0]
    without = [run for run in runs if run["lessons_used"] == 0]
    return {"With lessons": summarise(with_lessons), "Without lessons": summarise(without)}


def number(value, digits=1):
    return "-" if value is None else f"{value:,.{digits}f}"


def table(rows, header, markdown):
    if markdown:
        lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
        lines += ["| " + " | ".join(row) + " |" for row in rows]
        return "\n".join(lines)
    widths = [max(len(str(cell)) for cell in column) for column in zip(header, *rows)]
    line = lambda cells: "  ".join(str(cell).ljust(width) for cell, width in zip(cells, widths)).rstrip()
    return "\n".join([line(header), line(["-" * width for width in widths])] + [line(row) for row in rows])


def report(runs, markdown=False):
    if not runs:
        return "No finished runs with usage figures found."
    groups = compare(runs)
    summary = table(
        [[name, str(g["runs"]), str(g["completed"]), number(g["turns"]), number(g["seconds"]),
          number(g["input_tokens"], 0), number(g["cached_input_tokens"], 0), number(g["output_tokens"], 0)]
         for name, g in groups.items()],
        ["Group", "Runs", "Completed", "Avg turns", "Avg seconds", "Avg input tokens", "Avg cached input", "Avg output tokens"],
        markdown,
    )
    each = table(
        [[run["task"][:44], run["outcome"], str(run["turns"]), number(run["seconds"], 0),
          str(run["lessons_used"]), str(run["operator_messages"])] for run in runs],
        ["Task", "Ended", "Turns", "Seconds", "Lessons", "Messages"],
        markdown,
    )
    notes = []
    for name, g in groups.items():
        if 0 < g["runs"] < 5:
            notes.append(f"{name}: only {g['runs']} run(s). Too few to draw a conclusion.")
        if g["runs"] == 0:
            notes.append(f"{name}: no runs yet, so there is nothing to compare.")
    return "\n\n".join(part for part in [summary, each, "\n".join(notes)] if part)


def self_check():
    def write(folder, name, turns, lessons, started, ended, outcome="completed", usage=True):
        run = folder / name
        run.mkdir()
        record = {"id": name, "createdAt": started, "request": {"task": "Get the watch"},
                  "phase": {"state": "ended", "startedAt": started, "endedAt": ended, "outcome": {"kind": outcome}},
                  "memory": {"lessonsUsed": lessons, "lessonsWritten": 0, "operatorMessages": 1}}
        if usage:
            record["usage"] = {"turns": turns, "input_tokens": 1000 * turns, "cached_input_tokens": 0,
                               "output_tokens": 10 * turns, "reasoning_tokens": 0, "run_id": name}
        (run / "metadata.json").write_text(json.dumps(record))

    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        write(folder, "a", turns=20, lessons=0, started=0, ended=60_000)
        write(folder, "b", turns=30, lessons=0, started=100_000, ended=200_000, outcome="incomplete")
        write(folder, "c", turns=10, lessons=2, started=300_000, ended=330_000)
        write(folder, "no-usage", turns=0, lessons=2, started=400_000, ended=410_000, usage=False)
        (folder / "broken").mkdir()
        (folder / "broken" / "metadata.json").write_text("{not json")
        runs = load_runs(folder)
        assert [run["id"] for run in runs] == ["a", "b", "c"], runs
        groups = compare(runs)
        assert groups["Without lessons"]["runs"] == 2 and groups["Without lessons"]["completed"] == 1
        assert groups["Without lessons"]["turns"] == 25 and groups["Without lessons"]["seconds"] == 80
        assert groups["With lessons"]["turns"] == 10 and groups["With lessons"]["seconds"] == 30
        assert "Too few to draw a conclusion" in report(runs)
        assert report(runs, markdown=True).startswith("| Group |")
        assert report([]) == "No finished runs with usage figures found."
    print("PASS: compare_runs self-check")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Compare saved viewer runs with and without lessons.")
    parser.add_argument("folder", nargs="?", default=str(DEFAULT_RUNS))
    parser.add_argument("--task", help="only runs whose task contains this text")
    parser.add_argument("--markdown", action="store_true")
    parser.add_argument("--self-check", action="store_true")
    args = parser.parse_args()
    if args.self_check:
        self_check()
        sys.exit(0)
    if not Path(args.folder).is_dir():
        sys.exit(f"No runs folder at {args.folder}")
    found = load_runs(args.folder)
    if args.task:
        found = [run for run in found if args.task.lower() in run["task"].lower()]
    print(report(found, args.markdown))
