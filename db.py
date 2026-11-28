"""Database code: SQLite connection, tables, password hashing and demo data."""
import sqlite3
from datetime import date, timedelta

from flask import current_app, g
from werkzeug.security import generate_password_hash

import rules

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('student', 'librarian'))
);
CREATE TABLE IF NOT EXISTS books (
    id               INTEGER PRIMARY KEY,
    title            TEXT NOT NULL,
    author           TEXT NOT NULL,
    copies_available INTEGER NOT NULL CHECK (copies_available >= 0)
);
CREATE TABLE IF NOT EXISTS issued_books (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id),
    book_id     INTEGER NOT NULL REFERENCES books(id),
    issue_date  TEXT NOT NULL,
    due_date    TEXT NOT NULL,
    return_date TEXT,                      -- NULL means the book is still with the student
    fine        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS login_attempts (
    username     TEXT PRIMARY KEY,
    failed_count INTEGER NOT NULL DEFAULT 0
);
"""


def get_db():
    """Return the database connection for the current request (opened once)."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row      # lets us use row["title"]
    return g.db


def close_db(error=None):
    """Close the connection when the request ends."""
    connection = g.pop("db", None)
    if connection is not None:
        connection.close()


def init_db():
    """Create the tables and, on the very first run, insert the demo data."""
    db = get_db()
    db.executescript(SCHEMA)
    if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        seed_demo_data(db)
    db.commit()


def seed_demo_data(db):
    """Insert demo users, books and one overdue book for student1."""
    users = [
        ("librarian1", "lib123", "Librarian", "librarian"),
        ("student1", "stu123", "Student One", "student"),
        ("student2", "stu123", "Student Two", "student"),
    ]
    for username, password, full_name, role in users:
        db.execute(
            "INSERT INTO users (username, password_hash, full_name, role) VALUES (?, ?, ?, ?)",
            (username, generate_password_hash(password), full_name, role))

    books = [
        (201, "Python Crash Course", "Eric Matthes", 3),
        (202, "Clean Code", "Robert C. Martin", 2),
        (203, "Introduction to Algorithms", "Thomas H. Cormen", 2),
        (204, "Database System Concepts", "Abraham Silberschatz", 4),
        (205, "Computer Networks", "Andrew S. Tanenbaum", 0),     # shows "Not available"
        (206, "Operating System Concepts", "Peter Galvin", 2),
        (207, "Flask Web Development", "Miguel Grinberg", 3),
        (208, "Discrete Mathematics", "Kenneth Rosen", 2),
    ]
    db.executemany("INSERT INTO books VALUES (?, ?, ?, ?)", books)

    # One overdue book: issued 12 days ago, so it was due 5 days ago.
    issue_date = date.today() - timedelta(days=12)
    due_date = rules.calculate_due_date(issue_date)
    student1_id = db.execute("SELECT id FROM users WHERE username = 'student1'").fetchone()[0]
    db.execute(
        "INSERT INTO issued_books (user_id, book_id, issue_date, due_date) VALUES (?, ?, ?, ?)",
        (student1_id, 204, issue_date.isoformat(), due_date.isoformat()))
    db.execute("UPDATE books SET copies_available = copies_available - 1 WHERE id = 204")
