import csv
import shutil
import tempfile
import unittest
from pathlib import Path

from healthscope import assessment, storage
from healthscope.errors import HealthScopeError


def record_for(name="Juan Dela Cruz", **overrides):
    values = dict(
        full_name=name, age="30", blood_pressure="118",
        height="1.70", weight="65", temperature="36.6",
    )
    values.update(overrides)
    data = assessment.validate_input(**values)
    return data, assessment.assess(data)


class StorageTestCase(unittest.TestCase):
    def setUp(self):
        # Real PBKDF2 cost (600k iterations) would make the suite slow.
        self._iterations = storage.PBKDF2_ITERATIONS
        storage.PBKDF2_ITERATIONS = 1_000
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(setattr, storage, "PBKDF2_ITERATIONS", self._iterations)

    def assertCode(self, code, func, *args):
        with self.assertRaises(HealthScopeError) as ctx:
            func(*args)
        self.assertEqual(ctx.exception.code, code)


class PasswordHashTests(StorageTestCase):
    def test_round_trip_and_wrong_password(self):
        stored = storage.hash_password("correct horse")
        self.assertTrue(stored.startswith("pbkdf2_sha256$1000$"))
        self.assertTrue(storage.verify_password("correct horse", stored))
        self.assertFalse(storage.verify_password("wrong horse", stored))

    def test_same_password_gets_different_salt(self):
        self.assertNotEqual(storage.hash_password("abcdefgh"), storage.hash_password("abcdefgh"))

    def test_malformed_values_never_verify(self):
        for bad in ("", "plaintext", "pbkdf2_sha256$x$y$z", "pbkdf2_sha256$0$AA==$AA==",
                    "pbkdf2_sha256$99999999999$AA==$AA==", "other$1000$AA==$AA=="):
            with self.subTest(bad=bad):
                self.assertFalse(storage.verify_password("abcdefgh", bad))


class UserStoreTests(StorageTestCase):
    def setUp(self):
        super().setUp()
        self.users = storage.UserStore(self.tmp / "users.csv")

    def test_create_and_authenticate(self):
        self.assertEqual(self.users.create("alice", "password123"), "alice")
        self.assertEqual(self.users.authenticate("alice", "password123"), "alice")
        self.assertTrue(self.users.exists("alice"))

    def test_password_is_not_stored_in_plain_text(self):
        self.users.create("alice", "password123")
        self.assertNotIn("password123", (self.tmp / "users.csv").read_text(encoding="utf-8"))

    def test_username_is_case_insensitive_but_keeps_original_case(self):
        self.users.create("Alice", "password123")
        self.assertCode("E103", self.users.create, "ALICE", "password123")
        self.assertEqual(self.users.authenticate("alice", "password123"), "Alice")

    def test_invalid_credentials(self):
        self.users.create("alice", "password123")
        self.assertCode("E104", self.users.authenticate, "alice", "nope-nope")
        self.assertCode("E104", self.users.authenticate, "ghost", "password123")

    def test_username_and_password_rules(self):
        for bad in ("", "ab", "has space", "bad/name", "x" * 33, "=cmd"):
            with self.subTest(bad=bad):
                self.assertCode("E101", self.users.create, bad, "password123")
        self.assertCode("E102", self.users.create, "alice", "short")
        self.assertCode("E102", self.users.create, "alice", "x" * 129)

    def test_password_is_not_stripped(self):
        self.users.create("alice", " spaced pass ")
        self.assertCode("E104", self.users.authenticate, "alice", "spaced pass")
        self.assertEqual(self.users.authenticate("alice", " spaced pass "), "alice")

    def test_delete_user(self):
        self.users.create("alice", "password123")
        self.users.create("bob", "password123")
        self.assertTrue(self.users.delete("alice"))
        self.assertFalse(self.users.delete("alice"))
        self.assertEqual(self.users.usernames(), ["bob"])

    def test_legacy_plaintext_account_is_upgraded_on_login(self):
        path = self.tmp / "users.csv"
        path.write_text("Username,Password\r\nlegacy,oldpass\r\n", encoding="utf-8")
        self.assertCode("E104", self.users.authenticate, "legacy", "wrong")
        self.assertIn("oldpass", path.read_text(encoding="utf-8"))  # failed login changes nothing
        self.assertEqual(self.users.authenticate("legacy", "oldpass"), "legacy")
        text = path.read_text(encoding="utf-8")
        self.assertNotIn("oldpass", text)
        self.assertIn("PasswordHash", text)
        self.assertEqual(self.users.authenticate("legacy", "oldpass"), "legacy")

    def test_no_temporary_files_left_behind(self):
        self.users.create("alice", "password123")
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["users.csv"])


class AdminAuthTests(StorageTestCase):
    def test_set_and_verify(self):
        admin = storage.AdminAuth(self.tmp / "admin.hash")
        self.assertFalse(admin.is_configured())
        self.assertFalse(admin.verify("anything"))
        admin.set_code("admin-code-1")
        self.assertTrue(admin.is_configured())
        self.assertTrue(admin.verify("admin-code-1"))
        self.assertFalse(admin.verify("admin-code-2"))
        self.assertNotIn("admin-code-1", (self.tmp / "admin.hash").read_text(encoding="utf-8"))

    def test_too_short_code_is_rejected(self):
        admin = storage.AdminAuth(self.tmp / "admin.hash")
        self.assertCode("E105", admin.set_code, "short")
        self.assertFalse(admin.is_configured())


class RecordStoreTests(StorageTestCase):
    def setUp(self):
        super().setUp()
        self.records = storage.RecordStore(self.tmp / "health_data.csv")

    def test_create_then_update_same_person(self):
        data, result = record_for()
        self.assertTrue(self.records.upsert("alice", data, result))
        data2, result2 = record_for("juan  dela cruz", weight="90")
        self.assertFalse(self.records.upsert("alice", data2, result2))
        rows = self.records.list_records("alice")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["Weight"], "90.0")
        self.assertEqual(rows[0]["Health Status"], "At Risk")
        self.assertEqual(rows[0]["BMI"], "31.1")
        self.assertTrue(rows[0]["Last Updated"])

    def test_find_is_case_insensitive_and_owner_scoped(self):
        data, result = record_for()
        self.records.upsert("alice", data, result)
        self.assertIsNotNone(self.records.find("alice", "JUAN DELA CRUZ"))
        self.assertIsNotNone(self.records.find("ALICE", "juan dela cruz"))
        self.assertIsNone(self.records.find("bob", "Juan Dela Cruz"))  # other account: no access

    def test_same_name_under_two_owners_are_separate_records(self):
        data, result = record_for()
        self.records.upsert("alice", data, result)
        self.records.upsert("bob", data, result)
        self.assertEqual(len(self.records.list_records()), 2)
        self.assertEqual(len(self.records.list_records("bob")), 1)

    def test_names_with_commas_and_quotes_round_trip(self):
        data, result = record_for("Cruz, Juan O'Neil Jr.")
        self.records.upsert("alice", data, result)
        self.assertEqual(self.records.find("alice", "Cruz, Juan O'Neil Jr.")["Full Name"],
                         "Cruz, Juan O'Neil Jr.")
        with (self.tmp / "health_data.csv").open(newline="", encoding="utf-8") as handle:
            self.assertEqual(len(list(csv.DictReader(handle))), 1)

    def test_delete_and_delete_all_for_owner(self):
        for owner, name in (("alice", "Ana"), ("alice", "Ben"), ("bob", "Ana")):
            self.records.upsert(owner, *record_for(name))
        self.assertTrue(self.records.delete("alice", "ana"))
        self.assertFalse(self.records.delete("alice", "ana"))
        self.assertEqual(self.records.delete_all_for_owner("alice"), 1)
        self.assertEqual([r["Owner"] for r in self.records.list_records()], ["bob"])

    def test_legacy_file_without_owner_column_is_readable_by_admin_only(self):
        legacy = (
            "Full Name,Age,Blood Pressure,Height,Weight,Temperature,Health Status\r\n"
            "juan dela cruz,30,118,1.7,65.0,36.6,Healthy\r\n"
        )
        (self.tmp / "health_data.csv").write_text(legacy, encoding="utf-8")
        everything = self.records.list_records()
        self.assertEqual(len(everything), 1)
        self.assertEqual(everything[0]["Owner"], "")
        self.assertEqual(self.records.list_records("alice"), [])
        self.assertIsNone(self.records.find("alice", "juan dela cruz"))
        # saving something else rewrites the file in the new format and keeps the old row
        self.records.upsert("alice", *record_for("Ana"))
        self.assertEqual(len(self.records.list_records()), 2)
        header = (self.tmp / "health_data.csv").read_text(encoding="utf-8").splitlines()[0]
        self.assertEqual(header, ",".join(storage.RECORD_FIELDS))

    def test_missing_file_means_no_records(self):
        self.assertEqual(self.records.list_records(), [])
        self.assertIsNone(self.records.find("alice", "Anyone"))
        self.assertFalse(self.records.delete("alice", "Anyone"))


if __name__ == "__main__":
    unittest.main()
