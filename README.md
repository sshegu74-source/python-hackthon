# College Library Management (Flask + SQLite)

A web application that replaces the library's paper register. The librarian and
students log in; students borrow and return books; the system applies the
library rules automatically (due dates and late-return fines).

## Project structure
```
library/
├── app.py                  Flask routes, login/role decorators, flash messages
├── db.py                   SQLite connection, tables, password hashing, demo data
├── rules.py                Pure business rules (due date, fine, overdue, date parsing)
├── test_library.py         Automated tests (27 checks)
├── requirements.txt
├── static/style.css        Stylesheet
└── templates/
    ├── base.html           Common layout (top bar, flash messages)
    ├── login.html
    ├── student_dashboard.html
    └── librarian_dashboard.html
```

## Run it
```
pip install -r requirements.txt
python app.py
```
Open http://127.0.0.1:5000

The database `library.db` is created automatically with demo data.
Delete `library.db` and start again to reset everything (including locked accounts).

## Run the tests
```
python test_library.py
```

## Demo accounts
| Role      | Username   | Password |
|-----------|------------|----------|
| Librarian | librarian1 | lib123   |
| Student   | student1   | stu123   |
| Student   | student2   | stu123   |

`student1` already holds one OVERDUE book (due 5 days ago), and book 205 has
0 copies so it shows "Not available".

## Library rules (all in rules.py)
| Rule | Value |
|------|-------|
| Loan period | due date = issue date + 7 days |
| Books per student | maximum 3, never the same book twice at once |
| Late fine | Rs. 2 per day after the due date, maximum Rs. 50 per book |
| Login | account locked after 3 failed attempts |
