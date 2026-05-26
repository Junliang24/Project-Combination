from db import get_connection
from datetime import date, datetime
from utils import send_email
from urllib.parse import quote
import time


def check_expiry(app, mail):
    conn = get_connection()
    cursor = conn.cursor()

    # ========================
    # GET USERS
    # ========================
    cursor.execute("""
        SELECT Id, Name, Email
        FROM dbo.Users
        WHERE IsActive = 1 AND Email IS NOT NULL
    """)
    users = cursor.fetchall()

    # ========================
    # GET ITEMS
    # ========================
    cursor.execute("""
        SELECT Id, ItemName, ExpiryDate
        FROM dbo.Items
    """)
    items = cursor.fetchall()

    today = date.today()

    BASE_URL = "127.0.0.1:5000"

    # ========================
    # MAIN LOGIC
    # ========================
    with app.app_context():
        for user_id, user_name, email in users:

            messages = []
            email_item_ids = []

            for item_id, item_name, expiry in items:

                if not expiry:
                    continue

                if isinstance(expiry, datetime):
                    expiry = expiry.date()

                days_left = (expiry - today).days

                if days_left < 0:
                    continue

                # ========================
                # USER SETTINGS
                # ========================
                cursor.execute("""
                    SELECT StartDays, IsDisabled
                    FROM dbo.UserItemReminderSettings
                    WHERE UserId = ? AND ItemId = ?
                """, (user_id, item_id))

                pref = cursor.fetchone()

                if pref:
                    start_days, disabled = pref

                    if start_days is None:
                        start_days = 180
                    if disabled is None:
                        disabled = 0
                else:
                    start_days, disabled = 180, 0

                if disabled:
                    continue

                # ========================
                # CHECK CONDITION
                # ========================
                if days_left <= start_days:

                    messages.append(
                        f"<strong>{item_name}</strong> "
                        f"(Expiry: <strong>{expiry}</strong>) → "
                        f"<strong>{days_left} day(s)</strong> left"
                    )

                    email_item_ids.append(item_id)

            # ========================
            # ✅ SEND EMAIL (ONLY ONCE)
            # ========================
            if messages:

                query = ",".join([str(i) for i in email_item_ids])

                next_url = f"/dashboard?from_email=1&reminder_items={query}"
                encoded_next = quote(next_url, safe='')

                link = f"{BASE_URL}/login?next={encoded_next}"

                body = f"""
                <div style="
                    font-family: 'Segoe UI', Arial, sans-serif;
                    max-width: 600px;
                    margin: auto;
                    background: #ffffff;
                    border: 1px solid #e5e7eb;
                    border-radius: 10px;
                    padding: 20px;
                    color: #333;
                ">

                    <h2 style="
                        margin-top: 0;
                        color: #1f2a44;
                    ">
                        Expiry Reminder
                    </h2>

                    <p style="margin-bottom: 10px;">
                        Hello <strong>{user_name}</strong>,
                    </p>

                    <p style="margin-bottom: 15px;">
                        The following items are approaching their expiry date:
                    </p>

                    <ul style="
                        padding-left: 20px;
                        margin-bottom: 20px;
                    ">
                        {''.join([f"<li style='margin-bottom:6px;'>{msg}</li>" for msg in messages])}
                    </ul>

                    <a href="{link}" style="
                        display: inline-block;
                        padding: 10px 16px;
                        background-color: #1f7fd2;
                        color: #ffffff;
                        text-decoration: none;
                        border-radius: 6px;
                        font-weight: 600;
                    ">
                        Manage Reminders
                    </a>

                    <p style="
                        margin-top: 20px;
                        font-size: 12px;
                        color: #888;
                    ">
                        This is an automated message. Please do not reply.
                    </p>

                </div>
                """

                print(f"Sending email to {email}")
                print("EMAIL LINK:", link)

                send_email(mail, [email], "Expiry Reminder", body)

                time.sleep(1)

        conn.close()