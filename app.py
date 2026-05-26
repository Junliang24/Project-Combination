from flask import Flask, request, redirect, render_template, session, flash, url_for
from waitress import serve
import pyodbc
import bcrypt
import threading
import secrets
import schedule
import time
from utils import send_email
from scheduler import check_expiry
from flask_mail import Mail, Message
from datetime import date, timedelta, datetime
import smtplib
from email.message import EmailMessage
import re
import os

app = Flask(__name__)
app.secret_key = "supersecret"
app.config['MAIL_SERVER'] = '10.64.2.140' 
app.config['MAIL_PORT'] = 25                       
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_DEFAULT_SENDER'] = ('AKC Expiry System', 'akcexpiryreminder@sg-akc.com')
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'jpg', 'jpeg', 'png', 'pdf', 'docx'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

mail = Mail(app)


# ========================
# DATABASE CONNECTION
# ========================
def get_connection():
    server = '10.64.2.18'
    database = 'ExpiryReminderDB'

    conn = pyodbc.connect(
        'DRIVER={ODBC Driver 18 for SQL Server};'
        f'SERVER={server};'
        f'DATABASE={database};'
        'Trusted_Connection=yes;'
        'Encrypt=no;'
    )
    return conn


# ========================
# VALIDATION
# ========================
EMAIL_REGEX = r'^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$'
PASSWORD_REGEX = r'^(?=.*[a-z])(?=.*[A-Z])(?=.*\d)(?=.*[@$!%*?&.#_\-])[A-Za-z\d@$!%*?&.#_\-]{8,}$'


def is_valid_email(email):
    return re.match(EMAIL_REGEX, email) is not None


def is_valid_password(password):
    return re.match(PASSWORD_REGEX, password) is not None


def is_admin():
    return session.get('role') == 'admin'


def is_logged_in():
    return 'user_id' in session


# ========================
# LOGGING
# ========================
def log_action(user_id, action):
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO dbo.Logs (UserId, Action, Timestamp) VALUES (?, ?, ?)",
        (user_id, action, datetime.now())
    )
    conn.commit()
    conn.close()

# ========================
# ROUTES
# ========================
@app.route('/')
def home():
    return redirect('/login')

@app.route('/admin/reset_password_direct', methods=['POST'])
def admin_reset_password_direct():

    if not is_logged_in() or not is_admin():

        return {
            "success": False,
            "message": "Access denied."
        }, 403

    user_id = request.form.get('user_id')
    password = request.form.get('password', '')
    confirm_password = request.form.get('confirm_password', '')

    # ========================
    # VALIDATION
    # ========================
    if not user_id:

        return {
            "success": False,
            "message": "Please select a user."
        }, 400

    if password != confirm_password:

        return {
            "success": False,
            "message": "Passwords do not match."
        }, 400

    if not is_valid_password(password):

        return {
            "success": False,
            "message": "Password does not meet requirements."
        }, 400

    conn = get_connection()
    cursor = conn.cursor()

    try:

        # ========================
        # GET USER
        # ========================
        cursor.execute(
            "SELECT Name FROM dbo.Users WHERE Id = ?",
            (user_id,)
        )

        user = cursor.fetchone()

        if not user:

            return {
                "success": False,
                "message": "User not found."
            }, 404

        user_name = user[0]

        # ========================
        # HASH PASSWORD
        # ========================
        hashed = bcrypt.hashpw(
            password.encode('utf-8'),
            bcrypt.gensalt()
        ).decode('utf-8')

        # ========================
        # UPDATE PASSWORD
        # ========================
        cursor.execute("""
            UPDATE dbo.Users
            SET PasswordHash = ?,
                ResetToken = NULL,
                TokenExpiry = NULL
            WHERE Id = ?
        """, (
            hashed,
            user_id
        ))

        conn.commit()

        # ========================
        # LOG ACTION
        # ========================
        log_action(
            session['user_id'],
            f"Admin reset password for '{user_name}'"
        )

        return {
            "success": True,
            "message": "Password reset successfully."
        }

    except Exception as e:

        conn.rollback()

        return {
            "success": False,
            "message": f"Error resetting password: {str(e)}"
        }, 500

    finally:

        conn.close()

@app.route('/login', methods=['GET', 'POST'])
def login():
    # 🔥 GET next URL from query (when coming from email link)
    next_url = request.args.get('next', '/dashboard')

    if request.method == 'GET' and is_logged_in():
        return redirect(next_url)

    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        password = request.form.get('password', '')

        # 🔥 VERY IMPORTANT: get next from form (preserved after submit)
        next_url = request.form.get('next', '/dashboard')

        if not email or not password:
            flash("Please enter both email and password.", "error")
            return render_template('login.html', next_url=next_url)

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT Id, Name, PasswordHash, Role, IsActive
            FROM dbo.Users
            WHERE Email = ?
        """, (email,))
        user = cursor.fetchone()

        conn.close()

        if user:
            # account disabled
            if user[4] == 0:
                flash("Account has been deactivated.", "error")
                return render_template('login.html', next_url=next_url)

            # password check
            if bcrypt.checkpw(password.encode('utf-8'), user[2].encode('utf-8')):
                session['user_id'] = user[0]
                session['user_name'] = user[1]
                session['role'] = user[3]

                flash("Login successful.", "success")

                # 🔥 THIS LINE MAKES POPUP WORK
                return redirect(next_url)

        flash("Invalid email or password.", "error")
        return render_template('login.html', next_url=next_url)

    # GET request
    return render_template('login.html', next_url=next_url)

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/login')

@app.route('/request_reset', methods=['POST'])
def request_reset():
    email = request.form.get('email', '').strip().lower()

    conn = get_connection()
    cursor = conn.cursor()

    # 🔍 Check if user exists
    cursor.execute("SELECT Id FROM dbo.Users WHERE Email = ?", (email,))
    user = cursor.fetchone()

    # ❌ Block unregistered email
    if not user:
        conn.close()
        flash("Email is not registered.", "error")
        return redirect('/login')

    # ✅ Generate token + expiry
    token = secrets.token_urlsafe(32)
    expiry = datetime.now() + timedelta(minutes=30)

    cursor.execute("""
        UPDATE dbo.Users
        SET ResetToken = ?, TokenExpiry = ?
        WHERE Email = ?
    """, (token, expiry, email))

    conn.commit()
    conn.close()

    # 🔗 LOCAL testing (change to domain when deployed)
    BASE_URL = "reminder.sg-akc.com"  # change to your domain in production
    reset_link = f"{BASE_URL}/reset_password/{token}"

    # 📧 FORMAL HTML EMAIL
    body = f"""<html>
    <body>

    <p>Dear User,</p>

    <p>We have received a request to reset your password for the AKC Expiry Reminder System.</p>

    <p>Please click <a href="{reset_link}">here</a> to reset your password.</p>

    <p>This link will expire in 30 minutes for security reasons.</p>

    <p>If you did not request this, please disregard this email.</p>

    <p>Regards,<br>
    AKC Expiry System</p>

    </body>
    </html>"""

    # 📤 SEND EMAIL (IMPORTANT: uses HTML)
    send_email(mail, [email], "Password Reset Request", body)

    flash("A password reset link has been sent to your email.", "success")
    return redirect('/login')

@app.route('/reset_password/<token>', methods=['GET', 'POST'])
def reset_password(token):

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT Email, TokenExpiry
        FROM dbo.Users
        WHERE ResetToken = ?
    """, (token,))
    user = cursor.fetchone()

    if not user:
        conn.close()
        return "Invalid link"

    email, expiry = user

    if datetime.now() > expiry:
        conn.close()
        return "Link expired"

    if request.method == 'POST':
        new_password = request.form.get('password')
        confirm_password = request.form.get('confirm_password')

        # ✅ CHECK MATCH FIRST
        if new_password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("reset_password.html")

        # ✅ CHECK STRENGTH
        if not is_valid_password(new_password):
            flash(
                "Password must be at least 8 characters and include uppercase, lowercase, number, and special character.",
                "error"
            )
            return render_template("reset_password.html")

        if not is_valid_password(new_password):
            flash("Weak password", "error")
            return render_template("reset_password.html")

        hashed = bcrypt.hashpw(
            new_password.encode('utf-8'),
            bcrypt.gensalt()
        ).decode('utf-8')

        cursor.execute("""
            UPDATE dbo.Users
            SET PasswordHash = ?, ResetToken = NULL, TokenExpiry = NULL
            WHERE ResetToken = ?
        """, (hashed, token))

        conn.commit()
        conn.close()

        flash("Password reset successful", "success")
        return redirect('/login')

    conn.close()
    return render_template("reset_password.html")


# ========================
# DASHBOARD
# All logged-in users can VIEW items
# ========================
@app.route('/dashboard')
def dashboard():
    if not is_logged_in():
        return redirect(url_for('login', next=request.full_path))

    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 10))
    offset = (page - 1) * per_page

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM dbo.Items")
    total_items = cursor.fetchone()[0]

    cursor.execute("""
        SELECT
            i.Id,
            i.ItemName,
            CONVERT(VARCHAR(10), i.ExpiryDate, 23),
            ISNULL(u.Name, 'Deleted User'),
            i.Remarks,
            i.Category,
            i.CreatedBy,
            DATEDIFF(DAY, CAST(GETDATE() AS DATE), CAST(i.ExpiryDate AS DATE)),

            -- 🔥 ADD THESE 2
            ISNULL(r.StartDays, 180) AS StartDays,
            ISNULL(r.IsDisabled, 0) AS IsDisabled

        FROM dbo.Items i
        LEFT JOIN dbo.Users u ON i.CreatedBy = u.Id

        -- 🔥 ADD THIS JOIN
        LEFT JOIN dbo.UserItemReminderSettings r
            ON r.ItemId = i.Id AND r.UserId = ?

        ORDER BY i.ExpiryDate ASC
        OFFSET ? ROWS FETCH NEXT ? ROWS ONLY
    """, (session['user_id'], offset, per_page))

    items = cursor.fetchall()

    reminder_items = request.args.get('reminder_items', '')

    if reminder_items:
        reminder_items = [int(i) for i in reminder_items.split(',')]
    else:
        reminder_items = []

    email_items = []

    if reminder_items:
        # 🔥 convert to int (IMPORTANT)
        reminder_items = [int(i) for i in reminder_items]

        placeholders = ",".join(["?"] * len(reminder_items))

        cursor.execute(f"""
            SELECT
                i.Id,
                i.ItemName,
                CONVERT(VARCHAR(10), i.ExpiryDate, 23),
                DATEDIFF(DAY, CAST(GETDATE() AS DATE), CAST(i.ExpiryDate AS DATE)),

                -- 🔥 ADD THESE
                CASE 
                    WHEN r.Id IS NULL THEN 180
                    ELSE r.StartDays
                END AS StartDays,

                CASE 
                    WHEN r.Id IS NULL THEN 0
                    ELSE r.IsDisabled
                END AS IsDisabled

            FROM dbo.Items i

            LEFT JOIN dbo.UserItemReminderSettings r
                ON r.ItemId = i.Id AND r.UserId = ?

            WHERE i.Id IN ({placeholders})
        """, (session['user_id'], *reminder_items))

        results = cursor.fetchall()

        # 🔥 FORCE CORRECT ORDER (VERY IMPORTANT)
        id_order = {id_: idx for idx, id_ in enumerate(reminder_items)}

        email_items = sorted(results, key=lambda x: id_order.get(x[0], 999))

    cursor.execute("""
        SELECT Id, ItemId, FileName
        FROM dbo.ItemFiles
    """)
    file_rows = cursor.fetchall()

    file_map = {}
    file_id_map = {}

    for file_id, item_id, filename in file_rows:
        file_map.setdefault(item_id, []).append(filename)
        file_id_map.setdefault(item_id, []).append({
            "id": file_id,
            "filename": filename
        })

    cursor.execute("""
        SELECT Name
        FROM dbo.Categories
        ORDER BY Name ASC
    """)
    all_categories = [row[0] for row in cursor.fetchall()]

    cursor.execute("""
        SELECT DISTINCT Category
        FROM dbo.Items
        WHERE Category IS NOT NULL AND Category != ''
        ORDER BY Category ASC
    """)
    used_categories = [row[0] for row in cursor.fetchall()]

    conn.close()

    total_pages = (total_items + per_page - 1) // per_page

    return render_template(
        'dashboard.html',
        items=items,
        file_map=file_map,
        file_id_map=file_id_map,
        all_categories=all_categories,
        used_categories=used_categories,
        role=session.get('role'),
        user_name=session.get('user_name'),
        page=page,
        total_pages=total_pages,
        per_page=per_page,
        email_items=email_items,
        show_email_popup = request.args.get('from_email') == '1'
    )
    



# ========================
# ADD ITEM
# All logged-in users can ADD items
# ========================
@app.route('/add_item', methods=['POST'])
def add_item():
    if not is_logged_in():
        return redirect('/login')

    name = request.form.get('name', '').strip()
    category = request.form.get('category', '').strip()
    expiry = request.form.get('expiry', '').strip()
    remarks = request.form.get('remarks', '').strip()
    user_id = session['user_id']

    if not name:
        flash("Item name is required.", "error")
        return redirect('/dashboard')

    if not expiry:
        flash("Expiry date is required.", "error")
        return redirect('/dashboard')

    conn = get_connection()
    cursor = conn.cursor()

    # ✅ INSERT ITEM + GET ID
    cursor.execute("""
        INSERT INTO dbo.Items (ItemName, Category, ExpiryDate, CreatedBy, Remarks)
        OUTPUT INSERTED.Id
        VALUES (?, ?, ?, ?, ?)
    """, (name, category, expiry, user_id, remarks))

    item_id = cursor.fetchone()[0]

    # ========================
    # FILE UPLOAD
    # ========================
    files = request.files.getlist("files")
    print("FILES RECEIVED:", files)

    uploaded_files = []

    if files and files[0].filename != "":
        if len(files) > 5:
            flash("Max 5 files only", "error")
            return redirect('/dashboard')

        for file in files:
            if file and allowed_file(file.filename):
                filename = file.filename
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)

                file.save(filepath)

                # ✅ INSERT INTO DB
                cursor.execute("""
                    INSERT INTO dbo.ItemFiles (ItemId, FileName, FilePath)
                    VALUES (?, ?, ?)
                """, (item_id, filename, filepath))

                print("INSERTED FILE:", filename)

                uploaded_files.append(filename)

    # ✅ COMMIT EVERYTHING FIRST
    conn.commit()
    conn.close()

    # ========================
    # LOG AFTER DB CLOSE
    # ========================
    for f in uploaded_files:
        log_action(
            session['user_id'],
            f"Uploaded file '{f}' for item '{name}'"
        )

    log_action(
        session['user_id'],
        f"Added item '{name}' (Category: {category}, Expiry: {expiry})"
    )

    return {
        "success": True,
        "message": "Item added successfully.",
        "item_name": name,
        "category": category,
        "expiry": expiry,
        "remarks": remarks,
        "created_by": session.get("name", "You"),
        "start_days": 180,
        "is_disabled": 0
    }

# ========================
# EDIT ITEM
# Only admin can EDIT items
# ========================
@app.route('/edit_item/<int:item_id>', methods=['POST'])
def edit_item(item_id):
    if not is_logged_in():
        return redirect('/login')

    conn = get_connection()
    cursor = conn.cursor()

    # ========================
    # GET ITEM OWNER
    # ========================
    cursor.execute("SELECT CreatedBy FROM dbo.Items WHERE Id = ?", (item_id,))
    item = cursor.fetchone()

    if not item:
        conn.close()
        flash("Item not found.", "error")
        return redirect('/dashboard')

    created_by = item[0]
    current_user = session['user_id']

    # ========================
    # PERMISSION CHECK
    # ========================
    if not is_admin() and int(created_by) != int(current_user):
        conn.close()
        flash("You can only edit your own items.", "error")
        return redirect('/dashboard')

    # ========================
    # GET OLD VALUES
    # ========================
    cursor.execute("""
        SELECT ItemName, Category, CONVERT(VARCHAR(10), ExpiryDate, 23), Remarks
        FROM dbo.Items
        WHERE Id = ?
    """, (item_id,))
    old_item = cursor.fetchone()

    # 🔥 GET OLD REMINDER
    old_reminder = 'daily_6m'  # default

    cursor.execute("""
        SELECT ReminderMode FROM dbo.UserItemReminderSettings
        WHERE UserId = ? AND ItemId = ?
    """, (session['user_id'], item_id))

    r = cursor.fetchone()
    if r:
        old_reminder = r[0]

    if not old_item:
        conn.close()
        flash("Item not found.", "error")
        return redirect('/dashboard')

    old_name = old_item[0] or ""
    old_category = old_item[1] or ""
    old_expiry = old_item[2] or ""
    old_remarks = old_item[3] or ""

    # ========================
    # NEW VALUES
    # ========================
    new_name = request.form.get('name', '').strip()
    new_category = request.form.get('category', '').strip()
    new_expiry = request.form.get('expiry', '').strip()
    new_remarks = request.form.get('remarks')
    reminder = request.form.get('reminder', 'on')

    # ========================
    # KEEP OLD REMARKS IF EMPTY
    # ========================
    if new_remarks is None:
        new_remarks = old_remarks
    else:
        new_remarks = new_remarks.strip()

    # ========================
    # VALIDATION
    # ========================
    if not new_name or not new_expiry:
        conn.close()
        flash("Missing required fields.", "error")
        return redirect('/dashboard')

    # ========================
    # UPDATE ITEM
    # ========================
    cursor.execute("""
        UPDATE dbo.Items
        SET ItemName = ?, Category = ?, ExpiryDate = ?, Remarks = ?
        WHERE Id = ?
    """, (new_name, new_category, new_expiry, new_remarks, item_id))

    # ========================
    # COUNT EXISTING FILES
    # ========================
    cursor.execute("""
        SELECT COUNT(*) FROM dbo.ItemFiles WHERE ItemId = ?
    """, (item_id,))
    existing_count = cursor.fetchone()[0]

    # ========================
    # FILE UPLOAD (EDIT)
    # ========================
    files = request.files.getlist("files")

    # ========================
    # CHECK TOTAL FILE LIMIT
    # ========================
    new_files_count = len([f for f in files if f.filename != ""])

    if existing_count + new_files_count > 5:
        flash("Maximum 5 files allowed per item.", "error")
        conn.close()
        return redirect('/dashboard')

    new_uploaded_files = []

    if files and files[0].filename != "":
        for file in files:
            if file and allowed_file(file.filename):
                filename = file.filename
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)

                file.save(filepath)

                cursor.execute("""
                    INSERT INTO dbo.ItemFiles (ItemId, FileName, FilePath)
                    VALUES (?, ?, ?)
                """, (item_id, filename, filepath))

                new_uploaded_files.append(filename)

    conn.commit()

    # ========================
    # LOG CHANGES
    # ========================
    changes = []

    if old_name != new_name:
        changes.append(f"Name: '{old_name}' -> '{new_name}'")

    if old_category != new_category:
        changes.append(f"Category: '{old_category}' -> '{new_category}'")

    try:
        old_expiry_date = datetime.strptime(old_expiry, "%Y-%m-%d").date()
        new_expiry_date = datetime.strptime(new_expiry, "%Y-%m-%d").date()

        if old_expiry_date != new_expiry_date:
            changes.append(f"Expiry: {old_expiry} -> {new_expiry}")
    except:
        # fallback (just in case parsing fails)
        if old_expiry != new_expiry:
            changes.append(f"Expiry: {old_expiry} -> {new_expiry}")

    if old_remarks != new_remarks:
        changes.append(f"Remarks: '{old_remarks}' -> '{new_remarks}'")

    if new_uploaded_files:
        changes.append(f"Added files: {', '.join(new_uploaded_files)}")

    if changes:
        log_action(
            session['user_id'],
            f"Edited item '{new_name}' | " + " | ".join(changes)
        )
    else:
        log_action(
            session['user_id'],
            f"Edited item '{new_name}' (no changes made)"
        )

    # ========================
    # FINISH PROPERLY
    # ========================
    conn.close()

    flash("Item updated successfully.", "success")
    return redirect('/dashboard')

@app.route('/update_email_reminder', methods=['POST'])
def update_email_reminder():

    if not is_logged_in():
        return {
            "success": False,
            "message": "Not logged in."
        }, 401

    user_id = session['user_id']

    item_id = request.form.get('item_id')

    if not item_id:
        item_id = request.form.get('single_item_id')

    option = request.form.get('reminder_option')

    print("FINAL ITEM ID:", item_id)
    print("OPTION:", option)

    # ========================
    # VALIDATION
    # ========================
    if not item_id:

        return {
            "success": False,
            "message": "Please select an item."
        }, 400

    # ========================
    # DETERMINE VALUES
    # ========================
    if option == 'stop':

        start_days = 0
        is_disabled = 1

    else:

        value = request.form.get(
            'reminder_value',
            ''
        ).strip()

        unit = request.form.get(
            'reminder_unit',
            'days'
        )

        if not value:

            return {
                "success": False,
                "message": "Please enter a countdown value."
            }, 400

        value = int(value)

        if value < 1:

            return {
                "success": False,
                "message": "Reminder value must be at least 1."
            }, 400

        if unit == 'weeks':
            start_days = value * 7

        elif unit == 'months':
            start_days = value * 30

        else:
            start_days = value

        is_disabled = 0

    # ========================
    # DB UPDATE
    # ========================
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT ItemName
        FROM dbo.Items
        WHERE Id = ?
    """, (item_id,))

    item = cursor.fetchone()

    item_name = (
        item[0]
        if item
        else f"Item {item_id}"
    )

    cursor.execute("""
        SELECT Id
        FROM dbo.UserItemReminderSettings
        WHERE UserId = ?
        AND ItemId = ?
    """, (user_id, item_id))

    existing = cursor.fetchone()

    if existing:

        cursor.execute("""
            UPDATE dbo.UserItemReminderSettings
            SET
                StartDays = ?,
                IsDisabled = ?,
                UpdatedAt = GETDATE()
            WHERE UserId = ?
            AND ItemId = ?
        """, (
            start_days,
            is_disabled,
            user_id,
            item_id
        ))

    else:

        cursor.execute("""
            INSERT INTO dbo.UserItemReminderSettings
            (
                UserId,
                ItemId,
                StartDays,
                IsDisabled
            )
            VALUES (?, ?, ?, ?)
        """, (
            user_id,
            item_id,
            start_days,
            is_disabled
        ))

    conn.commit()
    conn.close()

    # ========================
    # LOG
    # ========================
    if is_disabled:

        log_action(
            user_id,
            f"Stopped reminder for '{item_name}'"
        )

    else:

        log_action(
            user_id,
            f"Updated reminder for '{item_name}' -> {start_days} day(s) before expiry"
        )

    # ========================
    # AJAX RESPONSE
    # ========================
    return {
        "success": True,
        "message": "Reminder updated successfully.",
        "start_days": start_days,
        "is_disabled": is_disabled,
        "item_id": item_id
    }

# ========================
# DELETE ITEM
# Only admin can DELETE items
# ========================
@app.route('/delete_item/<int:item_id>', methods=['POST'])
def delete_item(item_id):
    if not is_logged_in():
        return redirect('/login')

    conn = get_connection()
    cursor = conn.cursor()

    # ========================
    # GET ITEM
    # ========================
    cursor.execute("SELECT ItemName, CreatedBy FROM dbo.Items WHERE Id = ?", (item_id,))
    item = cursor.fetchone()

    if not item:
        conn.close()
        flash("Item not found.", "error")
        return redirect('/dashboard')

    item_name, created_by = item
    current_user = session['user_id']

    # ========================
    # PERMISSION CHECK
    # ========================
    if not is_admin() and int(created_by) != int(current_user):
        conn.close()
        flash("You can only delete your own items.", "error")
        return redirect('/dashboard')

    # ========================
    # 🔥 GET FILES FOR ITEM
    # ========================
    cursor.execute("""
        SELECT Id, FilePath
        FROM dbo.ItemFiles
        WHERE ItemId = ?
    """, (item_id,))
    files = cursor.fetchall()

    for file_id, filepath in files:

        # check if used by other items
        cursor.execute("""
            SELECT COUNT(*)
            FROM dbo.ItemFiles
            WHERE FilePath = ? AND ItemId != ?
        """, (filepath, item_id))

        count = cursor.fetchone()[0]

        # if no other reference → delete file
        if count == 0 and filepath and os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception as e:
                print("Error deleting file:", e)

    # ========================
    # DELETE FILE RECORDS
    # ========================
    cursor.execute("DELETE FROM dbo.ItemFiles WHERE ItemId = ?", (item_id,))

    # ========================
    # DELETE ITEM
    # ========================
    # 🔥 DELETE REMINDER SETTINGS FIRST (FIX ERROR)
    cursor.execute("""
        DELETE FROM dbo.UserItemReminderSettings
        WHERE ItemId = ?
    """, (item_id,))
    cursor.execute("DELETE FROM dbo.Items WHERE Id = ?", (item_id,))

    conn.commit()
    conn.close()

    log_action(session['user_id'], f"Deleted item '{item_name}'")

    flash("Item deleted successfully.", "success")
    return redirect('/dashboard')


# ========================
# ADMIN PAGE
# ========================
@app.route('/admin')
def admin():

    if not is_logged_in():
        return redirect('/login')

    if not is_admin():
        flash("Access denied.", "error")
        return redirect('/dashboard')

    conn = get_connection()
    cursor = conn.cursor()

    # ========================
    # USERS
    # ========================
    cursor.execute("""
        SELECT
            Id,
            Name,
            Email,
            Role,
            IsActive
        FROM dbo.Users
        ORDER BY Id ASC
    """)

    users = cursor.fetchall()

    # ========================
    # REMINDER ITEMS
    # ========================
    cursor.execute("""
        SELECT
            i.Id,
            i.ItemName,

            DATEDIFF(
                DAY,
                CAST(GETDATE() AS DATE),
                CAST(i.ExpiryDate AS DATE)
            ) AS DaysLeft,

            ISNULL(r.StartDays, 180),
            ISNULL(r.IsDisabled, 0)

        FROM dbo.Items i

        OUTER APPLY (
            SELECT TOP 1
                StartDays,
                IsDisabled
            FROM dbo.UserItemReminderSettings rs
            WHERE rs.ItemId = i.Id
            ORDER BY rs.Id DESC
        ) r

        ORDER BY i.ExpiryDate ASC
    """)

    email_items = cursor.fetchall()

    conn.close()

    return render_template(
        'admin.html',
        users=users,
        email_items=email_items,
        role=session.get('role')
    )

# ========================
# ADMIN - ADD USER
# ========================
@app.route('/admin/add_user', methods=['POST'])
def admin_add_user():

    if not is_logged_in() or not is_admin():

        return {
            "success": False,
            "message": "Access denied."
        }, 403

    name = request.form.get('name', '').strip()
    email = request.form.get('email', '').strip().lower()
    password = request.form.get('password', '')
    role = request.form.get('role', '').strip().lower()

    # ========================
    # NAME CHECK
    # ========================
    if not name:

        return {
            "success": False,
            "message": "Name is required."
        }, 400

    # ========================
    # EMAIL CHECK
    # ========================
    if not is_valid_email(email):

        return {
            "success": False,
            "message": "Invalid email format."
        }, 400

    # ========================
    # PASSWORD CHECK
    # ========================
    if not is_valid_password(password):

        return {
            "success": False,
            "message": (
                "Password must be at least 8 characters "
                "and include 1 uppercase letter, "
                "1 number, and 1 special character."
            )
        }, 400

    # ========================
    # ROLE CHECK
    # ========================
    if role not in ['admin', 'user']:

        return {
            "success": False,
            "message": "Invalid role selected."
        }, 400

    conn = get_connection()
    cursor = conn.cursor()

    try:

        # ========================
        # CHECK DUPLICATE EMAIL
        # ========================
        cursor.execute(
            "SELECT Id FROM dbo.Users WHERE Email = ?",
            (email,)
        )

        existing_user = cursor.fetchone()

        if existing_user:

            return {
                "success": False,
                "message": "Email already exists."
            }, 400

        # ========================
        # HASH PASSWORD
        # ========================
        hashed_pw = bcrypt.hashpw(
            password.encode('utf-8'),
            bcrypt.gensalt()
        ).decode('utf-8')

        # ========================
        # INSERT USER
        # ========================
        cursor.execute("""
            INSERT INTO dbo.Users
            (Name, Email, PasswordHash, Role, IsActive)
            VALUES (?, ?, ?, ?, 1)
        """, (
            name,
            email,
            hashed_pw,
            role
        ))

        conn.commit()

        # ========================
        # LOG ACTION
        # ========================
        log_action(
            session['user_id'],
            f"Added user '{name}' with role '{role}'"
        )

        return {
            "success": True,
            "message": "User created successfully."
        }

    except Exception as e:

        conn.rollback()

        return {
            "success": False,
            "message": f"Error adding user: {str(e)}"
        }, 500

    finally:

        conn.close()

# ========================
# ADMIN - UPDATE ROLE
# ========================
@app.route('/admin/update_role/<int:user_id>', methods=['POST'])
def update_role(user_id):
    if not is_logged_in() or not is_admin():
        return redirect('/dashboard')

    new_role = request.form.get('role', '').strip().lower()

    if new_role not in ['admin', 'user']:
        flash("Invalid role selected.", "error")
        return redirect('/admin')

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT Name, Role FROM dbo.Users WHERE Id = ?", (user_id,))
    old_user = cursor.fetchone()

    if not old_user:
        conn.close()
        flash("User not found.", "error")
        return redirect('/admin')

    cursor.execute("UPDATE dbo.Users SET Role = ? WHERE Id = ?", (new_role, user_id))
    conn.commit()
    conn.close()

    log_action(
        session['user_id'],
        f"Changed role for '{old_user[0]}' from '{old_user[1]}' to '{new_role}'"
    )

    flash("Role updated successfully.", "success")
    return redirect('/admin')


# ========================
# ADMIN - DELETE USER
# ========================
@app.route('/admin/deactivate_user/<int:user_id>', methods=['POST'])
def deactivate_user(user_id):
    if not is_logged_in() or not is_admin():
        return redirect('/dashboard')

    if user_id == session['user_id']:
        flash("You cannot deactivate your own account.", "error")
        return redirect('/admin')

    conn = get_connection()
    cursor = conn.cursor()

    try:
        # Get user
        cursor.execute("SELECT Name FROM dbo.Users WHERE Id = ?", (user_id,))
        user = cursor.fetchone()

        if not user:
            flash("User not found.", "error")
            return redirect('/admin')

        #DEACTIVATE USER
        cursor.execute("""
            UPDATE dbo.Users
            SET IsActive = 0
            WHERE Id = ?
        """, (user_id,))

        conn.commit()

        log_action(session['user_id'], f"Deactivated user '{user[0]}'")
        flash("User deactivated successfully.", "success")
        return redirect('/admin')

    except Exception as e:
        conn.rollback()
        flash("Unable to deactivate user.", "error")
        return redirect('/admin')

    finally:
        conn.close()

# ========================
# SYSTEM LOGS (ALL USERS CAN VIEW)
# ========================
@app.route('/logs')
def view_logs():
    if not is_logged_in():
        return redirect('/login')

    #GET PAGE + LIMIT (same as dashboard)
    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 10))

    offset = (page - 1) * per_page

    # ========================
    # DATE FILTERS
    # ========================
    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    conn = get_connection()
    cursor = conn.cursor()

    try:

        # ========================
        # DEFAULT = TODAY ONLY
        # ========================
        today = str(datetime.now().date())

        # 🔥 HANDLE EMPTY VALUES
        if not start_date:
            start_date = today

        if not end_date:
            end_date = today

        # 🔥 INCLUDE FULL END DAY
        end_datetime = f"{end_date} 23:59:59"

        cursor.execute(f"""
            SELECT *
            FROM (
                SELECT TOP 2000
                    u.Name,
                    l.Action,
                    CONVERT(VARCHAR(19), l.Timestamp, 120) AS Timestamp,
                    l.Timestamp AS RawTimestamp
                FROM dbo.Logs l
                JOIN dbo.Users u ON l.UserId = u.Id
                WHERE l.Timestamp BETWEEN ? AND ?
                ORDER BY l.Timestamp DESC
            ) AS TopLogs
            ORDER BY RawTimestamp DESC
            OFFSET {offset} ROWS
            FETCH NEXT {per_page} ROWS ONLY
        """, (start_date, end_datetime))

        logs = cursor.fetchall()

        #TOTAL COUNT (FOR PAGINATION)
        cursor.execute("""
            SELECT COUNT(*)
            FROM dbo.Logs
            WHERE Timestamp BETWEEN ? AND ?
        """, (start_date, end_datetime))

        total_logs = min(cursor.fetchone()[0], 2000)

        total_pages = (total_logs + per_page - 1) // per_page

    except Exception as e:
        logs = []
        total_pages = 1
        flash("Unable to load logs.", "error")

    finally:
        conn.close()

    return render_template(
        "logs.html",
        logs=logs,
        page=page,
        per_page=per_page,
        total_pages=total_pages,
        start_date=start_date,
        end_date=end_date,
        role=session.get('role')
    )

@app.route('/logs_partial')
def logs_partial():

    if not is_logged_in():
        return ""

    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 10))

    offset = (page - 1) * per_page

    start_date = request.args.get('start_date', '')
    end_date = request.args.get('end_date', '')

    conn = get_connection()
    cursor = conn.cursor()

    today = str(datetime.now().date())

    if not start_date:
        start_date = today

    if not end_date:
        end_date = today

    end_datetime = f"{end_date} 23:59:59"

    cursor.execute(f"""
        SELECT *
        FROM (
            SELECT TOP 2000
                u.Name,
                l.Action,
                CONVERT(VARCHAR(19), l.Timestamp, 120) AS Timestamp,
                l.Timestamp AS RawTimestamp
            FROM dbo.Logs l
            JOIN dbo.Users u ON l.UserId = u.Id
            WHERE l.Timestamp BETWEEN ? AND ?
            ORDER BY l.Timestamp DESC
        ) AS TopLogs
        ORDER BY RawTimestamp DESC
        OFFSET {offset} ROWS
        FETCH NEXT {per_page} ROWS ONLY
    """, (start_date, end_datetime))

    logs = cursor.fetchall()

    cursor.execute("""
        SELECT COUNT(*)
        FROM dbo.Logs
        WHERE Timestamp BETWEEN ? AND ?
    """, (start_date, end_datetime))

    total_logs = min(cursor.fetchone()[0], 2000)

    total_pages = (total_logs + per_page - 1) // per_page

    conn.close()

    return render_template(
        "logs_partial.html",
        logs=logs,
        page=page,
        per_page=per_page,
        total_pages=total_pages,
        start_date=start_date,
        end_date=end_date
    )
# ========================
# CLEAR LOGS (ADMIN ONLY)
# ========================
@app.route('/clear_logs', methods=['POST'])
def clear_logs():
    if not is_logged_in() or not is_admin():
        return redirect('/dashboard')

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("DELETE FROM dbo.Logs")
    conn.commit()
    conn.close()

    flash("All logs cleared.", "success")
    return redirect('/logs')

@app.route('/admin/activate_user/<int:user_id>', methods=['POST'])
def activate_user(user_id):
    if not is_logged_in() or not is_admin():
        return redirect('/dashboard')

    conn = get_connection()
    cursor = conn.cursor()

    try:
        #GET USER NAME FIRST (for logging)
        cursor.execute("SELECT Name FROM dbo.Users WHERE Id = ?", (user_id,))
        user = cursor.fetchone()

        if not user:
            flash("User not found.", "error")
            return redirect('/admin')

        user_name = user[0]

        #ACTIVATE USER
        cursor.execute("""
            UPDATE dbo.Users
            SET IsActive = 1
            WHERE Id = ?
        """, (user_id,))

        conn.commit()

        #LOG ACTION (IMPORTANT)
        log_action(
            session['user_id'],
            f"Activated user '{user_name}'"
        )

        flash("User activated successfully.", "success")
        return redirect('/admin')

    except Exception as e:
        conn.rollback()
        flash("Unable to activate user.", "error")
        return redirect('/admin')

    finally:
        conn.close()

@app.route('/run_now')
def run_now():
    if not is_logged_in() or not is_admin():
        return redirect('/dashboard')

    check_expiry(app, mail)   # 🔥 pass in
    flash("Expiry check executed manually.", "success")
    return redirect('/dashboard')

@app.route('/add_category', methods=['POST'])
def add_category():

    if not is_logged_in():
        return redirect('/login')

    data = request.get_json()

    category = data.get("category", "").strip()

    if not category:
        return {
            "success": False,
            "message": "Category name cannot be empty."
        }, 400

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT COUNT(*)
        FROM dbo.Categories
        WHERE LTRIM(RTRIM(Name)) = ?
    """, (category,))

    exists = cursor.fetchone()[0]

    if exists > 0:
        conn.close()
        return {
            "success": False,
            "message": "Category already exists."
        }, 400

    cursor.execute("""
        INSERT INTO dbo.Categories (Name)
        VALUES (?)
    """, (category,))

    conn.commit()
    conn.close()

    log_action(session['user_id'], f"Added category '{category}'")

    flash(f"Category '{category}' added successfully.", "success")
    return {
        "success": True,
        "message": f"Category '{category}' added successfully."
    }

@app.route('/delete_category', methods=['POST'])
def delete_category():

    if not is_logged_in():

        return {
            "success": False,
            "message": "Not logged in."
        }, 401

    name = request.form.get("category", "").strip()

    if not name:

        return {
            "success": False,
            "message": "No category selected."
        }, 400

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT COUNT(*)
        FROM dbo.Items
        WHERE LTRIM(RTRIM(Category)) = ?
    """, (name,))

    count = cursor.fetchone()[0]

    if count > 0:

        conn.close()

        return {
            "success": False,
            "message": "Cannot delete category because it is still used by items."
        }, 400

    cursor.execute("""
        DELETE FROM dbo.Categories
        WHERE LTRIM(RTRIM(Name)) = ?
    """, (name,))

    conn.commit()
    conn.close()

    log_action(
        session['user_id'],
        f"Deleted category '{name}'"
    )

    return {
        "success": True,
        "message": f"Category '{name}' deleted successfully."
    }
    
@app.route('/update_reminder_preference', methods=['POST'])
def update_reminder_preference():
    if not is_logged_in():
        return redirect('/login')

    user_id = session['user_id']
    item_id = request.form.get('item_id')
    choice = request.form.get('choice')

    if not item_id:
        flash("Invalid item.", "error")
        return redirect('/dashboard')

    if choice not in ['stop', '1m']:
        flash("Invalid option.", "error")
        return redirect('/dashboard')

    if choice == 'stop':
        reminder_mode = 'stopped'
        is_disabled = 1
    else:
        reminder_mode = 'daily_1m'
        is_disabled = 0

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT Id FROM dbo.UserItemReminderSettings
        WHERE UserId = ? AND ItemId = ?
    """, (user_id, item_id))
    existing = cursor.fetchone()

    if existing:
        cursor.execute("""
            UPDATE dbo.UserItemReminderSettings
            SET StartDays = ?, IsDisabled = ?, UpdatedAt = GETDATE()
            WHERE UserId = ? AND ItemId = ?
        """, (start_days, is_disabled, user_id, item_id))
    else:
        cursor.execute("""
            INSERT INTO dbo.UserItemReminderSettings
            (UserId, ItemId, StartDays, IsDisabled)
            VALUES (?, ?, ?, ?)
        """, (user_id, item_id, start_days, is_disabled))

    conn.commit()
    conn.close()

    log_action(user_id, f"Updated reminder setting for item {item_id} -> {start_days} days before (disabled: {is_disabled})")

    flash("Reminder preference updated.", "success")
    return redirect('/dashboard')

@app.route('/update_single_from_email', methods=['POST'])
def update_single_from_email():
    if not is_logged_in():
        return redirect('/login')

    user_id = session['user_id']
    item_id = request.form.get('item_id')
    choice = request.form.get('choice')

    if not item_id:
        flash("Please select an item.", "error")
        return redirect('/dashboard')

    # ========================
    # MAP CHOICE → DB VALUES
    # ========================
    if choice == 'off':
        reminder_mode = 'stopped'
        is_disabled = 1
    elif choice == '1m':
        reminder_mode = 'daily_1m'
        is_disabled = 0
    else:
        reminder_mode = 'daily_6m'
        is_disabled = 0

    conn = get_connection()
    cursor = conn.cursor()

    # ========================
    # 🔥 GET ITEM NAME
    # ========================
    cursor.execute("SELECT ItemName FROM dbo.Items WHERE Id = ?", (item_id,))
    item_result = cursor.fetchone()

    if item_result:
        item_name = item_result[0]
    else:
        item_name = f"Item {item_id}"

    # ========================
    # UPDATE / INSERT SETTINGS
    # ========================
    cursor.execute("""
        SELECT Id FROM dbo.UserItemReminderSettings
        WHERE UserId = ? AND ItemId = ?
    """, (user_id, item_id))

    existing = cursor.fetchone()

    if existing:
        cursor.execute("""
            UPDATE dbo.UserItemReminderSettings
            SET StartDays = ?, IsDisabled = ?, UpdatedAt = GETDATE()
            WHERE UserId = ? AND ItemId = ?
        """, (start_days, is_disabled, user_id, item_id))
    else:
        cursor.execute("""
            INSERT INTO dbo.UserItemReminderSettings
            (UserId, ItemId, StartDays, IsDisabled)
            VALUES (?, ?, ?, ?)
        """, (user_id, item_id, start_days, is_disabled))

    conn.commit()
    conn.close()

    # ========================
    # 🔥 FRIENDLY DISPLAY TEXT
    # ========================
    mode_display = {
        "daily_6m": "6 Months Daily",
        "daily_1m": "1 Month Before",
        "stopped": "Stopped"
    }

    display_text = mode_display.get(reminder_mode, reminder_mode)

    # ========================
    # LOG ACTION (WITH ITEM NAME)
    # ========================
    log_action(user_id, f"Updated reminder for '{item_name}' -> {display_text}")

    flash("Reminder updated.", "success")

    return redirect(f"/dashboard?from_email=1&reminder_items={item_id}")

@app.route('/categories')
def categories():

    if not is_logged_in():
        return redirect('/login')

    page = int(request.args.get('page', 1))
    per_page = 10
    offset = (page - 1) * per_page

    conn = get_connection()
    cursor = conn.cursor()

    # total count
    cursor.execute("SELECT COUNT(*) FROM dbo.Categories")
    total_categories = cursor.fetchone()[0]

    # paginated categories
    cursor.execute("""
        SELECT Name
        FROM dbo.Categories
        ORDER BY Name ASC
        OFFSET ? ROWS
        FETCH NEXT ? ROWS ONLY
    """, (offset, per_page))

    categories = cursor.fetchall()

    conn.close()

    total_pages = (total_categories + per_page - 1) // per_page

    return render_template(
        'categories.html',
        categories=categories,
        page=page,
        total_pages=total_pages,
        role=session.get('role')
    )

@app.route('/user')
def user_page():

    if not is_logged_in():
        return redirect('/login')

    if is_admin():
        return redirect('/admin')

    conn = get_connection()
    cursor = conn.cursor()

    # ========================
    # REMINDER ITEMS
    # ========================
    cursor.execute("""
        SELECT
            i.Id,
            i.ItemName,

            DATEDIFF(
                DAY,
                CAST(GETDATE() AS DATE),
                CAST(i.ExpiryDate AS DATE)
            ) AS DaysLeft,

            ISNULL(r.StartDays, 180),
            ISNULL(r.IsDisabled, 0)

        FROM dbo.Items i

        OUTER APPLY (
            SELECT TOP 1
                StartDays,
                IsDisabled
            FROM dbo.UserItemReminderSettings rs
            WHERE rs.ItemId = i.Id
            ORDER BY rs.Id DESC
        ) r

        ORDER BY i.ExpiryDate ASC
    """)

    email_items = cursor.fetchall()
    conn.close()

    return render_template(
        'user.html',
        email_items=email_items,
        role=session.get('role')
    )

@app.route('/delete_file/<int:file_id>', methods=['POST'])
def delete_file(file_id):
    if not is_logged_in():
        return redirect('/login')

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT ItemId, FileName, FilePath
        FROM dbo.ItemFiles
        WHERE Id = ?
    """, (file_id,))
    file = cursor.fetchone()

    if not file:
        conn.close()
        flash("File not found.", "error")
        return redirect('/dashboard')

    item_id, filename, filepath = file

    # 🔥 GET ITEM NAME
    cursor.execute("SELECT ItemName FROM dbo.Items WHERE Id = ?", (item_id,))
    item_row = cursor.fetchone()

    if item_row:
        item_name = item_row[0]
    else:
        item_name = f"Item {item_id}"

    # delete from disk
    if os.path.exists(filepath):
        os.remove(filepath)

    # delete from DB
    cursor.execute("DELETE FROM dbo.ItemFiles WHERE Id = ?", (file_id,))
    conn.commit()
    conn.close()

    log_action(
        session['user_id'],
        f"Deleted file '{filename}' from '{item_name}'"
    )

    flash("File deleted.", "success")
    return redirect('/dashboard')

@app.route('/dashboard_partial')
def dashboard_partial():

    if not is_logged_in():
        return ""

    page = int(request.args.get('page', 1))
    per_page = int(request.args.get('per_page', 10))

    offset = (page - 1) * per_page

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM dbo.Items")
    total_items = cursor.fetchone()[0]

    cursor.execute("""
        SELECT
            i.Id,
            i.ItemName,
            CONVERT(VARCHAR(10), i.ExpiryDate, 23),
            ISNULL(u.Name, 'Deleted User'),
            i.Remarks,
            i.Category,
            i.CreatedBy,
            DATEDIFF(DAY, CAST(GETDATE() AS DATE), CAST(i.ExpiryDate AS DATE)),
            ISNULL(r.StartDays, 180),
            ISNULL(r.IsDisabled, 0)

        FROM dbo.Items i

        LEFT JOIN dbo.Users u
            ON i.CreatedBy = u.Id

        LEFT JOIN dbo.UserItemReminderSettings r
            ON r.ItemId = i.Id
            AND r.UserId = ?

        ORDER BY i.ExpiryDate ASC

        OFFSET ? ROWS
        FETCH NEXT ? ROWS ONLY
    """, (
        session['user_id'],
        offset,
        per_page
    ))

    items = cursor.fetchall()

    cursor.execute("""
        SELECT Id, ItemId, FileName
        FROM dbo.ItemFiles
    """)

    file_rows = cursor.fetchall()

    file_id_map = {}

    for file_id, item_id, filename in file_rows:

        file_id_map.setdefault(item_id, []).append({
            "id": file_id,
            "filename": filename
        })

    conn.close()

    total_pages = (
        total_items + per_page - 1
    ) // per_page

    return render_template(
        "dashboard_partial.html",
        items=items,
        file_id_map=file_id_map,
        page=page,
        total_pages=total_pages,
        per_page=per_page,
        role=session.get('role')
    )
    
def run_scheduler():
    while True:
        schedule.run_pending()
        time.sleep(1)

schedule.every().day.at("08:30").do(lambda: check_expiry(app, mail))

if __name__ == "__main__":

    if not app.debug or os.environ.get("WERKZEUG_RUN_MAIN") == "true":
        scheduler_thread = threading.Thread(target=run_scheduler)
        scheduler_thread.daemon = True
        scheduler_thread.start()

    serve(app, host="0.0.0.0", port=5000)
