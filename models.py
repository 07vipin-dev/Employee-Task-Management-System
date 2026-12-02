"""Data models, validation helpers, custom exceptions, and iterators.

Demonstrates Core Python OOP concepts:
- Abstraction (abc.ABC)
- Encapsulation (@property getters/setters)
- Multilevel & multiple inheritance with super() and MRO
- Polymorphism and method overriding
- Bitwise permission flags
- Custom iterator (__iter__ / __next__)
- Regular expressions (re) for field validation
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from datetime import date, datetime
from typing import Any, Iterator

# Fixed tuple choices (immutable sequences)
PRIORITIES: tuple[str, ...] = ("Low", "Medium", "High")
STATUSES: tuple[str, ...] = ("Pending", "In Progress", "Completed")
ROLES: tuple[str, ...] = ("Admin", "Employee")

# Allowed status transitions mapping
VALID_STATUS_TRANSITIONS: dict[str, tuple[str, ...]] = {
    "Pending": ("In Progress", "Completed"),
    "In Progress": ("Pending", "Completed"),
    "Completed": ("In Progress",),
}

# Bitwise permission flags (combined with |, checked with &)
PERM_VIEW_OWN: int = 1 << 0         # 1
PERM_UPDATE_OWN: int = 1 << 1       # 2
PERM_MANAGE_EMPLOYEES: int = 1 << 2  # 4
PERM_MANAGE_TASKS: int = 1 << 3     # 8
PERM_VIEW_REPORTS: int = 1 << 4     # 16

EMPLOYEE_PERMISSIONS: int = PERM_VIEW_OWN | PERM_UPDATE_OWN
ADMIN_PERMISSIONS: int = (
    PERM_VIEW_OWN
    | PERM_UPDATE_OWN
    | PERM_MANAGE_EMPLOYEES
    | PERM_MANAGE_TASKS
    | PERM_VIEW_REPORTS
)

# Compiled regex patterns for strict input validation
EMP_ID_PATTERN = re.compile(r"^EMP\d{3,}$")
ADMIN_ID_PATTERN = re.compile(r"^ADM\d{3,}$")
TASK_ID_PATTERN = re.compile(r"^TSK\d{3,}$")
EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# Custom Exception Hierarchy
# ---------------------------------------------------------------------------
class ETMSException(Exception):
    """Base exception for the Employee Task Management System."""


class ValidationError(ETMSException):
    """Raised when input data fails validation rules."""


class AuthenticationError(ETMSException):
    """Raised when login credentials are invalid or user is not logged in."""


class AuthorizationError(ETMSException):
    """Raised when a user lacks permission or ownership for an action."""


class RecordNotFoundError(ETMSException):
    """Raised when a requested employee or task record does not exist."""


class StorageError(ETMSException):
    """Raised when reading or writing persistent storage fails."""


# ---------------------------------------------------------------------------
# Validation Helpers (using regex and datetime)
# ---------------------------------------------------------------------------
def validate_non_empty(value: str, field_name: str) -> str:
    """Ensure a string is non-empty after stripping whitespace."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} cannot be empty.")
    return value.strip()


def validate_email(email: str) -> str:
    """Validate email address format using regex."""
    cleaned = validate_non_empty(email, "Email").lower()
    if not EMAIL_PATTERN.match(cleaned):
        raise ValidationError(f"Invalid email format: '{email}'.")
    return cleaned


def validate_date(date_str: str, field_name: str = "Deadline") -> str:
    """Validate YYYY-MM-DD format via regex and calendar correctness."""
    cleaned = validate_non_empty(date_str, field_name)
    if not DATE_PATTERN.match(cleaned):
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format.")
    try:
        date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValidationError(f"{field_name} is not a valid calendar date: '{cleaned}'.") from exc
    return cleaned


def validate_choice(value: str, choices: tuple[str, ...], field_name: str) -> str:
    """Validate membership in a fixed tuple of allowed choices (case-insensitive)."""
    cleaned = validate_non_empty(value, field_name)
    lookup = {item.lower(): item for item in choices}
    if cleaned.lower() not in lookup:
        raise ValidationError(
            f"Invalid {field_name} '{value}'. Allowed values: {', '.join(choices)}."
        )
    return lookup[cleaned.lower()]


def validate_emp_id(emp_id: str) -> str:
    """Validate employee ID format (e.g., EMP001)."""
    cleaned = validate_non_empty(emp_id, "Employee ID").upper()
    if not EMP_ID_PATTERN.match(cleaned):
        raise ValidationError(f"Invalid Employee ID '{emp_id}'. Expected format like EMP001.")
    return cleaned


def validate_task_id(task_id: str) -> str:
    """Validate task ID format (e.g., TSK001)."""
    cleaned = validate_non_empty(task_id, "Task ID").upper()
    if not TASK_ID_PATTERN.match(cleaned):
        raise ValidationError(f"Invalid Task ID '{task_id}'. Expected format like TSK001.")
    return cleaned


# ---------------------------------------------------------------------------
# Base Classes & Mixins (Abstraction, Inheritance, Mixin MRO)
# ---------------------------------------------------------------------------
class BaseEntity(ABC):
    """Abstract base class for all persistent domain entities."""

    @abstractmethod
    def to_dict(self) -> dict[str, Any]:
        """Serialize the entity to a JSON-compatible dictionary."""

    @classmethod
    @abstractmethod
    def from_dict(cls, data: dict[str, Any]) -> BaseEntity:
        """Deserialize an entity from a dictionary."""

    @abstractmethod
    def summary(self) -> str:
        """Return a concise single-line human-readable representation."""


class AuditableMixin:
    """Mixin adding creation and update timestamps via cooperative super()."""

    def __init__(
        self,
        *args: Any,
        created_at: str | None = None,
        updated_at: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        now = datetime.now().isoformat(timespec="seconds")
        self.created_at: str = created_at or now
        self.updated_at: str = updated_at or now

    def touch(self) -> None:
        """Refresh the updated_at timestamp."""
        self.updated_at = datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# User Hierarchy (Multilevel & Hierarchical Inheritance)
# ---------------------------------------------------------------------------
class User(BaseEntity):
    """Base user class representing an authenticated system actor."""

    # Class variable shared across all User instances
    total_users_created: int = 0

    def __init__(
        self,
        user_id: str,
        name: str,
        email: str,
        password_hash: str,
        role: str,
        permissions: int = PERM_VIEW_OWN,
    ) -> None:
        self._user_id = validate_non_empty(user_id, "User ID").upper()
        self.name = name  # Invokes setter for validation
        self.email = email  # Invokes setter for validation
        self._password_hash = validate_non_empty(password_hash, "Password")
        self._role = validate_choice(role, ROLES, "Role")
        self._permissions = int(permissions)
        User.total_users_created += 1

    # Encapsulation via properties
    @property
    def user_id(self) -> str:
        return self._user_id

    @property
    def name(self) -> str:
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = validate_non_empty(value, "Name")

    @property
    def email(self) -> str:
        return self._email

    @email.setter
    def email(self, value: str) -> None:
        self._email = validate_email(value)

    @property
    def password_hash(self) -> str:
        return self._password_hash

    @password_hash.setter
    def password_hash(self, value: str) -> None:
        self._password_hash = validate_non_empty(value, "Password")

    @property
    def role(self) -> str:
        return self._role

    @property
    def permissions(self) -> int:
        return self._permissions

    def has_permission(self, flag: int) -> bool:
        """Check bitwise permission flag."""
        return (self._permissions & flag) == flag

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self._user_id,
            "name": self._name,
            "email": self._email,
            "password_hash": self._password_hash,
            "role": self._role,
            "permissions": self._permissions,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> User:
        return cls(
            user_id=data["user_id"],
            name=data["name"],
            email=data["email"],
            password_hash=data["password_hash"],
            role=data["role"],
            permissions=data.get("permissions", PERM_VIEW_OWN),
        )

    def summary(self) -> str:
        return f"[{self._user_id}] {self._name} ({self._role})"


class Admin(AuditableMixin, User):
    """Administrator user with full system permissions.

    MRO: Admin -> AuditableMixin -> User -> BaseEntity -> ABC -> object
    """

    def __init__(
        self,
        user_id: str,
        name: str,
        email: str,
        password_hash: str,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> None:
        if not ADMIN_ID_PATTERN.match(user_id.strip().upper()):
            raise ValidationError(f"Invalid Admin ID '{user_id}'. Expected format like ADM001.")
        super().__init__(
            created_at=created_at,
            updated_at=updated_at,
            user_id=user_id,
            name=name,
            email=email,
            password_hash=password_hash,
            role="Admin",
            permissions=ADMIN_PERMISSIONS,
        )

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update({"created_at": self.created_at, "updated_at": self.updated_at})
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Admin:
        return cls(
            user_id=data["user_id"],
            name=data["name"],
            email=data["email"],
            password_hash=data["password_hash"],
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )


class Employee(AuditableMixin, User):
    """Employee domain model inheriting from AuditableMixin and User.

    MRO: Employee -> AuditableMixin -> User -> BaseEntity -> ABC -> object
    """

    def __init__(
        self,
        user_id: str,
        name: str,
        email: str,
        password_hash: str,
        department: str,
        designation: str,
        is_active: bool = True,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> None:
        validated_id = validate_emp_id(user_id)
        super().__init__(
            created_at=created_at,
            updated_at=updated_at,
            user_id=validated_id,
            name=name,
            email=email,
            password_hash=password_hash,
            role="Employee",
            permissions=EMPLOYEE_PERMISSIONS,
        )
        self.department = department
        self.designation = designation
        self.is_active = bool(is_active)

    @property
    def department(self) -> str:
        return self._department

    @department.setter
    def department(self, value: str) -> None:
        self._department = validate_non_empty(value, "Department")

    @property
    def designation(self) -> str:
        return self._designation

    @designation.setter
    def designation(self, value: str) -> None:
        self._designation = validate_non_empty(value, "Designation")

    @staticmethod
    def generate_next_id(existing_ids: set[str]) -> str:
        """Generate the next unique EMP### ID from a set of existing IDs."""
        max_num = 0
        for emp_id in existing_ids:
            if EMP_ID_PATTERN.match(emp_id):
                max_num = max(max_num, int(emp_id[3:]))
        return f"EMP{max_num + 1:03d}"

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data.update(
            {
                "department": self._department,
                "designation": self._designation,
                "is_active": self.is_active,
                "created_at": self.created_at,
                "updated_at": self.updated_at,
            }
        )
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Employee:
        return cls(
            user_id=data["user_id"],
            name=data["name"],
            email=data["email"],
            password_hash=data["password_hash"],
            department=data["department"],
            designation=data["designation"],
            is_active=data.get("is_active", True),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )

    def summary(self) -> str:
        """Override User.summary (polymorphism) with department & designation."""
        status = "Active" if self.is_active else "Inactive"
        return (
            f"[{self.user_id}] {self.name} | {self._department} - {self._designation} "
            f"| {self.email} ({status})"
        )


# ---------------------------------------------------------------------------
# Task Model
# ---------------------------------------------------------------------------
class Task(AuditableMixin, BaseEntity):
    """Task entity supporting priorities, deadlines, status, tags, and subtasks."""

    def __init__(
        self,
        task_id: str,
        title: str,
        description: str,
        priority: str = "Medium",
        deadline: str = "",
        status: str = "Pending",
        assigned_to: str | None = None,
        tags: set[str] | list[str] | None = None,
        subtasks: list[dict[str, Any]] | None = None,
        created_at: str | None = None,
        updated_at: str | None = None,
    ) -> None:
        super().__init__(created_at=created_at, updated_at=updated_at)
        self._task_id = validate_task_id(task_id)
        self.title = title
        self.description = description
        self.priority = priority
        self.deadline = deadline
        self.status = status
        self.assigned_to = validate_emp_id(assigned_to) if assigned_to is not None else None
        # Store unique lowercase tags using a set
        self.tags: set[str] = {t.strip().lower() for t in (tags or ()) if t and t.strip()}
        self.subtasks: list[dict[str, Any]] = list(subtasks) if subtasks else []

    @property
    def task_id(self) -> str:
        return self._task_id

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        self._title = validate_non_empty(value, "Task Title")

    @property
    def description(self) -> str:
        return self._description

    @description.setter
    def description(self, value: str) -> None:
        self._description = validate_non_empty(value, "Task Description")

    @property
    def priority(self) -> str:
        return self._priority

    @priority.setter
    def priority(self, value: str) -> None:
        self._priority = validate_choice(value, PRIORITIES, "Priority")

    @property
    def deadline(self) -> str:
        return self._deadline

    @deadline.setter
    def deadline(self, value: str) -> None:
        self._deadline = validate_date(value, "Deadline")

    @property
    def status(self) -> str:
        return self._status

    @status.setter
    def status(self, value: str) -> None:
        self._status = validate_choice(value, STATUSES, "Status")

    def is_overdue(self, reference_date: date | None = None) -> bool:
        """Return True when a non-completed task's deadline has passed."""
        if self._status == "Completed":
            return False
        today = reference_date if reference_date is not None else date.today()
        return date.fromisoformat(self._deadline) < today

    @staticmethod
    def generate_next_id(existing_ids: set[str]) -> str:
        """Generate the next unique TSK### ID from a set of existing IDs."""
        max_num = 0
        for task_id in existing_ids:
            if TASK_ID_PATTERN.match(task_id):
                max_num = max(max_num, int(task_id[3:]))
        return f"TSK{max_num + 1:03d}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self._task_id,
            "title": self._title,
            "description": self._description,
            "priority": self._priority,
            "deadline": self._deadline,
            "status": self._status,
            "assigned_to": self.assigned_to,
            "tags": sorted(self.tags),
            "subtasks": self.subtasks,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Task:
        return cls(
            task_id=data["task_id"],
            title=data["title"],
            description=data["description"],
            priority=data.get("priority", "Medium"),
            deadline=data["deadline"],
            status=data.get("status", "Pending"),
            assigned_to=data.get("assigned_to"),
            tags=data.get("tags", []),
            subtasks=data.get("subtasks", []),
            created_at=data.get("created_at"),
            updated_at=data.get("updated_at"),
        )

    def summary(self) -> str:
        assignee = self.assigned_to if self.assigned_to is not None else "Unassigned"
        overdue_tag = " [OVERDUE]" if self.is_overdue() else ""
        return (
            f"[{self._task_id}] {self._title} | Priority: {self._priority} | "
            f"Status: {self._status} | Due: {self._deadline}{overdue_tag} | "
            f"Assigned: {assignee}"
        )


# ---------------------------------------------------------------------------
# Custom Iterator
# ---------------------------------------------------------------------------
class TaskCollection:
    """Custom iterable/iterator over a list of Task objects."""

    def __init__(self, tasks: list[Task]) -> None:
        self._tasks = list(tasks)
        self._index = 0

    def __iter__(self) -> Iterator[Task]:
        self._index = 0
        return self

    def __next__(self) -> Task:
        if self._index >= len(self._tasks):
            raise StopIteration
        task = self._tasks[self._index]
        self._index += 1
        return task

    def __len__(self) -> int:
        return len(self._tasks)
