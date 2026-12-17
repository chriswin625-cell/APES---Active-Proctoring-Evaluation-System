"""Run this once to initialize the database with sample data."""
import sqlite3, os
from werkzeug.security import generate_password_hash

DB_PATH = 'database/apes.db'
os.makedirs('database', exist_ok=True)

conn = sqlite3.connect(DB_PATH)
conn.executescript("""
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL,
    email TEXT UNIQUE NOT NULL,
    password TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'student',
    is_active INTEGER DEFAULT 1,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS exams (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT,
    duration INTEGER NOT NULL DEFAULT 60,
    created_by INTEGER NOT NULL,
    is_active INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (created_by) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL,
    question TEXT NOT NULL,
    opt_a TEXT NOT NULL,
    opt_b TEXT NOT NULL,
    opt_c TEXT NOT NULL,
    opt_d TEXT NOT NULL,
    correct_answer TEXT NOT NULL,
    marks INTEGER DEFAULT 1,
    FOREIGN KEY (exam_id) REFERENCES exams(id)
);
CREATE TABLE IF NOT EXISTS exam_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    score REAL DEFAULT 0,
    total_marks REAL DEFAULT 0,
    percentage REAL DEFAULT 0,
    answers TEXT,
    terminated INTEGER DEFAULT 0,
    submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (exam_id) REFERENCES exams(id),
    FOREIGN KEY (student_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS proctoring_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    exam_id INTEGER NOT NULL,
    student_id INTEGER NOT NULL,
    violation_type TEXT NOT NULL,
    details TEXT,
    timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (exam_id) REFERENCES exams(id),
    FOREIGN KEY (student_id) REFERENCES users(id)
);
""")

# Insert default users
users = [
    ('Admin', 'admin@apes.com', generate_password_hash('admin123'), 'admin'),
    ('Teacher Demo', 'teacher@apes.com', generate_password_hash('teacher123'), 'teacher'),
    ('Student Demo', 'student@apes.com', generate_password_hash('student123'), 'student'),
]
for u in users:
    try:
        conn.execute('INSERT INTO users (username, email, password, role) VALUES (?,?,?,?)', u)
    except:
        pass
conn.commit()
print("✅ Database initialized!")
print("Default accounts:")
print("  Admin:   admin@apes.com   / admin123")
print("  Teacher: teacher@apes.com / teacher123")
print("  Student: student@apes.com / student123")
conn.close()
