"""Flask routes for the College Library web application."""
import os
from datetime import date
from functools import wraps

from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash

import db
import rules

app = Flask(__name__)
app.secret_key = "change-this-secret-key"       # signs the session cookie
app.config["DATABASE"] = os.environ.get(
    "LIBRARY_DB", os.path.join(os.path.dirname(os.path.abspath(__file__)), "library.db"))
app.teardown_appcontext(db.close_db)

with app.app_context():                          # create tables + demo data if needed
    db.init_db()


# ---------------------------------------------------------------- decorators
def login_required(view):
    """Allow a page only for logged-in users; others are sent to the login page."""
    @wraps(view)
    def wrapped_view(*args, **kwargs):
        if "user_id" not in session:
            flash("Please log in to open that page.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped_view


def role_required(role):
    """Allow a page only for one role ('student' or 'librarian')."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped_view(*args, **kwargs):
            if session.get("role") != role:
                flash("Only a %s can do that." % role, "error")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapped_view
    return decorator


# ------------------------------------------------------------ login helpers
def get_failed_count(database, username):
    """How many wrong passwords in a row this username has entered."""
    row = database.execute(
        "SELECT failed_count FROM login_attempts WHERE username = ?", (username,)).fetchone()
    return row["failed_count"] if row else 0


def set_failed_count(database, username, count):
    """Save the failed-attempt counter for a username."""
    database.execute(
        "INSERT INTO login_attempts (username, failed_count) VALUES (?, ?) "
        "ON CONFLICT(username) DO UPDATE SET failed_count = excluded.failed_count",
        (username, count))
    database.commit()


# ------------------------------------------------------ login and logout
@app.route("/")
def home():
    return redirect(url_for("dashboard"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html")

    username = request.form.get("username", "").strip()
    password = request.form.get("password", "")
    database = db.get_db()
    user = database.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

    if user is None:
        flash("Invalid username or password.", "error")
    elif get_failed_count(database, username) >= rules.MAX_LOGIN_ATTEMPTS:
        # Locked: even the correct password is refused.
        flash("This account is locked after 3 failed attempts.", "error")
    elif not check_password_hash(user["password_hash"], password):
        failed = get_failed_count(database, username) + 1
        set_failed_count(database, username, failed)
        if failed >= rules.MAX_LOGIN_ATTEMPTS:
            flash("Wrong password. This account is now locked after 3 failed attempts.", "error")
        else:
            flash("Invalid username or password. Attempts left: %d."
                  % (rules.MAX_LOGIN_ATTEMPTS - failed), "error")
    else:
        set_failed_count(database, username, 0)          # success resets the counter
        session.clear()
        session["user_id"] = user["id"]
        session["role"] = user["role"]
        session["name"] = user["full_name"]
        return redirect(url_for("dashboard"))
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
@login_required
def logout():
    session.clear()                                       # ends the session
    flash("You have been logged out.", "success")
    return redirect(url_for("login"))


# -------------------------------------------------------------- dashboards
@app.route("/dashboard")
@login_required
def dashboard():
    """Send each user to the dashboard for their role."""
    if session["role"] == "librarian":
        return redirect(url_for("librarian_dashboard"))
    return redirect(url_for("student_dashboard"))


def get_catalogue():
    """All books, ordered by id."""
    return db.get_db().execute("SELECT * FROM books ORDER BY id").fetchall()


def get_active_loans(user_id=None):
    """Books that are issued and not yet returned (all students, or one student)."""
    sql = ("SELECT i.id, i.book_id, i.issue_date, i.due_date, b.title, u.full_name "
           "FROM issued_books i JOIN books b ON b.id = i.book_id "
           "JOIN users u ON u.id = i.user_id WHERE i.return_date IS NULL")
    args = ()
    if user_id is not None:
        sql += " AND i.user_id = ?"
        args = (user_id,)
    rows = db.get_db().execute(sql + " ORDER BY i.due_date", args).fetchall()

    loans = []
    for row in rows:
        loan = dict(row)
        loan["overdue"] = rules.is_overdue(rules.parse_date(row["due_date"]))
        loans.append(loan)
    return loans


@app.route("/student")
@role_required("student")
def student_dashboard():
    loans = get_active_loans(session["user_id"])
    held_book_ids = [loan["book_id"] for loan in loans]
    return render_template(
        "student_dashboard.html",
        books=get_catalogue(),
        loans=loans,
        held_book_ids=held_book_ids,
        at_limit=len(loans) >= rules.MAX_BOOKS_PER_STUDENT,
        max_books=rules.MAX_BOOKS_PER_STUDENT,
        overdue_count=sum(1 for loan in loans if loan["overdue"]),
        today=date.today().isoformat())


@app.route("/librarian")
@role_required("librarian")
def librarian_dashboard():
    loans = get_active_loans()
    return render_template(
        "librarian_dashboard.html",
        books=get_catalogue(),
        loans=loans,
        overdue_count=sum(1 for loan in loans if loan["overdue"]))


# ------------------------------------------------------------ issue a book
@app.route("/issue/<int:book_id>", methods=["POST"])
@role_required("student")
def issue_book(book_id):
    database = db.get_db()
    user_id = session["user_id"]
    book = database.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    holding = database.execute(
        "SELECT COUNT(*) FROM issued_books WHERE user_id = ? AND return_date IS NULL",
        (user_id,)).fetchone()[0]
    has_this_book = database.execute(
        "SELECT 1 FROM issued_books WHERE user_id = ? AND book_id = ? AND return_date IS NULL",
        (user_id, book_id)).fetchone()

    if book is None:
        flash("That book does not exist.", "error")
    elif book["copies_available"] <= 0:
        flash("'%s' is not available." % book["title"], "error")
    elif has_this_book:
        flash("You already hold a copy of '%s'." % book["title"], "error")
    elif holding >= rules.MAX_BOOKS_PER_STUDENT:
        flash("You already hold %d books. Return one before issuing another."
              % rules.MAX_BOOKS_PER_STUDENT, "error")
    else:
        issue_date = date.today()
        due_date = rules.calculate_due_date(issue_date)
        database.execute(
            "INSERT INTO issued_books (user_id, book_id, issue_date, due_date) VALUES (?, ?, ?, ?)",
            (user_id, book_id, issue_date.isoformat(), due_date.isoformat()))
        database.execute("UPDATE books SET copies_available = copies_available - 1 WHERE id = ?",
                         (book_id,))
        database.commit()
        flash("'%s' issued. Due date: %s." % (book["title"], due_date.isoformat()), "success")
    return redirect(url_for("student_dashboard"))


# ----------------------------------------------------------- return a book
@app.route("/return/<int:loan_id>", methods=["POST"])
@role_required("student")
def return_book(loan_id):
    database = db.get_db()
    loan = database.execute(
        "SELECT i.*, b.title FROM issued_books i JOIN books b ON b.id = i.book_id "
        "WHERE i.id = ? AND i.user_id = ? AND i.return_date IS NULL",
        (loan_id, session["user_id"])).fetchone()
    return_date = rules.parse_date(request.form.get("return_date"))

    if loan is None:
        flash("That issued book was not found.", "error")
    elif return_date is None:
        flash("Please enter a valid return date.", "error")
    elif return_date < rules.parse_date(loan["issue_date"]):
        flash("The return date cannot be before the issue date (%s)." % loan["issue_date"], "error")
    else:
        due_date = rules.parse_date(loan["due_date"])
        fine = rules.calculate_fine(due_date, return_date)
        late = rules.days_late(due_date, return_date)
        database.execute("UPDATE issued_books SET return_date = ?, fine = ? WHERE id = ?",
                         (return_date.isoformat(), fine, loan_id))
        database.execute("UPDATE books SET copies_available = copies_available + 1 WHERE id = ?",
                         (loan["book_id"],))
        database.commit()
        if fine == 0:
            flash("'%s' returned on time. Fine: Rs. 0." % loan["title"], "success")
        else:
            flash("'%s' returned %d day(s) late. Fine: Rs. %d." % (loan["title"], late, fine),
                  "error")
    return redirect(url_for("student_dashboard"))


if __name__ == "__main__":
    app.run(debug=False, port=5005)
