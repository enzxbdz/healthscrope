"""Tkinter user interface for HealthScope.

The window switches between three frames: login, health form and admin panel.
All business rules live in ``assessment`` and ``storage``; this module only
collects input, calls them and shows the outcome.
"""
from __future__ import annotations

import functools
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk
from typing import Dict, List, Optional

from . import assessment
from .errors import HealthScopeError
from .storage import (
    ADMIN_CODE_MIN,
    AdminAuth,
    RecordStore,
    UserStore,
    validate_password,
    validate_username,
)

APP_TITLE = "HealthScope"
HOSPITAL_URL = "https://healthwaymedicalnetwork.com.ph/md-pre-arranged-visit/"
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

# (key used by assessment.validate_input, label shown in the form)
FIELDS = (
    ("full_name", "Full Name"),
    ("age", "Age"),
    ("blood_pressure", "Blood Pressure (systolic, mmHg)"),
    ("height", "Height (m)"),
    ("weight", "Weight (kg)"),
    ("temperature", "Temperature (\u00b0C)"),
)


def guarded(method):
    """Show expected errors in a dialog instead of crashing the callback."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except HealthScopeError as error:
            messagebox.showerror(f"Error ({error.code})", error.message)
        except OSError as error:
            messagebox.showerror(
                "File Error (E900)",
                f"HealthScope could not read or write its data files.\n\n{error}",
            )

    return wrapper


def format_record(record: Dict[str, str]) -> str:
    """Text shown when a saved record is looked up."""
    return "\n".join(
        [
            f"Full Name: {record['Full Name']}",
            f"Age: {record['Age']}",
            f"Blood Pressure (systolic): {record['Blood Pressure']} mmHg",
            f"Height: {record['Height']} m",
            f"Weight: {record['Weight']} kg",
            f"Temperature: {record['Temperature']} \u00b0C",
            f"BMI: {record['BMI'] or 'n/a'}",
            f"Health Status: {record['Health Status']}",
            f"Last Updated: {record['Last Updated'] or 'n/a'}",
        ]
    )


class HealthScopeApp:
    """Owns the data stores, the current session and the three frames."""

    def __init__(self, root: tk.Tk, data_dir=DEFAULT_DATA_DIR):
        self.root = root
        root.title(APP_TITLE)
        data_dir = Path(data_dir)
        self.users = UserStore(data_dir / "users.csv")
        self.records = RecordStore(data_dir / "health_data.csv")
        self.admin = AdminAuth(data_dir / "admin.hash")
        self.current_user: Optional[str] = None

        self.login_frame = LoginFrame(root, self)
        self.health_frame = HealthFrame(root, self)
        self.admin_frame = AdminFrame(root, self)
        self._frames = (self.login_frame, self.health_frame, self.admin_frame)
        self.show(self.login_frame)

    def show(self, frame: ttk.Frame) -> None:
        for other in self._frames:
            other.pack_forget()
        frame.pack(fill="both", expand=True)
        frame.on_show()

    def start_session(self, username: str) -> None:
        self.current_user = username
        self.show(self.health_frame)

    def end_session(self) -> None:
        self.current_user = None
        self.show(self.login_frame)

    @guarded
    def open_admin(self) -> None:
        """Ask for the admin code (or create one on first use), then open the panel."""
        if not self.admin.is_configured():
            if not messagebox.askyesno(
                "Admin Setup", "No admin code has been set yet. Create one now?"
            ):
                return
            code = simpledialog.askstring(
                "Admin Setup",
                f"Choose an admin code (at least {ADMIN_CODE_MIN} characters):",
                show="*",
                parent=self.root,
            )
            if code is None:
                return
            confirm = simpledialog.askstring(
                "Admin Setup", "Re-enter the admin code:", show="*", parent=self.root
            )
            if confirm is None:
                return
            if confirm != code:
                raise HealthScopeError("E106", "The two entries do not match.")
            self.admin.set_code(code)
            messagebox.showinfo("Admin Setup", "Admin code saved.")
        else:
            code = simpledialog.askstring(
                "Admin Login", "Enter Admin Code:", show="*", parent=self.root
            )
            if code is None:
                return
            if not self.admin.verify(code):
                raise HealthScopeError("E107", "Invalid admin code.")
        self.show(self.admin_frame)


class LoginFrame(ttk.Frame):
    def __init__(self, parent, app: HealthScopeApp):
        super().__init__(parent, padding=20)
        self.app = app

        ttk.Label(
            self,
            text=(
                "Welcome to HealthScope! This app helps you track your health "
                "and provides recommendations for improvement."
            ),
            wraplength=400,
            justify="center",
        ).grid(row=0, column=0, columnspan=2, pady=10)

        ttk.Label(self, text="Username").grid(row=1, column=0, sticky="e", padx=5, pady=5)
        self.username = ttk.Entry(self, width=28)
        self.username.grid(row=1, column=1, sticky="w", padx=5, pady=5)

        ttk.Label(self, text="Password").grid(row=2, column=0, sticky="e", padx=5, pady=5)
        self.password = ttk.Entry(self, show="*", width=28)
        self.password.grid(row=2, column=1, sticky="w", padx=5, pady=5)

        ttk.Button(self, text="Log In", command=self.log_in).grid(row=3, column=0, pady=10)
        ttk.Button(self, text="Sign Up", command=self.sign_up).grid(row=3, column=1, pady=10)
        ttk.Button(self, text="Admin", command=app.open_admin).grid(
            row=4, column=0, columnspan=2, pady=10
        )

        self.username.bind("<Return>", lambda _event: self.password.focus_set())
        self.password.bind("<Return>", lambda _event: self.log_in())

    def on_show(self) -> None:
        self.username.delete(0, tk.END)
        self.password.delete(0, tk.END)
        self.username.focus_set()

    @guarded
    def log_in(self) -> None:
        username = self.username.get()
        password = self.password.get()
        if not username.strip() or not password:
            raise HealthScopeError("E100", "Both fields are required.")
        self.app.start_session(self.app.users.authenticate(username, password))

    @guarded
    def sign_up(self) -> None:
        username = self.username.get()
        password = self.password.get()
        if not username.strip() or not password:
            raise HealthScopeError("E100", "Both fields are required.")
        validate_username(username)
        validate_password(password)
        confirm = simpledialog.askstring(
            "Sign Up", "Re-enter your password:", show="*", parent=self
        )
        if confirm is None:
            return
        if confirm != password:
            raise HealthScopeError("E106", "The two entries do not match.")
        self.app.users.create(username, password)
        self.password.delete(0, tk.END)
        messagebox.showinfo("Success", "Account created successfully! Please log in.")


class HealthFrame(ttk.Frame):
    def __init__(self, parent, app: HealthScopeApp):
        super().__init__(parent, padding=20)
        self.app = app
        self.entries: Dict[str, ttk.Entry] = {}

        self.user_label = ttk.Label(self, text="")
        self.user_label.grid(row=0, column=0, sticky="w", pady=(0, 10))

        search_box = ttk.LabelFrame(self, text="Search your saved records", padding=10)
        search_box.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        ttk.Label(search_box, text="Full Name").grid(row=0, column=0, padx=5)
        self.search_entry = ttk.Entry(search_box, width=30)
        self.search_entry.grid(row=0, column=1, padx=5)
        self.search_entry.bind("<Return>", lambda _event: self.search())
        ttk.Button(search_box, text="Search", command=self.search).grid(
            row=0, column=2, padx=5
        )

        form = ttk.LabelFrame(self, text="Health data", padding=10)
        form.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        for row, (key, label) in enumerate(FIELDS):
            ttk.Label(form, text=label).grid(row=row, column=0, sticky="e", padx=5, pady=3)
            entry = ttk.Entry(form, width=30)
            entry.grid(row=row, column=1, padx=5, pady=3)
            self.entries[key] = entry

        buttons = ttk.Frame(self)
        buttons.grid(row=3, column=0)
        ttk.Button(buttons, text="Add/Update Data", command=self.save).grid(
            row=0, column=0, padx=5
        )
        ttk.Button(buttons, text="Clear", command=self.clear_form).grid(
            row=0, column=1, padx=5
        )
        ttk.Button(buttons, text="Log Out", command=app.end_session).grid(
            row=0, column=2, padx=5
        )

    def on_show(self) -> None:
        self.user_label.configure(text=f"Logged in as: {self.app.current_user or ''}")
        self.search_entry.delete(0, tk.END)
        self.clear_form()

    def clear_form(self) -> None:
        for entry in self.entries.values():
            entry.delete(0, tk.END)

    @guarded
    def save(self) -> None:
        data = assessment.validate_input(
            **{key: entry.get() for key, entry in self.entries.items()}
        )
        result = assessment.assess(data)
        created = self.app.records.upsert(self.app.current_user, data, result)
        self.clear_form()

        report = assessment.format_report(result)
        saved = "Record created." if created else "Record updated."
        if result.status == assessment.HEALTHY:
            messagebox.showinfo("Health Status", f"{saved}\n\n{report}")
        else:
            messagebox.showwarning("Health Status", f"{saved}\n\n{report}")
            self._offer_visit_page()

    def _offer_visit_page(self) -> None:
        wants_page = messagebox.askyesno(
            "Medical Visit",
            "Would you like to open the Healthway Medical Network "
            "pre-arranged visit page?\n\nSubmitting a request there does not "
            "guarantee an appointment; confirmation is subject to availability.",
        )
        if wants_page and not webbrowser.open(HOSPITAL_URL):
            raise HealthScopeError(
                "E305",
                f"Could not open your browser. Please visit:\n{HOSPITAL_URL}",
            )

    @guarded
    def search(self) -> None:
        name = self.search_entry.get().strip()
        if not name:
            raise HealthScopeError("E208", "Please enter a name to search for.")
        record = self.app.records.find(self.app.current_user, name)
        if record is None:
            raise HealthScopeError(
                "E209", "No saved record with that name was found under your account."
            )
        messagebox.showinfo("Health Record", format_record(record))


class AdminFrame(ttk.Frame):
    def __init__(self, parent, app: HealthScopeApp):
        super().__init__(parent, padding=20)
        self.app = app
        self._usernames: List[str] = []
        self._records: List[Dict[str, str]] = []

        ttk.Label(self, text="Admin Panel", font=("Arial", 16)).grid(
            row=0, column=0, columnspan=2, pady=10
        )
        ttk.Label(self, text="Users").grid(row=1, column=0)
        ttk.Label(self, text="Health Records").grid(row=1, column=1)

        self.user_tree = ttk.Treeview(
            self, columns=("username",), show="headings", height=10, selectmode="browse"
        )
        self.user_tree.heading("username", text="Username")
        self.user_tree.column("username", width=180)
        self.user_tree.grid(row=2, column=0, padx=5, pady=5, sticky="n")

        self.record_tree = ttk.Treeview(
            self,
            columns=("owner", "name", "status", "updated"),
            show="headings",
            height=10,
            selectmode="browse",
        )
        for column, title, width in (
            ("owner", "Owner", 110),
            ("name", "Full Name", 170),
            ("status", "Status", 80),
            ("updated", "Last Updated", 150),
        ):
            self.record_tree.heading(column, text=title)
            self.record_tree.column(column, width=width)
        self.record_tree.grid(row=2, column=1, padx=5, pady=5)

        ttk.Button(self, text="Delete User (and their records)",
                   command=self.delete_selected_user).grid(row=3, column=0, pady=5)
        ttk.Button(self, text="Delete Health Record",
                   command=self.delete_selected_record).grid(row=3, column=1, pady=5)
        ttk.Button(self, text="Refresh", command=self.refresh).grid(row=4, column=0, pady=5)
        ttk.Button(self, text="Back to Login",
                   command=lambda: app.show(app.login_frame)).grid(row=4, column=1, pady=5)

    def on_show(self) -> None:
        self.refresh()

    @guarded
    def refresh(self) -> None:
        self._usernames = self.app.users.usernames()
        self._records = self.app.records.list_records()
        self.user_tree.delete(*self.user_tree.get_children())
        self.record_tree.delete(*self.record_tree.get_children())
        # Rows are identified by list position (iid), never by displayed text:
        # Treeview converts number-like strings such as "007" when read back.
        for index, username in enumerate(self._usernames):
            self.user_tree.insert("", "end", iid=str(index), values=(username,))
        for index, row in enumerate(self._records):
            self.record_tree.insert(
                "",
                "end",
                iid=str(index),
                values=(
                    row["Owner"] or "(unassigned)",
                    row["Full Name"],
                    row["Health Status"],
                    row["Last Updated"],
                ),
            )

    @staticmethod
    def _selected_index(tree: ttk.Treeview, code: str, message: str) -> int:
        selection = tree.selection()
        if not selection:
            raise HealthScopeError(code, message)
        return int(selection[0])

    @guarded
    def delete_selected_user(self) -> None:
        index = self._selected_index(self.user_tree, "E301", "Please select a user.")
        username = self._usernames[index]
        if not messagebox.askyesno(
            "Delete User",
            f"Delete user '{username}' and all of their health records?\n\n"
            "This cannot be undone.",
        ):
            return
        if not self.app.users.delete(username):
            self.refresh()
            raise HealthScopeError(
                "E302",
                f"User '{username}' does not exist.\nIt may have been deleted by an admin.",
            )
        removed = self.app.records.delete_all_for_owner(username)
        messagebox.showinfo(
            "Success", f"User '{username}' and {removed} health record(s) deleted."
        )
        self.refresh()

    @guarded
    def delete_selected_record(self) -> None:
        index = self._selected_index(
            self.record_tree, "E303", "Please select a health record."
        )
        record = self._records[index]
        name, owner = record["Full Name"], record["Owner"]
        if not messagebox.askyesno(
            "Delete Health Record",
            f"Delete the health record for '{name}' "
            f"(owner: {owner or 'unassigned'})?\n\nThis cannot be undone.",
        ):
            return
        if not self.app.records.delete(owner, name):
            self.refresh()
            raise HealthScopeError(
                "E304",
                f"Health record for '{name}' does not exist.\n"
                "It may have been deleted by an admin.",
            )
        messagebox.showinfo("Success", f"Health record for '{name}' deleted successfully.")
        self.refresh()


def main() -> None:
    root = tk.Tk()
    HealthScopeApp(root)
    root.mainloop()
