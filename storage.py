"""Persistence layer, file operations (create, read, write, append), and logging.

Handles JSON persistence for admins, employees, and tasks, as well as
append-only audit logs and formatted text report exports.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from models import Admin, Employee, StorageError, Task


def setup_logging(log_file: Path) -> logging.Logger:
    """Configure application logger writing structured entries to a file."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("etms")
    logger.setLevel(logging.INFO)

    # Avoid adding duplicate handlers when re-initialized in tests
    if not logger.handlers:
        file_handler = logging.FileHandler(log_file, mode="a", encoding="utf-8")
        formatter = logging.Formatter(
            "%(asctime)s | %(levelname)s | %(name)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
        file_handler.setFormatter(formatter)
        logger.addHandler(file_handler)

    return logger


class StorageManager:
    """Manages file creation, reading, writing, and appending for the app."""

    def __init__(self, data_dir: str | Path = "data") -> None:
        self.data_dir = Path(data_dir)
        self.admins_file = self.data_dir / "admins.json"
        self.employees_file = self.data_dir / "employees.json"
        self.tasks_file = self.data_dir / "tasks.json"
        self.audit_log_file = self.data_dir / "audit_history.log"
        self.app_log_file = self.data_dir / "app.log"
        self.logger = setup_logging(self.app_log_file)
        self._initialize_storage()

    def _initialize_storage(self) -> None:
        """Create the data directory and missing JSON/log files safely."""
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            for json_file in (self.admins_file, self.employees_file, self.tasks_file):
                if not json_file.exists():
                    with json_file.open("w", encoding="utf-8") as fh:
                        json.dump([], fh, indent=2)
            if not self.audit_log_file.exists():
                with self.audit_log_file.open("w", encoding="utf-8") as fh:
                    fh.write("=== Employee Task Management System Audit Log ===\n")
        except OSError as exc:
            raise StorageError(f"Failed to initialize storage directory: {exc}") from exc

    def _read_json_list(self, file_path: Path) -> list[dict[str, Any]]:
        """Read a JSON array from disk with explicit try/except/else/finally."""
        fh = None
        try:
            fh = file_path.open("r", encoding="utf-8")
            data = json.load(fh)
        except FileNotFoundError:
            self.logger.warning("Missing file %s; recreating empty list.", file_path)
            self._write_json_list(file_path, [])
            return []
        except json.JSONDecodeError as exc:
            self.logger.error("Corrupt JSON in %s: %s", file_path, exc)
            raise StorageError(
                f"Data file '{file_path.name}' is corrupted and cannot be parsed."
            ) from exc
        except OSError as exc:
            self.logger.error("OS error reading %s: %s", file_path, exc)
            raise StorageError(f"Unable to read '{file_path.name}': {exc}") from exc
        else:
            if not isinstance(data, list):
                raise StorageError(f"Expected a JSON list in '{file_path.name}'.")
            return data
        finally:
            if fh is not None and not fh.closed:
                fh.close()

    def _write_json_list(self, file_path: Path, records: list[dict[str, Any]]) -> None:
        """Write a JSON array to disk atomically via a temp file."""
        temp_path = file_path.with_suffix(".tmp")
        try:
            with temp_path.open("w", encoding="utf-8") as fh:
                json.dump(records, fh, indent=2)
            temp_path.replace(file_path)
        except OSError as exc:
            self.logger.error("Failed writing %s: %s", file_path, exc)
            raise StorageError(f"Unable to save '{file_path.name}': {exc}") from exc

    def load_admins(self) -> list[Admin]:
        """Load persisted Admin records."""
        raw = self._read_json_list(self.admins_file)
        return [Admin.from_dict(item) for item in raw]

    def save_admins(self, admins: list[Admin]) -> None:
        """Persist Admin records."""
        self._write_json_list(self.admins_file, [admin.to_dict() for admin in admins])

    def load_employees(self) -> list[Employee]:
        """Load persisted Employee records."""
        raw = self._read_json_list(self.employees_file)
        return [Employee.from_dict(item) for item in raw]

    def save_employees(self, employees: list[Employee]) -> None:
        """Persist Employee records."""
        self._write_json_list(self.employees_file, [emp.to_dict() for emp in employees])

    def load_tasks(self) -> list[Task]:
        """Load persisted Task records."""
        raw = self._read_json_list(self.tasks_file)
        return [Task.from_dict(item) for item in raw]

    def save_tasks(self, tasks: list[Task]) -> None:
        """Persist Task records."""
        self._write_json_list(self.tasks_file, [task.to_dict() for task in tasks])

    def append_audit_entry(self, actor: str, action: str, details: str) -> None:
        """Append a human-readable audit record to audit_history.log."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{timestamp}] {actor} | {action} | {details}\n"
        try:
            with self.audit_log_file.open("a", encoding="utf-8") as fh:
                fh.write(line)
        except OSError as exc:
            self.logger.error("Failed to append audit entry: %s", exc)
            raise StorageError(f"Unable to append audit log: {exc}") from exc

    def export_text_report(self, filename: str, content: str) -> Path:
        """Write a formatted report text file inside the data directory."""
        report_path = self.data_dir / filename
        try:
            with report_path.open("w", encoding="utf-8") as fh:
                fh.write(content)
        except OSError as exc:
            raise StorageError(f"Unable to export report '{filename}': {exc}") from exc
        else:
            self.logger.info("Exported report to %s", report_path)
            return report_path
