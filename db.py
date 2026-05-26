import pyodbc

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

try:
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT 1")
    print("Connection successful:", cursor.fetchone())
    conn.close()
except Exception as e:
    print("Connection failed:", e)