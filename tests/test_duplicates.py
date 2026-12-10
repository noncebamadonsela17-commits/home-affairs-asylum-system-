"""Same name and date of birth is a duplicate. A different name is not.
Two new cases cannot receive the same case number.
"""
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout

import database
from app import find_duplicates
from database import next_case_number


def _insert_applicant(conn, case_number, first_name, last_name, date_of_birth):
    conn.execute(
        """
        INSERT INTO applicants (
            case_number, first_name, last_name, date_of_birth,
            nationality, country_of_origin, date_of_arrival, reason_for_claim
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            case_number, first_name, last_name, date_of_birth,
            "Somali", "Somalia", "2026-01-10", "Fleeing conflict",
        ),
    )


class DuplicateTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self._tmp.name, "test.db")
        with redirect_stdout(io.StringIO()):
            database.init_db()

    def tearDown(self):
        database.DB_PATH = self._old_db
        self._tmp.cleanup()

    def test_same_name_and_date_of_birth_is_a_duplicate(self):
        conn = database.get_db()
        _insert_applicant(conn, "SA-ASY-2026-000001", "Amina", "Hassan", "1990-05-15")
        conn.commit()
        conn.close()

        matches = find_duplicates("Amina", "Hassan", "1990-05-15")
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["case_number"], "SA-ASY-2026-000001")

    def test_same_birthday_with_a_different_name_is_not_a_duplicate(self):
        conn = database.get_db()
        _insert_applicant(conn, "SA-ASY-2026-000001", "Amina", "Hassan", "1990-05-15")
        conn.commit()
        conn.close()

        matches = find_duplicates("Lindiwe", "Dlamini", "1990-05-15")
        self.assertEqual(matches, [])

    def test_two_new_cases_cannot_get_the_same_case_number(self):
        first = self._create_case("Amina", "Hassan")
        second = self._create_case("Grace", "Mutale")
        self.assertNotEqual(first, second)

        conn = database.get_db()
        with self.assertRaises(sqlite3.IntegrityError):
            _insert_applicant(conn, first, "Mary", "Njoroge", "1992-11-30")
            conn.commit()
        conn.close()

    def _create_case(self, first_name, last_name):
        conn = database.get_db()
        conn.execute("BEGIN IMMEDIATE")
        case_number = next_case_number(conn)
        _insert_applicant(conn, case_number, first_name, last_name, "1990-05-15")
        conn.commit()
        conn.close()
        return case_number


if __name__ == "__main__":
    unittest.main()
