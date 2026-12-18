 about the import csv
import io
import math
import os
import re
import secrets
import sqlite3
from datetime import date, datetime, timedelta
from functools import wraps
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit

from flask import (
    Flask, abort, flash, redirect, render_template, request, send_file,
    session, url_for,
)
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
os.makedirs(app.instance_path, exist_ok=True)


def load_secret_key():
    configured_key = os.environ.get("SECRET_KEY")
    if configured_key:
        return configured_key
    secret_path = os.path.join(app.instance_path, ".flask_secret")
    try:
        with open(secret_path, "x", encoding="utf-8") as secret_file:
            secret_file.write(secrets.token_urlsafe(48))
    except FileExistsError:
        pass
    with open(secret_path, "r", encoding="utf-8") as secret_file:
        return secret_file.read().strip()


app.config["SECRET_KEY"] = load_secret_key()
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)
app.config["WTF_CSRF_TIME_LIMIT"] = 3600
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024
app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
    "DATABASE_URL", "sqlite:///" + os.path.join(app.instance_path, "academic_analytics.db")
)
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
csrf = CSRFProtect(app)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="admin")
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    usn = db.Column(db.String(30), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(160), unique=True, nullable=True)
    phone = db.Column(db.String(30), default="")
    department = db.Column(db.String(100), nullable=False, default="Computer Science")
    semester = db.Column(db.Integer, nullable=False, default=1)
    section = db.Column(db.String(10), nullable=False, default="A")
    dob = db.Column(db.Date)
    password_hash = db.Column(db.String(255), nullable=False)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    marks = db.relationship("Mark", backref="student", cascade="all, delete-orphan")
    attendance_records = db.relationship("Attendance", backref="student", cascade="all, delete-orphan")

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)


class Subject(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    semester = db.Column(db.Integer, nullable=False)
    credits = db.Column(db.Integer, nullable=False, default=3)
    department = db.Column(db.String(100), nullable=False, default="Computer Science")
    active = db.Column(db.Boolean, nullable=False, default=True)
    internal_max = db.Column(db.Float, nullable=False, default=30)
    assignment_max = db.Column(db.Float, nullable=False, default=20)
    exam_max = db.Column(db.Float, nullable=False, default=50)
    pass_mark = db.Column(db.Float, nullable=False, default=40)
    marks = db.relationship("Mark", back_populates="subject", cascade="all, delete-orphan")
    attendance_records = db.relationship("Attendance", back_populates="subject", cascade="all, delete-orphan")


class Mark(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    __table_args__ = (
        db.UniqueConstraint("student_id", "subject_id", name="uq_mark_student_subject"),
    )
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subject.id"), nullable=False)
    internal = db.Column(db.Float, nullable=False, default=0)
    assignment = db.Column(db.Float, nullable=False, default=0)
    exam = db.Column(db.Float, nullable=False, default=0)
    study_hours = db.Column(db.Float, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    subject = db.relationship("Subject", back_populates="marks")

    @property
    def total(self):
        return self.internal + self.assignment + self.exam

    @property
    def percentage(self):
        maximum = self.subject.internal_max + self.subject.assignment_max + self.subject.exam_max
        return min(100, max(0, self.total * 100 / maximum)) if maximum > 0 else 0


class Attendance(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    __table_args__ = (
        db.UniqueConstraint("student_id", "subject_id", name="uq_attendance_student_subject"),
    )
    student_id = db.Column(db.Integer, db.ForeignKey("student.id"), nullable=False)
    subject_id = db.Column(db.Integer, db.ForeignKey("subject.id"), nullable=False)
    present = db.Column(db.Integer, nullable=False, default=0)
    total_classes = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    subject = db.relationship("Subject", back_populates="attendance_records")

    @property
    def percentage(self):
        return round(self.present * 100 / self.total_classes, 1) if self.total_classes else 0


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    body = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(40), nullable=False, default="Announcement")
    target_usn = db.Column(db.String(30))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    created_by = db.Column(db.String(80), nullable=False)


class AcademicEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(180), nullable=False)
    event_date = db.Column(db.Date, nullable=False)
    category = db.Column(db.String(40), nullable=False, default="Examination")
    details = db.Column(db.String(500), default="")


class AdminActivity(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor = db.Column(db.String(80), nullable=False)
    action = db.Column(db.String(240), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class ImportHistory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    data_type = db.Column(db.String(32), nullable=False)
    source_filename = db.Column(db.String(255), nullable=False)
    created_count = db.Column(db.Integer, nullable=False, default=0)
    updated_count = db.Column(db.Integer, nullable=False, default=0)
    skipped_count = db.Column(db.Integer, nullable=False, default=0)
    error_summary = db.Column(db.Text, nullable=False, default="")
    actor = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


def record_activity(message):
    db.session.add(AdminActivity(actor=session.get("username", "system"), action=message))


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def student_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        student = db.session.get(Student, session.get("student_id")) if session.get("student_id") else None
        if not student or not student.active:
            session.clear()
            return redirect(url_for("login"))
        return view(student, *args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        user = db.session.get(User, session["user_id"])
        if not user or not user.active or user.role != "admin":
            session.clear()
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def form_int(key, default=None, minimum=None, maximum=None):
    try:
        value = int(request.form.get(key, default))
        if minimum is not None and value < minimum:
            raise ValueError()
        if maximum is not None and value > maximum:
            raise ValueError()
        return value
    except (TypeError, ValueError):
        raise ValueError("Please enter a valid " + key.replace("_", " ") + ".")


def form_float(key, default=0, minimum=0, maximum=None):
    try:
        value = float(request.form.get(key, default))
        if not math.isfinite(value) or value < minimum or (maximum is not None and value > maximum):
            raise ValueError()
        return value
    except (TypeError, ValueError):
        raise ValueError("Please enter a valid " + key.replace("_", " ") + ".")


def student_average(student):
    marks = [mark for mark in student.marks if mark.subject.active]
    return round(sum(m.percentage for m in marks) / len(marks), 1) if marks else None


def student_attendance_average(student):
    rows = [
        row for row in student.attendance_records
        if row.total_classes > 0 and row.subject.active
    ]
    classes = sum(row.total_classes for row in rows)
    return round(sum(row.present for row in rows) * 100 / classes, 1) if classes else None


def student_needs_support(student):
    has_failing_mark = any(
        mark.percentage < mark.subject.pass_mark
        for mark in student.marks if mark.subject.active
    )
    attendance = student_attendance_average(student)
    return has_failing_mark or (attendance is not None and attendance < 75)


def attendance_average():
    rows = Attendance.query.join(Student).join(Subject).filter(
        Student.active.is_(True), Subject.active.is_(True)
    ).all()
    total = sum(row.total_classes for row in rows)
    return round(sum(row.present for row in rows) * 100 / total, 1) if total else None


def chart_data():
    students = Student.query.filter_by(active=True).order_by(Student.name).all()
    subjects = Subject.query.filter_by(active=True).order_by(Subject.semester, Subject.name).all()
    subject_labels = []
    subject_values = []
    for subject in subjects:
        rows = Mark.query.join(Student).filter(
            Mark.subject_id == subject.id, Student.active.is_(True)
        ).all()
        if rows:
            subject_labels.append(subject.code)
            subject_values.append(round(sum(m.percentage for m in rows) / len(rows), 1))
    distributions = {"Excellent": 0, "Good": 0, "Needs focus": 0, "No marks": 0}
    for student in students:
        avg = student_average(student)
        if avg is None:
            distributions["No marks"] += 1
        else:
            distributions["Excellent" if avg >= 75 else "Good" if avg >= 50 else "Needs focus"] += 1
    evaluated_marks = Mark.query.join(Student).join(Subject).filter(
        Student.active.is_(True), Subject.active.is_(True)
    ).all()
    result_counts = {
        "Pass": sum(
            mark.percentage >= mark.subject.pass_mark for mark in evaluated_marks
        ),
        "Improvement required": sum(
            mark.percentage < mark.subject.pass_mark for mark in evaluated_marks
        ),
    }
    semester_labels = []
    semester_values = []
    for semester in sorted({subject.semester for subject in subjects}):
        rows = Mark.query.join(Subject).join(Student).filter(
            Subject.semester == semester, Subject.active.is_(True),
            Student.active.is_(True),
        ).all()
        if rows:
            semester_labels.append("Sem " + str(semester))
            semester_values.append(round(sum(m.percentage for m in rows) / len(rows), 1))
    line_students = sorted(
        [(s.name + " (" + s.usn + ")", student_average(s)) for s in students if student_average(s) is not None],
        key=lambda entry: entry[1], reverse=True
    )[:8]
    attendance_by_subject = []
    attendance_labels = []
    active_attendance = Attendance.query.join(Student).join(Subject).filter(
        Student.active.is_(True), Subject.active.is_(True)
    ).all()
    attendance_summary = {
        "Classes attended": sum(row.present for row in active_attendance),
        "Classes missed": sum(
            row.total_classes - row.present for row in active_attendance
        ),
    }
    for subject in subjects:
        rows = Attendance.query.join(Student).filter(
            Attendance.subject_id == subject.id, Student.active.is_(True)
        ).all()
        total = sum(a.total_classes for a in rows)
        if total:
            attendance_labels.append(subject.code)
            attendance_by_subject.append(round(sum(a.present for a in rows) * 100 / total, 1))
    return {
        "subject_labels": subject_labels, "subject_values": subject_values,
        "distribution_labels": list(distributions), "distribution_values": list(distributions.values()),
        "semester_labels": semester_labels, "semester_values": semester_values,
        "line_labels": [item[0] for item in line_students],
        "line_values": [item[1] for item in line_students],
        "attendance_labels": attendance_labels, "attendance_values": attendance_by_subject,
        "result_labels": list(result_counts),
        "result_values": list(result_counts.values()),
        "attendance_summary_labels": list(attendance_summary),
        "attendance_summary_values": list(attendance_summary.values()),
    }


@app.context_processor
def shared_context():
    return {
        "now": datetime.now,
        "nav_items": [
            ("dashboard", "Dashboard", "⌂"),
            ("students", "Student Management", "♙"),
            ("subjects", "Subject Management", "▤"),
            ("marks", "Marks Management", "▧"),
            ("attendance", "Attendance Management", "◷"),
            ("predictions", "Performance Prediction", "✧"),
            ("analytics", "Academic Analytics", "▥"),
            ("reports", "Student Reports", "▧"),
            ("notifications", "Notifications", "◉"),
            ("users", "User Management", "♧"),
            ("calendar", "Academic Calendar", "▦"),
            ("settings", "Settings", "⚙"),
        ],
        "current_user": db.session.get(User, session["user_id"]) if session.get("user_id") else None,
    }


@app.route("/")
@admin_required
def dashboard():
    students = Student.query.order_by(Student.created_at.desc()).all()
    subjects = Subject.query.filter_by(active=True).all()
    active_students = [student for student in students if student.active]
    averages = [student_average(s) for s in active_students]
    known_averages = [value for value in averages if value is not None]
    overall = round(sum(known_averages) / len(known_averages), 1) if known_averages else None
    active_marks = Mark.query.join(Student).join(Subject).filter(
        Student.active.is_(True), Subject.active.is_(True)
    ).all()
    performance = (
        round(
            sum(mark.percentage >= mark.subject.pass_mark for mark in active_marks)
            * 100 / len(active_marks), 1
        ) if active_marks else None
    )
    support_count = sum(
        1 for student in active_students if student_needs_support(student)
    )
    return render_template(
        "dashboard.html", title="Dashboard", students=students[:6],
        subjects=subjects, total_students=Student.query.count(),
        total_subjects=len(subjects), attendance_avg=attendance_average(),
        average_marks=overall, support_count=support_count,
        performance=performance, charts=chart_data(),
        activities=AdminActivity.query.order_by(AdminActivity.created_at.desc()).limit(6).all(),
        events=AcademicEvent.query.filter(AcademicEvent.event_date >= date.today())
        .order_by(AcademicEvent.event_date).limit(5).all(),
        notifications=Notification.query.order_by(Notification.created_at.desc()).limit(4).all(),
        last_csv_update=ImportHistory.query.filter(
            ImportHistory.data_type != "weekly_backup"
        ).order_by(ImportHistory.created_at.desc()).first(),
    )


@app.route("/login", methods=["GET", "POST"])
def login():
    return login_for_role()


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    return login_for_role("admin")


@app.route("/student/login", methods=["GET", "POST"])
def student_login():
    return login_for_role("student")


@app.route("/student/register", methods=["GET", "POST"])
def student_register():
    if session.get("student_id"):
        return redirect(url_for("student_portal"))

    form_data = {"name": "", "usn": ""}
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        usn = (
            request.form.get("usn", "")
            or request.form.get("student_id", "")
        ).strip().upper()
        password = request.form.get("password", "")
        form_data.update(name=name, usn=usn)

        try:
            if not name or len(name) > 120:
                raise ValueError("Enter a student name of 1 to 120 characters.")
            if not usn or len(usn) > 30:
                raise ValueError("Enter a USN / Student ID of 1 to 30 characters.")
            if len(password) < 8:
                raise ValueError("Password must be at least 8 characters.")
            if Student.query.filter_by(usn=usn).first():
                raise ValueError("That USN / Student ID is already registered.")

            student = Student(usn=usn, name=name, active=True)
            student.set_password(password)
            db.session.add(student)
            db.session.commit()
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        except IntegrityError:
            db.session.rollback()
            flash("That USN / Student ID is already registered.", "danger")
        else:
            flash("Registration complete. Sign in with your USN and password.", "success")
            return redirect(url_for("student_login"))

    return render_template(
        "student_register.html", title="Student registration",
        login_role="student", form_data=form_data,
    )


def login_for_role(required_role=None):
    if session.get("user_id") and required_role != "student":
        return redirect(url_for("dashboard"))
    if session.get("student_id") and required_role != "admin":
        return redirect(url_for("student_portal"))
    if request.method == "POST":
        login_role = required_role or request.form.get("login_role", "")
        username = request.form.get("username", "")
        if login_role == "student":
            username = (
                request.form.get("usn", "")
                or request.form.get("student_id", "")
                or username
            )
        username = username.strip()
        password = request.form.get("password", "")
        user = User.query.filter_by(username=username).first()
        if (
            login_role in ("", "admin")
            and user and user.active and user.role == "admin"
            and user.check_password(password)
        ):
            session.clear()
            session["user_id"] = user.id
            session["username"] = user.username
            session.permanent = True
            next_url = request.args.get("next", "")
            if next_url.startswith("/") and not next_url.startswith("//") and "\\" not in next_url and not urlsplit(next_url).netloc:
                return redirect(next_url)
            return redirect(url_for("dashboard"))
        student = Student.query.filter_by(usn=username.upper()).first()
        if (
            login_role in ("", "student")
            and student and student.active
            and check_password_hash(student.password_hash, password)
        ):
            session.clear()
            session["student_id"] = student.id
            session.permanent = True
            return redirect(url_for("student_portal"))
        flash("The username or password is incorrect, or this account is inactive.", "danger")
    role_title = {
        "admin": "Administrator sign in",
        "student": "Student sign in",
        None: "Sign in",
    }.get(required_role, "Sign in")
    return render_template(
        "login.html", title=role_title, login_role=required_role
    )


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/student")
@student_required
def student_portal(student):
    notices = Notification.query.filter(
        db.or_(Notification.target_usn.is_(None), Notification.target_usn == student.usn)
    ).order_by(Notification.created_at.desc()).all()
    marks = Mark.query.filter_by(student_id=student.id).join(Subject).order_by(Subject.semester, Subject.name).all()
    attendance = Attendance.query.filter_by(student_id=student.id).join(Subject).order_by(Subject.semester, Subject.name).all()
    average = student_average(student)
    attendance_average_value = student_attendance_average(student)
    semester_averages = []
    for semester in sorted({mark.subject.semester for mark in marks}):
        semester_marks = [mark for mark in marks if mark.subject.semester == semester]
        semester_averages.append({
            "semester": semester,
            "average": round(sum(mark.percentage for mark in semester_marks) / len(semester_marks), 1),
        })
    model, _, model_error = train_prediction_model(exclude_student_id=student.id)
    student_prediction = None
    if model is not None:
        current_semester_marks = [
            mark for mark in marks
            if mark.subject.active and mark.subject.semester == student.semester
        ]
        predictions_for_subjects = []
        for mark in current_semester_marks:
            features = prediction_features(mark)
            if features is not None:
                predictions_for_subjects.append(
                    min(100, max(0, float(model.predict([features])[0])))
                )
        if predictions_for_subjects:
            predicted_average = round(
                sum(predictions_for_subjects) / len(predictions_for_subjects), 1
            )
            previous_marks = [
                mark for mark in marks
                if mark.subject.active and mark.subject.semester < student.semester
            ]
            previous_average = (
                sum(mark.percentage for mark in previous_marks) / len(previous_marks)
                if previous_marks else None
            )
            student_prediction = {
                "score": predicted_average,
                "category": performance_category(predicted_average),
                "trend": (
                    "Not available" if previous_average is None
                    else "Improving" if predicted_average - previous_average > 2
                    else "Declining" if predicted_average - previous_average < -2
                    else "Stable"
                ),
                "recommendations": recommendations(
                    predicted_average, attendance_average_value or 0
                ),
            }
    student_subjects = Subject.query.filter(
        Subject.active.is_(True),
        Subject.semester == student.semester,
        db.func.lower(Subject.department) == student.department.casefold(),
    ).order_by(Subject.name).all()
    if not student_subjects:
        student_subjects = list({
            subject.id: subject
            for subject in (
                [mark.subject for mark in marks]
                + [record.subject for record in attendance]
            )
            if subject.semester == student.semester
        }.values())
        student_subjects.sort(key=lambda subject: subject.name.casefold())
    current_semester_marks = [
        mark for mark in marks
        if mark.subject.active and mark.subject.semester == student.semester
    ]
    current_semester_average = (
        round(
            sum(mark.percentage for mark in current_semester_marks)
            / len(current_semester_marks),
            1,
        )
        if current_semester_marks else None
    )
    student_charts = {
        "subject_labels": [
            "Sem {} · {}".format(mark.subject.semester, mark.subject.code)
            for mark in marks
        ],
        "subject_values": [round(mark.percentage, 1) for mark in marks],
        "attendance_labels": [
            "Sem {} · {}".format(row.subject.semester, row.subject.code)
            for row in attendance
        ],
        "attendance_values": [row.percentage for row in attendance],
        "result_labels": ["Overall marks", "Remaining to 100"],
        "result_values": (
            [average, max(0, 100 - average)] if average is not None else []
        ),
        "attendance_summary_labels": ["Classes attended", "Classes missed"],
        "attendance_summary_values": (
            [
                sum(row.present for row in attendance),
                sum(row.total_classes - row.present for row in attendance),
            ]
            if sum(row.total_classes for row in attendance) else []
        ),
        "prediction_labels": [
            "Current-semester actual", "Current-semester predicted",
        ],
        "prediction_values": (
            [current_semester_average, student_prediction["score"]]
            if current_semester_average is not None and student_prediction else []
        ),
    }
    return render_template(
        "student_portal.html", student=student, notices=notices, marks=marks,
        attendance=attendance, average=average,
        attendance_average=attendance_average_value,
        semester_averages=semester_averages,
        prediction=student_prediction, prediction_error=model_error,
        subjects=student_subjects, student_charts=student_charts,
    )


@app.route("/students", methods=["GET", "POST"])
@admin_required
def students():
    editing = db.session.get(Student, request.args.get("edit", type=int)) if request.args.get("edit") else None
    if request.method == "POST":
        student_id = request.form.get("student_id", type=int)
        student = db.session.get(Student, student_id) if student_id else Student()
        try:
            usn = request.form.get("usn", "").strip().upper()
            name = request.form.get("name", "").strip()
            if not usn or not name:
                raise ValueError("USN and full name are required.")
            if Student.query.filter(Student.usn == usn, Student.id != (student.id or 0)).first():
                raise ValueError("That USN is already registered.")
            student.usn, student.name = usn, name
            student.phone = request.form.get("phone", "").strip()
            student.department = request.form.get("department", "").strip()
            student.semester = form_int("semester", minimum=1, maximum=8)
            student.section = request.form.get("section", "A").strip().upper()[:10]
            dob_value = request.form.get("dob", "").strip()
            student.dob = datetime.strptime(dob_value, "%Y-%m-%d").date() if dob_value else None
            student.active = request.form.get("active") == "on"
            password = request.form.get("password", "")
            if not student.id and len(password) < 8:
                raise ValueError("New student passwords must be at least 8 characters.")
            if password:
                if len(password) < 8:
                    raise ValueError("Passwords must be at least 8 characters.")
                student.set_password(password)
            if not student.id:
                db.session.add(student)
            record_activity(("Updated" if student.id else "Added") + " student " + usn)
            db.session.commit()
            flash("Student record saved.", "success")
            return redirect(url_for("students"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
            editing = db.session.get(Student, student_id) if student_id else None
    query = Student.query
    search = request.args.get("q", "").strip()
    semester = request.args.get("semester", type=int)
    branch = request.args.get("branch", "").strip()
    section = request.args.get("section", "").strip()
    if search:
        query = query.filter(db.or_(Student.name.ilike("%" + search + "%"), Student.usn.ilike("%" + search + "%")))
    if semester:
        query = query.filter_by(semester=semester)
    if branch:
        query = query.filter_by(department=branch)
    if section:
        query = query.filter_by(section=section)
    rows = query.order_by(Student.created_at.desc()).all()
    return render_template(
        "students.html", title="Student Management", students=rows, editing=editing,
        search=search, selected_semester=semester, selected_branch=branch,
        selected_section=section,
        departments=[r[0] for r in db.session.query(Student.department).distinct().all() if r[0]],
        sections=[r[0] for r in db.session.query(Student.section).distinct().all() if r[0]],
    )


@app.route("/students/<int:student_id>/delete", methods=["POST"])
@admin_required
def delete_student(student_id):
    student = db.get_or_404(Student, student_id)
    record_activity("Deleted student " + student.usn)
    db.session.delete(student)
    db.session.commit()
    flash("Student and related academic records deleted.", "success")
    return redirect(url_for("students"))


@app.route("/students/<int:student_id>")
@admin_required
def student_profile(student_id):
    student = db.get_or_404(Student, student_id)
    return render_template(
        "student_profile.html", title=student.name, student=student,
        marks=Mark.query.filter_by(student_id=student.id).join(Subject).order_by(Subject.semester, Subject.name).all(),
        attendance=Attendance.query.filter_by(student_id=student.id).join(Subject).order_by(Subject.semester, Subject.name).all(),
        average=student_average(student),
    )


@app.route("/subjects", methods=["GET", "POST"])
@admin_required
def subjects():
    editing = db.session.get(Subject, request.args.get("edit", type=int)) if request.args.get("edit") else None
    if request.method == "POST":
        subject_id = request.form.get("subject_id", type=int)
        subject = db.session.get(Subject, subject_id) if subject_id else Subject()
        try:
            code = request.form.get("code", "").strip().upper()
            name = request.form.get("name", "").strip()
            if not code or not name:
                raise ValueError("Subject code and name are required.")
            if Subject.query.filter(Subject.code == code, Subject.id != (subject.id or 0)).first():
                raise ValueError("That subject code is already in use.")
            subject.code, subject.name = code, name
            subject.semester = form_int("semester", minimum=1, maximum=8)
            subject.credits = form_int("credits", minimum=1, maximum=10)
            subject.department = request.form.get("department", "").strip()
            if not subject.department:
                raise ValueError("Department is required.")
            subject.internal_max = form_float("internal_max", maximum=100)
            subject.assignment_max = form_float("assignment_max", maximum=100)
            subject.exam_max = form_float("exam_max", maximum=100)
            if subject.internal_max + subject.assignment_max + subject.exam_max <= 0:
                raise ValueError("The assessment scheme must have a positive total.")
            subject.pass_mark = form_float("pass_mark", maximum=100)
            subject.active = request.form.get("active") == "on"
            if not subject.id:
                db.session.add(subject)
            record_activity(("Updated" if subject.id else "Added") + " subject " + code)
            db.session.commit()
            flash("Subject saved.", "success")
            return redirect(url_for("subjects"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
            editing = db.session.get(Subject, subject_id) if subject_id else None
    query = Subject.query
    search = request.args.get("q", "").strip()
    semester = request.args.get("semester", type=int)
    department = request.args.get("department", "").strip()
    if search:
        query = query.filter(db.or_(
            Subject.code.ilike("%" + search + "%"),
            Subject.name.ilike("%" + search + "%"),
        ))
    if semester:
        query = query.filter_by(semester=semester)
    if department:
        query = query.filter_by(department=department)
    return render_template(
        "subjects.html", title="Subject Management",
        subjects=query.order_by(Subject.semester, Subject.name).all(),
        editing=editing, search=search, selected_semester=semester,
        selected_department=department,
        departments=[row[0] for row in db.session.query(Subject.department).distinct().all() if row[0]],
    )


@app.route("/subjects/<int:subject_id>/delete", methods=["POST"])
@admin_required
def delete_subject(subject_id):
    subject = db.get_or_404(Subject, subject_id)
    record_activity("Deleted subject " + subject.code)
    db.session.delete(subject)
    db.session.commit()
    flash("Subject and related records deleted.", "success")
    return redirect(url_for("subjects"))


@app.route("/marks", methods=["GET", "POST"])
@admin_required
def marks():
    editing = db.session.get(Mark, request.args.get("edit", type=int)) if request.args.get("edit") else None
    if request.method == "POST":
        try:
            student_id = form_int("student_id", minimum=1)
            subject_id = form_int("subject_id", minimum=1)
            student = db.get_or_404(Student, student_id)
            subject = db.get_or_404(Subject, subject_id)
            mark_id = request.form.get("mark_id", type=int)
            mark = db.session.get(Mark, mark_id) if mark_id else None
            mark = mark or Mark.query.filter_by(student_id=student.id, subject_id=subject.id).first()
            if mark and (mark.student_id != student.id or mark.subject_id != subject.id):
                raise ValueError("Choose the same student and subject as the marks record being edited.")
            mark = mark or Mark(student_id=student.id, subject_id=subject.id)
            mark.internal = form_float("internal", maximum=subject.internal_max)
            mark.assignment = form_float("assignment", maximum=subject.assignment_max)
            mark.exam = form_float("exam", maximum=subject.exam_max)
            mark.study_hours = form_float("study_hours", maximum=100)
            db.session.add(mark)
            record_activity("Saved marks for " + student.usn + " in " + subject.code)
            db.session.commit()
            flash("Marks saved. Total and percentage use this subject's assessment scheme.", "success")
            return redirect(url_for("marks"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    rows = Mark.query.join(Student).join(Subject).order_by(Mark.updated_at.desc()).all()
    subject_query = Subject.query.filter(Subject.active.is_(True))
    if editing:
        subject_query = Subject.query.filter(db.or_(
            Subject.active.is_(True), Subject.id == editing.subject_id
        ))
    return render_template(
        "marks.html", title="Marks Management", marks=rows, editing=editing,
        students=Student.query.order_by(Student.name).all(),
        subjects=subject_query.order_by(Subject.semester, Subject.name).all(),
    )


@app.route("/marks/<int:mark_id>/delete", methods=["POST"])
@admin_required
def delete_mark(mark_id):
    mark = db.get_or_404(Mark, mark_id)
    record_activity("Removed marks for " + mark.student.usn + " in " + mark.subject.code)
    db.session.delete(mark)
    db.session.commit()
    flash("Marks record removed.", "success")
    return redirect(url_for("marks"))


@app.route("/attendance", methods=["GET", "POST"])
@admin_required
def attendance():
    editing = db.session.get(Attendance, request.args.get("edit", type=int)) if request.args.get("edit") else None
    if request.method == "POST":
        try:
            student = db.get_or_404(Student, form_int("student_id", minimum=1))
            subject = db.get_or_404(Subject, form_int("subject_id", minimum=1))
            present = form_int("present", minimum=0)
            total = form_int("total_classes", minimum=1)
            if present > total:
                raise ValueError("Classes attended cannot exceed total classes.")
            record_id = request.form.get("attendance_id", type=int)
            record = db.session.get(Attendance, record_id) if record_id else None
            if record and (record.student_id != student.id or record.subject_id != subject.id):
                raise ValueError("Choose the same student and subject as the attendance record being edited.")
            record = record or Attendance.query.filter_by(student_id=student.id, subject_id=subject.id).first()
            if not record:
                record = Attendance(student_id=student.id, subject_id=subject.id)
            record.present, record.total_classes = present, total
            db.session.add(record)
            record_activity("Updated attendance for " + student.usn + " in " + subject.code)
            db.session.commit()
            flash("Attendance saved.", "success")
            return redirect(url_for("attendance"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    query = Attendance.query.join(Student).join(Subject)
    search = request.args.get("q", "").strip()
    selected_subject = request.args.get("subject_id", type=int)
    low_only = request.args.get("low_only") == "1"
    if search:
        query = query.filter(db.or_(
            Student.name.ilike("%" + search + "%"),
            Student.usn.ilike("%" + search + "%"),
        ))
    if selected_subject:
        query = query.filter(Attendance.subject_id == selected_subject)
    if low_only:
        query = query.filter(
            Attendance.total_classes > 0,
            Attendance.present * 100 / Attendance.total_classes < 75,
        )
    rows = query.order_by(Attendance.updated_at.desc()).all()
    subject_query = Subject.query.filter(Subject.active.is_(True))
    if editing:
        subject_query = Subject.query.filter(db.or_(
            Subject.active.is_(True), Subject.id == editing.subject_id
        ))
    return render_template(
        "attendance.html", title="Attendance Management", attendance=rows,
        editing=editing, students=Student.query.order_by(Student.name).all(),
        subjects=subject_query.order_by(Subject.semester, Subject.name).all(),
        search=search, selected_subject=selected_subject, low_only=low_only,
    )


@app.route("/attendance/<int:attendance_id>/delete", methods=["POST"])
@admin_required
def delete_attendance(attendance_id):
    record = db.get_or_404(Attendance, attendance_id)
    db.session.delete(record)
    db.session.commit()
    flash("Attendance record removed.", "success")
    return redirect(url_for("attendance"))


def prediction_features(mark):
    subject = mark.subject
    prior = Mark.query.join(Subject).filter(
        Mark.student_id == mark.student_id,
        Subject.semester < subject.semester,
        Subject.active.is_(True),
    ).all()
    previous_semester = max((item.subject.semester for item in prior), default=None)
    previous_marks = [
        item.percentage for item in prior
        if item.subject.semester == previous_semester
    ]
    same_subject_history = [
        item.percentage for item in prior
        if item.subject.name.casefold() == subject.name.casefold()
    ]
    attendance = Attendance.query.filter_by(
        student_id=mark.student_id, subject_id=mark.subject_id
    ).first()
    if not attendance or attendance.total_classes <= 0:
        return None
    return [
        sum(previous_marks) / len(previous_marks) if previous_marks else 0,
        mark.internal * 100 / subject.internal_max if subject.internal_max > 0 else 0,
        mark.assignment * 100 / subject.assignment_max if subject.assignment_max > 0 else 0,
        attendance.percentage,
        mark.study_hours,
        sum(same_subject_history) / len(same_subject_history) if same_subject_history else 0,
    ]


def prediction_dataset(exclude_student_id=None):
    records = []
    query = Mark.query.join(Student).join(Subject).filter(
        Student.active.is_(True), Subject.active.is_(True)
    )
    if exclude_student_id is not None:
        query = query.filter(Student.id != exclude_student_id)
    for mark in query.all():
        features = prediction_features(mark)
        if features is None:
            continue
        values = features + [mark.percentage]
        if not all(math.isfinite(value) for value in values):
            continue
        records.append((features, mark.percentage, mark.student_id))
    return records


def train_prediction_model(exclude_student_id=None):
    data = prediction_dataset(exclude_student_id=exclude_student_id)
    student_groups = {record[2] for record in data}
    if len(data) < 10 or len(student_groups) < 5:
        return (
            None,
            {"samples": len(data), "student_groups": len(student_groups)},
            "At least 10 valid marks-and-attendance records from 5 students are required for a grouped train/test evaluation.",
        )
    try:
        import numpy as np
        from sklearn.ensemble import RandomForestRegressor
        from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
        from sklearn.model_selection import GroupShuffleSplit

        features = np.asarray([record[0] for record in data], dtype=float)
        targets = np.asarray([record[1] for record in data], dtype=float)
        groups = np.asarray([record[2] for record in data])
        splitter = GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=42)
        train_indices, test_indices = next(splitter.split(features, targets, groups))
        evaluation_model = RandomForestRegressor(
            n_estimators=120, random_state=42, min_samples_leaf=2
        )
        evaluation_model.fit(features[train_indices], targets[train_indices])
        predicted = evaluation_model.predict(features[test_indices])
        actual = targets[test_indices]
        metrics = {
            "mae": round(float(mean_absolute_error(actual, predicted)), 2),
            "rmse": round(float(np.sqrt(mean_squared_error(actual, predicted))), 2),
            "r2": (
                round(float(r2_score(actual, predicted)), 3)
                if len(actual) > 1 and np.ptp(actual) > 0 else None
            ),
            "samples": len(data),
            "test_samples": len(test_indices),
            "student_groups": len(student_groups),
        }
        model = RandomForestRegressor(
            n_estimators=120, random_state=42, min_samples_leaf=2
        )
        model.fit(features, targets)
        return model, metrics, None
    except ImportError:
        return None, None, "Install the project dependencies to enable Scikit-learn predictions."


def performance_category(score):
    if score >= 85:
        return "Excellent"
    if score >= 70:
        return "Strong"
    if score >= 50:
        return "At risk"
    return "Needs support"


def recommendations(score, attendance):
    suggestions = []
    if attendance < 75:
        suggestions.append("Improve attendance; current recorded rate is below 75%.")
    if score < 50:
        suggestions.append("Schedule a faculty mentoring session and a focused subject recovery plan.")
    elif score < 70:
        suggestions.append("Review low-scoring topics and attend targeted practice or office hours.")
    if not suggestions:
        suggestions.append("Maintain the current study routine and continue regular revision.")
    return suggestions


@app.route("/predictions", methods=["GET", "POST"])
@admin_required
def predictions():
    model, metrics, model_error = train_prediction_model()
    result = None
    if request.method == "POST":
        try:
            values = [
                form_float("previous_marks", maximum=100),
                form_float("internal", maximum=100),
                form_float("assignment", maximum=100),
                form_float("attendance", maximum=100),
                form_float("study_hours", maximum=100),
                form_float("subject_performance", maximum=100),
            ]
            if model is None:
                flash(model_error or "Model could not be trained from the current records.", "warning")
            else:
                predicted = min(100, max(0, float(model.predict([values])[0])))
                difference = predicted - values[0]
                result = {
                    "score": round(predicted, 1),
                    "category": performance_category(predicted),
                    "trend": "Improving" if difference > 2 else "Declining" if difference < -2 else "Stable",
                    "recommendations": recommendations(predicted, values[3]),
                }
                record_activity("Generated an academic performance prediction")
                db.session.commit()
        except ValueError as exc:
            flash(str(exc), "danger")
    support_students = []
    for student in Student.query.filter_by(active=True).all():
        avg = student_average(student)
        att_rows = [
            row for row in student.attendance_records if row.subject.active
        ]
        total = sum(row.total_classes for row in att_rows)
        att = round(sum(row.present for row in att_rows) * 100 / total, 1) if total else None
        if student_needs_support(student):
            support_students.append({"student": student, "average": avg, "attendance": att})
    return render_template(
        "predictions.html", title="Performance Prediction", result=result,
        metrics=metrics, model_error=model_error, support_students=support_students,
        model_ready=model is not None,
    )


@app.route("/analytics")
@admin_required
def analytics():
    student_count = Student.query.count()
    marks = Mark.query.join(Student).join(Subject).filter(
        Student.active.is_(True), Subject.active.is_(True)
    ).all()
    pass_count = sum(1 for mark in marks if mark.percentage >= mark.subject.pass_mark)
    improvement_count = sum(1 for mark in marks if mark.percentage < mark.subject.pass_mark)
    return render_template(
        "analytics.html", title="Academic Analytics", charts=chart_data(),
        pass_count=pass_count, improvement_count=improvement_count,
        evaluated_records=len(marks), student_count=student_count,
    )


@app.route("/reports")
@admin_required
def reports():
    return render_template(
        "reports.html", title="Student Reports",
        students=Student.query.order_by(Student.name).all(),
        subjects=Subject.query.order_by(Subject.semester, Subject.name).all(),
        update_history=ImportHistory.query.order_by(
            ImportHistory.created_at.desc()
        ).limit(20).all(),
    )


CSV_FIELDS = {
    "students": {
        "usn": ("usn", "student_usn"),
        "name": ("name", "full_name", "student_name"),
        "email": ("email", "email_address"),
        "department": ("department", "branch"),
        "semester": ("semester",),
        "section": ("section",),
        "phone": ("phone", "phone_number"),
        "dob": ("dob", "date_of_birth"),
    },
    "marks": {
        "usn": ("usn", "student_usn"),
        "subject_code": ("subject_code", "subject", "code"),
        "internal": ("internal", "internal_marks"),
        "assignment": ("assignment", "assignment_marks"),
        "exam": ("exam", "exam_marks", "examination_marks"),
        "study_hours": ("study_hours", "study_hours_per_week"),
    },
    "attendance": {
        "usn": ("usn", "student_usn"),
        "subject_code": ("subject_code", "subject", "code"),
        "present": ("present", "classes_present", "classes_attended"),
        "total_classes": ("total_classes", "classes_held"),
    },
}
CSV_REQUIRED_FIELDS = {
    "students": ("usn", "name", "department", "semester", "section"),
    "marks": ("usn", "subject_code", "internal", "assignment", "exam"),
    "attendance": ("usn", "subject_code", "present", "total_classes"),
}
CSV_MAX_ROWS = 10000


def normalize_csv_heading(value):
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def csv_field(row, header_map, field, data_type):
    for alias in CSV_FIELDS[data_type][field]:
        heading = normalize_csv_heading(alias)
        if heading in header_map:
            return (row.get(header_map[heading]) or "").strip()
    return ""


def parse_import_csv(upload, data_type):
    if data_type not in CSV_FIELDS:
        raise ValueError("Choose a supported CSV type.")
    if not upload or not upload.filename:
        raise ValueError("Select a CSV file to upload.")
    if Path(upload.filename).suffix.casefold() != ".csv":
        raise ValueError("Only .csv files can be imported.")
    raw = upload.stream.read(app.config["MAX_CONTENT_LENGTH"] + 1)
    if len(raw) > app.config["MAX_CONTENT_LENGTH"]:
        raise ValueError("The CSV exceeds the 5 MB upload limit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("The CSV must use UTF-8 encoding.") from exc
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""))
        if not reader.fieldnames:
            raise ValueError("The CSV must include a header row.")
        header_map = {}
        for heading in reader.fieldnames:
            normalized = normalize_csv_heading(heading or "")
            if not normalized or normalized in header_map:
                raise ValueError("CSV headings must be non-empty and unique.")
            header_map[normalized] = heading
        missing = [
            field for field in CSV_REQUIRED_FIELDS[data_type]
            if not any(
                normalize_csv_heading(alias) in header_map
                for alias in CSV_FIELDS[data_type][field]
            )
        ]
        if missing:
            raise ValueError(
                "Missing required columns: " + ", ".join(missing) + "."
            )
        rows = list(reader)
    except csv.Error as exc:
        raise ValueError("The CSV file could not be parsed.") from exc
    if len(rows) > CSV_MAX_ROWS:
        raise ValueError("A single import is limited to 10,000 rows.")
    if not rows:
        raise ValueError("The CSV contains no data rows.")
    return rows, header_map


def apply_csv_import(rows, header_map, data_type):
    created = 0
    updated = 0
    skipped = 0
    errors = []
    seen_keys = set()
    seen_emails = set()

    def reject(row_number, message):
        nonlocal skipped
        skipped += 1
        if len(errors) < 20:
            errors.append("Row {}: {}".format(row_number, message))

    for row_number, row in enumerate(rows, start=2):
        try:
            usn = csv_field(row, header_map, "usn", data_type).upper()
            if not usn:
                raise ValueError("USN is required.")

            if data_type == "students":
                name = csv_field(row, header_map, "name", data_type)
                email = csv_field(row, header_map, "email", data_type).lower()
                department = csv_field(row, header_map, "department", data_type)
                semester = int(csv_field(row, header_map, "semester", data_type))
                section = csv_field(row, header_map, "section", data_type).upper()
                if not name or not department or not section:
                    raise ValueError("Name, department and section are required.")
                if (
                    len(usn) > 30 or len(name) > 120 or len(email) > 160
                    or len(department) > 100 or len(section) > 10
                    or len(csv_field(row, header_map, "phone", data_type)) > 30
                ):
                    raise ValueError("A student field exceeds its database length limit.")
                if not 1 <= semester <= 8:
                    raise ValueError("Semester must be between 1 and 8.")
                if usn in seen_keys:
                    raise ValueError("Duplicate USN in this file.")
                if email and email in seen_emails:
                    raise ValueError("Duplicate email in this file.")
                student = Student.query.filter_by(usn=usn).first()
                email_owner = Student.query.filter_by(email=email).first() if email else None
                if email_owner and (not student or email_owner.id != student.id):
                    raise ValueError("Email belongs to another student.")
                dob_text = csv_field(row, header_map, "dob", data_type)
                dob = datetime.strptime(dob_text, "%Y-%m-%d").date() if dob_text else None
                if student is None:
                    student = Student(
                        usn=usn,
                        name=name,
                        email=email or None,
                        department=department,
                        semester=semester,
                        section=section,
                        phone=csv_field(row, header_map, "phone", data_type),
                        dob=dob,
                        active=False,
                    )
                    student.set_password(secrets.token_urlsafe(32))
                    db.session.add(student)
                    created += 1
                else:
                    student.name = name
                    if email:
                        student.email = email
                    student.department = department
                    student.semester = semester
                    student.section = section
                    student.phone = csv_field(row, header_map, "phone", data_type)
                    student.dob = dob
                    updated += 1
                seen_keys.add(usn)
                if email:
                    seen_emails.add(email)
                continue

            student = Student.query.filter_by(usn=usn).first()
            subject_code = csv_field(row, header_map, "subject_code", data_type).upper()
            subject = Subject.query.filter_by(code=subject_code).first()
            if not student:
                raise ValueError("USN does not match an existing student.")
            if not subject:
                raise ValueError("Subject code does not match an existing subject.")
            record_key = (student.id, subject.id)
            if record_key in seen_keys:
                raise ValueError("Duplicate student and subject pair in this file.")

            if data_type == "marks":
                internal = float(csv_field(row, header_map, "internal", data_type))
                assignment = float(csv_field(row, header_map, "assignment", data_type))
                exam = float(csv_field(row, header_map, "exam", data_type))
                study_hours_text = csv_field(row, header_map, "study_hours", data_type)
                study_hours = float(study_hours_text) if study_hours_text else 0
                values = (internal, assignment, exam, study_hours)
                if not all(math.isfinite(value) for value in values):
                    raise ValueError("Marks and study hours must be finite numbers.")
                if not 0 <= internal <= subject.internal_max:
                    raise ValueError("Internal marks exceed the configured subject limit.")
                if not 0 <= assignment <= subject.assignment_max:
                    raise ValueError("Assignment marks exceed the configured subject limit.")
                if not 0 <= exam <= subject.exam_max:
                    raise ValueError("Examination marks exceed the configured subject limit.")
                if not 0 <= study_hours <= 100:
                    raise ValueError("Study hours must be between 0 and 100.")
                record = Mark.query.filter_by(
                    student_id=student.id, subject_id=subject.id
                ).first()
                if record is None:
                    record = Mark(student_id=student.id, subject_id=subject.id)
                    created += 1
                else:
                    updated += 1
                record.internal = internal
                record.assignment = assignment
                record.exam = exam
                record.study_hours = study_hours
            else:
                present = int(csv_field(row, header_map, "present", data_type))
                total_classes = int(
                    csv_field(row, header_map, "total_classes", data_type)
                )
                if present < 0 or total_classes < 1 or present > total_classes:
                    raise ValueError(
                        "Attendance must satisfy 0 <= present <= total classes."
                    )
                record = Attendance.query.filter_by(
                    student_id=student.id, subject_id=subject.id
                ).first()
                if record is None:
                    record = Attendance(student_id=student.id, subject_id=subject.id)
                    created += 1
                else:
                    updated += 1
                record.present = present
                record.total_classes = total_classes
            db.session.add(record)
            seen_keys.add(record_key)
        except (TypeError, ValueError, OverflowError) as exc:
            reject(row_number, str(exc))

    return created, updated, skipped, errors


@app.route("/reports/import.csv", methods=["POST"])
@admin_required
def import_csv():
    data_type = request.form.get("data_type", "").strip()
    upload = request.files.get("csv_file")
    filename = Path(upload.filename).name[:255] if upload and upload.filename else "upload.csv"
    if data_type not in CSV_FIELDS:
        flash("Choose students, marks, or attendance as the CSV type.", "danger")
        return redirect(url_for("reports"))
    try:
        rows, header_map = parse_import_csv(upload, data_type)
    except ValueError as exc:
        db.session.add(ImportHistory(
            data_type=data_type, source_filename=filename,
            skipped_count=0, error_summary=str(exc),
            actor=session["username"],
        ))
        db.session.commit()
        flash("CSV import failed: " + str(exc), "danger")
        return redirect(url_for("reports"))

    try:
        created, updated, skipped, errors = apply_csv_import(
            rows, header_map, data_type
        )
        error_summary = "\n".join(errors)
        if data_type == "students" and created:
            inactive_note = (
                "{} new student account(s) were created inactive; "
                "set a password and activate each account before sign-in.".format(created)
            )
            error_summary = "\n".join(filter(None, (error_summary, inactive_note)))
        db.session.add(ImportHistory(
            data_type=data_type, source_filename=filename,
            created_count=created, updated_count=updated,
            skipped_count=skipped, error_summary=error_summary,
            actor=session["username"],
        ))
        record_activity(
            "Imported {} CSV {}: {} added, {} updated, {} skipped".format(
                data_type, filename, created, updated, skipped
            )
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        app.logger.exception("CSV import database constraint failed")
        total_rows = len(rows)
        db.session.add(ImportHistory(
            data_type=data_type, source_filename=filename,
            skipped_count=total_rows,
            error_summary="No rows were committed because a database uniqueness constraint was violated.",
            actor=session["username"],
        ))
        db.session.commit()
        flash(
            "CSV import was not committed because a database uniqueness constraint "
            "was violated. Review the file and retry.",
            "danger",
        )
        return redirect(url_for("reports"))

    message = "CSV import complete: {} added, {} updated, {} skipped.".format(
        created, updated, skipped
    )
    if errors:
        message += " " + " | ".join(errors[:3])
    flash(message, "success" if not skipped else "warning")
    return redirect(url_for("reports"))


def _csv_value(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _csv_download(rows, report_type):
    contents = csv_file_bytes(rows)
    export_dir = Path(app.instance_path) / "exports"
    export_dir.mkdir(parents=True, exist_ok=True)
    filename = "{}_{}_{}.csv".format(
        report_type,
        datetime.now().strftime("%Y%m%d_%H%M%S"),
        uuid4().hex[:10],
    )
    export_path = export_dir / filename
    with export_path.open("xb") as report_file:
        report_file.write(contents)
    return send_file(
        export_path, as_attachment=True, download_name=filename,
        mimetype="text/csv; charset=utf-8",
    )


def csv_file_bytes(rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    for row in rows:
        writer.writerow([_csv_value(value) for value in row])
    return ("\ufeff" + output.getvalue()).encode("utf-8")


def academic_csv_rows(student_id=None, semester=None, subject_id=None):
    headers = [
        "USN", "Student", "Department", "Semester", "Subject", "Code",
        "Internal marks", "Internal maximum", "Assignment marks",
        "Assignment maximum", "Examination marks", "Examination maximum",
        "Total marks", "Maximum marks", "Percentage", "Pass threshold (%)",
        "Classes present", "Total classes", "Attendance (%)",
    ]
    mark_query = Mark.query.join(Student).join(Subject)
    attendance_query = Attendance.query.join(Student).join(Subject)
    if student_id is not None:
        mark_query = mark_query.filter(Student.id == student_id)
        attendance_query = attendance_query.filter(Student.id == student_id)
    if semester is not None:
        mark_query = mark_query.filter(Subject.semester == semester)
        attendance_query = attendance_query.filter(Subject.semester == semester)
    if subject_id is not None:
        mark_query = mark_query.filter(Subject.id == subject_id)
        attendance_query = attendance_query.filter(Subject.id == subject_id)

    records = {}
    for mark in mark_query.all():
        records[(mark.student_id, mark.subject_id)] = [
            mark.student, mark.subject, mark, None,
        ]
    for attendance in attendance_query.all():
        key = (attendance.student_id, attendance.subject_id)
        if key not in records:
            records[key] = [attendance.student, attendance.subject, None, attendance]
        else:
            records[key][3] = attendance

    rows = [headers]
    for _key, (student, subject, mark, attendance) in sorted(
        records.items(), key=lambda entry: (
            entry[1][0].name, entry[1][1].semester, entry[1][1].name
        )
    ):
        maximum = subject.internal_max + subject.assignment_max + subject.exam_max
        rows.append([
            student.usn, student.name, student.department, subject.semester,
            subject.name, subject.code,
            mark.internal if mark else "", subject.internal_max if mark else "",
            mark.assignment if mark else "", subject.assignment_max if mark else "",
            mark.exam if mark else "", subject.exam_max if mark else "",
            mark.total if mark else "", maximum if mark else "",
            round(mark.percentage, 1) if mark else "",
            subject.pass_mark if mark else "",
            attendance.present if attendance else "",
            attendance.total_classes if attendance else "",
            attendance.percentage if attendance else "",
        ])
    return rows


@app.route("/reports/export.csv")
@admin_required
def export_csv():
    report_type = request.args.get("report_type", "combined")
    supported_types = {
        "students", "marks", "semester_marks", "attendance",
        "subject_performance", "combined", "predictions",
    }
    if report_type not in supported_types:
        abort(400, description="Unknown report type.")

    def optional_int(name):
        raw = request.args.get(name, "").strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            abort(400, description="Invalid " + name + " filter.")

    student_id = optional_int("student_id")
    semester = optional_int("semester")
    subject_id = optional_int("subject_id")
    if semester is not None and not 1 <= semester <= 8:
        abort(400, description="Semester must be between 1 and 8.")

    if report_type == "predictions":
        rows = prediction_csv_rows(
            student_id=student_id, semester=semester, subject_id=subject_id
        )
        return _csv_download(rows, "predictions")

    if report_type == "students":
        query = Student.query
        if student_id is not None:
            query = query.filter_by(id=student_id)
        if semester is not None:
            query = query.filter_by(semester=semester)
        rows = [["Student ID", "USN", "Full name", "Email", "Phone", "Department", "Semester", "Section", "Date of birth", "Active", "Created"]]
        rows.extend([
            [student.id, student.usn, student.name, student.email, student.phone,
             student.department, student.semester, student.section,
             student.dob.isoformat() if student.dob else "", "Yes" if student.active else "No",
             student.created_at.isoformat(sep=" ", timespec="minutes")]
            for student in query.order_by(Student.name).all()
        ])
        return _csv_download(rows, "students")

    if report_type == "subject_performance":
        query = Subject.query
        if semester is not None:
            query = query.filter_by(semester=semester)
        if subject_id is not None:
            query = query.filter_by(id=subject_id)
        rows = [[
            "Subject code", "Subject", "Department", "Semester", "Credits",
            "Enrolled students with marks", "Average marks (%)", "Pass records",
            "Improvement-required records",
        ]]
        for subject in query.order_by(Subject.semester, Subject.name).all():
            marks = Mark.query.filter_by(subject_id=subject.id).all()
            rows.append([
                subject.code, subject.name, subject.department, subject.semester,
                subject.credits, len({mark.student_id for mark in marks}),
                round(sum(mark.percentage for mark in marks) / len(marks), 1) if marks else "",
                sum(mark.percentage >= subject.pass_mark for mark in marks),
                sum(mark.percentage < subject.pass_mark for mark in marks),
            ])
        return _csv_download(rows, "subject_performance")

    if report_type == "attendance":
        query = Attendance.query.join(Student).join(Subject)
        if student_id is not None:
            query = query.filter(Student.id == student_id)
        if semester is not None:
            query = query.filter(Subject.semester == semester)
        if subject_id is not None:
            query = query.filter(Subject.id == subject_id)
        rows = [[
            "USN", "Student", "Department", "Semester", "Subject", "Code",
            "Classes present", "Total classes", "Attendance (%)",
        ]]
        rows.extend([
            [record.student.usn, record.student.name, record.student.department,
             record.subject.semester, record.subject.name, record.subject.code,
             record.present, record.total_classes, record.percentage]
            for record in query.order_by(Student.name, Subject.semester, Subject.name).all()
        ])
        return _csv_download(rows, "attendance")

    if report_type == "combined":
        rows = academic_csv_rows(student_id, semester, subject_id)
        for row in rows[1:]:
            for index in (16, 17, 18):
                if row[index] == "":
                    row[index] = "Not recorded"
        return _csv_download(rows, "academic")

    query = Mark.query.join(Student).join(Subject)
    if student_id is not None:
        query = query.filter(Student.id == student_id)
    if semester is not None:
        query = query.filter(Subject.semester == semester)
    if subject_id is not None:
        query = query.filter(Subject.id == subject_id)
    rows = [[
        "USN", "Student", "Department", "Semester", "Subject", "Code",
        "Internal marks", "Internal maximum", "Assignment marks",
        "Assignment maximum", "Examination marks", "Examination maximum",
        "Total marks", "Maximum marks", "Percentage", "Pass threshold (%)",
    ]]
    rows.extend([
        [mark.student.usn, mark.student.name, mark.student.department,
         mark.subject.semester, mark.subject.name, mark.subject.code,
         mark.internal, mark.subject.internal_max, mark.assignment,
         mark.subject.assignment_max, mark.exam, mark.subject.exam_max,
         mark.total, mark.subject.internal_max + mark.subject.assignment_max + mark.subject.exam_max,
         round(mark.percentage, 1), mark.subject.pass_mark]
        for mark in query.order_by(Student.name, Subject.semester, Subject.name).all()
    ])
    return _csv_download(rows, report_type)


def prediction_csv_rows(student_id=None, semester=None, subject_id=None):
    rows = [[
        "USN", "Student", "Semester", "Subject", "Predicted marks (%)",
        "Performance category", "Trend", "Prediction status",
    ]]
    query = Student.query.filter_by(active=True)
    if student_id is not None:
        query = query.filter_by(id=student_id)
    for student in query.order_by(Student.name).all():
        model, _metrics, model_error = train_prediction_model(
            exclude_student_id=student.id
        )
        current_marks = [
            mark for mark in student.marks
            if mark.subject.active
            and (semester is None or mark.subject.semester == semester)
            and (subject_id is None or mark.subject_id == subject_id)
        ]
        if model is None:
            rows.append([
                student.usn, student.name, student.semester, "", "", "", "",
                model_error or "Model evaluation unavailable",
            ])
            continue
        previous_marks = [
            mark.percentage for mark in student.marks
            if mark.subject.active and mark.subject.semester < student.semester
        ]
        previous_average = (
            sum(previous_marks) / len(previous_marks) if previous_marks else None
        )
        emitted = False
        for mark in current_marks:
            features = prediction_features(mark)
            if features is None:
                continue
            predicted = min(100, max(0, float(model.predict([features])[0])))
            trend = (
                "Not available" if previous_average is None
                else "Improving" if predicted - previous_average > 2
                else "Declining" if predicted - previous_average < -2
                else "Stable"
            )
            rows.append([
                student.usn, student.name, mark.subject.semester,
                mark.subject.name, round(predicted, 1),
                performance_category(predicted), trend,
                "Model trained without this student's records",
            ])
            emitted = True
        if not emitted:
            rows.append([
                student.usn, student.name, student.semester, "", "", "", "",
                "No eligible marks with attendance are available for this prediction",
            ])
    return rows


def build_student_pdf(student):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import (
        Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
    )
    from xml.sax.saxutils import escape

    marks = Mark.query.filter_by(student_id=student.id).join(Subject).order_by(
        Subject.semester, Subject.name
    ).all()
    attendance_records = Attendance.query.filter_by(student_id=student.id).join(
        Subject
    ).order_by(Subject.semester, Subject.name).all()
    buffer = io.BytesIO()
    document = SimpleDocTemplate(
        buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm,
        topMargin=17 * mm, bottomMargin=17 * mm,
        title="Academic report - " + student.usn,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AcademicReportTitle", parent=styles["Title"], textColor=colors.HexColor("#2864da"),
        alignment=TA_CENTER, fontName="Helvetica-Bold", fontSize=18, spaceAfter=12,
    )
    body_style = styles["BodyText"]
    story = [
        Paragraph("AI-Based Student Performance Prediction System", title_style),
        Paragraph("<b>Student:</b> {} &nbsp;&nbsp; <b>USN:</b> {}".format(
            escape(student.name), escape(student.usn)
        ), body_style),
        Paragraph("<b>Department:</b> {} &nbsp;&nbsp; <b>Semester:</b> {} &nbsp;&nbsp; <b>Section:</b> {}".format(
            escape(student.department), student.semester, escape(student.section)
        ), body_style),
        Paragraph("<b>Overall marks average:</b> {}".format(
            "{:.1f}%".format(student_average(student))
            if student_average(student) is not None else "Not available"
        ), body_style),
        Spacer(1, 8 * mm),
        Paragraph("Marks history", styles["Heading2"]),
    ]
    mark_rows = [[
        "Sem", "Code · Subject", "Internal", "Assignment", "Exam", "Total", "%",
    ]]
    mark_rows.extend([
        [mark.subject.semester, "{} · {}".format(mark.subject.code, mark.subject.name),
         "{}/{}".format(mark.internal, mark.subject.internal_max),
         "{}/{}".format(mark.assignment, mark.subject.assignment_max),
         "{}/{}".format(mark.exam, mark.subject.exam_max),
         "{}/{}".format(mark.total, mark.subject.internal_max + mark.subject.assignment_max + mark.subject.exam_max),
         "{:.1f}%".format(mark.percentage)]
        for mark in marks
    ])
    if len(mark_rows) == 1:
        mark_rows.append(["—", "No marks recorded", "—", "—", "—", "—", "—"])
    mark_table = Table(mark_rows, repeatRows=1, colWidths=[12 * mm, 63 * mm, 19 * mm, 22 * mm, 19 * mm, 22 * mm, 16 * mm])
    mark_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf1ff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#243955")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dce4ef")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fc")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([mark_table, Spacer(1, 8 * mm), Paragraph("Attendance history", styles["Heading2"])])
    attendance_rows = [["Sem", "Code · Subject", "Present", "Classes", "Attendance"]]
    attendance_rows.extend([
        [record.subject.semester,
         "{} · {}".format(record.subject.code, record.subject.name),
         record.present, record.total_classes, "{:.1f}%".format(record.percentage)]
        for record in attendance_records
    ])
    if len(attendance_rows) == 1:
        attendance_rows.append(["—", "No attendance recorded", "—", "—", "—"])
    attendance_table = Table(attendance_rows, repeatRows=1, colWidths=[14 * mm, 86 * mm, 25 * mm, 25 * mm, 28 * mm])
    attendance_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eaf1ff")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#243955")),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#dce4ef")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fc")]),
    ]))
    story.append(attendance_table)
    document.build(story)
    return buffer.getvalue()


@app.route("/reports/student/<int:student_id>.pdf")
@admin_required
def student_pdf(student_id):
    student = db.get_or_404(Student, student_id)
    try:
        response = send_file(
            io.BytesIO(build_student_pdf(student)), as_attachment=True,
            download_name="{}-academic-report.pdf".format(student.usn),
            mimetype="application/pdf",
        )
        return response
    except ImportError:
        flash("PDF export requires the reportlab dependency. Install requirements.txt and retry.", "danger")
        return redirect(url_for("reports"))


@app.route("/student/report.csv")
@student_required
def student_csv(student):
    rows = academic_csv_rows(student_id=student.id)
    for row in rows[1:]:
        for index in (16, 17, 18):
            if row[index] == "":
                row[index] = "Not recorded"
    return _csv_download(rows, "student_academic")


@app.route("/student/report.pdf")
@student_required
def student_pdf_self(student):
    try:
        return send_file(
            io.BytesIO(build_student_pdf(student)), as_attachment=True,
            download_name="{}-academic-report.pdf".format(student.usn),
            mimetype="application/pdf",
        )
    except ImportError:
        abort(503, description="PDF report support is unavailable.")


@app.route("/notifications", methods=["GET", "POST"])
@admin_required
def notifications():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        body = request.form.get("body", "").strip()
        category = request.form.get("category", "Announcement").strip()
        if not title or not body:
            flash("Notification title and message are required.", "danger")
        else:
            target_id = request.form.get("target_student_id", type=int)
            target = db.session.get(Student, target_id) if target_id else None
            if target_id and (not target or not target.active):
                flash("Select a valid active student recipient.", "danger")
                return redirect(url_for("notifications"))
            db.session.add(Notification(
                title=title, body=body, category=category,
                target_usn=target.usn if target else None,
                created_by=session["username"],
            ))
            record_activity("Published notification: " + title)
            db.session.commit()
            flash("Notification published to " + (target.name if target else "all students") + ".", "success")
            return redirect(url_for("notifications"))
    return render_template(
        "notifications.html", title="Notifications",
        notifications=Notification.query.order_by(Notification.created_at.desc()).all(),
        students=Student.query.filter_by(active=True).order_by(Student.name).all(),
    )


@app.route("/notifications/<int:notification_id>/delete", methods=["POST"])
@admin_required
def delete_notification(notification_id):
    db.session.delete(db.get_or_404(Notification, notification_id))
    db.session.commit()
    flash("Notification removed.", "success")
    return redirect(url_for("notifications"))


@app.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        try:
            username = request.form.get("username", "").strip()
            full_name = request.form.get("full_name", "").strip()
            password = request.form.get("password", "")
            if not username or not full_name or len(password) < 10:
                raise ValueError("Username and name are required; passwords must be at least 10 characters.")
            if User.query.filter_by(username=username).first():
                raise ValueError("That username already exists.")
            user = User(username=username, full_name=full_name, role="admin", active=True)
            user.set_password(password)
            db.session.add(user)
            record_activity("Created administrator account " + username)
            db.session.commit()
            flash("Administrator account created.", "success")
            return redirect(url_for("users"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return render_template("users.html", title="User Management", users=User.query.order_by(User.created_at.desc()).all())


@app.route("/users/<int:user_id>/toggle", methods=["POST"])
@admin_required
def toggle_user(user_id):
    user = db.get_or_404(User, user_id)
    if user.id == session["user_id"]:
        flash("You cannot deactivate your own account.", "warning")
    else:
        user.active = not user.active
        record_activity(("Activated" if user.active else "Deactivated") + " administrator " + user.username)
        db.session.commit()
        flash("Administrator account updated.", "success")
    return redirect(url_for("users"))


@app.route("/calendar", methods=["GET", "POST"])
@admin_required
def calendar():
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        try:
            event_date = datetime.strptime(request.form.get("event_date", ""), "%Y-%m-%d").date()
            if not title:
                raise ValueError("Event title is required.")
            event = AcademicEvent(title=title, event_date=event_date, category=request.form.get("category", "Examination"), details=request.form.get("details", "").strip())
            db.session.add(event)
            record_activity("Added calendar event: " + title)
            db.session.commit()
            flash("Academic event added.", "success")
            return redirect(url_for("calendar"))
        except ValueError:
            flash("Enter a valid event title and date.", "danger")
    events = AcademicEvent.query.order_by(AcademicEvent.event_date).all()
    return render_template("calendar.html", title="Academic Calendar", events=events)


@app.route("/calendar/<int:event_id>/delete", methods=["POST"])
@admin_required
def delete_event(event_id):
    db.session.delete(db.get_or_404(AcademicEvent, event_id))
    db.session.commit()
    flash("Calendar event removed.", "success")
    return redirect(url_for("calendar"))


@app.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        user = db.session.get(User, session["user_id"])
        current = request.form.get("current_password", "")
        new_password = request.form.get("new_password", "")
        if not user.check_password(current):
            flash("Current password is incorrect.", "danger")
        elif len(new_password) < 10:
            flash("New passwords must be at least 10 characters.", "danger")
        else:
            user.set_password(new_password)
            record_activity("Changed password for " + user.username)
            db.session.commit()
            flash("Password updated successfully.", "success")
    return render_template("settings.html", title="Settings")


def make_student_email_optional():
    if db.engine.dialect.name != "sqlite":
        raise RuntimeError("The student email migration currently supports SQLite only.")

    email_column = next(
        (
            column for column in inspect(db.engine).get_columns("student")
            if column["name"] == "email"
        ),
        None,
    )
    if email_column is None or email_column["nullable"]:
        return

    connection = db.engine.raw_connection()
    cursor = connection.cursor()
    foreign_keys_enabled = cursor.execute("PRAGMA foreign_keys").fetchone()[0]
    try:
        cursor.execute("PRAGMA foreign_keys=OFF")
        cursor.execute("BEGIN IMMEDIATE")

        table_row = cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='student'"
        ).fetchone()
        if not table_row or not table_row[0]:
            raise RuntimeError("The student table schema could not be read.")
        if cursor.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' "
            "AND name='student_email_migration'"
        ).fetchone():
            raise RuntimeError("A prior student email migration table already exists.")

        create_sql = re.sub(
            r"(?i)^CREATE TABLE\s+student\b",
            "CREATE TABLE student_email_migration",
            table_row[0],
            count=1,
        )
        if create_sql == table_row[0]:
            raise RuntimeError("The student table definition has an unsupported format.")

        create_sql, changed = re.subn(
            r"(?im)^(\s*[\"`\[]?email[\"`\]]?\s+[^,\r\n]+?)\s+NOT NULL(\s*,?)\s*$",
            r"\1\2",
            create_sql,
            count=1,
        )
        if changed != 1:
            raise RuntimeError("The student email constraint could not be made optional.")

        columns = [
            row[1] for row in cursor.execute("PRAGMA table_info(student)").fetchall()
        ]
        if "email" not in columns:
            raise RuntimeError("The student table has no email column to migrate.")
        quoted_columns = ", ".join(
            '"{}"'.format(column.replace('"', '""')) for column in columns
        )
        indexes_and_triggers = [
            row[0] for row in cursor.execute(
                "SELECT sql FROM sqlite_master "
                "WHERE tbl_name='student' AND type IN ('index', 'trigger') "
                "AND sql IS NOT NULL"
            ).fetchall()
        ]
        student_count = cursor.execute("SELECT COUNT(*) FROM student").fetchone()[0]

        cursor.execute(create_sql)
        cursor.execute(
            "INSERT INTO student_email_migration ({}) "
            "SELECT {} FROM student".format(quoted_columns, quoted_columns)
        )
        cursor.execute("DROP TABLE student")
        cursor.execute(
            "ALTER TABLE student_email_migration RENAME TO student"
        )
        for schema_sql in indexes_and_triggers:
            cursor.execute(schema_sql)

        migrated_count = cursor.execute("SELECT COUNT(*) FROM student").fetchone()[0]
        if migrated_count != student_count:
            raise RuntimeError("Student records changed during the email migration.")
        violations = cursor.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                "Student email migration found existing foreign-key violations; "
                "the migration was rolled back."
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        if foreign_keys_enabled:
            cursor.execute("PRAGMA foreign_keys=ON")
            connection.commit()
        cursor.close()
        connection.close()


def upgrade_database_schema():
    db.create_all()
    column_additions = {
        "department": "VARCHAR(100) NOT NULL DEFAULT 'Computer Science'",
        "active": "BOOLEAN NOT NULL DEFAULT 1",
        "internal_max": "FLOAT NOT NULL DEFAULT 30",
        "assignment_max": "FLOAT NOT NULL DEFAULT 20",
        "exam_max": "FLOAT NOT NULL DEFAULT 50",
        "pass_mark": "FLOAT NOT NULL DEFAULT 40",
    }
    with db.engine.begin() as connection:
        existing_columns = {
            column["name"] for column in inspect(connection).get_columns("subject")
        }
        for column_name, declaration in column_additions.items():
            if column_name not in existing_columns:
                connection.exec_driver_sql(
                    "ALTER TABLE subject ADD COLUMN {} {}".format(column_name, declaration)
                )
        for table_name in ("mark", "attendance"):
            duplicates = connection.exec_driver_sql(
                "SELECT COUNT(*) FROM ("
                "SELECT student_id, subject_id FROM {} "
                "GROUP BY student_id, subject_id HAVING COUNT(*) > 1"
                ")".format(table_name)
            ).scalar_one()
            if duplicates:
                raise RuntimeError(
                    "Cannot add the {} uniqueness rule: {} duplicate student/subject pairs exist. "
                    "No rows were deleted.".format(table_name, duplicates)
                )
            connection.exec_driver_sql(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_{}_student_subject "
                "ON {} (student_id, subject_id)".format(table_name, table_name)
            )
    make_student_email_optional()


@app.cli.command("upgrade-db")
def upgrade_db():
    """Apply additive schema changes without dropping or replacing database rows."""
    upgrade_database_schema()
    print("Database schema upgraded additively; existing records were preserved.")


@app.cli.command("weekly-maintenance")
def weekly_maintenance():
    """Write unique SQLite and CSV snapshots of the current academic data."""
    db.create_all()
    backup_dir = Path(app.instance_path) / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = uuid4().hex[:10]

    with db.engine.connect() as connection:
        database_path = connection.exec_driver_sql(
            "PRAGMA database_list"
        ).fetchone()[2]
    if not database_path:
        raise RuntimeError(
            "Weekly backups require a file-backed SQLite database."
        )

    database_backup = backup_dir / "weekly_{}_{}_database.db".format(stamp, suffix)
    source = sqlite3.connect(database_path)
    try:
        target = sqlite3.connect(database_backup)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()

    student_rows = [[
        "Student ID", "USN", "Full name", "Email", "Phone", "Department",
        "Semester", "Section", "Date of birth", "Active", "Created",
    ]]
    student_rows.extend([
        [
            student.id, student.usn, student.name, student.email, student.phone,
            student.department, student.semester, student.section,
            student.dob.isoformat() if student.dob else "",
            "Yes" if student.active else "No",
            student.created_at.isoformat(sep=" ", timespec="minutes"),
        ]
        for student in Student.query.order_by(Student.name).all()
    ])
    academic_rows = academic_csv_rows()
    student_backup = backup_dir / "weekly_{}_{}_students.csv".format(stamp, suffix)
    academic_backup = backup_dir / "weekly_{}_{}_academic.csv".format(stamp, suffix)
    with student_backup.open("xb") as backup_file:
        backup_file.write(csv_file_bytes(student_rows))
    with academic_backup.open("xb") as backup_file:
        backup_file.write(csv_file_bytes(academic_rows))

    db.session.add(ImportHistory(
        data_type="weekly_backup",
        source_filename=database_backup.name,
        error_summary="CSV snapshots: {}, {}".format(
            student_backup.name, academic_backup.name
        ),
        actor="system",
    ))
    record_activity("Completed weekly database and CSV backup")
    db.session.commit()
    print("Weekly backups created:")
    print(str(database_backup))
    print(str(student_backup))
    print(str(academic_backup))


@app.cli.command("init-db")
def init_db():
    """Create missing tables, apply safe additive changes, and seed first admin if needed."""
    upgrade_database_schema()
    if not User.query.first():
        user = User(
            username=os.environ.get("ADMIN_USERNAME", "admin"),
            full_name=os.environ.get("ADMIN_NAME", "System Administrator"),
            role="admin",
        )
        user.set_password(os.environ.get("ADMIN_PASSWORD", "Admin@12345"))
        db.session.add(user)
        db.session.commit()
        print("Created initial administrator. Change the demo password immediately.")
    print("Database initialized.")


@app.errorhandler(403)
def forbidden(_error):
    return render_template("error.html", title="Access denied", code=403, message="You do not have permission to access this page."), 403


@app.errorhandler(404)
def not_found(_error):
    return render_template("error.html", title="Not found", code=404, message="The requested page or record was not found."), 404


@app.errorhandler(413)
def request_too_large(_error):
    return render_template(
        "error.html", title="Upload too large", code=413,
        message="CSV uploads are limited to 5 MB.",
    ), 413


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
