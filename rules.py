"""Library business rules - pure Python.

This file has NO Flask and NO SQL code, so every rule can be read, tested
and explained on its own.
"""
from datetime import date, datetime, timedelta

# ---------------- Library rules (change a rule here, in one place) ----------------
LOAN_DAYS = 7                # due date = issue date + 7 days
MAX_BOOKS_PER_STUDENT = 3    # a student can hold at most 3 books
FINE_PER_DAY = 2             # Rs. 2 for every day after the due date
MAX_FINE_PER_BOOK = 50       # the fine for one book never exceeds Rs. 50
MAX_LOGIN_ATTEMPTS = 3       # the 3rd wrong password locks the account


def calculate_due_date(issue_date):
    """Return the due date: issue date + 7 days."""
    return issue_date + timedelta(days=LOAN_DAYS)


def days_late(due_date, return_date):
    """Return how many days after the due date the book came back (never negative)."""
    return max((return_date - due_date).days, 0)


def calculate_fine(due_date, return_date):
    """Return the late fine: Rs. 2 per late day, capped at Rs. 50.

    Formula:  min(days_late * 2, 50)
    """
    return min(days_late(due_date, return_date) * FINE_PER_DAY, MAX_FINE_PER_BOOK)


def is_overdue(due_date, today=None):
    """Return True when today is after the due date."""
    if today is None:
        today = date.today()
    return today > due_date


def parse_date(text):
    """Convert 'YYYY-MM-DD' text into a date. Return None if the text is invalid."""
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None
