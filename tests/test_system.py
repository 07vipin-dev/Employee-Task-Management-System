"""Unit and integration tests for all Employee Task Management System modules."""

from __future__ import annotations

import logging
import tempfile
import unittest
from datetime import date
from pathlib import Path

from auth import AuthService, hash_password, verify_task_ownership
from menus import ConsoleMenuApp
from models import (
    PERM_MANAGE_EMPLOYEES,
    PERM_UPDATE_OWN,
    Admin,
    AuthenticationError,
    AuthorizationError,
    BaseEntity,
    Employee,
    RecordNotFoundError,
    StorageError,
    Task,
    TaskCollection,
    ValidationError,
    validate_date,
    validate_email,
    validate_emp_id,
)
from storage import StorageManager
from task_engine import TaskEngine, count_task_items_recursive


def _close_etms_loggers() -> None:
    """Release file handles on Windows before TemporaryDirectory cleanup."""
    logger = logging.getLogger("etms")
    for handler in list(logger.handlers):
        handler.close()
        logger.removeHandler(handler)


class TestModels(unittest.TestCase):
    """Independent tests for models, validation, OOP, and iterators."""

    def test_validation_helpers(self) -> None:
        self.assertEqual(validate_email("Alice@Company.COM"), "alice@company.com")
        self.assertEqual(validate_date("2026-12-31"), "2026-12-31")
        self.assertEqual(validate_emp_id("emp007"), "EMP007")

        with self.assertRaises(ValidationError):
            validate_email("not-an-email")
        with self.assertRaises(ValidationError):
            validate_date("31-12-2026")
        with self.assertRaises(ValidationError):
            validate_date("2026-02-30")
        with self.assertRaises(ValidationError):
            validate_emp_id("USER1")

    def test_oop_hierarchy_mro_and_permissions(self) -> None:
        with self.assertRaises(TypeError):
            BaseEntity()  # type: ignore[abstract]

        emp = Employee(
            user_id="EMP001",
            name="Alice",
            email="alice@company.com",
            password_hash=hash_password("secret"),
            department="Engineering",
            designation="Developer",
        )
        admin = Admin(
            user_id="ADM001",
            name="Boss",
            email="boss@company.com",
            password_hash=hash_password("admin123"),
        )
        self.assertIn("AuditableMixin", [cls.__name__ for cls in Employee.__mro__])
        self.assertTrue(emp.has_permission(PERM_UPDATE_OWN))
        self.assertFalse(emp.has_permission(PERM_MANAGE_EMPLOYEES))
        self.assertTrue(admin.has_permission(PERM_MANAGE_EMPLOYEES))
        self.assertIn("Engineering", emp.summary())

    def test_task_collection_iterator_and_overdue(self) -> None:
        t1 = Task("TSK001", "Fix Bug", "Null pointer", "High", "2026-10-01", "Pending")
        t2 = Task("TSK002", "Write Docs", "API docs", "Low", "2026-10-01", "Completed")
        self.assertTrue(t1.is_overdue(reference_date=date(2026, 11, 1)))
        self.assertFalse(t2.is_overdue(reference_date=date(2026, 11, 1)))

        collection = TaskCollection([t1, t2])
        ids = [task.task_id for task in collection]
        self.assertEqual(ids, ["TSK001", "TSK002"])


class TestStorageAndAuth(unittest.TestCase):
    """Tests for StorageManager persistence, error handling, and AuthService."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = StorageManager(data_dir=self.tmp.name)
        self.auth = AuthService(self.storage)

    def tearDown(self) -> None:
        _close_etms_loggers()
        self.tmp.cleanup()

    def test_default_admin_seeded_and_login(self) -> None:
        admin = self.auth.login_admin("ADM001", "admin123")
        self.assertEqual(admin.role, "Admin")
        with self.assertRaises(AuthenticationError):
            self.auth.login_admin("ADM001", "wrongpass")

    def test_corrupt_json_raises_storage_error(self) -> None:
        self.storage.tasks_file.write_text("{corrupt json", encoding="utf-8")
        with self.assertRaises(StorageError):
            self.storage.load_tasks()

    def test_missing_file_recovers_cleanly(self) -> None:
        self.storage.employees_file.unlink()
        self.assertEqual(self.storage.load_employees(), [])
        self.assertTrue(self.storage.employees_file.exists())


class TestTaskEngineWorkflow(unittest.TestCase):
    """Integration tests for TaskEngine CRUD, access control, stack/queue, reports."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = StorageManager(data_dir=self.tmp.name)
        self.auth = AuthService(self.storage)
        self.engine = TaskEngine(self.storage)
        self.admin = self.auth.login_admin("ADM001", "admin123")

    def tearDown(self) -> None:
        _close_etms_loggers()
        self.tmp.cleanup()

    def test_employee_crud_and_persistence_across_restart(self) -> None:
        e1 = self.engine.register_employee(
            self.admin, "Alice Smith", "alice@co.com", "pass1", "Engineering", "Backend Dev"
        )
        e2 = self.engine.register_employee(
            self.admin, "Bob Jones", "bob@co.com", "pass2", "QA", "QA Engineer"
        )
        self.assertEqual(e1.user_id, "EMP001")
        self.assertEqual(e2.user_id, "EMP002")

        # Duplicate email rejected
        with self.assertRaises(ValidationError):
            self.engine.register_employee(
                self.admin, "Alice 2", "alice@co.com", "pass3", "Engineering", "Dev"
            )

        # Search and update
        self.assertEqual(len(self.engine.search_employees("alice")), 1)
        self.engine.update_employee(self.admin, "EMP001", designation="Senior Dev")

        # Simulate application restart
        restarted_engine = TaskEngine(StorageManager(data_dir=self.tmp.name))
        reloaded_e1 = restarted_engine.get_employee("EMP001")
        self.assertEqual(reloaded_e1.designation, "Senior Dev")

        # Delete employee unassigns their tasks
        t1 = restarted_engine.create_task(
            self.admin, "API Auth", "Add JWT", "High", "2026-12-10", assigned_to="EMP002"
        )
        restarted_engine.delete_employee(self.admin, "EMP002")
        self.assertIsNone(restarted_engine.get_task(t1.task_id).assigned_to)
        with self.assertRaises(RecordNotFoundError):
            restarted_engine.get_employee("EMP002")

    def test_ownership_status_transitions_stack_queue_and_reports(self) -> None:
        e1 = self.engine.register_employee(
            self.admin, "Alice", "alice@co.com", "pass1", "Engineering", "Dev"
        )
        e2 = self.engine.register_employee(
            self.admin, "Bob", "bob@co.com", "pass2", "Engineering", "Dev"
        )
        t1 = self.engine.create_task(
            self.admin,
            "Build CLI",
            "Create modular CLI",
            "High",
            "2026-11-01",
            tags=["python", "cli"],
            subtasks=[
                {"title": "models", "status": "Completed", "subtasks": []},
                {"title": "storage", "status": "Pending", "subtasks": []},
            ],
        )
        self.engine.create_task(
            self.admin, "Write Tests", "Unit tests", "Medium", "2026-12-20", assigned_to="EMP002"
        )
        self.engine.assign_task(self.admin, t1.task_id, e1.user_id)

        # FIFO Queue notification delivered to Alice
        alice_notes = self.engine.consume_notifications(e1.user_id)
        self.assertEqual(len(alice_notes), 1)
        self.assertIn("TSK001", alice_notes[0])

        # Bob cannot update Alice's task
        with self.assertRaises(AuthorizationError):
            self.engine.update_task_status(e2, t1.task_id, "In Progress")

        # Employee role cannot register employees
        with self.assertRaises(AuthorizationError):
            self.engine.register_employee(e1, "Eve", "eve@co.com", "p", "HR", "Recruiter")

        # Alice updates her own task and Admin undoes via LIFO stack
        self.engine.update_task_status(e1, t1.task_id, "In Progress")
        self.engine.update_task_status(e1, t1.task_id, "Completed")
        self.assertEqual(self.engine.get_task(t1.task_id).status, "Completed")

        self.engine.undo_last_action(self.admin)
        self.assertEqual(self.engine.get_task(t1.task_id).status, "In Progress")

        # Recursive subtask count: 1 parent + 2 children = 3 total, 1 completed
        total_items, completed_items = count_task_items_recursive(self.engine.get_task(t1.task_id))
        self.assertEqual((total_items, completed_items), (3, 1))

        # Summary & employee-wise reports with fixed reference date
        summary = self.engine.generate_summary_report(
            self.admin, reference_date=date(2026, 11, 26)
        )
        self.assertEqual(summary["total"], 2)
        self.assertEqual(summary["overdue"], 1)  # TSK001 due 2026-11-01 & In Progress
        self.assertEqual(summary["completion_pct"], 0.0)

        emp_report = self.engine.generate_employee_wise_report(
            self.admin, reference_date=date(2026, 11, 26)
        )
        self.assertEqual(emp_report["EMP001"]["overdue"], 1)
        self.assertEqual(emp_report["EMP002"]["pending"], 1)

        # Verify audit log append worked
        audit_text = self.storage.audit_log_file.read_text(encoding="utf-8")
        self.assertIn("ASSIGN_TASK", audit_text)
        self.assertIn("UPDATE_TASK_STATUS", audit_text)


class TestMenusCLI(unittest.TestCase):
    """End-to-end scripted CLI menu flow test."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = StorageManager(data_dir=self.tmp.name)
        self.auth = AuthService(self.storage)
        self.engine = TaskEngine(self.storage)

    def tearDown(self) -> None:
        _close_etms_loggers()
        self.tmp.cleanup()

    def test_scripted_admin_and_employee_session(self) -> None:
        inputs = iter(
            [
                # Admin login
                "1", "ADM001", "admin123",
                # Register employee
                "1", "Charlie", "charlie@co.com", "pw123", "DevOps", "SRE",
                # Create & assign task
                "3", "Deploy", "Deploy v1", "High", "2026-12-15", "deploy", "EMP001",
                # Logout Admin
                "8",
                # Employee login
                "2", "EMP001", "pw123",
                # View assigned tasks, update status, view completed, logout
                "2",
                "3", "TSK001", "Completed",
                "4",
                "5",
                # Exit main menu
                "3",
            ]
        )
        outputs: list[str] = []
        app = ConsoleMenuApp(
            auth=self.auth,
            engine=self.engine,
            input_fn=lambda _: next(inputs),
            output_fn=outputs.append,
        )
        app.run()

        full_output = "\n".join(outputs)
        self.assertIn("Registered [EMP001] Charlie", full_output)
        self.assertIn("Created [TSK001] Deploy", full_output)
        self.assertIn("My Completed Tasks (1)", full_output)
        self.assertIn("Goodbye!", full_output)


if __name__ == "__main__":
    unittest.main()
