from werkzeug.security import generate_password_hash
import sqlite3

conn = sqlite3.connect("database/apes.db")

conn.execute(
    "UPDATE users SET password=? WHERE email=?",
    (generate_password_hash("admin123"), "admin@apes.com")
)

conn.commit()
conn.close()

print("✅ Admin password updated successfully")