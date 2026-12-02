"""Authentication, role/permission decorators, and task ownership checks.

Demonstrates Core Python concepts:
- Decorators with functools.wraps, *args, and **kwargs
- Bitwise permission flag verification (&)
- Membership (in / not in) and identity (is / is not) operators
- Composition with StorageManager
"""

from __future__ import annotations

import functools
import hashlib
import logging
import time
from typing import Any, Callable, TypeVar

from models import (
    Admin,
    AuthenticationError,
    AuthorizationError,
    Employee,
    Task,
    User,
    validate_non_empty,
)
from storage import StorageManager

F = TypeVar("F", bound=Callable[..., Any])


def hash_password(password: str) -> str:
    """Hash a plain-text password with SHA-256."""
    cleaned = validate_non_empty(password, "Password")
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plain-text password against a stored SHA-256 hex digest."""
    if not plain_password:
        return False
    return hashlib.sha256(plain_password.encode("utf-8")).hexdigest() == password_hash


# ---------------------------------------------------------------------------
# Decorators (Auth, Permissions, and Logging/Timing)
# ---------------------------------------------------------------------------
def require_role(*allowed_roles: str) -> Callable[[F], F]:
    """Decorator enforcing that current_user has one of the allowed roles."""

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            current_user = _extract_current_user(args, kwargs)
            if current_user is None:
                raise AuthenticationError("Authentication required. Please log in first.")
            if current_user.role not in allowed_roles:
                raise AuthorizationError(
                    f"Access denied for role '{current_user.role}'. "
                    f"Required: {', '.join(allowed_roles)}."
                )
            return func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


def require_permission(flag: int) -> Callable[[F], F]:
    """Decorator enforcing a bitwise permission flag on current_user."""

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            current_user = _extract_current_user(args, kwargs)
            if current_user is None:
                raise AuthenticationError("Authentication required. Please log in first.")
            if not current_user.has_permission(flag):
                raise AuthorizationError(
                    f"User '{current_user.user_id}' lacks required permission flag ({flag})."
                )
            return func(*args, **kwargs)

        return wrapper  # type: ignore[return-value]

    return decorator


def log_action(action_name: str) -> Callable[[F], F]:
    """Decorator that logs service calls and execution duration."""

    def decorator(func: F) -> F:
        @functools.wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            logger = logging.getLogger("etms")
            start = time.perf_counter()
            try:
                result = func(*args, **kwargs)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - start) * 1000
                logger.warning("%s failed in %.2fms: %s", action_name, elapsed_ms, exc)
                raise
            else:
                elapsed_ms = (time.perf_counter() - start) * 1000
                logger.info("%s succeeded in %.2fms", action_name, elapsed_ms)
                return result

        return wrapper  # type: ignore[return-value]

    return decorator


def _extract_current_user(args: tuple[Any, ...], kwargs: dict[str, Any]) -> User | None:
    """Resolve current_user from keyword args or method positional args."""
    if "current_user" in kwargs:
        return kwargs["current_user"]
    # Methods receive (self, current_user, ...); standalone functions receive (current_user, ...)
    for arg in args:
        if isinstance(arg, User):
            return arg
    return None


def verify_task_ownership(user: User, task: Task) -> None:
    """Ensure Employees can only view or modify tasks assigned to them."""
    if user.role == "Admin":
        return
    if task.assigned_to is None or task.assigned_to != user.user_id:
        raise AuthorizationError(
            f"Access denied: Task '{task.task_id}' is not assigned to '{user.user_id}'."
        )


# ---------------------------------------------------------------------------
# Authentication Service
# ---------------------------------------------------------------------------
class AuthService:
    """Handles Admin and Employee authentication backed by StorageManager."""

    DEFAULT_ADMIN_ID = "ADM001"
    DEFAULT_ADMIN_EMAIL = "admin@company.com"
    DEFAULT_ADMIN_PASS = "admin123"

    def __init__(self, storage: StorageManager) -> None:
        self.storage = storage
        self._admins: dict[str, Admin] = {}
        self._load_or_seed_admins()

    def _load_or_seed_admins(self) -> None:
        """Load admins from storage or create a default Admin on first run."""
        admins = self.storage.load_admins()
        if not admins:
            default_admin = Admin(
                user_id=self.DEFAULT_ADMIN_ID,
                name="System Admin",
                email=self.DEFAULT_ADMIN_EMAIL,
                password_hash=hash_password(self.DEFAULT_ADMIN_PASS),
            )
            admins = [default_admin]
            self.storage.save_admins(admins)
            self.storage.logger.info("Seeded default admin account (%s).", self.DEFAULT_ADMIN_ID)
        self._admins = {admin.user_id: admin for admin in admins}

    def login_admin(self, identifier: str, password: str) -> Admin:
        """Authenticate an Admin by user ID (e.g., ADM001) or email."""
        cleaned_id = validate_non_empty(identifier, "Admin ID or Email").strip()
        matched_admin = self._find_user_by_identifier(self._admins, cleaned_id)
        if matched_admin is None or not verify_password(password, matched_admin.password_hash):
            self.storage.append_audit_entry(cleaned_id, "ADMIN_LOGIN_FAILED", "Invalid credentials")
            raise AuthenticationError("Invalid Admin credentials.")
        self.storage.append_audit_entry(matched_admin.user_id, "ADMIN_LOGIN", "Logged in")
        return matched_admin

    def login_employee(
        self,
        identifier: str,
        password: str,
        employees_by_id: dict[str, Employee],
    ) -> Employee:
        """Authenticate an Employee by employee ID (e.g., EMP001) or email."""
        cleaned_id = validate_non_empty(identifier, "Employee ID or Email").strip()
        matched_emp = self._find_user_by_identifier(employees_by_id, cleaned_id)
        if matched_emp is None or not verify_password(password, matched_emp.password_hash):
            self.storage.append_audit_entry(cleaned_id, "EMPLOYEE_LOGIN_FAILED", "Invalid credentials")
            raise AuthenticationError("Invalid Employee credentials.")
        if not matched_emp.is_active:
            raise AuthorizationError(
                f"Employee account '{matched_emp.user_id}' is inactive. Contact Admin."
            )
        self.storage.append_audit_entry(matched_emp.user_id, "EMPLOYEE_LOGIN", "Logged in")
        return matched_emp

    @staticmethod
    def _find_user_by_identifier(users_map: dict[str, Any], identifier: str) -> Any | None:
        """Lookup user by exact ID (case-insensitive) or email address."""
        upper_id = identifier.upper()
        if upper_id in users_map:
            return users_map[upper_id]
        lower_email = identifier.lower()
        for user in users_map.values():
            if user.email.lower() == lower_email:
                return user
        return None
