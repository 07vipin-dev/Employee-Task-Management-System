"""Console menu interface for Main, Admin, and Employee workflows.

Accepts injectable input/output functions for clean standalone testing
while using standard input() and print() in normal CLI execution.
"""

from __future__ import annotations

from typing import Callable

from auth import AuthService
from models import (
    PRIORITIES,
    STATUSES,
    Admin,
    Employee,
    ETMSException,
    User,
)
from task_engine import TaskEngine


class ConsoleMenuApp:
    """Interactive CLI controller coordinating menus and user prompts."""

    def __init__(
        self,
        auth: AuthService,
        engine: TaskEngine,
        input_fn: Callable[[str], str] = input,
        output_fn: Callable[[str], None] = print,
    ) -> None:
        self.auth = auth
        self.engine = engine
        self._input = input_fn
        self._output = output_fn
        self.current_user: User | None = None

    def _prompt(self, label: str, required: bool = True) -> str:
        """Prompt the user for text input."""
        value = self._input(label).strip()
        if required and not value:
            raise ValueError("Input cannot be empty.")
        return value

    def _print_header(self, title: str) -> None:
        self._output("")
        self._output("=" * 55)
        self._output(f"  {title}")
        self._output("=" * 55)

    # -----------------------------------------------------------------------
    # Main Menu
    # -----------------------------------------------------------------------
    def run(self) -> None:
        """Main application event loop."""
        self._print_header("EMPLOYEE TASK MANAGEMENT SYSTEM")
        self._output("Default Admin -> ID: ADM001 | Password: admin123")

        while True:
            self._output("\n--- Main Menu ---")
            self._output("1. Admin Login")
            self._output("2. Employee Login")
            self._output("3. Exit")

            choice = self._input("Select option (1-3): ").strip()
            if choice == "1":
                self._handle_admin_login()
            elif choice == "2":
                self._handle_employee_login()
            elif choice == "3":
                self._output("Goodbye! All data has been saved.")
                break
            else:
                self._output("Invalid choice. Please enter 1, 2, or 3.")

    def _handle_admin_login(self) -> None:
        try:
            identifier = self._prompt("Admin ID or Email: ")
            password = self._prompt("Password: ")
            admin = self.auth.login_admin(identifier, password)
            self.current_user = admin
            self._output(f"\nWelcome, {admin.name} ({admin.user_id})!")
            self._admin_menu(admin)
        except (ETMSException, ValueError) as exc:
            self._output(f"[Error] {exc}")
        finally:
            self.current_user = None

    def _handle_employee_login(self) -> None:
        try:
            identifier = self._prompt("Employee ID or Email: ")
            password = self._prompt("Password: ")
            employee = self.auth.login_employee(
                identifier, password, self.engine.employees_by_id
            )
            self.current_user = employee
            self._output(f"\nWelcome, {employee.name} ({employee.user_id})!")
            self._show_employee_notifications(employee)
            self._employee_menu(employee)
        except (ETMSException, ValueError) as exc:
            self._output(f"[Error] {exc}")
        finally:
            self.current_user = None

    def _show_employee_notifications(self, employee: Employee) -> None:
        notes = self.engine.consume_notifications(employee.user_id)
        if notes:
            self._output("\n[Notifications]")
            for note in notes:
                self._output(f"  * {note}")

    # -----------------------------------------------------------------------
    # Admin Menu (8 numbered options)
    # -----------------------------------------------------------------------
    def _admin_menu(self, admin: Admin) -> None:
        while True:
            self._print_header(f"ADMIN MENU ({admin.user_id})")
            self._output("1. Register Employee")
            self._output("2. View Employees")
            self._output("3. Create Task")
            self._output("4. Assign Task")
            self._output("5. View All Tasks")
            self._output("6. Update Task")
            self._output("7. Generate Reports")
            self._output("8. Logout")

            choice = self._input("Select option (1-8): ").strip()
            try:
                if choice == "1":
                    self._admin_register_employee(admin)
                elif choice == "2":
                    self._admin_view_employees_menu(admin)
                elif choice == "3":
                    self._admin_create_task(admin)
                elif choice == "4":
                    self._admin_assign_task(admin)
                elif choice == "5":
                    self._admin_view_tasks_menu()
                elif choice == "6":
                    self._admin_update_task_menu(admin)
                elif choice == "7":
                    self._admin_generate_reports(admin)
                elif choice == "8":
                    self._output("Logged out of Admin session.")
                    break
                else:
                    self._output("Invalid option. Please choose 1-8.")
            except (ETMSException, ValueError) as exc:
                self._output(f"[Error] {exc}")

    def _admin_register_employee(self, admin: Admin) -> None:
        self._output("\n--- Register New Employee ---")
        name = self._prompt("Full Name: ")
        email = self._prompt("Email: ")
        password = self._prompt("Initial Password: ")
        department = self._prompt("Department: ")
        designation = self._prompt("Designation: ")

        emp = self.engine.register_employee(
            admin, name, email, password, department, designation
        )
        self._output(f"[Success] Registered {emp.summary()}")

    def _admin_view_employees_menu(self, admin: Admin) -> None:
        while True:
            employees = self.engine.list_employees()
            self._output("\n--- Employee Directory ---")
            if not employees:
                self._output("No employees registered yet.")
            else:
                for emp in employees:
                    self._output(f"  {emp.summary()}")

            self._output("\nActions: [1] Search by ID/Name  [2] Update Employee  [3] Delete Employee  [4] Back")
            sub = self._input("Select action (1-4): ").strip()
            if sub == "1":
                query = self._prompt("Enter Employee ID or Name to search: ")
                matches = self.engine.search_employees(query)
                self._output(f"\nFound {len(matches)} match(es):")
                for emp in matches:
                    self._output(f"  {emp.summary()}")
            elif sub == "2":
                self._admin_update_employee(admin)
            elif sub == "3":
                self._admin_delete_employee(admin)
            elif sub == "4":
                break
            else:
                self._output("Invalid action. Please enter 1-4.")

    def _admin_update_employee(self, admin: Admin) -> None:
        emp_id = self._prompt("Employee ID to update (e.g., EMP001): ")
        current = self.engine.get_employee(emp_id)
        self._output(f"Current: {current.summary()}")
        self._output("Leave blank to keep existing value.")

        name = self._input(f"New Name [{current.name}]: ").strip() or None
        email = self._input(f"New Email [{current.email}]: ").strip() or None
        department = self._input(f"New Department [{current.department}]: ").strip() or None
        designation = self._input(f"New Designation [{current.designation}]: ").strip() or None
        active_raw = self._input(f"Active? (y/n) [{'y' if current.is_active else 'n'}]: ").strip().lower()
        is_active: bool | None = None
        if active_raw in ("y", "yes"):
            is_active = True
        elif active_raw in ("n", "no"):
            is_active = False

        updated = self.engine.update_employee(
            admin,
            emp_id,
            name=name,
            email=email,
            department=department,
            designation=designation,
            is_active=is_active,
        )
        self._output(f"[Success] Updated: {updated.summary()}")

    def _admin_delete_employee(self, admin: Admin) -> None:
        emp_id = self._prompt("Employee ID to delete (e.g., EMP001): ")
        confirm = self._input(f"Confirm delete '{emp_id.upper()}'? (yes/no): ").strip().lower()
        if confirm != "yes":
            self._output("Deletion cancelled.")
            return
        removed = self.engine.delete_employee(admin, emp_id)
        self._output(f"[Success] Deleted employee {removed.user_id} ({removed.name}).")

    def _admin_create_task(self, admin: Admin) -> None:
        self._output("\n--- Create New Task ---")
        title = self._prompt("Title: ")
        description = self._prompt("Description: ")
        priority = self._input(f"Priority {PRIORITIES} [Medium]: ").strip() or "Medium"
        deadline = self._prompt("Deadline (YYYY-MM-DD): ")
        tags_raw = self._input("Tags (comma-separated, optional): ").strip()
        tags = [t.strip() for t in tags_raw.split(",") if t.strip()] if tags_raw else None
        assigned_to = self._input("Assign to Employee ID (optional): ").strip() or None

        task = self.engine.create_task(
            admin,
            title=title,
            description=description,
            priority=priority,
            deadline=deadline,
            assigned_to=assigned_to,
            tags=tags,
        )
        self._output(f"[Success] Created {task.summary()}")

    def _admin_assign_task(self, admin: Admin) -> None:
        self._output("\n--- Assign Task to Employee ---")
        task_id = self._prompt("Task ID (e.g., TSK001): ")
        emp_id = self._prompt("Employee ID (e.g., EMP001): ")
        task = self.engine.assign_task(admin, task_id, emp_id)
        self._output(f"[Success] {task.summary()}")

    def _admin_view_tasks_menu(self) -> None:
        self._output("\n--- View Tasks ---")
        self._output("1. All Tasks")
        self._output("2. Employee-Wise Assigned Tasks")
        self._output("3. Filter Tasks (Status / Priority / Overdue)")

        sub = self._input("Select view (1-3) [1]: ").strip() or "1"
        if sub == "1":
            tasks = self.engine.list_tasks()
            self._display_task_list(tasks, "All Tasks")
        elif sub == "2":
            grouped = self.engine.get_employee_wise_tasks()
            self._output("\n--- Employee-Wise Tasks ---")
            if not grouped:
                self._output("No employees or tasks found.")
                return
            for emp_id, emp_tasks in grouped.items():
                label = emp_id
                if emp_id in self.engine.employees_by_id:
                    label = f"{emp_id} ({self.engine.employees_by_id[emp_id].name})"
                self._output(f"\n[{label}] ({len(emp_tasks)} task(s))")
                for task in emp_tasks:
                    self._output(f"  {task.summary()}")
        elif sub == "3":
            status = self._input(f"Filter Status {STATUSES} (blank=any): ").strip() or None
            priority = self._input(f"Filter Priority {PRIORITIES} (blank=any): ").strip() or None
            overdue_raw = self._input("Overdue only? (y/n) [n]: ").strip().lower()
            overdue_only = overdue_raw in ("y", "yes")
            filtered = list(
                self.engine.stream_tasks(
                    status=status, priority=priority, overdue_only=overdue_only
                )
            )
            self._display_task_list(filtered, "Filtered Tasks")
        else:
            self._output("Invalid view selection.")

    def _admin_update_task_menu(self, admin: Admin) -> None:
        self._output("\n--- Update Task ---")
        self._output("1. Edit Task Details / Status")
        self._output("2. Undo Last Status/Assignment Action")
        choice = self._input("Select option (1-2) [1]: ").strip() or "1"

        if choice == "2":
            msg = self.engine.undo_last_action(admin)
            self._output(f"[Undo] {msg}")
            return

        task_id = self._prompt("Task ID to update (e.g., TSK001): ")
        current = self.engine.get_task(task_id)
        self._output(f"Current: {current.summary()}")
        self._output("Leave blank to keep existing value.")

        title = self._input(f"New Title [{current.title}]: ").strip() or None
        description = self._input(f"New Description [{current.description}]: ").strip() or None
        priority = self._input(f"New Priority {PRIORITIES} [{current.priority}]: ").strip() or None
        deadline = self._input(f"New Deadline YYYY-MM-DD [{current.deadline}]: ").strip() or None
        status = self._input(f"New Status {STATUSES} [{current.status}]: ").strip() or None

        updated = self.engine.update_task(
            admin,
            task_id,
            title=title,
            description=description,
            priority=priority,
            deadline=deadline,
            status=status,
        )
        self._output(f"[Success] Updated: {updated.summary()}")

    def _admin_generate_reports(self, admin: Admin) -> None:
        report_text = self.engine.format_full_report(admin)
        self._output("\n" + report_text)
        export = self._input("\nExport report to text file? (y/n) [n]: ").strip().lower()
        if export in ("y", "yes"):
            path = self.engine.storage.export_text_report("latest_report.txt", report_text)
            self._output(f"[Success] Report exported to {path}")

    # -----------------------------------------------------------------------
    # Employee Menu (5 numbered options)
    # -----------------------------------------------------------------------
    def _employee_menu(self, employee: Employee) -> None:
        while True:
            self._print_header(f"EMPLOYEE MENU ({employee.user_id})")
            self._output("1. View My Profile")
            self._output("2. View Assigned Tasks")
            self._output("3. Update Task Status")
            self._output("4. View Completed Tasks")
            self._output("5. Logout")

            choice = self._input("Select option (1-5): ").strip()
            try:
                if choice == "1":
                    self._output("\n--- My Profile ---")
                    self._output(f"ID          : {employee.user_id}")
                    self._output(f"Name        : {employee.name}")
                    self._output(f"Email       : {employee.email}")
                    self._output(f"Department  : {employee.department}")
                    self._output(f"Designation : {employee.designation}")
                    self._show_employee_notifications(employee)
                elif choice == "2":
                    tasks = self.engine.get_tasks_for_user(employee)
                    self._display_task_list(tasks, "My Assigned Tasks")
                elif choice == "3":
                    task_id = self._prompt("Task ID to update (e.g., TSK001): ")
                    new_status = self._prompt(f"New Status {STATUSES}: ")
                    updated = self.engine.update_task_status(employee, task_id, new_status)
                    self._output(f"[Success] {updated.summary()}")
                elif choice == "4":
                    completed = self.engine.get_tasks_for_user(employee, status_filter="Completed")
                    self._display_task_list(completed, "My Completed Tasks")
                elif choice == "5":
                    self._output("Logged out of Employee session.")
                    break
                else:
                    self._output("Invalid option. Please choose 1-5.")
            except (ETMSException, ValueError) as exc:
                self._output(f"[Error] {exc}")

    def _display_task_list(self, tasks: list, heading: str) -> None:
        self._output(f"\n--- {heading} ({len(tasks)}) ---")
        if not tasks:
            self._output("No tasks found.")
            return
        for task in self.engine.iter_tasks(tasks):
            self._output(f"  {task.summary()}")
            self._output(f"      Desc: {task.description}")
