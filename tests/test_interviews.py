"""Booking an interview does not change an Approved case."""
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout

import database
from app import app


class InterviewTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self._old_db = database.DB_PATH
        database.DB_PATH = os.path.join(self._tmp.name, "test.db")
        with redirect_stdout(io.StringIO()):
            database.init_db()
        conn = database.get_db()
        conn.execute(
            """
            INSERT INTO users (
                username, password_hash, full_name, role, active, must_change_password
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            ("officer", "not-used", "Test Officer", "Junior Officer", 1, 0),
        )
        conn.execute(
            """
            INSERT INTO applicants (
                case_number, first_name, last_name, date_of_birth,
                nationality, country_of_origin, date_of_arrival,
                reason_for_claim, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "SA-ASY-2026-000001", "Amina", "Hassan", "1990-05-15",
                "Somali", "Somalia", "2026-01-10", "Fleeing conflict", "Approved",
            ),
        )
        conn.commit()
        conn.close()
        self.client = app.test_client()

    def tearDown(self):
        database.DB_PATH = self._old_db
        self._tmp.cleanup()

    def test_booking_an_interview_does_not_change_an_approved_case(self):
        with self.client.session_transaction() as session:
            session["user_id"] = 1
            session["user_full_name"] = "Test Officer"
            session["user_role"] = "Junior Officer"

        response = self.client.post(
            "/interviews/book",
            data={
                "case_number": "SA-ASY-2026-000001",
                "interview_date": "2026-12-01",
                "interview_time": "09:00",
            },
            follow_redirects=True,
        )
        self.assertEqual(response.status_code, 200)

        conn = database.get_db()
        status = conn.execute(
            "SELECT status FROM applicants WHERE case_number = ?",
            ("SA-ASY-2026-000001",),
        ).fetchone()["status"]
        booked = conn.execute(
            "SELECT COUNT(*) FROM interviews WHERE case_number = ?",
            ("SA-ASY-2026-000001",),
        ).fetchone()[0]
        conn.close()

        self.assertEqual(status, "Approved")
        self.assertEqual(booked, 1)


if __name__ == "__main__":
    unittest.main()
