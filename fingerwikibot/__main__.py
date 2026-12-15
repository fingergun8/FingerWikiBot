import argparse, tomllib
from pathlib import Path
from .api import API
from .tasks import TASKS
from .state import connect, scan
from .report import report
from .execution import run


def main():
    import sys

    if sys.argv[1:2] == ["nasa"]:
        from . import nasa

        return nasa.main(sys.argv[2:])
    p = argparse.ArgumentParser()
    p.add_argument(
        "command",
        choices=[
            "sample",
            "inventory",
            "scan",
            "report",
            "apply",
            "rollback",
            "journal",
        ],
    )
    p.add_argument("--task", choices=TASKS, default="eu")
    p.add_argument("--folder", type=Path, default=Path("local"))
    p.add_argument("--config", type=Path, default=Path("settings.toml"))
    p.add_argument("--limit", type=int, default=10)
    p.add_argument("--ids", type=int, nargs="+")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true")
    mode.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    cfg = tomllib.loads(a.config.read_text(encoding="utf8"))
    if not (
        cfg["request_seconds"] >= 1
        and cfg["edit_seconds"] >= 15
        and 1 <= cfg["maxlag"] <= 5
        and 1 <= cfg["batch"] <= 20
        and 0 <= cfg["retries"] <= 8
        and 1 <= cfg["error_limit"] <= 10
    ):
        p.error("unsafe settings")
    if a.limit <= 0:
        p.error("limit")
    if a.write and a.command not in ("apply", "rollback"):
        p.error("read-only command")
    folder = a.folder / a.task
    folder.mkdir(parents=True, exist_ok=True)

    api = API(cfg)
    task = TASKS[a.task]
    if a.command == "sample":
        from .inventory import sample

        sample(api, folder, task)
        return
    if a.command == "inventory":
        from .inventory import collect, summarize

        path = folder / "inventory.sqlite"
        collect(api, reversed(task.ROOTS), path)
        summarize(path, folder, task)
        return
    db = connect(folder / "state.sqlite")
    if a.command == "journal":
        for row in db.execute("SELECT * FROM journal"):
            print(*row)
        return
    if a.command == "scan":
        scan(db, api, task, a.limit)
    report(db, api, folder)
    if a.command in ("apply", "rollback"):
        if not a.ids or len(a.ids) > min(20, a.limit):
            p.error("specify --ids within limit (max 20)")
        if a.write and db.execute("SELECT 1 FROM journal WHERE new IS NULL").fetchone():
            p.error("unresolved journal")
        run(db, api, task, a.command, a.ids, a.write)


if __name__ == "__main__":
    main()
