"""Library Manager: books, members and loans.
Run with:  python library_app.py   (nothing to install)
"""
import csv
import re
import sqlite3
import tkinter as tk
from datetime import date, timedelta
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

DB_FILE = Path(__file__).with_name("library.db")
LOAN_DAYS = 14


# ============================================================
# DATABASE
# ============================================================
class Database:
    def __init__(self, path):
        self.con = sqlite3.connect(path)
        self.con.execute("PRAGMA foreign_keys = ON")
        self.con.executescript("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY, title TEXT, author TEXT,
                year INTEGER, copies INTEGER);
            CREATE TABLE IF NOT EXISTS members (
                id INTEGER PRIMARY KEY, name TEXT, email TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS loans (
                id INTEGER PRIMARY KEY,
                book_id INTEGER REFERENCES books(id) ON DELETE CASCADE,
                member_id INTEGER REFERENCES members(id) ON DELETE CASCADE,
                loan_date TEXT, due_date TEXT, return_date TEXT);
        """)

    def query(self, sql, args=()):
        """Run a SELECT and return all rows."""
        return self.con.execute(sql, args).fetchall()

    def run(self, sql, args=()):
        """Run INSERT, UPDATE or DELETE and save the change."""
        with self.con:
            self.con.execute(sql, args)


# ============================================================
# LIBRARY RULES AND VALIDATION
# ============================================================
class Library:
    def __init__(self, db):
        self.db = db

    # ---------- books ----------
    def books(self):
        return self.db.query("""
            SELECT id, title, author, year, copies,
                   copies - (SELECT COUNT(*) FROM loans
                             WHERE book_id = books.id AND return_date IS NULL)
            FROM books ORDER BY title""")

    def on_loan(self, column, key):
        """Number of books not yet returned, for one book or one member."""
        sql = f"SELECT COUNT(*) FROM loans WHERE {column} = ? AND return_date IS NULL"
        return self.db.query(sql, (key,))[0][0]

    def save_book(self, key, title, author, year, copies):
        title, author = title.strip(), author.strip()
        if not title or not author:
            raise ValueError("Title and author are required.")
        try:
            year, copies = int(year), int(copies)
        except ValueError:
            raise ValueError("Year and copies must be whole numbers.")
        if not 1000 <= year <= date.today().year:
            raise ValueError(f"Year must be between 1000 and {date.today().year}.")
        if not 0 <= copies <= 1000:
            raise ValueError("Copies must be between 0 and 1000.")
        for row in self.books():
            if row[0] != key and (row[1].casefold(), row[2].casefold()) == (
                    title.casefold(), author.casefold()):
                raise ValueError("This book is already in the library.")
        if key is None:
            self.db.run("INSERT INTO books (title, author, year, copies) VALUES (?,?,?,?)",
                        (title, author, year, copies))
        else:
            if copies < self.on_loan("book_id", key):
                raise ValueError("Copies cannot be fewer than the number on loan.")
            self.db.run("UPDATE books SET title=?, author=?, year=?, copies=? WHERE id=?",
                        (title, author, year, copies, key))

    def delete_book(self, key):
        if self.on_loan("book_id", key):
            raise ValueError("This book is on loan. Return it first.")
        self.db.run("DELETE FROM books WHERE id=?", (key,))

    # ---------- members ----------
    def members(self):
        return self.db.query("""
            SELECT id, name, email,
                   (SELECT COUNT(*) FROM loans
                    WHERE member_id = members.id AND return_date IS NULL)
            FROM members ORDER BY name""")

    def save_member(self, key, name, email):
        name, email = name.strip(), email.strip().lower()
        if len(name) < 2:
            raise ValueError("Please enter the member's name.")
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
            raise ValueError("Please enter a valid e-mail, like anna@example.com.")
        try:
            if key is None:
                self.db.run("INSERT INTO members (name, email) VALUES (?,?)", (name, email))
            else:
                self.db.run("UPDATE members SET name=?, email=? WHERE id=?", (name, email, key))
        except sqlite3.IntegrityError:
            raise ValueError("Another member already uses this e-mail.")

    def delete_member(self, key):
        if self.on_loan("member_id", key):
            raise ValueError("This member still has books. Return them first.")
        self.db.run("DELETE FROM members WHERE id=?", (key,))

    # ---------- loans ----------
    def loans(self):
        rows = self.db.query("""
            SELECT loans.id, title, name, loan_date, due_date, return_date
            FROM loans JOIN books ON books.id = book_id
                       JOIN members ON members.id = member_id
            ORDER BY loan_date DESC""")
        result = []
        for key, title, name, start, due, returned in rows:
            if returned:
                status = "Returned"
            elif due < date.today().isoformat():
                status = "Overdue"
            else:
                status = "Active"
            result.append((key, title, name, start, due, returned or "", status))
        return result

    def lend(self, book_id, member_id):
        available = {row[0]: row[5] for row in self.books()}
        if book_id not in available or member_id is None:
            raise ValueError("Please choose a book and a member.")
        if available[book_id] < 1:
            raise ValueError("No copies of this book are available.")
        today = date.today()
        self.db.run("INSERT INTO loans (book_id, member_id, loan_date, due_date) VALUES (?,?,?,?)",
                    (book_id, member_id, today.isoformat(),
                     (today + timedelta(days=LOAN_DAYS)).isoformat()))

    def return_book(self, key):
        self.db.run("UPDATE loans SET return_date=? WHERE id=? AND return_date IS NULL",
                    (date.today().isoformat(), key))

    def extend_loan(self, key):
        """Add 7 days to the due date of an open loan."""
        rows = self.db.query("SELECT due_date FROM loans WHERE id=? AND return_date IS NULL",
                             (key,))
        if not rows:
            raise ValueError("A returned loan cannot be extended.")
        new_date = date.fromisoformat(rows[0][0]) + timedelta(days=7)
        self.db.run("UPDATE loans SET due_date=? WHERE id=?", (new_date.isoformat(), key))

    def delete_loan(self, key):
        if self.db.query("SELECT 1 FROM loans WHERE id=? AND return_date IS NULL", (key,)):
            raise ValueError("Return the book before deleting the record.")
        self.db.run("DELETE FROM loans WHERE id=?", (key,))


# ============================================================
# USER INTERFACE
# ============================================================
class FormWindow(tk.Toplevel):
    """A small window with input fields and a Save button."""

    def __init__(self, parent, title, fields, on_save):
        """fields is a list of (label, starting value, choices or None)."""
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.on_save = on_save
        self.inputs = []
        for row, (label, value, choices) in enumerate(fields):
            ttk.Label(self, text=label).grid(row=row, column=0, sticky="w", padx=10, pady=5)
            if choices is None:
                widget = ttk.Entry(self, width=40)
                widget.insert(0, value)
            else:
                widget = ttk.Combobox(self, values=choices, state="readonly", width=38)
            widget.grid(row=row, column=1, padx=10, pady=5)
            self.inputs.append(widget)
        ttk.Button(self, text="Save", command=self.save).grid(
            row=len(fields), column=1, sticky="e", padx=10, pady=10)
        self.transient(parent)
        self.inputs[0].focus_set()
        self.wait_visibility()
        self.grab_set()             # block the main window while open

    def save(self):
        try:
            self.on_save(*[widget.get() for widget in self.inputs])
        except ValueError as error:
            messagebox.showwarning("Please check", str(error), parent=self)
            return
        except sqlite3.Error as error:
            messagebox.showerror("Database error", str(error), parent=self)
            return
        self.destroy()


class Page(ttk.Frame):
    """One tab: search box, sortable table and buttons."""

    def __init__(self, notebook, name, columns, load_rows, buttons):
        super().__init__(notebook, padding=10)
        notebook.add(self, text=name)
        self.name, self.columns, self.load_rows = name, columns, load_rows
        self.sort_column, self.reverse = None, False

        top = ttk.Frame(self)
        top.pack(fill="x", pady=(0, 8))
        ttk.Label(top, text="Search:").pack(side="left")
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *_: self.refresh())
        ttk.Entry(top, textvariable=self.search, width=40).pack(side="left", padx=8)

        bottom = ttk.Frame(self)
        bottom.pack(side="bottom", fill="x", pady=(8, 0))
        for text, command in buttons:
            ttk.Button(bottom, text=text, command=command).pack(side="left", padx=(0, 8))

        self.table = ttk.Treeview(self, columns=columns, show="headings", selectmode="browse")
        for index, column in enumerate(columns):
            self.table.heading(column, text=column, command=lambda i=index: self.sort(i))
            self.table.column(column, width=130)
        self.table.tag_configure("Overdue", foreground="red")
        self.table.pack(fill="both", expand=True)

    def sort(self, index):
        self.reverse = not self.reverse if self.sort_column == index else False
        self.sort_column = index
        self.refresh()

    def visible_rows(self):
        """Rows that match the search, in the chosen order. row[0] is the hidden id."""
        text = self.search.get().strip().casefold()
        rows = [row for row in self.load_rows()
                if text in " ".join(str(value) for value in row[1:]).casefold()]
        if self.sort_column is not None:
            i = self.sort_column + 1
            rows.sort(key=lambda r: r[i] if isinstance(r[i], int) else r[i].casefold(),
                      reverse=self.reverse)
        return rows

    def refresh(self):
        self.table.delete(*self.table.get_children())
        for row in self.visible_rows():
            self.table.insert("", "end", iid=row[0], values=row[1:], tags=(row[-1],))

    def selected_id(self):
        selection = self.table.selection()
        if not selection:
            raise ValueError("Please select a row first.")
        return int(selection[0])

    def export_csv(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            initialfile=f"{self.name.lower()}.csv",
                                            filetypes=[("CSV file", "*.csv")])
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.writer(file)
            writer.writerow(self.columns)
            writer.writerows(row[1:] for row in self.visible_rows())
        messagebox.showinfo("Export", "The file was saved.")


class Dashboard(ttk.Frame):
    """First page: four number cards and a bar chart."""

    def __init__(self, notebook, library):
        super().__init__(notebook, padding=20)
        notebook.add(self, text="Dashboard")
        self.library = library

        cards = ttk.Frame(self)
        cards.pack(fill="x")
        self.numbers = []
        for title in ("Books", "Members", "On loan", "Overdue"):
            card = tk.Frame(cards, bg="white", padx=20, pady=12)
            card.pack(side="left", expand=True, fill="x", padx=5)
            tk.Label(card, text=title, bg="white").pack()
            number = tk.Label(card, bg="white", fg="#2563a8", font=("Segoe UI", 22, "bold"))
            number.pack()
            self.numbers.append(number)

        ttk.Label(self, text="Available copies of each book").pack(anchor="w", pady=(20, 5))
        self.chart = tk.Canvas(self, bg="white", highlightthickness=0)
        self.chart.pack(fill="both", expand=True)

    def refresh(self):
        books = self.library.books()
        loans = self.library.loans()

        # The four numbers, in the same order as the cards
        values = [len(books),
                  len(self.library.members()),
                  len([loan for loan in loans if loan[6] != "Returned"]),
                  len([loan for loan in loans if loan[6] == "Overdue"])]
        for label, value in zip(self.numbers, values):
            label.config(text=value)

        # The chart: one bar for each of the first 8 books
        self.chart.delete("all")
        for i, book in enumerate(books[:8]):
            title, available = book[1], book[5]
            y = 15 + i * 30
            width = min(available * 40, 320)
            self.chart.create_text(10, y + 8, text=title[:25], anchor="w")
            self.chart.create_rectangle(200, y, 200 + width, y + 16, fill="#2563a8", width=0)
            self.chart.create_text(210 + width, y + 8, text=available, anchor="w")


class App(tk.Tk):
    def __init__(self, library):
        super().__init__()
        self.library = library
        self.title("Library Manager")
        self.geometry("950x560")
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), background="#f4f6fb")
        style.configure("TButton", background="#2563a8", foreground="white", padding=6)
        style.map("TButton", background=[("active", "#1d4f88")])
        style.configure("TNotebook.Tab", padding=(16, 8))
        style.map("TNotebook.Tab", background=[("selected", "#2563a8")],
                  foreground=[("selected", "white")], padding=[("selected", (16, 8))])
        style.configure("Treeview", rowheight=28, background="white", fieldbackground="white")
        style.configure("Treeview.Heading", background="#dbe4f0", font=("Segoe UI", 10, "bold"))
        self.option_add("*Toplevel.background", "#f4f6fb")
        # Any other error shows a message instead of failing silently.
        self.report_callback_exception = lambda kind, error, trace: messagebox.showerror(
            "Unexpected error", str(error))

        # "wn" puts the page buttons on the left side, like a menu
        style.configure("TNotebook", tabposition="wn")
        style.configure("TNotebook.Tab", width=13)

        notebook = ttk.Notebook(self)
        notebook.pack(fill="both", expand=True)
        self.dashboard = Dashboard(notebook, library)
        self.books = Page(notebook, "Books",
                          ("Title", "Author", "Year", "Copies", "Available"), library.books, [
                              ("Add", self.safe(self.add_book)),
                              ("Edit", self.safe(self.edit_book)),
                              ("Delete", self.safe(self.delete_book)),
                              ("Import CSV", self.safe(self.import_books)),
                              ("Export CSV", self.safe(lambda: self.books.export_csv()))])
        self.members = Page(notebook, "Members",
                            ("Name", "E-mail", "Books held"), library.members, [
                                ("Add", self.safe(self.add_member)),
                                ("Edit", self.safe(self.edit_member)),
                                ("Delete", self.safe(self.delete_member)),
                                ("Export CSV", self.safe(lambda: self.members.export_csv()))])
        self.loans = Page(notebook, "Loans",
                          ("Book", "Member", "Borrowed", "Due", "Returned", "Status"),
                          library.loans, [
                              ("Lend book", self.safe(self.lend)),
                              ("Return", self.safe(self.return_book)),
                              ("Extend 7 days", self.safe(self.extend)),
                              ("Delete", self.safe(self.delete_loan)),
                              ("Export CSV", self.safe(lambda: self.loans.export_csv()))])
        self.add_help_page(notebook)
        notebook.bind("<<NotebookTabChanged>>", lambda event: self.refresh_all())
        self.refresh_all()

    def add_help_page(self, notebook):
        page = ttk.Frame(notebook, padding=20)
        notebook.add(page, text="Help / About")
        text = (
            "HOW TO USE\n\n"
            "Books and Members: add, edit and delete records.\n"
            "Loans: lend, return or extend a book.\n"
            "Type in Search to filter. Click a column title to sort.\n"
            f"A loan lasts {LOAN_DAYS} days. Overdue loans are red.\n\n"
            "ABOUT\n\n"
            "Library Manager, a Visual Programming project.\n"
            "Made with Python, Tkinter and SQLite."
        )
        ttk.Label(page, text=text, justify="left").pack(anchor="nw")

    def refresh_all(self):
        for page in (self.dashboard, self.books, self.members, self.loans):
            page.refresh()

    def safe(self, action):
        """Wrap a button action so that errors show a message and never crash."""
        def wrapper():
            try:
                action()
            except ValueError as error:
                messagebox.showwarning("Please check", str(error))
            except (sqlite3.Error, OSError, csv.Error) as error:
                messagebox.showerror("Error", str(error))
            self.refresh_all()
        return wrapper

    # ---------- book actions ----------
    def book_form(self, title, key, values):
        labels = ("Title", "Author", "Year", "Copies")
        fields = [(label, value, None) for label, value in zip(labels, values)]
        window = FormWindow(self, title, fields,
                            lambda *data: self.library.save_book(key, *data))
        self.wait_window(window)

    def add_book(self):
        self.book_form("Add book", None, ("", "", date.today().year, 1))

    def edit_book(self):
        key = self.books.selected_id()
        row = next(r for r in self.library.books() if r[0] == key)
        self.book_form("Edit book", key, row[1:5])

    def delete_book(self):
        key = self.books.selected_id()
        if messagebox.askyesno("Confirm", "Delete this book and its history?"):
            self.library.delete_book(key)

    def import_books(self):
        """CSV columns: Title, Author, Year, Copies."""
        path = filedialog.askopenfilename(filetypes=[("CSV file", "*.csv")])
        if not path:
            return
        added, skipped = 0, 0
        with open(path, newline="", encoding="utf-8-sig") as file:
            for row in csv.DictReader(file):
                try:
                    self.library.save_book(None, row["Title"], row["Author"],
                                           row["Year"], row["Copies"])
                    added += 1
                except (KeyError, ValueError, TypeError, AttributeError):
                    skipped += 1
        messagebox.showinfo("Import", f"Added: {added}\nSkipped (invalid): {skipped}")

    # ---------- member actions ----------
    def member_form(self, title, key, values):
        fields = [("Name", values[0], None), ("E-mail", values[1], None)]
        window = FormWindow(self, title, fields,
                            lambda *data: self.library.save_member(key, *data))
        self.wait_window(window)

    def add_member(self):
        self.member_form("Add member", None, ("", ""))

    def edit_member(self):
        key = self.members.selected_id()
        row = next(r for r in self.library.members() if r[0] == key)
        self.member_form("Edit member", key, row[1:3])

    def delete_member(self):
        key = self.members.selected_id()
        if messagebox.askyesno("Confirm", "Delete this member and their history?"):
            self.library.delete_member(key)

    # ---------- loan actions ----------
    def lend(self):
        books = {f"{r[1]} (#{r[0]})": r[0] for r in self.library.books() if r[5] > 0}
        members = {f"{r[1]} <{r[2]}>": r[0] for r in self.library.members()}
        fields = [("Book", "", list(books)), ("Member", "", list(members))]
        window = FormWindow(self, "Lend book", fields, lambda book, member:
                            self.library.lend(books.get(book), members.get(member)))
        self.wait_window(window)

    def return_book(self):
        self.library.return_book(self.loans.selected_id())

    def extend(self):
        self.library.extend_loan(self.loans.selected_id())

    def delete_loan(self):
        key = self.loans.selected_id()
        if messagebox.askyesno("Confirm", "Delete this loan record?"):
            self.library.delete_loan(key)


# ============================================================
# START
# ============================================================
def add_sample_data(library):
    for book in [("Clean Code", "Robert C. Martin", 2008, 3),
                 ("The Hobbit", "J. R. R. Tolkien", 1937, 2),
                 ("Pride and Prejudice", "Jane Austen", 1813, 4)]:
        library.save_book(None, *book)
    library.save_member(None, "Anna Kowalska", "anna@example.com")
    library.save_member(None, "John Smith", "john@example.com")


def main():
    first_run = not DB_FILE.exists()
    try:
        library = Library(Database(DB_FILE))
        if first_run:
            add_sample_data(library)
    except (sqlite3.Error, OSError) as error:
        messagebox.showerror("Cannot start", str(error))
        return
    App(library).mainloop()


if __name__ == "__main__":
    main()
