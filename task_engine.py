"""Core business logic for Employee management, Task management, and Reports.

Demonstrates Core Python concepts:
- Data structures: list, tuple, set, dict, nested dict, Stack (list), Queue (deque)
- Functions: default args, *args, **kwargs, lambda, and recursive subtask summary
- Generators (yield) and custom iterator integration (TaskCollection)
- Composition (StorageManager) and role/permission decorators
"""

from __future__ import annotations

from collections import deque
from datetime import date
from typing import Any, Callable, Iterator

from auth import hash_password, log_action, require_permission, require_role, verify_task_ownership
from models import (
    PERM_MANAGE_EMPLOYEES,
    PERM_MANAGE_TASKS,
    PERM_UPDATE_OWN,
    PERM_VIEW_REPORTS,
    PRIORITIES,
    STATUSES,
    VALID_STATUS_TRANSITIONS,
    Employee,
    RecordNotFoundError,
    Task,
    TaskCollection,
    User,
    ValidationError,
    validate_choice,
    validate_emp_id,
    validate_non_empty,
    validate_task_id,
)
from storage import StorageManager


def count_task_items_recursive(node: Task | dict[str, Any]) -> tuple[int, int]:
    """Recursively count total and completed items across a task and nested subtasks.

    Returns a tuple of (total_items, completed_items).
    """
    if isinstance(node, Task):
        status = node.status
        subtasks = node.subtasks
    else:
        status = str(node.get("status", "Pending"))
        subtasks = node.get("subtasks", [])

    total = 1
    completed = 1 if status == "Completed" else 0

    for child in subtasks:
        child_total, child_completed = count_task_items_recursive(child)
        total += child_total
        completed += child_completed

    return total, completed


class TaskEngine:
    """Coordinates employees, tasks, notifications, undo stack, and reporting."""

    def __init__(self, storage: StorageManager) -> None:
        self.storage = storage
        self._employees: dict[str, Employee] = {}
        self._tasks: dict[str, Task] = {}
        self._departments: set[str] = set()

        # Stack (LIFO) for recent reversible actions / undo history
        self.action_stack: list[dict[str, Any]] = []
        # Queue (FIFO) for pending employee notifications
        self.notification_queue: deque[dict[str, str]] = deque()

        self.reload()

    def reload(self) -> None:
        """Load employees and tasks from persistent storage into indexed dicts."""
        employees = self.storage.load_employees()
        tasks = self.storage.load_tasks()
        self._employees = {emp.user_id: emp for emp in employees}
        self._tasks = {task.task_id: task for task in tasks}
        self._departments = {emp.department for emp in employees}

    @property
    def employees_by_id(self) -> dict[str, Employee]:
        """Expose read-friendly mapping of employees for AuthService lookups."""
        return self._employees

    @property
    def departments(self) -> set[str]:
        """Return unique set of active departments."""
        return set(self._departments)

    def _persist_employees(self) -> None:
        ordered = sorted(self._employees.values(), key=lambda e: e.user_id)
        self.storage.save_employees(ordered)
        self._departments = {emp.department for emp in ordered}

    def _persist_tasks(self) -> None:
        ordered = sorted(self._tasks.values(), key=lambda t: t.task_id)
        self.storage.save_tasks(ordered)

    # -----------------------------------------------------------------------
    # Employee Management (Requirement A)
    # -----------------------------------------------------------------------
    @log_action("register_employee")
    @require_role("Admin")
    @require_permission(PERM_MANAGE_EMPLOYEES)
    def register_employee(
        self,
        current_user: User,
        name: str,
        email: str,
        password: str,
        department: str,
        designation: str,
    ) -> Employee:
        """Register a new employee with an auto-generated unique EMP### ID."""
        cleaned_email = email.strip().lower()
        for existing in self._employees.values():
            if existing.email == cleaned_email:
                raise ValidationError(f"Email '{cleaned_email}' is already registered.")

        new_id = Employee.generate_next_id(set(self._employees.keys()))
        employee = Employee(
            user_id=new_id,
            name=name,
            email=cleaned_email,
            password_hash=hash_password(password),
            department=department,
            designation=designation,
        )
        self._employees[new_id] = employee
        self._persist_employees()
        self.storage.append_audit_entry(
            current_user.user_id, "REGISTER_EMPLOYEE", f"Created {new_id} ({employee.name})"
        )
        return employee

    def get_employee(self, emp_id: str) -> Employee:
        """Fetch an employee by ID or raise RecordNotFoundError."""
        cleaned_id = validate_emp_id(emp_id)
        if cleaned_id not in self._employees:
            raise RecordNotFoundError(f"Employee '{cleaned_id}' not found.")
        return self._employees[cleaned_id]

    def list_employees(self, sort_by: str = "user_id") -> list[Employee]:
        """Return all employees sorted by a chosen attribute using lambda."""
        sort_keys: dict[str, Callable[[Employee], str]] = {
            "user_id": lambda e: e.user_id,
            "name": lambda e: e.name.lower(),
            "department": lambda e: e.department.lower(),
        }
        key_fn = sort_keys.get(sort_by, sort_keys["user_id"])
        return sorted(self._employees.values(), key=key_fn)

    def search_employees(self, query: str) -> list[Employee]:
        """Search employees by exact/partial ID or case-insensitive name."""
        cleaned = validate_non_empty(query, "Search query").lower()
        results = list(
            filter(
                lambda emp: cleaned in emp.user_id.lower() or cleaned in emp.name.lower(),
                self._employees.values(),
            )
        )
        return sorted(results, key=lambda e: e.user_id)

    @log_action("update_employee")
    @require_role("Admin")
    @require_permission(PERM_MANAGE_EMPLOYEES)
    def update_employee(self, current_user: User, emp_id: str, **updates: Any) -> Employee:
        """Update allowed employee fields dynamically via **kwargs."""
        employee = self.get_employee(emp_id)
        allowed_fields = {"name", "email", "department", "designation", "password", "is_active"}

        for field_name, value in updates.items():
            if field_name not in allowed_fields:
                raise ValidationError(f"Unsupported employee update field: '{field_name}'.")
            if value is None:
                continue
            if field_name == "email":
                cleaned_email = str(value).strip().lower()
                for other_id, other in self._employees.items():
                    if other_id != employee.user_id and other.email == cleaned_email:
                        raise ValidationError(f"Email '{cleaned_email}' belongs to another employee.")
                employee.email = cleaned_email
            elif field_name == "password":
                employee.password_hash = hash_password(str(value))
            elif field_name == "is_active":
                employee.is_active = bool(value)
            else:
                setattr(employee, field_name, value)

        employee.touch()
        self._persist_employees()
        self.storage.append_audit_entry(
            current_user.user_id, "UPDATE_EMPLOYEE", f"Updated {employee.user_id}"
        )
        return employee

    @log_action("delete_employee")
    @require_role("Admin")
    @require_permission(PERM_MANAGE_EMPLOYEES)
    def delete_employee(self, current_user: User, emp_id: str) -> Employee:
        """Delete an employee and unassign any tasks linked to them."""
        employee = self.get_employee(emp_id)
        del self._employees[employee.user_id]
        self._persist_employees()

        unassigned_count = 0
        for task in self._tasks.values():
            if task.assigned_to == employee.user_id:
                task.assigned_to = None
                task.touch()
                unassigned_count += 1
        if unassigned_count:
            self._persist_tasks()

        self.storage.append_audit_entry(
            current_user.user_id,
            "DELETE_EMPLOYEE",
            f"Deleted {employee.user_id}; unassigned {unassigned_count} task(s)",
        )
        return employee

    # -----------------------------------------------------------------------
    # Task Management (Requirement B)
    # -----------------------------------------------------------------------
    @log_action("create_task")
    @require_role("Admin")
    @require_permission(PERM_MANAGE_TASKS)
    def create_task(
        self,
        current_user: User,
        title: str,
        description: str,
        priority: str = "Medium",
        deadline: str = "",
        assigned_to: str | None = None,
        tags: set[str] | list[str] | None = None,
        subtasks: list[dict[str, Any]] | None = None,
    ) -> Task:
        """Create a new task with auto-generated TSK### ID and optional assignment."""
        assignee_id: str | None = None
        if assigned_to is not None and assigned_to.strip():
            emp = self.get_employee(assigned_to)
            if not emp.is_active:
                raise ValidationError(f"Cannot assign task to inactive employee '{emp.user_id}'.")
            assignee_id = emp.user_id

        new_id = Task.generate_next_id(set(self._tasks.keys()))
        task = Task(
            task_id=new_id,
            title=title,
            description=description,
            priority=priority,
            deadline=deadline,
            status="Pending",
            assigned_to=assignee_id,
            tags=tags,
            subtasks=subtasks,
        )
        self._tasks[new_id] = task
        self._persist_tasks()

        if assignee_id is not None:
            self._enqueue_notification(
                assignee_id,
                f"New task [{new_id}] '{task.title}' assigned (Due: {task.deadline}).",
            )

        self.storage.append_audit_entry(
            current_user.user_id, "CREATE_TASK", f"Created {new_id} ({task.title})"
        )
        return task

    def get_task(self, task_id: str) -> Task:
        """Fetch a task by ID or raise RecordNotFoundError."""
        cleaned_id = validate_task_id(task_id)
        if cleaned_id not in self._tasks:
            raise RecordNotFoundError(f"Task '{cleaned_id}' not found.")
        return self._tasks[cleaned_id]

    @log_action("assign_task")
    @require_role("Admin")
    @require_permission(PERM_MANAGE_TASKS)
    def assign_task(self, current_user: User, task_id: str, emp_id: str) -> Task:
        """Assign an existing task to an active employee and enqueue notification."""
        task = self.get_task(task_id)
        employee = self.get_employee(emp_id)
        if not employee.is_active:
            raise ValidationError(f"Employee '{employee.user_id}' is inactive.")

        previous_assignee = task.assigned_to
        task.assigned_to = employee.user_id
        task.touch()
        self._persist_tasks()

        self.action_stack.append(
            {
                "type": "assign",
                "task_id": task.task_id,
                "previous_assigned_to": previous_assignee,
            }
        )
        self._enqueue_notification(
            employee.user_id,
            f"Task [{task.task_id}] '{task.title}' assigned to you (Priority: {task.priority}).",
        )
        self.storage.append_audit_entry(
            current_user.user_id,
            "ASSIGN_TASK",
            f"Assigned {task.task_id} to {employee.user_id}",
        )
        return task

    @log_action("update_task")
    @require_role("Admin")
    @require_permission(PERM_MANAGE_TASKS)
    def update_task(self, current_user: User, task_id: str, **updates: Any) -> Task:
        """Admin update for task metadata (title, description, priority, deadline, status, tags)."""
        task = self.get_task(task_id)
        allowed_fields = {"title", "description", "priority", "deadline", "status", "tags"}

        for field_name, value in updates.items():
            if field_name not in allowed_fields:
                raise ValidationError(f"Unsupported task update field: '{field_name}'.")
            if value is None:
                continue
            if field_name == "status":
                self._apply_status_transition(task, str(value))
            elif field_name == "tags":
                task.tags = {str(t).strip().lower() for t in value if str(t).strip()}
            else:
                setattr(task, field_name, value)

        task.touch()
        self._persist_tasks()
        self.storage.append_audit_entry(
            current_user.user_id, "UPDATE_TASK", f"Updated {task.task_id}"
        )
        return task

    @log_action("update_task_status")
    @require_permission(PERM_UPDATE_OWN)
    def update_task_status(self, current_user: User, task_id: str, new_status: str) -> Task:
        """Update a task's status after verifying ownership and valid transition."""
        task = self.get_task(task_id)
        verify_task_ownership(current_user, task)

        previous_status = task.status
        self._apply_status_transition(task, new_status)
        task.touch()
        self._persist_tasks()

        # Push onto LIFO stack so recent status changes can be undone
        self.action_stack.append(
            {
                "type": "status_change",
                "task_id": task.task_id,
                "previous_status": previous_status,
                "new_status": task.status,
                "actor": current_user.user_id,
            }
        )
        self.storage.append_audit_entry(
            current_user.user_id,
            "UPDATE_TASK_STATUS",
            f"{task.task_id}: {previous_status} -> {task.status}",
        )
        return task

    @staticmethod
    def _apply_status_transition(task: Task, new_status: str) -> None:
        """Validate and apply a status transition on a Task."""
        target = validate_choice(new_status, STATUSES, "Status")
        if target == task.status:
            raise ValidationError(f"Task '{task.task_id}' is already '{target}'.")
        allowed = VALID_STATUS_TRANSITIONS.get(task.status, ())
        if target not in allowed:
            raise ValidationError(
                f"Invalid status transition from '{task.status}' to '{target}'. "
                f"Allowed: {', '.join(allowed)}."
            )
        task.status = target

    @log_action("undo_last_action")
    @require_role("Admin")
    def undo_last_action(self, current_user: User) -> str:
        """Pop the most recent action from the LIFO stack and revert it."""
        if not self.action_stack:
            raise ValidationError("Nothing to undo; action history stack is empty.")

        action = self.action_stack.pop()
        task = self.get_task(action["task_id"])

        if action["type"] == "status_change":
            task.status = action["previous_status"]
            task.touch()
            self._persist_tasks()
            msg = f"Reverted {task.task_id} status back to '{task.status}'."
        elif action["type"] == "assign":
            task.assigned_to = action["previous_assigned_to"]
            task.touch()
            self._persist_tasks()
            prev = task.assigned_to if task.assigned_to is not None else "Unassigned"
            msg = f"Reverted {task.task_id} assignment back to '{prev}'."
        else:
            msg = "Unknown action popped from stack."

        self.storage.append_audit_entry(current_user.user_id, "UNDO_ACTION", msg)
        return msg

    # -----------------------------------------------------------------------
    # Queue (Notifications) & Task Queries (Generators + Custom Iterator)
    # -----------------------------------------------------------------------
    def _enqueue_notification(self, emp_id: str, message: str) -> None:
        self.notification_queue.append({"emp_id": emp_id, "message": message})

    def consume_notifications(self, emp_id: str | None = None) -> list[str]:
        """Drain FIFO notifications for a specific employee (or all if None)."""
        delivered: list[str] = []
        remaining: deque[dict[str, str]] = deque()
        while self.notification_queue:
            item = self.notification_queue.popleft()
            if emp_id is None or item["emp_id"] == emp_id:
                delivered.append(item["message"])
            else:
                remaining.append(item)
        self.notification_queue = remaining
        return delivered

    def list_tasks(self, sort_by: str = "deadline") -> list[Task]:
        """Return all tasks sorted by deadline, priority, status, or task_id."""
        priority_rank = {"High": 0, "Medium": 1, "Low": 2}
        sort_keys: dict[str, Callable[[Task], Any]] = {
            "deadline": lambda t: (t.deadline, priority_rank[t.priority], t.task_id),
            "priority": lambda t: (priority_rank[t.priority], t.deadline, t.task_id),
            "status": lambda t: (t.status, t.deadline, t.task_id),
            "task_id": lambda t: t.task_id,
        }
        key_fn = sort_keys.get(sort_by, sort_keys["deadline"])
        return sorted(self._tasks.values(), key=key_fn)

    def iter_tasks(self, tasks: list[Task] | None = None) -> TaskCollection:
        """Return a custom TaskCollection iterator over tasks."""
        source = tasks if tasks is not None else self.list_tasks()
        return TaskCollection(source)

    def stream_tasks(
        self,
        *predicates: Callable[[Task], bool],
        status: str | None = None,
        priority: str | None = None,
        assigned_to: str | None = None,
        overdue_only: bool = False,
        reference_date: date | None = None,
    ) -> Iterator[Task]:
        """Generator yielding tasks matching optional filters and *predicates."""
        for task in self.list_tasks():
            if status is not None and task.status.lower() != status.lower():
                continue
            if priority is not None and task.priority.lower() != priority.lower():
                continue
            if assigned_to is not None and task.assigned_to != assigned_to:
                continue
            if overdue_only and not task.is_overdue(reference_date):
                continue
            if any(not pred(task) for pred in predicates):
                continue
            yield task

    def get_tasks_for_user(self, user: User, status_filter: str | None = None) -> list[Task]:
        """Return tasks visible to the given user (Employees see only their own)."""
        if user.role == "Admin":
            return list(self.stream_tasks(status=status_filter))
        return list(self.stream_tasks(assigned_to=user.user_id, status=status_filter))

    def get_employee_wise_tasks(self) -> dict[str, list[Task]]:
        """Group tasks into a dictionary keyed by Employee ID (plus 'Unassigned')."""
        grouped: dict[str, list[Task]] = {emp_id: [] for emp_id in sorted(self._employees)}
        unassigned: list[Task] = []
        for task in self.list_tasks():
            if task.assigned_to is not None and task.assigned_to in grouped:
                grouped[task.assigned_to].append(task)
            else:
                unassigned.append(task)
        if unassigned:
            grouped["Unassigned"] = unassigned
        return grouped

    # -----------------------------------------------------------------------
    # Reports & Tracking Metrics (Requirement C)
    # -----------------------------------------------------------------------
    def get_overdue_tasks(self, reference_date: date | None = None) -> list[Task]:
        """Identify all non-completed tasks past their deadline."""
        return list(self.stream_tasks(overdue_only=True, reference_date=reference_date))

    @require_role("Admin")
    @require_permission(PERM_VIEW_REPORTS)
    def generate_summary_report(
        self,
        current_user: User,
        reference_date: date | None = None,
    ) -> dict[str, Any]:
        """Calculate overall task counts, overdue tasks, and completion percentage."""
        tasks = list(self._tasks.values())
        total = len(tasks)
        completed = sum(1 for t in tasks if t.status == "Completed")
        in_progress = sum(1 for t in tasks if t.status == "In Progress")
        pending = sum(1 for t in tasks if t.status == "Pending")
        overdue_tasks = self.get_overdue_tasks(reference_date)
        completion_pct = round((completed / total) * 100, 2) if total > 0 else 0.0

        by_priority: dict[str, dict[str, int]] = {
            p: {"total": 0, "completed": 0, "overdue": 0} for p in PRIORITIES
        }
        subtask_total = 0
        subtask_completed = 0
        for task in tasks:
            by_priority[task.priority]["total"] += 1
            if task.status == "Completed":
                by_priority[task.priority]["completed"] += 1
            if task.is_overdue(reference_date):
                by_priority[task.priority]["overdue"] += 1
            t_items, c_items = count_task_items_recursive(task)
            subtask_total += t_items
            subtask_completed += c_items

        return {
            "total": total,
            "completed": completed,
            "in_progress": in_progress,
            "pending": pending,
            "overdue": len(overdue_tasks),
            "overdue_task_ids": [t.task_id for t in overdue_tasks],
            "completion_pct": completion_pct,
            "by_priority": by_priority,
            "recursive_item_counts": {
                "total_items": subtask_total,
                "completed_items": subtask_completed,
            },
        }

    @require_role("Admin")
    @require_permission(PERM_VIEW_REPORTS)
    def generate_employee_wise_report(
        self,
        current_user: User,
        reference_date: date | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Generate nested dictionary metrics per employee."""
        report: dict[str, dict[str, Any]] = {}
        grouped = self.get_employee_wise_tasks()

        for emp_id, emp in sorted(self._employees.items()):
            emp_tasks = grouped.get(emp_id, [])
            total = len(emp_tasks)
            completed = sum(1 for t in emp_tasks if t.status == "Completed")
            pending = sum(1 for t in emp_tasks if t.status == "Pending")
            in_progress = sum(1 for t in emp_tasks if t.status == "In Progress")
            overdue = sum(1 for t in emp_tasks if t.is_overdue(reference_date))
            pct = round((completed / total) * 100, 2) if total > 0 else 0.0

            report[emp_id] = {
                "name": emp.name,
                "department": emp.department,
                "designation": emp.designation,
                "total_assigned": total,
                "completed": completed,
                "in_progress": in_progress,
                "pending": pending,
                "overdue": overdue,
                "completion_pct": pct,
                "tasks": [t.summary() for t in emp_tasks],
            }
        return report

    @require_role("Admin")
    @require_permission(PERM_VIEW_REPORTS)
    def format_full_report(
        self,
        current_user: User,
        reference_date: date | None = None,
    ) -> str:
        """Build a printable multi-section text report."""
        summary = self.generate_summary_report(current_user, reference_date)
        emp_report = self.generate_employee_wise_report(current_user, reference_date)
        overdue = self.get_overdue_tasks(reference_date)

        lines = [
            "============================================================",
            "         EMPLOYEE TASK MANAGEMENT - SUMMARY REPORT",
            "============================================================",
            f"Total Tasks        : {summary['total']}",
            f"Completed Tasks    : {summary['completed']}",
            f"In Progress Tasks  : {summary['in_progress']}",
            f"Pending Tasks      : {summary['pending']}",
            f"Overdue Tasks      : {summary['overdue']}",
            f"Completion Rate    : {summary['completion_pct']}%",
            "",
            "--- Priority Breakdown ---",
        ]
        for prio, stats in summary["by_priority"].items():
            lines.append(
                f"  {prio:<7}: Total={stats['total']}, Completed={stats['completed']}, "
                f"Overdue={stats['overdue']}"
            )

        lines.append("")
        lines.append("--- Overdue Tasks ---")
        if overdue:
            for task in self.iter_tasks(overdue):
                lines.append(f"  * {task.summary()}")
        else:
            lines.append("  None")

        lines.append("")
        lines.append("--- Employee-Wise Task Report ---")
        if not emp_report:
            lines.append("  No employees registered.")
        for emp_id, info in emp_report.items():
            lines.append(
                f"  {emp_id} - {info['name']} ({info['department']}): "
                f"Total={info['total_assigned']}, Done={info['completed']}, "
                f"InProg={info['in_progress']}, Pending={info['pending']}, "
                f"Overdue={info['overdue']} ({info['completion_pct']}%)"
            )
        lines.append("============================================================")
        return "\n".join(lines)
