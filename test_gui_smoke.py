"""End-to-end smoke test of the Tkinter screens.

Skipped automatically when tkinter is not installed or no display is
available (for example on a headless CI server). All pop-up dialogs are
replaced by mocks, so nothing blocks waiting for a click.
"""
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from healthscope import storage


class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk
            from tkinter import messagebox, simpledialog
            from healthscope.gui import HealthScopeApp

            self.root = tk.Tk()
        except Exception as exc:  # ImportError (no tkinter) or TclError (no display)
            self.skipTest(f"Tk is not available here: {exc}")

        self.root.withdraw()
        self._iterations = storage.PBKDF2_ITERATIONS
        storage.PBKDF2_ITERATIONS = 1_000
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(setattr, storage, "PBKDF2_ITERATIONS", self._iterations)
        self.addCleanup(self.root.destroy)

        self.info = self._patch(messagebox, "showinfo")
        self.warning = self._patch(messagebox, "showwarning")
        self.error = self._patch(messagebox, "showerror")
        self.yesno = self._patch(messagebox, "askyesno", return_value=False)
        self.ask = self._patch(simpledialog, "askstring", return_value="password123")
        self.browser = self._patch_attr("healthscope.gui.webbrowser.open", return_value=True)
        self.app = HealthScopeApp(self.root, data_dir=self.tmp)

    def _patch(self, module, name, **kwargs):
        patcher = mock.patch.object(module, name, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _patch_attr(self, target, **kwargs):
        patcher = mock.patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def _fill(self, entry, text):
        entry.delete(0, "end")
        entry.insert(0, text)

    def _log_in(self, username, password="password123"):
        login = self.app.login_frame
        self._fill(login.username, username)
        self._fill(login.password, password)
        login.log_in()

    def _enter_health_data(self, **overrides):
        values = dict(full_name="Juan Dela Cruz", age="30", blood_pressure="118",
                      height="1.70", weight="65", temperature="36.6")
        values.update(overrides)
        for key, text in values.items():
            self._fill(self.app.health_frame.entries[key], text)

    def _last_error_title(self):
        return self.error.call_args[0][0]

    def test_sign_up_log_in_save_and_search(self):
        login = self.app.login_frame
        self._fill(login.username, "alice")
        self._fill(login.password, "password123")
        login.sign_up()
        self.assertTrue(self.app.users.exists("alice"))

        self._log_in("alice")
        self.assertEqual(self.app.current_user, "alice")

        self._enter_health_data()
        self.app.health_frame.save()
        self.info.assert_called()  # healthy result
        self.assertIsNotNone(self.app.records.find("alice", "Juan Dela Cruz"))

        self._fill(self.app.health_frame.search_entry, "juan dela cruz")
        self.app.health_frame.search()
        self.assertIn("Juan Dela Cruz", self.info.call_args[0][1])
        self.error.assert_not_called()

    def test_at_risk_result_offers_visit_page(self):
        self.app.users.create("alice", "password123")
        self._log_in("alice")
        self.yesno.return_value = True
        self._enter_health_data(temperature="39")
        self.app.health_frame.save()
        self.warning.assert_called_once()
        self.browser.assert_called_once()

    def test_invalid_input_shows_coded_error_and_saves_nothing(self):
        self.app.users.create("alice", "password123")
        self._log_in("alice")
        self._enter_health_data(height="0")
        self.app.health_frame.save()
        self.assertIn("E205", self._last_error_title())
        self.assertEqual(self.app.records.list_records(), [])

    def test_users_cannot_search_each_others_records(self):
        self.app.users.create("alice", "password123")
        self.app.users.create("bob", "password123")
        self._log_in("alice")
        self._enter_health_data()
        self.app.health_frame.save()
        self.app.end_session()

        self._log_in("bob")
        self._fill(self.app.health_frame.search_entry, "Juan Dela Cruz")
        self.app.health_frame.search()
        self.assertIn("E209", self._last_error_title())

    def test_wrong_password_is_rejected(self):
        self.app.users.create("alice", "password123")
        self._log_in("alice", "not-the-password")
        self.assertIn("E104", self._last_error_title())
        self.assertIsNone(self.app.current_user)

    def test_admin_setup_and_delete_user_with_records(self):
        self.app.users.create("alice", "password123")
        self.app.users.create("bob", "password123")
        self._log_in("alice")
        self._enter_health_data()
        self.app.health_frame.save()
        self.app.end_session()

        self.yesno.return_value = True  # "create admin code now?" and later confirmations
        self.ask.return_value = "admin-code-1"
        self.app.open_admin()
        self.assertTrue(self.app.admin.is_configured())

        admin = self.app.admin_frame
        admin.refresh()
        admin.user_tree.selection_set("0")  # alice (first row)
        admin.delete_selected_user()
        self.assertEqual(self.app.users.usernames(), ["bob"])
        self.assertEqual(self.app.records.list_records(), [])

    def test_admin_requires_correct_code_once_configured(self):
        self.app.admin.set_code("admin-code-1")
        self.ask.return_value = "wrong-code-xx"
        self.app.open_admin()
        self.assertIn("E107", self._last_error_title())


if __name__ == "__main__":
    unittest.main()
