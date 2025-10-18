from flask import Flask, render_template, request, redirect, url_for, session, jsonify
import subprocess
import sys
import uuid
from datetime import timedelta
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import json
import os
import random

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY", "a_super_secret_default_key_if_not_set")
app.permanent_session_lifetime = timedelta(minutes=80)  # 70 minutes exam + buffer

# --- Email Configuration ---
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "vinaykandula970@gmail.com")
SENDER_PASSWORD = os.environ.get("SENDER_PASSWORD", "rozyaubeafydnieo")
SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", 587))

# --- Load Questions ---
try:
    with open('questions.json', 'r') as f:
        ALL_QUESTIONS = json.load(f)
    if len(ALL_QUESTIONS) < 20:
        print("WARNING: Less than 20 questions available in questions.json.")
except FileNotFoundError:
    print("Error: questions.json not found.")
    ALL_QUESTIONS = []

MAX_FOCUS_VIOLATIONS = 3
NUMBER_OF_EXAM_QUESTIONS = 20

# --- Helper: Escape strings for JS ---
def js_string_filter(s):
    if s is None:
        return ""
    return s.replace('\\', '\\\\').replace("'", "\\'").replace('\n', '\\n').replace('\r', '\\r')

app.jinja_env.filters['js_string'] = js_string_filter

def execute_python_code(code, input_data=None):
    """Safely execute Python code and return output"""
    try:
        temp_file = f"temp_{uuid.uuid4().hex}.py"
        
        # Write code to temporary file
        with open(temp_file, "w", encoding="utf-8") as f:
            f.write(code)
        
        # Execute the code
        process = subprocess.Popen(
            [sys.executable, temp_file],
            stdin=subprocess.PIPE if input_data else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        
        try:
            if input_data:
                stdout, stderr = process.communicate(input=input_data, timeout=10)
            else:
                stdout, stderr = process.communicate(timeout=10)
            output = stdout + stderr
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()
            output = "Error: Code execution timed out!"
        finally:
            if os.path.exists(temp_file):
                os.remove(temp_file)
        
        return output.strip()
    except Exception as e:
        return f"Error: {str(e)}"

def check_write_code(user_code, question):
    """Check write-type questions by executing and comparing output"""
    try:
        # For write questions, we need to execute the user's complete code
        user_output = execute_python_code(user_code)
        
        # Get expected output from question description
        expected_output = extract_expected_output(question)
        
        # Normalize outputs for comparison
        user_clean = normalize_output(user_output)
        expected_clean = normalize_output(expected_output)
        
        return user_clean == expected_clean
    except Exception as e:
        print(f"Error checking write code: {e}")
        return False

def check_function_code(user_code, question):
    """Check function-type questions"""
    try:
        # Get function template and replace the blank
        function_template = question.get("code", "")
        complete_code = function_template.replace("____", user_code)
        
        # Add test cases based on question type
        test_code = complete_code + "\n\n"
        
        # Test with common inputs based on question
        question_text = question.get("question", "").lower()
        
        if "prime" in question_text:
            test_code += "print(is_prime(7))\nprint(is_prime(4))\nprint(is_prime(2))"
            expected_outputs = ["True", "False", "True"]
        elif "reverse_string" in question_text:
            test_code += "print(reverse_string('hello'))\nprint(reverse_string('python'))"
            expected_outputs = ["olleh", "nohtyp"]
        elif "fibonacci" in question_text:
            test_code += "fibonacci(5)"
            expected_outputs = ["0", "1", "1", "2", "3"]
        elif "gcd" in question_text:
            test_code += "print(gcd(48, 18))\nprint(gcd(17, 13))"
            expected_outputs = ["6", "1"]
        elif "lcm" in question_text:
            test_code += "print(lcm(12, 18))\nprint(lcm(5, 7))"
            expected_outputs = ["36", "35"]
        elif "factorial" in question_text and "recursive" in question_text:
            test_code += "print(factorial(5))\nprint(factorial(0))"
            expected_outputs = ["120", "1"]
        elif "armstrong" in question_text:
            test_code += "print(is_armstrong(153))\nprint(is_armstrong(123))"
            expected_outputs = ["True", "False"]
        elif "sum_squares" in question_text:
            test_code += "print(sum_squares([1,2,3]))\nprint(sum_squares([2,4]))"
            expected_outputs = ["14", "20"]
        elif "perfect" in question_text:
            test_code += "print(is_perfect(6))\nprint(is_perfect(5))"
            expected_outputs = ["True", "False"]
        else:
            # Default test - just check if it runs without errors
            output = execute_python_code(complete_code)
            has_errors = "Error" in output or "Traceback" in output
            return not has_errors
        
        output = execute_python_code(test_code)
        output_lines = [line.strip() for line in output.split('\n') if line.strip()]
        
        # Check if expected outputs match
        for expected in expected_outputs:
            if expected not in output_lines:
                return False
        return True
        
    except Exception as e:
        print(f"Error checking function code: {e}")
        return False

def check_fill_code(user_code, question):
    """Check fill-in-the-blank questions"""
    try:
        template = question.get("code", "")
        complete_code = template.replace("____", user_code)
        
        # Execute the completed code
        output = execute_python_code(complete_code)
        
        # Get expected output from question
        expected_output = extract_expected_output(question)
        
        # Normalize and compare
        output_clean = normalize_output(output)
        expected_clean = normalize_output(expected_output)
        
        return output_clean == expected_clean
        
    except Exception as e:
        print(f"Error checking fill code: {e}")
        return False

def check_debug_code(user_code, question):
    """Check debug questions"""
    try:
        # For debug questions, user provides the complete fixed code
        output = execute_python_code(user_code)
        
        # Debug code should run without errors
        has_errors = "Error" in output or "Traceback" in output or "exception" in output.lower()
        return not has_errors
            
    except Exception as e:
        print(f"Error checking debug code: {e}")
        return False

def extract_expected_output(question):
    """Extract expected output from question text"""
    question_text = question.get("question", "")
    
    # Look for "Example Output:" in the question
    if "Example Output:" in question_text:
        output_part = question_text.split("Example Output:")[1].split("Example")[0].strip()
        # Take the first line as expected output
        return output_part.split('\n')[0].strip()
    
    # For specific question types
    if "even numbers from 1 to 50" in question_text.lower():
        return "2"
    elif "factorial" in question_text.lower() and "5" in question_text:
        return "120"
    elif "prime numbers between 1 and 100" in question_text.lower():
        return "2"
    elif "vowels" in question_text.lower() and "hello" in question_text.lower():
        return "2"
    
    return ""

def normalize_output(output):
    """Normalize output for comparison"""
    if not output:
        return ""
    
    # Remove extra whitespace and normalize line endings
    lines = [line.strip() for line in output.split('\n') if line.strip()]
    return '\n'.join(lines)

def send_detailed_exam_results_email(recipient_email, username, attempted, total, correct, wrong, focus_violations, exam_questions, student_answers, question_results):
    """Send detailed exam results with all questions and answers"""
    if not SENDER_EMAIL or not SENDER_PASSWORD:
        print("Email credentials not set. Skipping email send.")
        return

    marks = correct * 5
    accuracy = (correct / total) * 100 if total > 0 else 0

    msg = MIMEMultipart()
    msg['From'] = SENDER_EMAIL
    msg['To'] = recipient_email
    msg['Subject'] = f"Python Exam Detailed Results - {username}"

    # Detailed results with ALL questions and answers
    body = f"""
    🐍 PYTHON CODING EXAM - DETAILED RESULTS
    ==========================================

    Student Name: {username}
    
    📊 PERFORMANCE SUMMARY:
    ======================
    - Total Questions: {total}
    - Questions Attempted: {attempted}
    - Correct Answers: {correct}
    - Wrong Answers: {wrong}
    - Total Marks: {marks}/{total * 5}
    - Accuracy: {accuracy:.2f}%
    - Focus Violations: {focus_violations}

    📝 DETAILED QUESTION-WISE ANALYSIS:
    ===================================

    """

    # Add each question, student's answer, and correct answer
    for i in range(len(exam_questions)):
        question = exam_questions[i]
        student_answer = student_answers[i] if i < len(student_answers) else "Not Attempted"
        correct_answer = question.get("answer", "No answer provided")
        is_correct = question_results[i] if i < len(question_results) else False
        
        body += f"""
    ❓ QUESTION {i+1} ({question['type'].upper()} TYPE):
    {question['question']}

    👨‍💻 STUDENT'S ANSWER:
    {student_answer}

    ✅ CORRECT ANSWER:
    {correct_answer}

    📈 STATUS: {'✓ CORRECT' if is_correct else '✗ WRONG'}
    {'='*60}
        """

    body += f"""
    ==========================================
    Regards,
    Python Exam Portal Team
    """

    msg.attach(MIMEText(body, 'plain', 'utf-8'))

    try:
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(SENDER_EMAIL, SENDER_PASSWORD)
            server.send_message(msg)
        print(f"📧 Detailed exam results email sent to {recipient_email}")
        return True
    except Exception as e:
        print(f"❌ Failed to send email: {e}")
        return False

@app.route("/")
def home():
    session.clear()
    return render_template("index.html")

@app.route("/start", methods=["POST"])
def start_exam():
    username = request.form.get("username")
    email = request.form.get("email")
    
    if not username or not email:
        return redirect(url_for("home"))

    print(f"🎯 Starting exam for: {username} ({email})")

    if len(ALL_QUESTIONS) >= NUMBER_OF_EXAM_QUESTIONS:
        session["exam_questions"] = random.sample(ALL_QUESTIONS, NUMBER_OF_EXAM_QUESTIONS)
    else:
        session["exam_questions"] = list(ALL_QUESTIONS)

    session["username"] = username
    session["email"] = email
    session["current"] = 0
    session["attempted"] = 0
    session["focus_violations"] = 0
    session["correct"] = 0
    session["wrong"] = 0
    session["student_answers"] = [""] * len(session["exam_questions"])
    session["question_results"] = [False] * len(session["exam_questions"])

    return redirect(url_for("exam"))

@app.route("/exam")
def exam():
    if "username" not in session or "exam_questions" not in session:
        return redirect(url_for("home"))

    questions = session["exam_questions"]
    q_index = session.get("current", 0)

    if q_index >= len(questions):
        return redirect(url_for("result"))

    question = questions[q_index]

    if question.get("type") in ["function", "fill", "debug"]:
        initial_code = question.get("code", "").replace("____", "# Your code here")
    else:
        initial_code = "# Write your Python code here\n\n"

    return render_template("exam.html",
                           question=question,
                           q_index=q_index + 1,
                           total=len(questions),
                           initial_code=initial_code,
                           max_violations=MAX_FOCUS_VIOLATIONS,
                           current_violations=session.get("focus_violations", 0))

@app.route("/run_code", methods=["POST"])
def run_code():
    code = request.json.get("code")
    output = execute_python_code(code)
    return output

@app.route("/next", methods=["POST"])
def next_question():
    user_code = request.form.get("user_code", "").strip()
    q_index = session.get("current", 0)
    questions = session.get("exam_questions", [])
    
    # Store student's answer
    if q_index < len(questions):
        session["student_answers"][q_index] = user_code
    
    if q_index < len(questions):
        current_question = questions[q_index]
        question_type = current_question.get("type", "write")
        
        # Check the answer based on question type
        if question_type == "function":
            is_correct = check_function_code(user_code, current_question)
        elif question_type == "fill":
            is_correct = check_fill_code(user_code, current_question)
        elif question_type == "debug":
            is_correct = check_debug_code(user_code, current_question)
        else:  # write type
            is_correct = check_write_code(user_code, current_question)
        
        # Store per-question result
        session["question_results"][q_index] = is_correct
        
        if is_correct:
            session["correct"] = session.get("correct", 0) + 1
            print(f"✅ Question {q_index + 1}: CORRECT")
        else:
            session["wrong"] = session.get("wrong", 0) + 1
            print(f"❌ Question {q_index + 1}: WRONG")

    session["attempted"] = session.get("attempted", 0) + 1
    session["current"] = session.get("current", 0) + 1
    return redirect(url_for("exam"))

@app.route("/proctor_violation", methods=["POST"])
def proctor_violation():
    if "username" in session:
        session["focus_violations"] = session.get("focus_violations", 0) + 1
        print(f"Proctoring violation for {session['username']}. Total: {session['focus_violations']}")
        return jsonify({"status": "success", "violations": session["focus_violations"]})
    return jsonify({"status": "error", "message": "Not in active session"})

@app.route("/result")
def result():
    user = session.get("username")
    email = session.get("email")
    attempted = session.get("attempted", 0)
    total = len(session.get("exam_questions", []))
    correct = session.get("correct", 0)
    wrong = session.get("wrong", 0)
    focus_violations = session.get("focus_violations", 0)
    student_answers = session.get("student_answers", [])
    exam_questions = session.get("exam_questions", [])
    question_results = session.get("question_results", [])

    marks = correct * 5
    accuracy = (correct / total) * 100 if total > 0 else 0

    print(f"🎯 Exam completed for {user}")
    print(f"📊 Results: {correct}/{total} correct - {accuracy:.1f}%")

    # Send email to trainer
    trainer_email = "vinaykandula970@gmail.com"
    if trainer_email:
        email_sent = send_detailed_exam_results_email(
            trainer_email, user, attempted, total, correct, wrong, 
            focus_violations, exam_questions, student_answers, question_results
        )
        
        if email_sent:
            print("✅ Results email sent to trainer")
        else:
            print("❌ Failed to send results email")

    session.clear()
    return render_template("result.html",
                           user=user,
                           attempted=attempted,
                           total=total,
                           correct=correct,
                           wrong=wrong,
                           marks=marks,
                           accuracy=f"{accuracy:.1f}",
                           focus_violations=focus_violations)

if __name__ == "__main__":
    print("🚀 Starting Python Exam Portal...")
    print(f"📧 Email: {SENDER_EMAIL}")
    print(f"⏰ Exam Time: 70 minutes")
    print(f"📝 Questions: {NUMBER_OF_EXAM_QUESTIONS}")
    app.run(debug=True)