"""Application entry point for the Employee Task Management System CLI."""

from __future__ import annotations

import sys

from auth import AuthService
from menus import ConsoleMenuApp
from models import StorageError
from storage import StorageManager
from task_engine import TaskEngine


def main() -> int:
    """Wire storage, auth, task engine, and console menus together."""
    try:
        storage = StorageManager(data_dir="data")
        auth_service = AuthService(storage)
        task_engine = TaskEngine(storage)
        app = ConsoleMenuApp(auth=auth_service, engine=task_engine)
        app.run()
        return 0
    except StorageError as exc:
        print(f"[Fatal Storage Error] {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nApplication interrupted by user. Exiting cleanly.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
