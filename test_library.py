"""Automated checks for every library rule.  Run:  python test_library.py"""
import os
import sqlite3
import tempfile
import unittest
from datetime import date, timedelta

# Use a temporary database so the real library.db is never touched.
os.environ["LIBRARY_DB"] = os.path.join(tempfile.mkdtemp(), "test_library.db")

import app as library_app      # noqa: E402  (must come after the line above)
import db                      # noqa: E402
import rules                   # noqa: E402

DB_PATH = library_app.app.config["DATABASE"]


def query(sql, args=()):
    """Run a SELECT directly on the test database."""
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    rows = connection.execute(sql, args).fetchall()
    connection.close()
    return rows


class RulesTests(unittest.TestCase):
    """Pure business rules (rules.py) - no Flask, no database."""

    def test_due_date_is_7_days_after_issue(self):
        self.assertEqual(rules.calculate_due_date(date(2026, 1, 1)), date(2026, 1, 8))

    def test_fine_values(self):
        due = date(2026, 1, 8)
        self.assertEqual(rules.calculate_fine(due, due - timedelta(days=3)), 0)    # early
        self.assertEqual(rules.calculate_fine(due, due), 0)                         # on the day
        self.assertEqual(rules.calculate_fine(due, due + timedelta(days=1)), 2)
        self.assertEqual(rules.calculate_fine(due, due + timedelta(days=10)), 20)
        self.assertEqual(rules.calculate_fine(due, due + timedelta(days=25)), 50)   # cap reached
        self.assertEqual(rules.calculate_fine(due, due + timedelta(days=26)), 50)   # stays capped
        self.assertEqual(rules.calculate_fine(due, due + timedelta(days=100)), 50)

    def test_overdue_and_parse_date(self):
        today = date(2026, 1, 10)
        self.assertTrue(rules.is_overdue(date(2026, 1, 9), today))
        self.assertFalse(rules.is_overdue(date(2026, 1, 10), today))
        self.assertEqual(rules.parse_date("2026-02-03"), date(2026, 2, 3))
        self.assertIsNone(rules.parse_date("not a date"))
        self.assertIsNone(rules.parse_date(None))


class LibraryAppTests(unittest.TestCase):
    """Routes and rules, checked through Flask's test client."""

    def setUp(self):
        if os.path.exists(DB_PATH):
            os.remove(DB_PATH)
        with library_app.app.app_context():
            db.init_db()                       # fresh tables + demo data for every test
        self.client = library_app.app.test_client()

    # ---- small helpers ----
    def login(self, username, password):
        return self.client.post("/login", data={"username": username, "password": password},
                                follow_redirects=True)

    def page(self, response):
        return response.get_data(as_text=True)

    def issue(self, book_id):
        return self.page(self.client.post("/issue/%d" % book_id, follow_redirects=True))

    def return_loan(self, loan_id, return_date):
        return self.page(self.client.post("/return/%d" % loan_id,
                                          data={"return_date": return_date.isoformat()},
                                          follow_redirects=True))

    def copies(self, book_id):
        return query("SELECT copies_available FROM books WHERE id = ?", (book_id,))[0][0]

    def active_loans(self, username):
        return query("SELECT i.* FROM issued_books i JOIN users u ON u.id = i.user_id "
                     "WHERE u.username = ? AND i.return_date IS NULL", (username,))

    # ---- 1. login and session ----
    def test_wrong_password_shows_error(self):
        self.assertIn("Invalid username or password", self.page(self.login("student1", "bad")))

    def test_unknown_user_shows_error(self):
        self.assertIn("Invalid username or password", self.page(self.login("nobody", "x")))

    def test_three_failed_logins_lock_the_account(self):
        self.login("student1", "bad")
        self.login("student1", "bad")
        self.assertIn("locked", self.page(self.login("student1", "bad")))
        # The correct password is refused after the lock.
        self.assertIn("locked", self.page(self.login("student1", "stu123")))
        self.assertEqual(self.client.get("/student").status_code, 302)      # not logged in

    def test_success_resets_the_failed_counter(self):
        self.login("student1", "bad")
        self.login("student1", "bad")
        self.assertIn("Student Dashboard", self.page(self.login("student1", "stu123")))
        self.client.post("/logout")
        self.login("student1", "bad")
        self.login("student1", "bad")
        self.assertIn("Student Dashboard", self.page(self.login("student1", "stu123")))

    def test_pages_need_login_and_logout_ends_session(self):
        for url in ("/student", "/librarian", "/dashboard"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login", response.headers["Location"])
        self.login("student1", "stu123")
        self.assertEqual(self.client.get("/student").status_code, 200)
        self.client.post("/logout")
        self.assertEqual(self.client.get("/student").status_code, 302)

    # ---- 2. catalogue ----
    def test_catalogue_columns_and_not_available(self):
        html = self.page(self.login("student1", "stu123"))
        for heading in ("Book ID", "Title", "Author", "Copies Available"):
            self.assertIn(heading, html)
        self.assertIn("Not available", html)          # book 205 has 0 copies
        self.assertIn("disabled", html)               # its Issue button is disabled

    def test_issue_zero_copy_book_is_rejected(self):
        self.login("student2", "stu123")
        self.assertIn("not available", self.issue(205))
        self.assertEqual(len(self.active_loans("student2")), 0)

    # ---- 3. issuing ----
    def test_issue_sets_due_date_and_reduces_copies(self):
        self.login("student2", "stu123")
        before = self.copies(201)
        self.assertIn("issued", self.issue(201))
        loan = self.active_loans("student2")[0]
        self.assertEqual(loan["issue_date"], date.today().isoformat())
        self.assertEqual(loan["due_date"], (date.today() + timedelta(days=7)).isoformat())
        self.assertEqual(self.copies(201), before - 1)

    def test_duplicate_book_is_blocked(self):
        self.login("student2", "stu123")
        self.issue(201)
        self.assertIn("already hold", self.issue(201))
        self.assertEqual(len(self.active_loans("student2")), 1)

    def test_fourth_book_is_blocked(self):
        self.login("student2", "stu123")
        for book_id in (201, 202, 203):
            self.issue(book_id)
        self.assertIn("already hold 3 books", self.issue(204))
        self.assertEqual(len(self.active_loans("student2")), 3)

    def test_seeded_loan_counts_towards_the_limit(self):
        self.login("student1", "stu123")             # already holds book 204
        self.issue(201)
        self.issue(202)
        self.assertIn("already hold 3 books", self.issue(203))

    # ---- 4. returning and fine ----
    def issue_and_return(self, book_id, days_after_due):
        self.login("student2", "stu123")
        self.issue(book_id)
        loan = self.active_loans("student2")[0]
        due = rules.parse_date(loan["due_date"])
        return self.return_loan(loan["id"], due + timedelta(days=days_after_due)), loan["id"]

    def test_return_on_or_before_due_date_has_no_fine(self):
        html, loan_id = self.issue_and_return(201, 0)
        self.assertIn("Fine: Rs. 0", html)
        html, _ = self.issue_and_return(202, -3)
        self.assertIn("Fine: Rs. 0", html)

    def test_return_10_days_late_costs_rs_20(self):
        html, loan_id = self.issue_and_return(201, 10)
        self.assertIn("Fine: Rs. 20", html)
        self.assertEqual(query("SELECT fine FROM issued_books WHERE id = ?", (loan_id,))[0][0], 20)

    def test_fine_is_capped_at_rs_50(self):
        for late_days in (25, 30, 90):
            html, loan_id = self.issue_and_return(201, late_days)
            self.assertIn("Fine: Rs. 50", html)

    def test_return_restores_copy_and_frees_a_slot(self):
        self.login("student2", "stu123")
        for book_id in (201, 202, 203):
            self.issue(book_id)
        before = self.copies(201)
        loan = [l for l in self.active_loans("student2") if l["book_id"] == 201][0]
        self.return_loan(loan["id"], date.today())
        self.assertEqual(self.copies(201), before + 1)
        self.assertIsNotNone(query("SELECT return_date FROM issued_books WHERE id = ?",
                                   (loan["id"],))[0][0])
        self.assertIn("issued", self.issue(204))     # a slot is free again

    def test_same_book_can_be_borrowed_again_after_return(self):
        self.login("student2", "stu123")
        self.issue(201)
        loan = self.active_loans("student2")[0]
        self.return_loan(loan["id"], date.today())
        self.assertIn("issued", self.issue(201))     # no active copy any more, so allowed
        self.assertEqual(len(self.active_loans("student2")), 1)

    def test_return_date_before_issue_date_is_rejected(self):
        self.login("student2", "stu123")
        self.issue(201)
        loan = self.active_loans("student2")[0]
        html = self.return_loan(loan["id"], date.today() - timedelta(days=1))
        self.assertIn("cannot be before the issue date", html)
        self.assertEqual(len(self.active_loans("student2")), 1)

    def test_invalid_return_date_is_rejected(self):
        self.login("student2", "stu123")
        self.issue(201)
        loan = self.active_loans("student2")[0]
        html = self.page(self.client.post("/return/%d" % loan["id"],
                                          data={"return_date": "abc"}, follow_redirects=True))
        self.assertIn("valid return date", html)

    def test_student_cannot_return_someone_elses_book(self):
        self.login("student2", "stu123")
        loan_id = self.active_loans("student1")[0]["id"]
        self.assertIn("not found", self.return_loan(loan_id, date.today()))
        self.assertEqual(len(self.active_loans("student1")), 1)

    # ---- 5. dashboards ----
    def test_student_dashboard_marks_overdue_book(self):
        html = self.page(self.login("student1", "stu123"))
        self.assertIn("OVERDUE", html)
        self.assertIn("Overdue books", html)

    def test_overdue_book_returned_today_costs_rs_10(self):
        self.login("student1", "stu123")
        loan = self.active_loans("student1")[0]       # due 5 days ago
        self.assertIn("Fine: Rs. 10", self.return_loan(loan["id"], date.today()))

    def test_librarian_dashboard_shows_student_name_and_due_date(self):
        html = self.page(self.login("librarian1", "lib123"))
        self.assertIn("Librarian Dashboard", html)
        self.assertIn("Student One", html)
        self.assertIn(self.active_loans("student1")[0]["due_date"], html)
        self.assertIn("OVERDUE", html)

    def test_librarian_cannot_issue_or_return(self):
        self.login("librarian1", "lib123")
        self.assertIn("Only a student", self.issue(201))
        self.assertEqual(self.copies(201), 3)
        loan_id = self.active_loans("student1")[0]["id"]
        self.assertIn("Only a student", self.return_loan(loan_id, date.today()))
        self.assertEqual(len(self.active_loans("student1")), 1)

    def test_student_cannot_open_librarian_dashboard(self):
        self.login("student1", "stu123")
        self.assertEqual(self.client.get("/librarian").status_code, 302)


if __name__ == "__main__":
    unittest.main(verbosity=2)
