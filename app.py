from flask import Flask, request, redirect, url_for, session, flash, render_template_string
from datetime import datetime
from functools import wraps
import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATABASE = os.path.join(BASE_DIR, "kofdom.db")



app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "kofdom-foundation-secret-key")


ADMIN_USERNAME = "admin"
ADMIN_PASSWORD = "admin123"


# ============================================================
# DATABASE
# ============================================================

def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS donations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            donor_name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            amount REAL NOT NULL,
            purpose TEXT,
            payment_method TEXT,
            reference TEXT,
            status TEXT DEFAULT 'Pending',
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS beneficiaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT,
            location TEXT,
            category TEXT,
            assistance TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS volunteers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            skills TEXT,
            availability TEXT,
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT,
            target REAL DEFAULT 0,
            raised REAL DEFAULT 0,
            beneficiaries INTEGER DEFAULT 0,
            status TEXT DEFAULT 'Active',
            created_at TEXT NOT NULL
        )
    """)

    cur.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            event_date TEXT,
            location TEXT,
            created_at TEXT NOT NULL
        )
    """)

    conn.commit()

    # Demo projects
    count = cur.execute("SELECT COUNT(*) FROM projects").fetchone()[0]

    if count == 0:
        cur.execute("""
            INSERT INTO projects
            (name, description, target, raised, beneficiaries, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            "Education Support Program",
            "Supporting students and children with educational materials and scholarships.",
            20000,
            8500,
            35,
            "Active",
            now()
        ))

        cur.execute("""
            INSERT INTO projects
            (name, description, target, raised, beneficiaries, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            "Community Health Outreach",
            "Providing health education and basic support to underserved communities.",
            15000,
            6000,
            120,
            "Active",
            now()
        ))

        conn.commit()

    conn.close()


def now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ============================================================
# LOGIN
# ============================================================

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not session.get("admin"):
            flash("Please log in as administrator.", "error")
            return redirect(url_for("login"))
        return f(*args, **kwargs)

    return decorated


# ============================================================
# COMMON HTML
# ============================================================

BASE = """
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">

<title>{{ title }} | KOFDOM Foundation</title>

<style>

* {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
}

body {
    font-family: Arial, Helvetica, sans-serif;
    background: #f5f7fb;
    color: #222;
    line-height: 1.6;
}

nav {
    background: #ffffff;
    padding: 16px 7%;
    display: flex;
    justify-content: space-between;
    align-items: center;
    box-shadow: 0 2px 10px rgba(0,0,0,.08);
    position: sticky;
    top: 0;
    z-index: 100;
}

.logo {
    font-size: 23px;
    font-weight: bold;
    color: #6a1b9a;
}

.logo span {
    color: #f57c00;
}

nav a {
    text-decoration: none;
    color: #333;
    margin-left: 18px;
    font-weight: 600;
}

nav a:hover {
    color: #6a1b9a;
}

.hero {
    background: linear-gradient(135deg, #6a1b9a, #8e24aa);
    color: white;
    padding: 90px 7%;
}

.hero-content {
    max-width: 800px;
}

.hero h1 {
    font-size: 52px;
    margin-bottom: 20px;
}

.hero p {
    font-size: 19px;
    margin-bottom: 30px;
}

.btn {
    display: inline-block;
    padding: 13px 22px;
    border-radius: 8px;
    text-decoration: none;
    font-weight: bold;
    border: none;
    cursor: pointer;
}

.btn-primary {
    background: #f57c00;
    color: white;
}

.btn-secondary {
    background: white;
    color: #6a1b9a;
    margin-left: 10px;
}

.container {
    width: 86%;
    max-width: 1200px;
    margin: 45px auto;
}

.section-title {
    text-align: center;
    margin-bottom: 30px;
}

.section-title h2 {
    color: #6a1b9a;
    font-size: 32px;
}

.cards {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
    gap: 22px;
}

.card {
    background: white;
    padding: 25px;
    border-radius: 14px;
    box-shadow: 0 4px 18px rgba(0,0,0,.07);
}

.card h3 {
    color: #6a1b9a;
    margin-bottom: 10px;
}

.stats {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 20px;
}

.stat {
    background: white;
    padding: 25px;
    border-radius: 12px;
    box-shadow: 0 3px 15px rgba(0,0,0,.06);
}

.stat h2 {
    color: #6a1b9a;
    font-size: 30px;
}

form {
    background: white;
    padding: 30px;
    border-radius: 14px;
    box-shadow: 0 4px 20px rgba(0,0,0,.07);
}

.form-group {
    margin-bottom: 18px;
}

label {
    display: block;
    margin-bottom: 7px;
    font-weight: bold;
}

input,
textarea,
select {
    width: 100%;
    padding: 12px;
    border: 1px solid #ddd;
    border-radius: 7px;
    font-size: 15px;
}

textarea {
    min-height: 120px;
}

table {
    width: 100%;
    border-collapse: collapse;
    background: white;
}

th,
td {
    padding: 13px;
    border-bottom: 1px solid #eee;
    text-align: left;
}

th {
    background: #6a1b9a;
    color: white;
}

.alert {
    padding: 14px;
    border-radius: 8px;
    margin-bottom: 20px;
    background: #eee;
}

.alert.success {
    background: #d9f7e3;
    color: #126b35;
}

.alert.error {
    background: #ffe0e0;
    color: #a00000;
}

.dashboard-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 20px;
    margin-bottom: 35px;
}

.dashboard-card {
    background: white;
    padding: 25px;
    border-radius: 12px;
    box-shadow: 0 3px 15px rgba(0,0,0,.06);
}

.dashboard-card h2 {
    font-size: 32px;
    color: #6a1b9a;
}

.admin-nav {
    background: #30104d;
    padding: 12px 7%;
}

.admin-nav a {
    color: white;
    text-decoration: none;
    margin-right: 18px;
}

.progress {
    background: #eee;
    height: 10px;
    border-radius: 20px;
    margin-top: 10px;
    overflow: hidden;
}

.progress-bar {
    background: #f57c00;
    height: 100%;
}

footer {
    margin-top: 60px;
    background: #24112f;
    color: white;
    padding: 45px 7%;
}

.footer-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 30px;
}

footer h3 {
    color: #f57c00;
    margin-bottom: 12px;
}

@media(max-width: 700px) {

    nav {
        flex-direction: column;
        gap: 12px;
    }

    nav a {
        margin-left: 8px;
        font-size: 13px;
    }

    .hero h1 {
        font-size: 36px;
    }

    .hero {
        padding: 60px 7%;
    }

    table {
        font-size: 12px;
    }
}

</style>
</head>

<body>

<nav>

    <div class="logo">
        KOFDOM <span>Foundation</span>
    </div>

    <div>
        <a href="{{ url_for('home') }}">Home</a>
        <a href="{{ url_for('about') }}">About</a>
        <a href="{{ url_for('projects') }}">Projects</a>
        <a href="{{ url_for('events') }}">Events</a>
        <a href="{{ url_for('volunteer') }}">Volunteer</a>
        <a href="{{ url_for('donate') }}">Donate</a>
        <a href="{{ url_for('contact') }}">Contact</a>
    </div>

</nav>

{% with messages = get_flashed_messages(with_categories=true) %}
    {% for category, message in messages %}
        <div class="container" style="margin-bottom:0;">
            <div class="alert {{ category }}">{{ message }}</div>
        </div>
    {% endfor %}
{% endwith %}

{{ content|safe }}

<footer>

<div class="footer-grid">

    <div>
        <h3>KOFDOM Foundation</h3>
        <p>
            Creating opportunities, supporting communities
            and changing lives through compassion and action.
        </p>
    </div>

    <div>
        <h3>Quick Links</h3>
        <p>About Us</p>
        <p>Our Projects</p>
        <p>Volunteer</p>
        <p>Donate</p>
    </div>

    <div>
        <h3>Contact</h3>
        <p>Email: info@kofdomfoundation.org</p>
        <p>Phone: +233 XX XXX XXXX</p>
        <p>Ghana</p>
    </div>

</div>

<p style="margin-top:30px;text-align:center;">
© 2026 KOFDOM Foundation. All Rights Reserved.
</p>

</footer>

</body>
</html>
"""


def page(title, body):
    return render_template_string(
        BASE,
        title=title,
        content=body
    )


# ============================================================
# HOME
# ============================================================

@app.route("/")
def home():

    conn = get_db()

    projects = conn.execute("""
        SELECT * FROM projects
        ORDER BY id DESC
        LIMIT 3
    """).fetchall()

    total_donations = conn.execute("""
        SELECT COALESCE(SUM(amount),0)
        FROM donations
        WHERE status='Confirmed'
    """).fetchone()[0]

    beneficiaries = conn.execute("""
        SELECT COUNT(*) FROM beneficiaries
    """).fetchone()[0]

    volunteers = conn.execute("""
        SELECT COUNT(*) FROM volunteers
    """).fetchone()[0]

    conn.close()

    body = render_template_string("""
    <section class="hero">

        <div class="hero-content">

            <h1>Changing Lives. Building Communities.</h1>

            <p>
                KOFDOM Foundation is committed to creating opportunities,
                supporting vulnerable people and developing stronger
                communities through meaningful action.
            </p>

            <a class="btn btn-primary"
               href="{{ url_for('donate') }}">
               Donate Now
            </a>

            <a class="btn btn-secondary"
               href="{{ url_for('volunteer') }}">
               Become a Volunteer
            </a>

        </div>

    </section>

    <div class="container">

        <div class="section-title">
            <h2>Our Impact</h2>
        </div>

        <div class="stats">

            <div class="stat">
                <h2>GHS {{ "%.2f"|format(total_donations) }}</h2>
                <p>Confirmed Donations</p>
            </div>

            <div class="stat">
                <h2>{{ beneficiaries }}</h2>
                <p>Beneficiaries</p>
            </div>

            <div class="stat">
                <h2>{{ volunteers }}</h2>
                <p>Volunteers</p>
            </div>

            <div class="stat">
                <h2>{{ projects|length }}</h2>
                <p>Featured Projects</p>
            </div>

        </div>

    </div>

    <div class="container">

        <div class="section-title">
            <h2>What We Do</h2>
            <p>Our work focuses on practical community impact.</p>
        </div>

        <div class="cards">

            <div class="card">
                <h3>🎓 Education</h3>
                <p>
                    Supporting students with educational resources,
                    scholarships and opportunities.
                </p>
            </div>

            <div class="card">
                <h3>❤️ Health</h3>
                <p>
                    Supporting health outreach programs and
                    community health initiatives.
                </p>
            </div>

            <div class="card">
                <h3>🤝 Community Support</h3>
                <p>
                    Providing assistance to vulnerable individuals
                    and families.
                </p>
            </div>

            <div class="card">
                <h3>🌱 Development</h3>
                <p>
                    Supporting sustainable initiatives that
                    strengthen local communities.
                </p>
            </div>

        </div>

    </div>

    <div class="container">

        <div class="section-title">
            <h2>Featured Projects</h2>
        </div>

        <div class="cards">

        {% for project in projects %}

            <div class="card">

                <h3>{{ project['name'] }}</h3>

                <p>{{ project['description'] }}</p>

                <br>

                <strong>
                    GHS {{ "%.2f"|format(project['raised']) }}
                    /
                    GHS {{ "%.2f"|format(project['target']) }}
                </strong>

                {% set percent = (project['raised'] / project['target'] * 100) if project['target'] else 0 %}

                <div class="progress">
                    <div class="progress-bar"
                         style="width:{{ [percent,100]|min }}%;">
                    </div>
                </div>

                <p style="margin-top:10px;">
                    {{ project['beneficiaries'] }} beneficiaries
                </p>

            </div>

        {% endfor %}

        </div>

    </div>
    """,
    projects=projects,
    total_donations=total_donations,
    beneficiaries=beneficiaries,
    volunteers=volunteers
    )

    return page("Home", body)


# ============================================================
# ABOUT
# ============================================================

@app.route("/about")
def about():

    body = """
    <div class="container">

        <div class="section-title">
            <h2>About KOFDOM Foundation</h2>
        </div>

        <div class="card">

            <h3>Who We Are</h3>

            <p>
                KOFDOM Foundation is a community-focused charitable
                organization dedicated to supporting people,
                developing communities and creating opportunities
                for a better future.
            </p>

            <br>

            <h3>Our Mission</h3>

            <p>
                To empower individuals and communities through
                education, health support, social intervention
                and sustainable development initiatives.
            </p>

            <br>

            <h3>Our Vision</h3>

            <p>
                A society where every individual has access to
                opportunities and the support needed to live
                a dignified and productive life.
            </p>

            <br>

            <h3>Our Values</h3>

            <ul>
                <li>Integrity</li>
                <li>Compassion</li>
                <li>Accountability</li>
                <li>Transparency</li>
                <li>Community</li>
                <li>Service</li>
            </ul>

        </div>

    </div>
    """

    return page("About", body)


# ============================================================
# PROJECTS
# ============================================================

@app.route("/projects")
def projects():

    conn = get_db()

    projects = conn.execute("""
        SELECT * FROM projects
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="container">

        <div class="section-title">
            <h2>Our Projects</h2>
            <p>See how KOFDOM Foundation is making an impact.</p>
        </div>

        <div class="cards">

        {% for project in projects %}

            <div class="card">

                <h3>{{ project['name'] }}</h3>

                <p>{{ project['description'] }}</p>

                <br>

                <p>
                    <strong>Status:</strong>
                    {{ project['status'] }}
                </p>

                <p>
                    <strong>Beneficiaries:</strong>
                    {{ project['beneficiaries'] }}
                </p>

                <p>
                    <strong>Raised:</strong>
                    GHS {{ "%.2f"|format(project['raised']) }}
                </p>

                <p>
                    <strong>Target:</strong>
                    GHS {{ "%.2f"|format(project['target']) }}
                </p>

                {% set percent = (project['raised'] / project['target'] * 100) if project['target'] else 0 %}

                <div class="progress">
                    <div class="progress-bar"
                         style="width:{{ [percent,100]|min }}%;">
                    </div>
                </div>

            </div>

        {% else %}

            <p>No projects available.</p>

        {% endfor %}

        </div>

    </div>
    """, projects=projects)

    return page("Projects", body)


# ============================================================
# EVENTS
# ============================================================

@app.route("/events")
def events():

    conn = get_db()

    events = conn.execute("""
        SELECT * FROM events
        ORDER BY event_date ASC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="container">

        <div class="section-title">
            <h2>Upcoming Events</h2>
        </div>

        <div class="cards">

        {% for event in events %}

            <div class="card">

                <h3>{{ event['title'] }}</h3>

                <p>{{ event['description'] }}</p>

                <br>

                <strong>Date:</strong>
                {{ event['event_date'] }}

                <br>

                <strong>Location:</strong>
                {{ event['location'] }}

            </div>

        {% else %}

            <p>No upcoming events.</p>

        {% endfor %}

        </div>

    </div>
    """, events=events)

    return page("Events", body)


# ============================================================
# DONATION
# ============================================================

@app.route("/donate", methods=["GET", "POST"])
def donate():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        amount = request.form.get("amount", "").strip()
        purpose = request.form.get("purpose", "").strip()
        payment = request.form.get("payment_method", "").strip()

        if not name or not amount:
            flash("Name and donation amount are required.", "error")
            return redirect(url_for("donate"))

        try:
            amount = float(amount)

            if amount <= 0:
                raise ValueError

        except ValueError:

            flash("Please enter a valid donation amount.", "error")
            return redirect(url_for("donate"))

        reference = "KFD-" + datetime.now().strftime("%Y%m%d%H%M%S")

        conn = get_db()

        conn.execute("""
            INSERT INTO donations
            (donor_name, phone, email, amount, purpose,
             payment_method, reference, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            name,
            phone,
            email,
            amount,
            purpose,
            payment,
            reference,
            "Pending",
            now()
        ))

        conn.commit()
        conn.close()

        flash(
            f"Donation recorded successfully. Reference: {reference}",
            "success"
        )

        return redirect(url_for("donate"))

    body = """
    <div class="container">

        <div class="section-title">
            <h2>Support Our Work</h2>
            <p>
                Every contribution can make a difference.
            </p>
        </div>

        <form method="POST">

            <div class="form-group">
                <label>Full Name</label>
                <input name="name" required>
            </div>

            <div class="form-group">
                <label>Phone Number</label>
                <input name="phone">
            </div>

            <div class="form-group">
                <label>Email</label>
                <input type="email" name="email">
            </div>

            <div class="form-group">
                <label>Donation Amount (GHS)</label>
                <input type="number"
                       name="amount"
                       step="0.01"
                       min="1"
                       required>
            </div>

            <div class="form-group">
                <label>Purpose</label>

                <select name="purpose">

                    <option value="General Support">
                        General Support
                    </option>

                    <option value="Education">
                        Education
                    </option>

                    <option value="Health">
                        Health
                    </option>

                    <option value="Community Support">
                        Community Support
                    </option>

                    <option value="Other">
                        Other
                    </option>

                </select>

            </div>

            <div class="form-group">

                <label>Payment Method</label>

                <select name="payment_method">

                    <option value="Mobile Money">
                        Mobile Money
                    </option>

                    <option value="Bank Transfer">
                        Bank Transfer
                    </option>

                    <option value="Cash">
                        Cash
                    </option>

                </select>

            </div>

            <button class="btn btn-primary">
                Submit Donation
            </button>

        </form>

    </div>
    """

    return page("Donate", body)


# ============================================================
# VOLUNTEER
# ============================================================

@app.route("/volunteer", methods=["GET", "POST"])
def volunteer():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        skills = request.form.get("skills", "").strip()
        availability = request.form.get("availability", "").strip()

        if not name:
            flash("Your name is required.", "error")
            return redirect(url_for("volunteer"))

        conn = get_db()

        conn.execute("""
            INSERT INTO volunteers
            (name, phone, email, skills, availability, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            name,
            phone,
            email,
            skills,
            availability,
            now()
        ))

        conn.commit()
        conn.close()

        flash(
            "Thank you for volunteering with KOFDOM Foundation!",
            "success"
        )

        return redirect(url_for("volunteer"))

    body = """
    <div class="container">

        <div class="section-title">
            <h2>Become a Volunteer</h2>

            <p>
                Join us and use your time and skills to serve
                communities.
            </p>
        </div>

        <form method="POST">

            <div class="form-group">
                <label>Full Name</label>
                <input name="name" required>
            </div>

            <div class="form-group">
                <label>Phone Number</label>
                <input name="phone">
            </div>

            <div class="form-group">
                <label>Email</label>
                <input type="email" name="email">
            </div>

            <div class="form-group">
                <label>Skills / Area of Interest</label>

                <textarea
                    name="skills"
                    placeholder="Example: Teaching, IT, Health, Media, Fundraising">
                </textarea>

            </div>

            <div class="form-group">

                <label>Availability</label>

                <select name="availability">

                    <option>Weekdays</option>
                    <option>Weekends</option>
                    <option>Both</option>
                    <option>Occasionally</option>

                </select>

            </div>

            <button class="btn btn-primary">
                Register as Volunteer
            </button>

        </form>

    </div>
    """

    return page("Volunteer", body)


# ============================================================
# CONTACT
# ============================================================

@app.route("/contact")
def contact():

    body = """
    <div class="container">

        <div class="section-title">
            <h2>Contact KOFDOM Foundation</h2>
        </div>

        <div class="cards">

            <div class="card">

                <h3>📧 Email</h3>

                <p>
                    juliusowusuofori@gmail.com
                </p>

            </div>

            <div class="card">

                <h3>📞 Phone</h3>

                <p>
                    +233 595378657
                </p>

            </div>

            <div class="card">

                <h3>📍 Location</h3>

                <p>
                    Ghana
                </p>

            </div>

        </div>

    </div>
    """

    return page("Contact", body)


# ============================================================
# ADMIN LOGIN
# ============================================================

@app.route("/admin/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        username = request.form.get("username")
        password = request.form.get("password")

        if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:

            session["admin"] = True

            return redirect(url_for("admin_dashboard"))

        flash("Invalid username or password.", "error")

    body = """
    <div class="container" style="max-width:500px;">

        <div class="section-title">
            <h2>Admin Login</h2>
        </div>

        <form method="POST">

            <div class="form-group">
                <label>Username</label>
                <input name="username" required>
            </div>

            <div class="form-group">
                <label>Password</label>
                <input type="password"
                       name="password"
                       required>
            </div>

            <button class="btn btn-primary">
                Login
            </button>

        </form>

        <p style="margin-top:20px;">
            Demo login:
            <strong>admin / admin123</strong>
        </p>

    </div>
    """

    return page("Admin Login", body)


# ============================================================
# ADMIN DASHBOARD
# ============================================================

@app.route("/admin")
@admin_required
def admin_dashboard():

    conn = get_db()

    donations = conn.execute("""
        SELECT COALESCE(SUM(amount),0)
        FROM donations
        WHERE status='Confirmed'
    """).fetchone()[0]

    pending_donations = conn.execute("""
        SELECT COALESCE(SUM(amount),0)
        FROM donations
        WHERE status='Pending'
    """).fetchone()[0]

    beneficiaries = conn.execute("""
        SELECT COUNT(*) FROM beneficiaries
    """).fetchone()[0]

    volunteers = conn.execute("""
        SELECT COUNT(*) FROM volunteers
    """).fetchone()[0]

    projects = conn.execute("""
        SELECT COUNT(*) FROM projects
    """).fetchone()[0]

    events = conn.execute("""
        SELECT COUNT(*) FROM events
    """).fetchone()[0]

    recent_donations = conn.execute("""
        SELECT * FROM donations
        ORDER BY id DESC
        LIMIT 8
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="admin-nav">

        <a href="{{ url_for('admin_dashboard') }}">
            Dashboard
        </a>

        <a href="{{ url_for('admin_donations') }}">
            Donations
        </a>

        <a href="{{ url_for('admin_beneficiaries') }}">
            Beneficiaries
        </a>

        <a href="{{ url_for('admin_volunteers') }}">
            Volunteers
        </a>

        <a href="{{ url_for('admin_projects') }}">
            Projects
        </a>

        <a href="{{ url_for('admin_events') }}">
            Events
        </a>

        <a href="{{ url_for('logout') }}">
            Logout
        </a>

    </div>

    <div class="container">

        <div class="section-title">
            <h2>KOFDOM Admin Dashboard</h2>
        </div>

        <div class="dashboard-grid">

            <div class="dashboard-card">
                <h2>GHS {{ "%.2f"|format(donations) }}</h2>
                <p>Confirmed Donations</p>
            </div>

            <div class="dashboard-card">
                <h2>GHS {{ "%.2f"|format(pending_donations) }}</h2>
                <p>Pending Donations</p>
            </div>

            <div class="dashboard-card">
                <h2>{{ beneficiaries }}</h2>
                <p>Beneficiaries</p>
            </div>

            <div class="dashboard-card">
                <h2>{{ volunteers }}</h2>
                <p>Volunteers</p>
            </div>

            <div class="dashboard-card">
                <h2>{{ projects }}</h2>
                <p>Projects</p>
            </div>

            <div class="dashboard-card">
                <h2>{{ events }}</h2>
                <p>Events</p>
            </div>

        </div>

        <h2>Recent Donations</h2>

        <br>

        <div style="overflow-x:auto;">

        <table>

            <tr>
                <th>Donor</th>
                <th>Amount</th>
                <th>Purpose</th>
                <th>Status</th>
                <th>Date</th>
            </tr>

            {% for d in recent_donations %}

            <tr>

                <td>{{ d['donor_name'] }}</td>

                <td>
                    GHS {{ "%.2f"|format(d['amount']) }}
                </td>

                <td>{{ d['purpose'] }}</td>

                <td>{{ d['status'] }}</td>

                <td>{{ d['created_at'] }}</td>

            </tr>

            {% endfor %}

        </table>

        </div>

    </div>

    """,
    donations=donations,
    pending_donations=pending_donations,
    beneficiaries=beneficiaries,
    volunteers=volunteers,
    projects=projects,
    events=events,
    recent_donations=recent_donations
    )

    return page("Admin Dashboard", body)


# ============================================================
# ADMIN DONATIONS
# ============================================================

@app.route("/admin/donations")
@admin_required
def admin_donations():

    conn = get_db()

    donations = conn.execute("""
        SELECT * FROM donations
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="admin-nav">

        <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
        <a href="{{ url_for('admin_donations') }}">Donations</a>
        <a href="{{ url_for('admin_beneficiaries') }}">Beneficiaries</a>
        <a href="{{ url_for('admin_volunteers') }}">Volunteers</a>
        <a href="{{ url_for('admin_projects') }}">Projects</a>
        <a href="{{ url_for('admin_events') }}">Events</a>

    </div>

    <div class="container">

        <h2>Donations</h2>

        <br>

        <div style="overflow-x:auto;">

        <table>

        <tr>
            <th>Donor</th>
            <th>Phone</th>
            <th>Amount</th>
            <th>Purpose</th>
            <th>Method</th>
            <th>Reference</th>
            <th>Status</th>
            <th>Action</th>
        </tr>

        {% for d in donations %}

        <tr>

            <td>{{ d['donor_name'] }}</td>

            <td>{{ d['phone'] }}</td>

            <td>
                GHS {{ "%.2f"|format(d['amount']) }}
            </td>

            <td>{{ d['purpose'] }}</td>

            <td>{{ d['payment_method'] }}</td>

            <td>{{ d['reference'] }}</td>

            <td>{{ d['status'] }}</td>

            <td>

                {% if d['status'] == 'Pending' %}

                <a class="btn btn-primary"
                   href="{{ url_for('confirm_donation', donation_id=d['id']) }}">
                   Confirm
                </a>

                {% endif %}

            </td>

        </tr>

        {% endfor %}

        </table>

        </div>

    </div>
    """, donations=donations)

    return page("Donations", body)


@app.route("/admin/donations/confirm/<int:donation_id>")
@admin_required
def confirm_donation(donation_id):

    conn = get_db()

    conn.execute("""
        UPDATE donations
        SET status='Confirmed'
        WHERE id=?
    """, (donation_id,))

    conn.commit()
    conn.close()

    flash("Donation confirmed.", "success")

    return redirect(url_for("admin_donations"))


# ============================================================
# ADMIN BENEFICIARIES
# ============================================================

@app.route("/admin/beneficiaries", methods=["GET", "POST"])
@admin_required
def admin_beneficiaries():

    conn = get_db()

    if request.method == "POST":

        name = request.form.get("name")
        phone = request.form.get("phone")
        location = request.form.get("location")
        category = request.form.get("category")
        assistance = request.form.get("assistance")
        notes = request.form.get("notes")

        conn.execute("""
            INSERT INTO beneficiaries
            (name, phone, location, category,
             assistance, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            name,
            phone,
            location,
            category,
            assistance,
            notes,
            now()
        ))

        conn.commit()

        flash("Beneficiary added successfully.", "success")

    beneficiaries = conn.execute("""
        SELECT * FROM beneficiaries
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="admin-nav">

        <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
        <a href="{{ url_for('admin_donations') }}">Donations</a>
        <a href="{{ url_for('admin_beneficiaries') }}">Beneficiaries</a>
        <a href="{{ url_for('admin_volunteers') }}">Volunteers</a>
        <a href="{{ url_for('admin_projects') }}">Projects</a>
        <a href="{{ url_for('admin_events') }}">Events</a>

    </div>

    <div class="container">

        <h2>Add Beneficiary</h2>

        <br>

        <form method="POST">

            <div class="form-group">
                <label>Name</label>
                <input name="name" required>
            </div>

            <div class="form-group">
                <label>Phone</label>
                <input name="phone">
            </div>

            <div class="form-group">
                <label>Location</label>
                <input name="location">
            </div>

            <div class="form-group">
                <label>Category</label>
                <input name="category"
                       placeholder="Student, Family, Elderly, etc.">
            </div>

            <div class="form-group">
                <label>Assistance Provided</label>
                <textarea name="assistance"></textarea>
            </div>

            <div class="form-group">
                <label>Notes</label>
                <textarea name="notes"></textarea>
            </div>

            <button class="btn btn-primary">
                Add Beneficiary
            </button>

        </form>

        <br><br>

        <h2>Beneficiaries</h2>

        <br>

        <div style="overflow-x:auto;">

        <table>

            <tr>
                <th>Name</th>
                <th>Location</th>
                <th>Category</th>
                <th>Assistance</th>
                <th>Date</th>
            </tr>

            {% for b in beneficiaries %}

            <tr>
                <td>{{ b['name'] }}</td>
                <td>{{ b['location'] }}</td>
                <td>{{ b['category'] }}</td>
                <td>{{ b['assistance'] }}</td>
                <td>{{ b['created_at'] }}</td>
            </tr>

            {% endfor %}

        </table>

        </div>

    </div>
    """, beneficiaries=beneficiaries)

    return page("Beneficiaries", body)


# ============================================================
# ADMIN VOLUNTEERS
# ============================================================

@app.route("/admin/volunteers")
@admin_required
def admin_volunteers():

    conn = get_db()

    volunteers = conn.execute("""
        SELECT * FROM volunteers
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="admin-nav">

        <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
        <a href="{{ url_for('admin_donations') }}">Donations</a>
        <a href="{{ url_for('admin_beneficiaries') }}">Beneficiaries</a>
        <a href="{{ url_for('admin_volunteers') }}">Volunteers</a>
        <a href="{{ url_for('admin_projects') }}">Projects</a>
        <a href="{{ url_for('admin_events') }}">Events</a>

    </div>

    <div class="container">

        <h2>Volunteers</h2>

        <br>

        <div style="overflow-x:auto;">

        <table>

        <tr>
            <th>Name</th>
            <th>Phone</th>
            <th>Email</th>
            <th>Skills</th>
            <th>Availability</th>
            <th>Date</th>
        </tr>

        {% for v in volunteers %}

        <tr>

            <td>{{ v['name'] }}</td>
            <td>{{ v['phone'] }}</td>
            <td>{{ v['email'] }}</td>
            <td>{{ v['skills'] }}</td>
            <td>{{ v['availability'] }}</td>
            <td>{{ v['created_at'] }}</td>

        </tr>

        {% endfor %}

        </table>

        </div>

    </div>
    """, volunteers=volunteers)

    return page("Volunteers", body)


# ============================================================
# ADMIN PROJECTS
# ============================================================

@app.route("/admin/projects", methods=["GET", "POST"])
@admin_required
def admin_projects():

    conn = get_db()

    if request.method == "POST":

        name = request.form.get("name")
        description = request.form.get("description")

        target = float(
            request.form.get("target") or 0
        )

        beneficiaries = int(
            request.form.get("beneficiaries") or 0
        )

        status = request.form.get("status")

        conn.execute("""
            INSERT INTO projects
            (name, description, target,
             beneficiaries, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            name,
            description,
            target,
            beneficiaries,
            status,
            now()
        ))

        conn.commit()

        flash("Project added successfully.", "success")

    projects = conn.execute("""
        SELECT * FROM projects
        ORDER BY id DESC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="admin-nav">

        <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
        <a href="{{ url_for('admin_donations') }}">Donations</a>
        <a href="{{ url_for('admin_beneficiaries') }}">Beneficiaries</a>
        <a href="{{ url_for('admin_volunteers') }}">Volunteers</a>
        <a href="{{ url_for('admin_projects') }}">Projects</a>
        <a href="{{ url_for('admin_events') }}">Events</a>

    </div>

    <div class="container">

        <h2>Add Project</h2>

        <br>

        <form method="POST">

            <div class="form-group">
                <label>Project Name</label>
                <input name="name" required>
            </div>

            <div class="form-group">
                <label>Description</label>
                <textarea name="description"></textarea>
            </div>

            <div class="form-group">
                <label>Funding Target (GHS)</label>
                <input type="number"
                       step="0.01"
                       name="target">
            </div>

            <div class="form-group">
                <label>Number of Beneficiaries</label>
                <input type="number"
                       name="beneficiaries">
            </div>

            <div class="form-group">

                <label>Status</label>

                <select name="status">
                    <option>Active</option>
                    <option>Completed</option>
                    <option>Upcoming</option>
                </select>

            </div>

            <button class="btn btn-primary">
                Add Project
            </button>

        </form>

        <br><br>

        <h2>Projects</h2>

        <br>

        <table>

        <tr>
            <th>Name</th>
            <th>Target</th>
            <th>Raised</th>
            <th>Beneficiaries</th>
            <th>Status</th>
        </tr>

        {% for p in projects %}

        <tr>
            <td>{{ p['name'] }}</td>
            <td>GHS {{ "%.2f"|format(p['target']) }}</td>
            <td>GHS {{ "%.2f"|format(p['raised']) }}</td>
            <td>{{ p['beneficiaries'] }}</td>
            <td>{{ p['status'] }}</td>
        </tr>

        {% endfor %}

        </table>

    </div>
    """, projects=projects)

    return page("Projects", body)


# ============================================================
# ADMIN EVENTS
# ============================================================

@app.route("/admin/events", methods=["GET", "POST"])
@admin_required
def admin_events():

    conn = get_db()

    if request.method == "POST":

        title = request.form.get("title")
        description = request.form.get("description")
        event_date = request.form.get("event_date")
        location = request.form.get("location")

        conn.execute("""
            INSERT INTO events
            (title, description, event_date,
             location, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (
            title,
            description,
            event_date,
            location,
            now()
        ))

        conn.commit()

        flash("Event added successfully.", "success")

    events = conn.execute("""
        SELECT * FROM events
        ORDER BY event_date ASC
    """).fetchall()

    conn.close()

    body = render_template_string("""
    <div class="admin-nav">

        <a href="{{ url_for('admin_dashboard') }}">Dashboard</a>
        <a href="{{ url_for('admin_donations') }}">Donations</a>
        <a href="{{ url_for('admin_beneficiaries') }}">Beneficiaries</a>
        <a href="{{ url_for('admin_volunteers') }}">Volunteers</a>
        <a href="{{ url_for('admin_projects') }}">Projects</a>
        <a href="{{ url_for('admin_events') }}">Events</a>

    </div>

    <div class="container">

        <h2>Add Event</h2>

        <br>

        <form method="POST">

            <div class="form-group">
                <label>Event Title</label>
                <input name="title" required>
            </div>

            <div class="form-group">
                <label>Description</label>
                <textarea name="description"></textarea>
            </div>

            <div class="form-group">
                <label>Event Date</label>
                <input type="date" name="event_date">
            </div>

            <div class="form-group">
                <label>Location</label>
                <input name="location">
            </div>

            <button class="btn btn-primary">
                Add Event
            </button>

        </form>

        <br><br>

        <h2>Events</h2>

        <br>

        <table>

        <tr>
            <th>Title</th>
            <th>Date</th>
            <th>Location</th>
        </tr>

        {% for e in events %}

        <tr>
            <td>{{ e['title'] }}</td>
            <td>{{ e['event_date'] }}</td>
            <td>{{ e['location'] }}</td>
        </tr>

        {% endfor %}

        </table>

    </div>
    """, events=events)

    return page("Events", body)


# ============================================================
# LOGOUT
# ============================================================

@app.route("/admin/logout")
def logout():

    session.pop("admin", None)

    return redirect(url_for("home"))


# ============================================================
# START APPLICATION
# ============================================================

if __name__ == "__main__":

    init_db()

    print()
    print("==========================================")
    print("       KOFDOM FOUNDATION APP")
    print("==========================================")
    print()
    print("Website:")
    print("http://127.0.0.1:5000")
    print()
    print("Admin:")
    print("http://127.0.0.1:5000/admin/login")
    print()
    print("Username: admin")
    print("Password: admin123")
    print()
    print("==========================================")
    print()

    app.run(debug=True)