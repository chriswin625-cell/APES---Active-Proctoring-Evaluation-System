# APES – Active Proctoring & Evaluation System

A full-stack web-based online examination platform with real-time proctoring.

## Tech Stack
- **Backend:** Python 3, Flask
- **Database:** SQLite
- **Frontend:** HTML5, CSS3, Bootstrap 5, JavaScript (WebRTC)
- **Proctoring:** Browser-based camera/mic via MediaDevices API

## Project Structure
```
apes/
├── app.py                  # Main Flask application
├── init_db.py              # Database initialization script
├── requirements.txt
├── database/
│   └── schema.sql
├── static/
│   ├── css/style.css
│   └── js/proctor.js       # Proctoring engine
└── templates/
    ├── base.html
    ├── login.html
    ├── register.html
    ├── admin_dashboard.html
    ├── teacher_dashboard.html
    ├── student_dashboard.html
    ├── create_exam.html
    ├── manage_questions.html
    ├── exam_intro.html
    ├── take_exam.html
    ├── exam_result.html
    ├── exam_results.html
    └── manage_users.html
```

## Setup & Run

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Initialize the database
```bash
python init_db.py
```

### 3. Run the app
```bash
python app.py
```

### 4. Open in browser
```
http://127.0.0.1:5000
```

## Default Login Accounts

| Role    | Email              | Password    |
|---------|--------------------|-------------|
| Admin   | admin@apes.com     | admin123    |
| Teacher | teacher@apes.com   | teacher123  |
| Student | student@apes.com   | student123  |

## Features

### 👨‍💼 Admin
- View all users, exams, and proctoring violations
- Suspend/activate user accounts
- Delete users and exams

### 👩‍🏫 Teacher
- Create and manage exams
- Add MCQ questions with marks
- Activate/deactivate exams
- View per-exam results and violation logs

### 👨‍🎓 Student
- Browse available exams
- Take exams with live proctoring
- View results after submission

## Active Proctoring Engine (proctor.js)

### 10-Second Rule
- **Face absence:** If the student leaves camera frame for >10 seconds → Warning
- **Background noise:** If mic detects sustained noise >10 seconds → Warning

### Instant Violations
- **Tab switch:** Warning issued immediately
- **Window blur:** Warning issued immediately

### Warning System
- 3 warnings → Exam is auto-terminated
- All violations logged to database with timestamps

### Controls
- Copy/paste disabled (`Ctrl+C`, `Ctrl+V`, `Ctrl+A`, `Ctrl+U`)
- Right-click context menu disabled
- Live camera feed visible in bottom-right corner
