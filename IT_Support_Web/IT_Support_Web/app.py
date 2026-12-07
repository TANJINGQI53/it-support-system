import json
import os
import re
import smtplib
import sqlite3
import urllib.error
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "it-support-super-secret-key-2026")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "support_system.db")

MAX_ADMINS = 3
MAX_USERS = 100
ADMIN_INVITE_CODE = "2727"
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
RESEND_FROM = os.environ.get("RESEND_FROM", "IT Service Desk <onboarding@resend.dev>").strip()

SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
APP_URL = os.environ.get("APP_URL", "")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    conn = get_db()
    c = conn.cursor()

    c.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            email TEXT,
            password_hash TEXT NOT NULL,
            plain_password TEXT,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        )
    """)

    user_cols = [row["name"] for row in c.execute("PRAGMA table_info(users)").fetchall()]
    if "email" not in user_cols:
        c.execute("ALTER TABLE users ADD COLUMN email TEXT")
    if "plain_password" not in user_cols:
        c.execute("ALTER TABLE users ADD COLUMN plain_password TEXT")

    c.execute("""
        CREATE TABLE IF NOT EXISTS tickets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_username TEXT NOT NULL,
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
            created_at TEXT NOT NULL
        )
    """)

    ticket_cols = [row["name"] for row in c.execute("PRAGMA table_info(tickets)").fetchall()]
    for col, default_val in [
        ("admin_reply", "''"),
        ("onsite_required", "'No'"),
        ("onsite_time", "''"),
        ("onsite_location", "''"),
    ]:
        if col not in ticket_cols:
            c.execute(f"ALTER TABLE tickets ADD COLUMN {col} TEXT DEFAULT {default_val}")

    admin_exists = c.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
    if not admin_exists:
        c.execute(
            "INSERT INTO users (username, email, password_hash, plain_password, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                "admin",
                "",
                generate_password_hash("admin123"),
                "admin123",
                "admin",
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )

    conn.commit()
    conn.close()


init_db()


def _build_registration_html(to_email, username, created_at, portal_url):
    return f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; max-width: 560px; margin: 0 auto; border: 1px solid #e2e8f0; border-radius: 12px; overflow: hidden;">
        <div style="background: linear-gradient(135deg, #1e3a8a, #2563eb); color: #ffffff; padding: 22px 26px;">
            <h2 style="margin: 0; font-size: 20px;">AI-Powered IT Support Portal</h2>
            <p style="margin: 6px 0 0; font-size: 13px; opacity: 0.9;">Account Registration Confirmation</p>
        </div>
        <div style="padding: 24px 26px; color: #1e293b; line-height: 1.6; font-size: 14px;">
            <p>Hello <strong>{username}</strong>,</p>
            <p>Your user account has been successfully registered and linked to this email address:</p>
            <table style="width: 100%; border-collapse: collapse; margin: 16px 0; background: #f8fafc; border-radius: 8px;">
                <tr>
                    <td style="padding: 10px 14px; border-bottom: 1px solid #e2e8f0; color: #64748b; width: 140px;">Username</td>
                    <td style="padding: 10px 14px; border-bottom: 1px solid #e2e8f0; font-weight: 600;">{username}</td>
                </tr>
                <tr>
                    <td style="padding: 10px 14px; border-bottom: 1px solid #e2e8f0; color: #64748b;">Linked Email</td>
                    <td style="padding: 10px 14px; border-bottom: 1px solid #e2e8f0; font-weight: 600;">{to_email}</td>
                </tr>
                <tr>
                    <td style="padding: 10px 14px; color: #64748b;">Registered At</td>
                    <td style="padding: 10px 14px; font-weight: 600;">{created_at}</td>
                </tr>
            </table>
            <div style="text-align: center; margin: 22px 0 10px;">
                <a href="{portal_url}" style="background: #2563eb; color: #ffffff; text-decoration: none; padding: 11px 22px; border-radius: 8px; font-weight: 600; display: inline-block;">Sign In to IT Support Portal</a>
            </div>
        </div>
    </div>
    """


def send_registration_email(to_email, username, created_at, portal_url):
    api_key = os.environ.get("RESEND_API_KEY", "").strip() or RESEND_API_KEY
    subject = "Welcome to AI-Powered IT Support Portal — Account Registration Details"
    html_body = _build_registration_html(to_email, username, created_at, portal_url)

    if api_key:
        try:
            payload = json.dumps({
                "from": RESEND_FROM,
                "to": [to_email],
                "subject": subject,
                "html": html_body,
            }).encode("utf-8")

            req = urllib.request.Request(
                "https://api.resend.com/emails",
                data=payload,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) IT-Support-Portal/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                print(f"[Resend OK] Sent to {to_email}, status={resp.status}")
                return True, f"Confirmation email sent to {to_email}!"
        except urllib.error.HTTPError as e:
            err_detail = e.read().decode("utf-8", errors="ignore")
            print(f"[Resend HTTP Error] {e.code}: {err_detail}")
            return False, f"Email failed ({e.code}): {err_detail}"
        except Exception as e:
            print(f"[Resend Error] {e}")
            return False, f"Email failed: {str(e)}"

    if SMTP_USER and SMTP_PASS:
        try:
            msg = MIMEMultipart("alternative")
            msg["Subject"] = subject
            msg["From"] = f"IT Service Desk <{SMTP_USER}>"
            msg["To"] = to_email
            msg.attach(MIMEText(html_body, "html", "utf-8"))

            if SMTP_PORT == 465:
                with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=15) as server:
                    server.login(SMTP_USER, SMTP_PASS)
                    server.sendmail(SMTP_USER, [to_email], msg.as_string())
            else:
                with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as server:
                    server.starttls()
                    server.login(SMTP_USER, SMTP_PASS)
                    server.sendmail(SMTP_USER, [to_email], msg.as_string())
            return True, f"Confirmation email sent to {to_email}!"
        except Exception as e:
            return False, f"SMTP failed: {str(e)}"

    return False, "RESEND_API_KEY not detected in server environment."


def generate_ai_troubleshooting(category, description):
    desc_lower = description.lower()
    if category == "Network / Wi-Fi" or any(k in desc_lower for k in ["wifi", "wi-fi", "internet", "network", "vpn"]):
        return (
            "1. Toggle Wi-Fi off and back on, or switch between 2.4GHz and 5GHz corporate SSID.\n"
            "2. Run 'ipconfig /flushdns' (Windows) or renew DHCP lease in Network Settings.\n"
            "3. Disconnect and reconnect your VPN client if internal portals fail to load.\n"
            "4. Check whether colleagues nearby experience the same drop (helps isolate router vs. device)."
        )
    if category == "Account / Password" or any(k in desc_lower for k in ["password", "login", "locked", "account", "2fa"]):
        return (
            "1. Verify Caps Lock is off and test signing in via an Incognito/Private browser window.\n"
            "2. Clear cached credentials in Windows Credential Manager or macOS Keychain.\n"
            "3. Ensure your authenticator app time is synced automatically.\n"
            "4. If your account is locked after multiple attempts, submit a ticket below for an instant reset."
        )
    if category == "Printer" or any(k in desc_lower for k in ["print", "printer", "scanner", "paper", "toner"]):
        return (
            "1. Confirm the printer is powered on and displays 'Ready' with no paper jam warning.\n"
            "2. Check that your PC is connected to the office network (not Guest Wi-Fi).\n"
            "3. Open Print Queue, cancel stalled jobs, and restart the 'Print Spooler' service.\n"
            "4. Try printing a test page using the default PCL/Universal driver."
        )
    if category == "Hardware" or any(k in desc_lower for k in ["screen", "monitor", "keyboard", "mouse", "battery", "laptop", "usb"]):
        return (
            "1. Perform a full restart (not just Sleep) to re-initialize hardware controllers.\n"
            "2. Reseat docking station, HDMI/DisplayPort, and USB-C power cables firmly.\n"
            "3. Test the peripheral on a different port to rule out a faulty cable or port.\n"
            "4. If physical damage or overheating occurs, power off and submit a ticket for an onsite check."
        )
    return (
        "1. Save your open work and restart the affected application (or reboot your computer).\n"
        "2. Check for pending OS or software updates and ensure stable network connectivity.\n"
        "3. Note any exact error code or screenshot so our engineer can resolve it faster.\n"
        "4. If the issue persists after these steps, click 'Submit Support Ticket' for engineer assistance."
    )


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/session", methods=["GET"])
def check_session():
    if "username" in session:
        return jsonify({
            "logged_in": True,
            "username": session["username"],
            "role": session.get("role", "user"),
        })
    return jsonify({"logged_in": False})


@app.route("/api/register", methods=["POST"])
def register():
    data = request.get_json() or {}
    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = (data.get("password") or "").strip()
    role = (data.get("role") or "user").strip().lower()
    admin_code = (data.get("admin_code") or "").strip()

    if role not in ("user", "admin"):
        role = "user"
    if len(username) < 3:
        return jsonify({"error": "Username must be at least 3 characters."}), 400
    if len(password) < 4:
        return jsonify({"error": "Password must be at least 4 characters."}), 400

    if role == "admin":
        if admin_code != ADMIN_INVITE_CODE:
            return jsonify({"error": "Invalid Admin Authorization Password."}), 403
        email = ""
    else:
        if not email or not EMAIL_REGEX.match(email):
            return jsonify({"error": "Please enter a valid email address (e.g., name@example.com)."}), 400

    conn = get_db()
    c = conn.cursor()

    existing_user = c.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (username,)).fetchone()
    if existing_user:
        conn.close()
        return jsonify({"error": "Username already exists. Please choose another."}), 400

    if role == "user":
        existing_email = c.execute(
            "SELECT id FROM users WHERE email != '' AND LOWER(email) = LOWER(?)", (email,)
        ).fetchone()
        if existing_email:
            conn.close()
            return jsonify({"error": "This email is already linked to another account."}), 400

    count = c.execute("SELECT COUNT(*) FROM users WHERE role = ?", (role,)).fetchone()[0]
    limit = MAX_ADMINS if role == "admin" else MAX_USERS
    if count >= limit:
        conn.close()
        return jsonify({"error": f"Maximum number of {role} accounts ({limit}) reached."}), 400

    created_at = datetime.now().strftime("%Y-%m-%d %H:%M")
    c.execute(
        "INSERT INTO users (username, email, password_hash, plain_password, role, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (username, email, generate_password_hash(password), password, role, created_at),
    )
    conn.commit()
    conn.close()

    if role == "user" and email:
        portal_url = APP_URL or request.host_url.rstrip("/")
        sent_ok, mail_info = send_registration_email(email, username, created_at, portal_url)
        msg = f"Account registered! {mail_info}"
    else:
        msg = "Admin account registered successfully! Please sign in."

    return jsonify({"message": msg})


@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json() or {}
    username = (data.get("username") or "").strip()
    password = (data.get("password") or "").strip()

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    conn.close()

    if not user or not check_password_hash(user["password_hash"], password):
        return jsonify({"error": "Invalid username or password."}), 401

    session["username"] = user["username"]
    session["role"] = user["role"]
    return jsonify({"username": user["username"], "role": user["role"]})


@app.route("/api/logout", methods=["POST"])
def logout():
    session.clear()
    return jsonify({"message": "Logged out"})


@app.route("/api/recommend", methods=["POST"])
def recommend():
    data = request.get_json() or {}
    category = data.get("category", "General")
    description = data.get("description", "")
    advice = generate_ai_troubleshooting(category, description)
    return jsonify({"recommendation": advice})


@app.route("/api/tickets", methods=["GET", "POST"])
def handle_tickets():
    if "username" not in session:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db()
    c = conn.cursor()

    if request.method == "POST":
        data = request.get_json() or {}
        name = (data.get("name") or "").strip()
        department = (data.get("department") or "IT").strip()
        category = (data.get("category") or "General").strip()
        priority = (data.get("priority") or "Medium").strip()
        description = (data.get("description") or "").strip()

        if not name or not description:
            conn.close()
            return jsonify({"error": "Name and description are required."}), 400

        c.execute(
            """
            INSERT INTO tickets (owner_username, name, department, category, priority, description, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'Open', ?)
            """,
            (
                session["username"],
                name,
                department,
                category,
                priority,
                description,
                datetime.now().strftime("%Y-%m-%d %H:%M"),
            ),
        )
        conn.commit()
        conn.close()
        return jsonify({"message": "Ticket submitted"}), 201

    if session.get("role") == "admin":
        rows = c.execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()
    else:
        rows = c.execute(
            "SELECT * FROM tickets WHERE owner_username = ? ORDER BY id DESC",
            (session["username"],),
        ).fetchall()

    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/tickets/<int:ticket_id>", methods=["PUT"])
def update_ticket(ticket_id):
    if session.get("role") != "admin":
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json() or {}
    status = data.get("status", "Open")
    admin_reply = data.get("admin_reply", "")
    onsite_required = data.get("onsite_required", "No")
    onsite_time = data.get("onsite_time", "")
    onsite_location = data.get("onsite_location", "")

    conn = get_db()
    conn.execute(
        """
        UPDATE tickets
        SET status = ?, admin_reply = ?, onsite_required = ?, onsite_time = ?, onsite_location = ?
        WHERE id = ?
        """,
        (status, admin_reply, onsite_required, onsite_time, onsite_location, ticket_id),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Ticket updated"})


@app.route("/api/admin/users", methods=["GET"])
def admin_list_users():
    if session.get("role") != "admin":
        return jsonify({"error": "Admin privileges required"}), 403

    conn = get_db()
    rows = conn.execute(
        "SELECT id, username, email, plain_password, role, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    conn.close()

    return jsonify({
        "users": [dict(r) for r in rows],
        "max_admins": MAX_ADMINS,
        "max_users": MAX_USERS,
        "current_username": session.get("username"),
    })


@app.route("/api/admin/users/<int:user_id>/password", methods=["PUT"])
def admin_reset_password(user_id):
    if session.get("role") != "admin":
        return jsonify({"error": "Admin privileges required"}), 403

    data = request.get_json() or {}
    new_pw = (data.get("password") or "").strip()
    if len(new_pw) < 4:
        return jsonify({"error": "Password must be at least 4 characters."}), 400

    conn = get_db()
    conn.execute(
        "UPDATE users SET password_hash = ?, plain_password = ? WHERE id = ?",
        (generate_password_hash(new_pw), new_pw, user_id),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Password updated"})


@app.route("/api/admin/users/<int:user_id>", methods=["DELETE"])
def admin_delete_user(user_id):
    if session.get("role") != "admin":
        return jsonify({"error": "Admin privileges required"}), 403

    conn = get_db()
    target = conn.execute("SELECT username FROM users WHERE id = ?", (user_id,)).fetchone()
    if not target:
        conn.close()
        return jsonify({"error": "User not found"}), 404
    if target["username"] == session.get("username"):
        conn.close()
        return jsonify({"error": "Cannot delete currently logged-in account."}), 400

    conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    return jsonify({"message": "User deleted"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
