from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from werkzeug.security import generate_password_hash, check_password_hash
import sqlite3, os, json
from datetime import datetime
from functools import wraps

app = Flask(__name__)
app.secret_key = 'apes_secret_key_2024'

DB_PATH = 'database/apes.db'    
# Recognised violation types from proctor.js (v2 adds multiple_faces)
VALID_VIOLATION_TYPES = {
    'camera_denied', 'face_absent', 'multiple_faces',
    'noise_detected', 'tab_switch', 'window_blur'
}

# How many logged violations trigger server-side termination
MAX_WARNINGS = 3


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.executescript(open('database/schema.sql').read())

def ensure_tables():
    """Create extra tables / indexes that may not be in schema.sql.
    Safe to run on both fresh and existing databases."""
    with get_db() as conn:
        conn.executescript('''
            CREATE TABLE IF NOT EXISTS exam_feedback (
                id           INTEGER PRIMARY KEY AUTOINCREMENT,
                exam_id      INTEGER NOT NULL,
                student_id   INTEGER NOT NULL,
                comment      TEXT    NOT NULL,
                rating       INTEGER CHECK(rating BETWEEN 1 AND 5),
                submitted_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (exam_id)    REFERENCES exams(id),
                FOREIGN KEY (student_id) REFERENCES users(id),
                UNIQUE (exam_id, student_id)
            );

            -- Speed up the per-student violation count used on every /api/log_violation call
            CREATE INDEX IF NOT EXISTS idx_proctoring_exam_student
                ON proctoring_logs (exam_id, student_id);
        ''')

# --- AUTH DECORATORS ----------------------------------------------------------

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if session.get('role') not in roles:
                flash('Access denied.', 'danger')
                return redirect(url_for('dashboard'))
            return f(*args, **kwargs)
        return decorated
    return decorator

# --- AUTH ROUTES --------------------------------------------------------------

@app.route('/')
def index():
    if 'user_id' in session:
        return redirect(url_for('dashboard'))
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE email=?', (email,)).fetchone()
        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            return redirect(url_for('dashboard'))
        flash('Invalid email or password.', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# --- DASHBOARD ----------------------------------------------------------------

@app.route('/dashboard')
@login_required
def dashboard():
    role = session['role']
    db = get_db()
    if role == 'admin':
        users = db.execute('SELECT * FROM users').fetchall()
        exams = db.execute('SELECT * FROM exams').fetchall()
        violations = db.execute(
            'SELECT p.*, u.username, e.title FROM proctoring_logs p '
            'JOIN users u ON p.student_id=u.id JOIN exams e ON p.exam_id=e.id '
            'ORDER BY p.timestamp DESC LIMIT 10'
        ).fetchall()
        feedbacks = db.execute(
            'SELECT f.*, u.username, e.title as exam_title '
            'FROM exam_feedback f '
            'JOIN users u ON f.student_id=u.id '
            'JOIN exams e ON f.exam_id=e.id '
            'ORDER BY f.submitted_at DESC LIMIT 10'
        ).fetchall()
        return render_template('admin_dashboard.html', users=users, exams=exams,
                               violations=violations, feedbacks=feedbacks)
    elif role == 'teacher':
        exams = db.execute('SELECT * FROM exams WHERE created_by=?', (session['user_id'],)).fetchall()
        return render_template('teacher_dashboard.html', exams=exams)
    else:
        available = db.execute(
            '''SELECT e.*, u.username as teacher_name,
               (SELECT COUNT(*) FROM exam_attempts a WHERE a.exam_id=e.id AND a.student_id=?) as attempted
               FROM exams e JOIN users u ON e.created_by=u.id WHERE e.is_active=1''',
            (session['user_id'],)
        ).fetchall()
        return render_template('student_dashboard.html', exams=available)

# --- EXAM MANAGEMENT (Teacher/Admin) -----------------------------------------

@app.route('/exams/create', methods=['GET', 'POST'])
@login_required
@role_required('teacher', 'admin')
def create_exam():
    if request.method == 'POST':
        title = request.form['title']
        description = request.form['description']
        duration = int(request.form['duration'])
        db = get_db()
        cursor = db.execute(
            'INSERT INTO exams (title, description, duration, created_by) VALUES (?,?,?,?)',
            (title, description, duration, session['user_id'])
        )
        db.commit()
        flash('Exam created!', 'success')
        return redirect(url_for('manage_questions', exam_id=cursor.lastrowid))
    return render_template('create_exam.html')

@app.route('/exams/<int:exam_id>/questions', methods=['GET', 'POST'])
@login_required
@role_required('teacher', 'admin')
def manage_questions(exam_id):
    db = get_db()
    exam = db.execute('SELECT * FROM exams WHERE id=?', (exam_id,)).fetchone()
    if request.method == 'POST':
        q_text  = request.form['question']
        opt_a   = request.form['opt_a']
        opt_b   = request.form['opt_b']
        opt_c   = request.form['opt_c']
        opt_d   = request.form['opt_d']
        correct = request.form['correct']
        marks   = int(request.form.get('marks', 1))
        db.execute(
            'INSERT INTO questions (exam_id, question, opt_a, opt_b, opt_c, opt_d, correct_answer, marks) '
            'VALUES (?,?,?,?,?,?,?,?)',
            (exam_id, q_text, opt_a, opt_b, opt_c, opt_d, correct, marks)
        )
        db.commit()
        flash('Question added!', 'success')
    questions = db.execute('SELECT * FROM questions WHERE exam_id=?', (exam_id,)).fetchall()
    return render_template('manage_questions.html', exam=exam, questions=questions)

@app.route('/exams/<int:exam_id>/toggle')
@login_required
@role_required('teacher', 'admin')
def toggle_exam(exam_id):
    db = get_db()
    exam = db.execute('SELECT is_active FROM exams WHERE id=?', (exam_id,)).fetchone()
    db.execute('UPDATE exams SET is_active=? WHERE id=?', (0 if exam['is_active'] else 1, exam_id))
    db.commit()
    flash('Exam status updated.', 'success')
    return redirect(url_for('dashboard'))

@app.route('/exams/<int:exam_id>/delete')
@login_required
@role_required('teacher', 'admin')
def delete_exam(exam_id):
    db = get_db()
    # Delete all child records before the exam row itself
    db.execute('DELETE FROM questions WHERE exam_id=?',       (exam_id,))
    db.execute('DELETE FROM exam_feedback WHERE exam_id=?',   (exam_id,))
    db.execute('DELETE FROM proctoring_logs WHERE exam_id=?', (exam_id,))
    db.execute('DELETE FROM exam_attempts WHERE exam_id=?',   (exam_id,))
    db.execute('DELETE FROM exams WHERE id=?',                (exam_id,))
    db.commit()
    flash('Exam deleted.', 'success')
    return redirect(url_for('dashboard'))

@app.route('/exams/<int:exam_id>/results')
@login_required
@role_required('teacher', 'admin')
def exam_results(exam_id):
    db = get_db()
    exam = db.execute('SELECT * FROM exams WHERE id=?', (exam_id,)).fetchone()
    results = db.execute(
        '''SELECT a.*, u.username, u.email FROM exam_attempts a
           JOIN users u ON a.student_id=u.id
           WHERE a.exam_id=? ORDER BY a.score DESC''', (exam_id,)
    ).fetchall()
    violations = db.execute(
        '''SELECT p.*, u.username FROM proctoring_logs p
           JOIN users u ON p.student_id=u.id
           WHERE p.exam_id=? ORDER BY p.timestamp DESC''', (exam_id,)
    ).fetchall()
    feedbacks = db.execute(
        '''SELECT f.*, u.username FROM exam_feedback f
           JOIN users u ON f.student_id=u.id
           WHERE f.exam_id=? ORDER BY f.submitted_at DESC''', (exam_id,)
    ).fetchall()
    return render_template('exam_results.html', exam=exam, results=results,
                           violations=violations, feedbacks=feedbacks)

# --- EXAM TAKING (Student) ----------------------------------------------------

@app.route('/exam/<int:exam_id>/start')
@login_required
@role_required('student')
def start_exam(exam_id):
    db = get_db()
    attempted = db.execute(
        'SELECT * FROM exam_attempts WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    if attempted:
        flash('You have already attempted this exam.', 'warning')
        return redirect(url_for('dashboard'))
    exam = db.execute('SELECT * FROM exams WHERE id=? AND is_active=1', (exam_id,)).fetchone()
    if not exam:
        flash('Exam not available.', 'danger')
        return redirect(url_for('dashboard'))
    return render_template('exam_intro.html', exam=exam)

@app.route('/exam/<int:exam_id>/take')
@login_required
@role_required('student')
def take_exam(exam_id):
    db = get_db()
    # Block re-entry if already submitted (back-button guard)
    attempted = db.execute(
        'SELECT id FROM exam_attempts WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    if attempted:
        flash('You have already submitted this exam.', 'warning')
        return redirect(url_for('exam_result', exam_id=exam_id))
    exam = db.execute('SELECT * FROM exams WHERE id=? AND is_active=1', (exam_id,)).fetchone()
    questions = db.execute('SELECT * FROM questions WHERE exam_id=?', (exam_id,)).fetchall()
    if not exam or not questions:
        flash('Exam not available.', 'danger')
        return redirect(url_for('dashboard'))
    return render_template('take_exam.html', exam=exam, questions=questions)

@app.route('/exam/<int:exam_id>/submit', methods=['POST'])
@login_required
@role_required('student')
def submit_exam(exam_id):
    db = get_db()

    # Guard against double submission (back-button / double-click)
    already = db.execute(
        'SELECT id FROM exam_attempts WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    if already:
        return redirect(url_for('exam_result', exam_id=exam_id))

    questions  = db.execute('SELECT * FROM questions WHERE exam_id=?', (exam_id,)).fetchall()
    total      = sum(q['marks'] for q in questions)
    score      = 0
    answers    = {}
    for q in questions:
        selected = request.form.get(f'q_{q["id"]}')
        answers[q['id']] = selected
        if selected == q['correct_answer']:
            score += q['marks']

    percentage = round((score / total) * 100, 2) if total > 0 else 0
    terminated = request.form.get('terminated', '0')

    db.execute(
        'INSERT INTO exam_attempts '
        '(exam_id, student_id, score, total_marks, percentage, answers, terminated) '
        'VALUES (?,?,?,?,?,?,?)',
        (exam_id, session['user_id'], score, total, percentage, json.dumps(answers), terminated)
    )
    db.commit()
    return redirect(url_for('exam_result', exam_id=exam_id))

@app.route('/exam/<int:exam_id>/result')
@login_required
@role_required('student')
def exam_result(exam_id):
    db = get_db()
    attempt = db.execute(
        'SELECT * FROM exam_attempts WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    if not attempt:
        flash('No result found. Please complete the exam first.', 'warning')
        return redirect(url_for('dashboard'))
    exam = db.execute('SELECT * FROM exams WHERE id=?', (exam_id,)).fetchone()
    existing_feedback = db.execute(
        'SELECT * FROM exam_feedback WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    return render_template('exam_result.html', attempt=attempt, exam=exam,
                           existing_feedback=existing_feedback)

# --- FEEDBACK ROUTES ----------------------------------------------------------

@app.route('/exam/<int:exam_id>/feedback', methods=['POST'])
@login_required
@role_required('student')
def submit_feedback(exam_id):
    comment = request.form.get('comment', '').strip()
    rating  = request.form.get('rating', '').strip()

    if not comment:
        flash('Please write a comment before submitting feedback.', 'warning')
        return redirect(url_for('exam_result', exam_id=exam_id))

    db = get_db()
    attempt = db.execute(
        'SELECT * FROM exam_attempts WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    if not attempt:
        flash('You must complete the exam before giving feedback.', 'danger')
        return redirect(url_for('dashboard'))

    existing = db.execute(
        'SELECT id FROM exam_feedback WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()
    if existing:
        flash('You have already submitted feedback for this exam.', 'info')
        return redirect(url_for('exam_result', exam_id=exam_id))

    db.execute(
        'INSERT INTO exam_feedback (exam_id, student_id, comment, rating) VALUES (?,?,?,?)',
        (exam_id, session['user_id'], comment, rating if rating else None)
    )
    db.commit()
    flash('Thank you for your feedback!', 'success')
    return redirect(url_for('exam_result', exam_id=exam_id))

@app.route('/admin/feedback')
@login_required
@role_required('admin')
def all_feedback():
    db = get_db()
    feedbacks = db.execute(
        '''SELECT f.*, u.username, e.title as exam_title
           FROM exam_feedback f
           JOIN users u ON f.student_id=u.id
           JOIN exams e ON f.exam_id=e.id
           ORDER BY f.submitted_at DESC'''
    ).fetchall()
    return render_template('admin_feedback.html', feedbacks=feedbacks)

@app.route('/admin/feedback/<int:feedback_id>/delete')
@login_required
@role_required('admin')
def delete_feedback(feedback_id):
    db = get_db()
    db.execute('DELETE FROM exam_feedback WHERE id=?', (feedback_id,))
    db.commit()
    flash('Feedback removed.', 'success')
    return redirect(url_for('all_feedback'))

# --- PROCTORING API -----------------------------------------------------------

@app.route('/api/log_violation', methods=['POST'])
@login_required
def log_violation():
    data = request.get_json(silent=True)

    # Input validation
    if not data:
        return jsonify({'error': 'Invalid JSON'}), 400

    exam_id        = data.get('exam_id')
    violation_type = data.get('type', '')
    details        = data.get('details', '')

    if not exam_id or not isinstance(exam_id, int):
        return jsonify({'error': 'Missing or invalid exam_id'}), 400

    if violation_type not in VALID_VIOLATION_TYPES:
        return jsonify({'error': f'Unknown violation type: {violation_type}'}), 400

    db = get_db()

    # Confirm exam exists and is active
    exam_row = db.execute(
        'SELECT id FROM exams WHERE id=? AND is_active=1', (exam_id,)
    ).fetchone()
    if not exam_row:
        return jsonify({'error': 'Exam not found or inactive'}), 404

    db.execute(
        'INSERT INTO proctoring_logs (exam_id, student_id, violation_type, details) '
        'VALUES (?,?,?,?)',
        (exam_id, session['user_id'], violation_type, details)
    )
    db.commit()

    # Server-side authoritative warning count
    warning_count = db.execute(
        'SELECT COUNT(*) as cnt FROM proctoring_logs WHERE exam_id=? AND student_id=?',
        (exam_id, session['user_id'])
    ).fetchone()['cnt']

    # Tell the client whether the server also considers the exam terminated
    should_terminate = warning_count >= MAX_WARNINGS

    return jsonify({
        'warnings':  warning_count,
        'terminate': should_terminate,   # proctor.js trusts this flag
        'max':       MAX_WARNINGS
    })

@app.route('/api/violations/<int:exam_id>')
@login_required
@role_required('teacher', 'admin')
def get_violations(exam_id):
    db = get_db()
    logs = db.execute(
        '''SELECT p.*, u.username FROM proctoring_logs p
           JOIN users u ON p.student_id=u.id WHERE p.exam_id=?
           ORDER BY p.timestamp DESC''', (exam_id,)
    ).fetchall()
    return jsonify([dict(l) for l in logs])

# --- ADMIN ROUTES -------------------------------------------------------------

@app.route('/admin/users')
@login_required
@role_required('admin')
def manage_users():
    db = get_db()
    users = db.execute('SELECT * FROM users ORDER BY role').fetchall()
    return render_template('manage_users.html', users=users)

@app.route('/admin/users/<int:user_id>/delete')
@login_required
@role_required('admin')
def delete_user(user_id):
    if user_id == session['user_id']:
        flash('Cannot delete yourself.', 'danger')
        return redirect(url_for('manage_users'))
    db = get_db()
    db.execute('DELETE FROM users WHERE id=?', (user_id,))
    db.commit()
    flash('User deleted.', 'success')
    return redirect(url_for('manage_users'))

@app.route('/admin/users/<int:user_id>/toggle')
@login_required
@role_required('admin')
def toggle_user(user_id):
    db = get_db()
    user = db.execute('SELECT is_active FROM users WHERE id=?', (user_id,)).fetchone()
    db.execute('UPDATE users SET is_active=? WHERE id=?', (0 if user['is_active'] else 1, user_id))
    db.commit()
    flash('User status updated.', 'success')
    return redirect(url_for('manage_users'))

# REPLACE WITH — Admin-only add user route:
@app.route('/admin/users/add', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def add_user():
    if request.method == 'POST':
        username = request.form['username']
        email    = request.form['email']
        password = generate_password_hash(request.form['password'])
        role     = request.form.get('role', 'student')
        db = get_db()
        try:
            db.execute('INSERT INTO users (username, email, password, role) VALUES (?,?,?,?)',
                       (username, email, password, role))
            db.commit()
            flash('User added successfully!', 'success')
            return redirect(url_for('manage_users'))
        except sqlite3.IntegrityError:
            flash('Email already exists.', 'danger')
    return render_template('add_user.html')

# ADD — Admin update any user's profile:
@app.route('/admin/users/<int:user_id>/edit', methods=['GET', 'POST'])
@login_required
@role_required('admin')
def edit_user(user_id):
    db = get_db()
    user = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
    if not user:
        flash('User not found.', 'danger')
        return redirect(url_for('manage_users'))
    if request.method == 'POST':
        username = request.form['username']
        email    = request.form['email']
        role     = request.form.get('role', user['role'])
        new_pass = request.form.get('password', '').strip()
        try:
            if new_pass:
                db.execute('UPDATE users SET username=?, email=?, role=?, password=? WHERE id=?',
                           (username, email, role, generate_password_hash(new_pass), user_id))
            else:
                db.execute('UPDATE users SET username=?, email=?, role=? WHERE id=?',
                           (username, email, role, user_id))
            db.commit()
            flash('User updated successfully!', 'success')
            return redirect(url_for('manage_users'))
        except sqlite3.IntegrityError:
            flash('Email already exists.', 'danger')
    return render_template('edit_user.html', user=user)



if __name__ == '__main__':
    os.makedirs('database', exist_ok=True)
    if not os.path.exists(DB_PATH):
        init_db()
    ensure_tables()   # always runs — idempotent, creates missing tables/indexes
    app.run(debug=True)