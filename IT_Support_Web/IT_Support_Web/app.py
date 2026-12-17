import os
import sqlite3
import requests
import psycopg2
from psycopg2.extras import RealDictCursor
from datetime import datetime
from functools import wraps
from flask import Flask, render_template, request, jsonify, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "it_support_secret_key_2026")

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
DB_PATH = os.environ.get("DB_PATH", "it_support.db")
ADMIN_AUTH_CODE = os.environ.get("ADMIN_AUTH_CODE", "2727")

BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "").strip()
BREVO_SENDER = os.environ.get("BREVO_SENDER", "").strip()

MAX_ADMINS = 3
MAX_USERS = 100

USE_POSTGRES = DATABASE_URL.startswith("postgres://") or DATABASE_URL.startswith("postgresql://")


class DBConnection:
    """统一封装 PostgreSQL (Neon) 与本地 SQLite，确保更新代码后数据永久保留"""
    def __init__(self):
        if USE_POSTGRES:
            db_url = DATABASE_URL.replace("postgres://", "postgresql://", 1)
            self.conn = psycopg2.connect(db_url, cursor_factory=RealDictCursor)
            self.cursor = self.conn.cursor()
        else:
            self.conn = sqlite3.connect(DB_PATH)
            self.conn.row_factory = sqlite3.Row
            self.cursor = self.conn.cursor()

    def execute(self, query, params=()):
        if USE_POSTGRES:
            query = query.replace("?", "%s")
        self.cursor.execute(query, params)
        return self.cursor

    def fetchone(self):
        return self.cursor.fetchone()

    def fetchall(self):
        return self.cursor.fetchall()

    def commit(self):
        self.conn.commit()

    def close(self):
        self.cursor.close()
        self.conn.close()


def get_db():
    return DBConnection()


def send_email_notification(to_email, subject, html_body):
    if not to_email or "@" not in to_email:
        return False, "No linked email on user account"
    if not BREVO_API_KEY:
        return False, "BREVO_API_KEY is missing in Render Environment"
    if not BREVO_SENDER:
        return False, "BREVO_SENDER is missing in Render Environment"

    try:
        resp = requests.post(
            "https://api.brevo.com/v3/smtp/email",
            headers={
                "api-key": BREVO_API_KEY,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json={
                "sender": {"name": "IT Service Desk", "email": BREVO_SENDER},
                "to": [{"email": to_email}],
                "subject": subject,
                "htmlContent": html_body,
            },
            timeout=10,
        )
        if resp.status_code in (200, 201, 202):
            return True, "Sent via Brevo"
        return False, f"Brevo error ({resp.status_code}): {resp.text}"
    except Exception as e:
        return False, f"Brevo request failed: {str(e)}"


def init_db():
    db = get_db()
    if USE_POSTGRES:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT DEFAULT '',
                password_hash TEXT NOT NULL DEFAULT '',
                plain_password TEXT DEFAULT '',
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL DEFAULT ''
            )
        """)
        for col_name, col_def in [
            ("email", "TEXT DEFAULT ''"),
            ("password_hash", "TEXT NOT NULL DEFAULT ''"),
            ("plain_password", "TEXT DEFAULT ''"),
            ("role", "TEXT NOT NULL DEFAULT 'user'"),
            ("created_at", "TEXT DEFAULT ''"),
        ]:
            db.execute(f"ALTER TABLE users ADD COLUMN IF NOT EXISTS {col_name} {col_def}")

        db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id SERIAL PRIMARY KEY,
                owner_username TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                department TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                admin_reply TEXT DEFAULT '',
                onsite_required TEXT DEFAULT 'No',
                onsite_time TEXT DEFAULT '',
                onsite_location TEXT DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT DEFAULT '',
                handled_by TEXT DEFAULT ''
            )
        """)
        for col_name, col_def in [
            ("owner_username", "TEXT DEFAULT ''"),
            ("admin_reply", "TEXT DEFAULT ''"),
            ("onsite_required", "TEXT DEFAULT 'No'"),
            ("onsite_time", "TEXT DEFAULT ''"),
            ("onsite_location", "TEXT DEFAULT ''"),
            ("created_at", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
            ("handled_by", "TEXT DEFAULT ''"),
        ]:
            db.execute(f"ALTER TABLE tickets ADD COLUMN IF NOT EXISTS {col_name} {col_def}")
    else:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                email TEXT,
                password_hash TEXT NOT NULL DEFAULT '',
                plain_password TEXT,
                role TEXT NOT NULL DEFAULT 'user',
                created_at TEXT NOT NULL DEFAULT ''
            )
        """)
        db.execute("PRAGMA table_info(users)")
        user_cols = [row["name"] for row in db.fetchall()]
        for col_name, col_def in [
            ("email", "TEXT DEFAULT ''"),
            ("password_hash", "TEXT NOT NULL DEFAULT ''"),
            ("plain_password", "TEXT DEFAULT ''"),
            ("role", "TEXT NOT NULL DEFAULT 'user'"),
            ("created_at", "TEXT DEFAULT ''"),
        ]:
            if col_name not in user_cols:
                db.execute(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}")

        db.execute("""
            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                owner_username TEXT NOT NULL DEFAULT '',
                name TEXT NOT NULL,
                department TEXT NOT NULL,
                category TEXT NOT NULL,
                priority TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Open',
                admin_reply TEXT DEFAULT '',
                onsite_required TEXT DEFAULT 'No',
                onsite_time TEXT DEFAULT '',
                onsite_location TEXT DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                updated_at TEXT DEFAULT '',
                handled_by TEXT DEFAULT ''
            )
        """)
        db.execute("PRAGMA table_info(tickets)")
        ticket_cols = [row["name"] for row in db.fetchall()]
        for col_name, col_def in [
            ("owner_username", "TEXT DEFAULT ''"),
            ("admin_reply", "TEXT DEFAULT ''"),
            ("onsite_required", "TEXT DEFAULT 'No'"),
            ("onsite_time", "TEXT DEFAULT ''"),
            ("onsite_location", "TEXT DEFAULT ''"),
            ("created_at", "TEXT DEFAULT ''"),
            ("updated_at", "TEXT DEFAULT ''"),
            ("handled_by", "TEXT DEFAULT ''"),
        ]:
            if col_name not in ticket_cols:
                db.execute(f"ALTER TABLE tickets ADD COLUMN {col_name} {col_def}")

    db.commit()
    db.close()


init_db()


def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "username" not in session:
            return jsonify({"error": "Authentication required"}), 401
        return f(*args, **kwargs)
    return decorated


def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "username" not in session or session.get("role") != "admin":
            return jsonify({"error": "Admin privileges required"}), 403
        return f(*args, **kwargs)
    return decorated


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/session", methods=["GET"])
def check_session():
    if "username" in session:
        return jsonify({
            "logged_in": True,
            "username": session["username"],
            "role": session["role"]
        })
    return jsonify({"logged_in": False})


@app.route("/api/register", methods=["POST"])
def register():
    try:
        init_db()
        data = request.get_json(silent=True) or {}
        username = data.get("username", "").strip()
        email = data.get("email", "").strip()
        password = data.get("password", "").strip()
        role = data.get("role", "user").strip().lower()
        admin_code = data.get("admin_code", "").strip()

        if role not in ("user", "admin"):
            return jsonify({"error": "Invalid account role."}), 400
        if len(username) < 3:
            return jsonify({"error": "Username must be at least 3 characters."}), 400
        if len(password) < 4:
            return jsonify({"error": "Password must be at least 4 characters."}), 400

        if role == "admin":
            if admin_code != ADMIN_AUTH_CODE:
                return jsonify({"error": "Invalid Admin Authorization Code."}), 403
        else:
            if not email or "@" not in email:
                return jsonify({"error": "Please enter a valid email address."}), 400

        db = get_db()
        db.execute("SELECT COUNT(*) AS cnt FROM users WHERE role = ?", (role,))
        row = db.fetchone()
        current_count = row["cnt"] if row else 0

        if role == "admin" and current_count >= MAX_ADMINS:
            db.close()
            return jsonify({"error": f"Maximum limit of {MAX_ADMINS} admin accounts reached."}), 400
        if role == "user" and current_count >= MAX_USERS:
            db.close()
            return jsonify({"error": f"Maximum limit of {MAX_USERS} user accounts reached."}), 400

        db.execute("SELECT id FROM users WHERE username = ?", (username,))
        if db.fetchone():
            db.close()
            return jsonify({"error": "Username already exists."}), 409

        db.execute(
            "INSERT INTO users (username, email, password_hash, plain_password, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                username,
                email if role == "user" else "",
                generate_password_hash(password),
                password,
                role,
                datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            )
        )
        db.commit()
        db.close()

        if role == "user" and email:
            welcome_html = f"""
            <div style="font-family: Arial, sans-serif; line-height: 1.6; color: #1e293b;">
                <h2 style="color: #1d4ed8;">Welcome to IT Service Desk Portal!</h2>
                <p>Hi <strong>{username}</strong>,</p>
                <p>Your user account has been successfully created and linked to <strong>{email}</strong>.</p>
                <p>You can now sign in to get instant AI troubleshooting recommendations or submit support tickets to our IT engineering team.</p>
                <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 16px 0;">
                <p style="font-size: 12px; color: #64748b;">IT Support Ticketing System</p>
            </div>
            """
            ok, detail = send_email_notification(
                email,
                "Welcome to IT Service Desk — Registration Successful",
                welcome_html
            )
            if ok:
                return jsonify({"message": f"Account created & welcome email sent to {email}!"}), 201
            else:
                return jsonify({"message": f"Account created, but email failed: {detail}"}), 201

        return jsonify({"message": "Admin account created successfully! Please sign in."}), 201
    except Exception as e:
        return jsonify({"error": f"Server error: {str(e)}"}), 500


@app.route("/api/login", methods=["POST"])
def login():
    try:
        data = request.get_json(silent=True) or {}
        username = data.get("username", "").strip()
        password = data.get("password", "").strip()

        db = get_db()
        db.execute("SELECT * FROM users WHERE username = ?", (username,))
        user = db.fetchone()
        db.close()

        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid username or password."}), 401

        session["username"] = user["username"]
        session["role"] = user["role"]
        return jsonify({
            "username": user["username"],
            "role": user["role"]
        })
    except Exception as e:
        return jsonify({"error": f"Server error: {str(e)}"}), 500


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"message": "Logged out"})


@app.route("/api/recommend", methods=["POST"])
@login_required
def recommend():
    data = request.get_json(silent=True) or {}
    category = data.get("category", "")
    description = data.get("description", "").lower()

    suggestions = {
        "Laptop / PC Repair": (
            "1. Unplug all external USB drives, docks, and monitors, then hold the power button for 10 seconds to perform a hard reboot.\n"
            "2. Check if the power adapter LED lights up and verify cooling vents are clear of dust.\n"
            "3. Listen for any unusual fan grinding, clicking, or motherboard beep codes.\n"
            "4. If the device won't boot or overheats, submit a ticket and bring your laptop + original charger for walk-in diagnostics."
        ),
        "Screen / Battery / Keyboard": (
            "1. For display flicker/black screen: connect an external monitor (Win + P) to verify if the GPU or LCD panel is affected.\n"
            "2. For battery drain/not charging: inspect the charging port for debris and test with a known-good charger.\n"
            "3. For stuck/unresponsive keys: check keyboard layout settings and test an external USB keyboard.\n"
            "4. If the battery is swollen or screen is cracked, power off immediately and submit a ticket for parts replacement."
        ),
        "OS Reinstall / Data Backup": (
            "1. Back up all critical files from Desktop, Documents, and Downloads to OneDrive / Google Drive or an external drive first.\n"
            "2. Export browser bookmarks and note down any specialized software licenses you use.\n"
            "3. Ensure the laptop is plugged into AC power before starting any Windows/macOS reset.\n"
            "4. Submit a ticket specifying whether you need data migration before a clean OS installation."
        ),
        "Wi-Fi / Network & VPN": (
            "1. Toggle Wi-Fi off and back on, or switch to Airplane Mode for 10 seconds.\n"
            "2. Forget the corporate/campus Wi-Fi network and reconnect with your credentials.\n"
            "3. If using VPN, disconnect and reconnect, or test whether standard websites load without VPN.\n"
            "4. Run Network Troubleshooter or renew your IP (`ipconfig /release` then `ipconfig /renew`)."
        ),
        "Software & License": (
            "1. Force-close the frozen app via Task Manager (Ctrl+Shift+Esc) / Force Quit and relaunch it.\n"
            "2. Check if pending OS or application updates need to be installed.\n"
            "3. For license activation issues, sign out of your work/school account inside the app and sign back in.\n"
            "4. Submit a ticket with the exact software name and error message if admin installation rights are required."
        ),
        "Account & Password Reset": (
            "1. Ensure Caps Lock is off and your keyboard input language is set to English.\n"
            "2. If locked out after multiple failed attempts, wait 15 minutes before retrying.\n"
            "3. Try the self-service password reset portal if configured for your account.\n"
            "4. Submit a ticket with your username so IT Admin can verify your identity and reset your password."
        ),
        "Other": (
            "1. Save your open work and perform a complete system restart.\n"
            "2. Check cable connections and network availability.\n"
            "3. Take a photo or note down any error codes shown on screen, then submit a support ticket."
        )
    }

    base_advice = suggestions.get(
        category,
        "1. Save your work and restart your device.\n2. Check cable and network connections.\n3. Submit a ticket with error details if the issue persists."
    )
    if "blue screen" in description or "bsod" in description or "crash" in description:
        base_advice += "\n\n⚠️ Note: Frequent crashes/BSOD may indicate storage or hardware failure—please submit a High/Urgent ticket."

    return jsonify({"recommendation": base_advice})


@app.route("/api/tickets", methods=["GET"])
@login_required
def get_tickets():
    db = get_db()
    if session["role"] == "admin":
        db.execute("""
            SELECT t.*, COALESCE(u.email, '') AS user_email
            FROM tickets t
            LEFT JOIN users u ON t.owner_username = u.username
            ORDER BY t.id DESC
        """)
    else:
        db.execute("SELECT * FROM tickets WHERE owner_username = ? ORDER BY id DESC", (session["username"],))
    rows = [dict(row) for row in db.fetchall()]
    db.close()
    return jsonify(rows)


@app.route("/api/tickets", methods=["POST"])
@login_required
def create_ticket():
    data = request.get_json(silent=True) or {}
    name = data.get("name", "").strip()
    department = data.get("department", "").strip()
    category = data.get("category", "").strip()
    priority = data.get("priority", "Medium").strip()
    description = data.get("description", "").strip()

    if not name or not category or not description:
        return jsonify({"error": "Name, category, and description are required."}), 400

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    db = get_db()
    db.execute(
        """
        INSERT INTO tickets (owner_username, name, department, category, priority, description, status, created_at, updated_at, handled_by)
        VALUES (?, ?, ?, ?, ?, ?, 'Open', ?, '', '')
        """,
        (
            session["username"],
            name,
            department,
            category,
            priority,
            description,
            now_str
        )
    )
    db.commit()
    db.close()
    return jsonify({"message": "Ticket submitted successfully"}), 201


@app.route("/api/tickets/<int:ticket_id>", methods=["PUT"])
@admin_required
def update_ticket(ticket_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status", "Open")
    admin_reply = data.get("admin_reply", "")
    onsite_required = data.get("onsite_required", "No")
    onsite_time = data.get("onsite_time", "")
    onsite_location = data.get("onsite_location", "")
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    handled_by = session.get("username", "admin")

    db = get_db()
    db.execute(
        """
        UPDATE tickets
        SET status = ?, admin_reply = ?, onsite_required = ?, onsite_time = ?, onsite_location = ?, updated_at = ?, handled_by = ?
        WHERE id = ?
        """,
        (status, admin_reply, onsite_required, onsite_time, onsite_location, updated_at, handled_by, ticket_id)
    )
    db.commit()

    db.execute("""
        SELECT t.id, t.name, t.category, t.owner_username, u.email
        FROM tickets t
        LEFT JOIN users u ON t.owner_username = u.username
        WHERE t.id = ?
    """, (ticket_id,))
    info = db.fetchone()
    db.close()

    email_sent = False
    email_note = "No email linked to this user"

    if info and info["email"]:
        formatted_time = onsite_time.replace("T", " ") if onsite_time else "TBD"
        walkin_info = (
            f"""
            <div style="background: #f0f9ff; border-left: 4px solid #0284c7; padding: 12px 14px; margin: 14px 0; border-radius: 6px;">
                <p style="margin: 0 0 6px 0; font-weight: bold; color: #0369a1;">🏢 Walk-in / Drop-off Appointment Details</p>
                <p style="margin: 4px 0;"><strong>Appointment Status:</strong> {onsite_required}</p>
                <p style="margin: 4px 0;"><strong>Date &amp; Time:</strong> {formatted_time}</p>
                <p style="margin: 4px 0;"><strong>IT Service Counter / Location:</strong> {onsite_location or 'IT Support Center'}</p>
            </div>
            """
            if onsite_required != "No" else ""
        )
        html_content = f"""
        <div style="font-family: Arial, sans-serif; line-height: 1.6; color: #1e293b;">
            <h2 style="color: #1d4ed8;">IT Support Ticket #{info['id']} Updated</h2>
            <p>Hi <strong>{info['name']}</strong>, your support ticket (<strong>{info['category']}</strong>) has been reviewed by IT Support.</p>
            <p><strong>Current Status:</strong> {status}</p>
            <p><strong>Handled By:</strong> @{handled_by}</p>
            <p><strong>Handled At:</strong> {updated_at}</p>
            <p><strong>IT Engineer Reply / Instructions:</strong><br>{admin_reply or 'No additional notes.'}</p>
            {walkin_info}
            <hr style="border: none; border-top: 1px solid #e2e8f0; margin: 16px 0;">
            <p style="font-size: 12px; color: #64748b;">IT Support Ticketing System</p>
        </div>
        """
        email_sent, detail = send_email_notification(
            info["email"],
            f"[Ticket #{info['id']}] Status Updated: {status}",
            html_content
        )
        email_note = f"Email sent to {info['email']}" if email_sent else f"Email failed: {detail}"

    return jsonify({
        "message": "Ticket updated",
        "updated_at": updated_at,
        "handled_by": handled_by,
        "email_sent": email_sent,
        "email_note": email_note
    })


@app.route("/api/tickets/<int:ticket_id>", methods=["DELETE"])
@login_required
def delete_ticket(ticket_id):
    db = get_db()
    db.execute(
        "SELECT id, owner_username, status, handled_by, updated_at FROM tickets WHERE id = ?",
        (ticket_id,)
    )
    ticket = db.fetchone()

    if not ticket:
        db.close()
        return jsonify({"error": "Ticket not found."}), 404

    if session.get("role") != "admin":
        if ticket["owner_username"] != session.get("username"):
            db.close()
            return jsonify({"error": "Permission denied: you can only delete your own tickets."}), 403

        is_handled = (
            ticket["status"] != "Open"
            or bool((ticket["handled_by"] or "").strip())
            or bool((ticket["updated_at"] or "").strip())
        )
        if is_handled:
            db.close()
            return jsonify({
                "error": "Cannot delete this ticket because an administrator has already handled it."
            }), 403

    db.execute("DELETE FROM tickets WHERE id = ?", (ticket_id,))
    db.commit()
    db.close()
    return jsonify({"message": f"Ticket #{ticket_id} deleted successfully."})


@app.route("/api/admin/users", methods=["GET"])
@admin_required
def admin_get_users():
    db = get_db()
    db.execute("SELECT id, username, email, plain_password, role, created_at FROM users ORDER BY id ASC")
    users = [dict(row) for row in db.fetchall()]
    db.close()
    return jsonify({
        "users": users,
        "max_admins": MAX_ADMINS,
        "max_users": MAX_USERS,
        "current_username": session["username"]
    })


@app.route("/api/admin/users/<int:user_id>/password", methods=["PUT"])
@admin_required
def admin_reset_password(user_id):
    data = request.get_json(silent=True) or {}
    new_pw = data.get("password", "").strip()
    if len(new_pw) < 4:
        return jsonify({"error": "Password must be at least 4 characters."}), 400

    db = get_db()
    db.execute(
        "UPDATE users SET password_hash = ?, plain_password = ? WHERE id = ?",
        (generate_password_hash(new_pw), new_pw, user_id)
    )
    db.commit()
    db.close()
    return jsonify({"message": "Password updated"})


@app.route("/api/admin/users/<int:user_id>", methods=["DELETE"])
@admin_required
def admin_delete_user(user_id):
    db = get_db()
    db.execute("SELECT username FROM users WHERE id = ?", (user_id,))
    row = db.fetchone()
    if not row:
        db.close()
        return jsonify({"error": "User not found."}), 404
    if row["username"] == session["username"]:
        db.close()
        return jsonify({"error": "Cannot delete your own active session account."}), 400

    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    db.close()
    return jsonify({"message": "User deleted"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port）
