from db import get_connection
from flask_mail import Message
from datetime import datetime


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
# EMAIL (FLASK-MAIL)
# ========================
def send_email(mail, to_list, subject, body):
    try:
        msg = Message(
            subject=subject,
            recipients=to_list
        )

        msg.html = body
        mail.send(msg)

        print(f"Email sent to {to_list}")

    except Exception as e:
        print(f"Email failed: {e}")