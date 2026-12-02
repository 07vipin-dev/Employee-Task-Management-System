# Employee Task Management System

A modular Core Python command-line (CLI) application for managing employees, tasks, assignments, status tracking, and reports. Built exclusively with the Python standard library.

## Features

- **Role-Based Access Control:** Separate Admin and Employee login flows with task ownership verification.
- **Employee Management (Admin):** Register employees with auto-generated IDs (`EMP001`, ...), view directory, search by ID or name, update details, and delete records.
- **Task Management (Admin):** Create tasks (`TSK001`, ...) with priorities (`Low`, `Medium`, `High`) and `YYYY-MM-DD` deadlines, assign to employees, view/filter all or employee-wise tasks, update task details, and undo recent actions.
- **Task Tracking & Reports (Admin):** Summary metrics, completion percentage, overdue detection, employee-wise task reports, and optional text report export.
- **Employee Self-Service:** View profile and notifications, view assigned/completed tasks, and update status (`Pending` → `In Progress` → `Completed`) on owned tasks.

## Project Structure

- `main.py` — Application entry point wiring all layers together.
- `menus.py` — Interactive CLI menus (Main, Admin, Employee).
- `auth.py` — Admin/Employee authentication, SHA-256 password hashing, role/permission decorators, and ownership checks.
- `task_engine.py` — Core business logic, LIFO undo stack, FIFO notification queue, generator filtering, recursive subtask summary, and reporting.
- `models.py` — Domain models (`User`, `Admin`, `Employee`, `Task`), custom exceptions, regex/date validators, bitwise permission flags, and `TaskCollection` iterator.
- `storage.py` — Atomic JSON persistence, append-only audit log (`audit_history.log`), report export, and `logging` setup.
- `tests/test_system.py` — Unit and integration test suite (`unittest`).

## Getting Started

Run the CLI:

```bash
python main.py
```

Default seeded Admin credentials on first run:
- **Admin ID:** `ADM001` (or `admin@company.com`)
- **Password:** `admin123`

Run the test suite:

```bash
python -m unittest discover -s tests -v
```
