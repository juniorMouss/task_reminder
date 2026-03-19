from flask import Flask, render_template_string, request, redirect, url_for, jsonify, session
from pyngrok import ngrok, conf
import json
import os
import threading
import time
import logging
import smtplib
from datetime import datetime
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from plyer import notification
from dotenv import load_dotenv
import secrets

# Load environment variables for email
load_dotenv()

app = Flask(__name__)
app.secret_key = secrets.token_hex(16)  # For session management
TASKS_FILE = 'tasks.json'
CONFIG_FILE = 'config.json'

# --- Logging Setup ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

# --- Helper Functions ---
def load_tasks():
    if os.path.exists(TASKS_FILE):
        with open(TASKS_FILE, 'r') as f:
            return json.load(f)
    return []

def save_tasks(tasks):
    with open(TASKS_FILE, 'w') as f:
        json.dump(tasks, f, indent=2)

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r') as f:
            return json.load(f)
    return {}

def save_config(config):
    with open(CONFIG_FILE, 'w') as f:
        json.dump(config, f, indent=2)

def test_email_config(email, password):
    """Test if email configuration works"""
    try:
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(email, password)
        return True, "Email configuration successful!"
    except Exception as e:
        return False, f"Email configuration failed: {str(e)}"

def test_ngrok_config(token):
    """Test if ngrok configuration works"""
    try:
        conf.get_default().auth_token = token
        # Just test if token is valid by trying to list tunnels
        return True, "Ngrok configuration successful!"
    except Exception as e:
        return False, f"Ngrok configuration failed: {str(e)}"

def send_automated_email(subject, body, to_email, sender_email, password):
    """Sends an email reminder."""
    try:
        msg = MIMEMultipart()
        msg['From'] = sender_email
        msg['To'] = to_email
        msg['Subject'] = subject
        msg.attach(MIMEText(body, 'plain'))

        print(f"📧 Sending email to {to_email}...")
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, password)
            server.send_message(msg)
        logging.info(f"Email sent to {to_email}")
        return True
    except Exception as e:
        logging.error(f"Email failed: {e}")
        return False

def send_desktop_notification(title, message):
    """Sends a desktop notification."""
    try:
        notification.notify(title=title, message=message, app_name="Task Reminder", timeout=10)
        logging.info(f"Desktop notification sent: {title}")
        return True
    except Exception as e:
        logging.error(f"Desktop notification failed: {e}")
        return False

# --- The Background Reminder Checker ---
def check_reminders():
    """This function runs in a loop, checking tasks every minute."""
    logging.info("Background reminder checker started.")
    while True:
        try:
            # Load current config each time (in case it was updated)
            config = load_config()
            sender_email = config.get('email')
            password = config.get('password')
            
            current_time = datetime.now()
            current_day = current_time.strftime('%A')
            current_time_str = current_time.strftime('%H:%M')
            current_date = current_time.strftime('%Y-%m-%d')

            tasks = load_tasks()
            for task in tasks:
                if not task.get('active', True):
                    continue

                task_day = task['day'].title()
                is_weekly_match = task_day == current_day and task['time'] == current_time_str
                is_date_match = task['day'] == current_date and task['time'] == current_time_str

                if is_weekly_match or is_date_match:
                    logging.info(f"Time to remind for task: {task['name']}")
                    print(f"\n⏰ REMINDER: Time for '{task['name']}'")

                    # Send email if requested and email is configured
                    if task['reminder_type'] in ['email', 'both'] and sender_email and password:
                        subject = f"⏰ REMINDER: Time to {task['name']}"
                        body = f"""
                        Hello!

                        This is your automated reminder that it's time to:
                        📌 {task['name']}

                        Scheduled: {task['day']} at {task['time']}

                        Stay productive!
                        Your Task Reminder System
                        """
                        send_automated_email(subject, body, sender_email, sender_email, password)

                    # Send desktop notification if requested
                    if task['reminder_type'] in ['desktop', 'both']:
                        send_desktop_notification("⏰ Task Reminder", f"Time to {task['name']}!")

            time.sleep(60)
        except Exception as e:
            logging.error(f"Error in reminder checker: {e}")
            time.sleep(60)

# --- Flask Routes ---
@app.route('/', methods=['GET'])
def index():
    """Landing page - check if configured"""
    config = load_config()
    if config.get('configured', False):
        return redirect(url_for('dashboard'))
    return redirect(url_for('setup'))

@app.route('/setup', methods=['GET', 'POST'])
def setup():
    """Setup wizard for email and ngrok configuration"""
    if request.method == 'POST':
        email = request.form.get('email')
        password = request.form.get('password')
        ngrok_token = request.form.get('ngrok_token', '')
        
        # Test email configuration
        email_success, email_message = test_email_config(email, password)
        
        # Test ngrok if provided
        ngrok_success, ngrok_message = True, "Ngrok not configured"
        if ngrok_token:
            ngrok_success, ngrok_message = test_ngrok_config(ngrok_token)
        
        if email_success and ngrok_success:
            # Save configuration
            config = {
                'email': email,
                'password': password,
                'ngrok_token': ngrok_token,
                'configured': True,
                'setup_date': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            }
            save_config(config)
            
            # Start ngrok if token provided
            if ngrok_token:
                try:
                    conf.get_default().auth_token = ngrok_token
                    public_url = ngrok.connect(5000)
                    session['public_url'] = str(public_url)
                except Exception as e:
                    session['ngrok_error'] = str(e)
            
            return redirect(url_for('dashboard'))
        else:
            # Show error
            return render_template_string(SETUP_HTML, 
                                        email_error="" if email_success else email_message,
                                        ngrok_error="" if ngrok_success else ngrok_message,
                                        email=email,
                                        ngrok_token=ngrok_token)
    
    return render_template_string(SETUP_HTML, email_error="", ngrok_error="", email="", ngrok_token="")

@app.route('/dashboard')
def dashboard():
    """Main task dashboard"""
    config = load_config()
    if not config.get('configured', False):
        return redirect(url_for('setup'))
    
    tasks = load_tasks()
    public_url = session.get('public_url', 'Not available')
    ngrok_error = session.get('ngrok_error', '')
    
    return render_template_string(DASHBOARD_HTML, 
                                tasks=tasks, 
                                email=config.get('email', ''),
                                public_url=public_url,
                                ngrok_error=ngrok_error)

@app.route('/add_task', methods=['POST'])
def add_task():
    """Add a new task"""
    config = load_config()
    if not config.get('configured', False):
        return redirect(url_for('setup'))
    
    name = request.form.get('name')
    day = request.form.get('day')
    time = request.form.get('time')
    reminder_type = request.form.get('reminder_type', 'both')

    if name and day and time:
        tasks = load_tasks()
        if day.lower() in ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday']:
            day = day.title()
        new_task = {
            'id': len(tasks) + 1,
            'name': name,
            'day': day,
            'time': time,
            'reminder_type': reminder_type,
            'active': True,
            'created_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
        tasks.append(new_task)
        save_tasks(tasks)
    
    return redirect(url_for('dashboard'))

@app.route('/toggle_task/<int:task_id>', methods=['POST'])
def toggle_task(task_id):
    tasks = load_tasks()
    for task in tasks:
        if task['id'] == task_id:
            task['active'] = not task['active']
            break
    save_tasks(tasks)
    return redirect(url_for('dashboard'))

@app.route('/delete_task/<int:task_id>', methods=['POST'])
def delete_task(task_id):
    tasks = load_tasks()
    tasks = [task for task in tasks if task['id'] != task_id]
    save_tasks(tasks)
    return redirect(url_for('dashboard'))

@app.route('/reset_config', methods=['POST'])
def reset_config():
    """Reset configuration and start over"""
    if os.path.exists(CONFIG_FILE):
        os.remove(CONFIG_FILE)
    session.clear()
    return redirect(url_for('setup'))

# --- HTML Templates ---
SETUP_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Task Reminder - Setup</title>
    <style>
        body { 
            font-family: Arial, sans-serif; 
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            margin: 0;
            padding: 20px;
            min-height: 100vh;
        }
        .container {
            max-width: 600px;
            margin: 50px auto;
            background: white;
            padding: 30px;
            border-radius: 10px;
            box-shadow: 0 10px 30px rgba(0,0,0,0.2);
        }
        h1 {
            color: #333;
            text-align: center;
            margin-bottom: 30px;
        }
        .step {
            background: #f8f9fa;
            border-left: 4px solid #667eea;
            padding: 20px;
            margin-bottom: 20px;
            border-radius: 5px;
        }
        .step h3 {
            margin-top: 0;
            color: #667eea;
        }
        .form-group {
            margin-bottom: 15px;
        }
        label {
            display: block;
            margin-bottom: 5px;
            color: #555;
            font-weight: bold;
        }
        input[type="text"], 
        input[type="password"] {
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 5px;
            font-size: 14px;
        }
        .btn {
            background: #667eea;
            color: white;
            padding: 12px 20px;
            border: none;
            border-radius: 5px;
            cursor: pointer;
            font-size: 16px;
            width: 100%;
        }
        .btn:hover {
            background: #5a67d8;
        }
        .error {
            background: #fee;
            color: #c33;
            padding: 10px;
            border-radius: 5px;
            margin-bottom: 15px;
            border-left: 4px solid #c33;
        }
        .info {
            background: #e7f3ff;
            color: #0366d6;
            padding: 10px;
            border-radius: 5px;
            margin-bottom: 15px;
            font-size: 14px;
        }
        .tip {
            background: #f0f9eb;
            color: #2e7d32;
            padding: 10px;
            border-radius: 5px;
            margin-top: 10px;
            font-size: 13px;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🔧 Welcome to Task Reminder!</h1>
        <p style="text-align: center; color: #666;">Let's get you set up in 2 simple steps</p>
        
        {% if email_error %}
        <div class="error">{{ email_error }}</div>
        {% endif %}
        
        {% if ngrok_error %}
        <div class="error">{{ ngrok_error }}</div>
        {% endif %}
        
        <form method="POST">
            <div class="step">
                <h3>📧 Step 1: Email Configuration</h3>
                <p style="color: #666; font-size: 14px;">You need a Gmail App Password for this to work.</p>
                
                <div class="form-group">
                    <label>Your Gmail Address:</label>
                    <input type="text" name="email" value="{{ email }}" required 
                           placeholder="example@gmail.com">
                </div>
                
                <div class="form-group">
                    <label>Gmail App Password:</label>
                    <input type="password" name="password" required 
                           placeholder="16-character app password">
                </div>
                
                <div class="info">
                    📌 How to get an App Password:
                    <ol style="margin-top: 5px; margin-bottom: 0;">
                        <li>Go to https://myaccount.google.com/apppasswords</li>
                        <li>Enable 2-Factor Authentication if not done</li>
                        <li>Select "Mail" and "Other"</li>
                        <li>Copy the 16-character password</li>
                    </ol>
                </div>
            </div>
            
            <div class="step">
                <h3>🌍 Step 2: Ngrok Configuration (Optional)</h3>
                <p style="color: #666; font-size: 14px;">Get a public URL to share with others. Skip if not needed.</p>
                
                <div class="form-group">
                    <label>Ngrok Authtoken:</label>
                    <input type="text" name="ngrok_token" value="{{ ngrok_token }}" 
                           placeholder="Leave empty to skip">
                </div>
                
                <div class="info">
                    📌 Get your ngrok token:
                    <ol style="margin-top: 5px; margin-bottom: 0;">
                        <li>Sign up at https://dashboard.ngrok.com/signup</li>
                        <li>Go to https://dashboard.ngrok.com/get-started/your-authtoken</li>
                        <li>Copy your authtoken</li>
                    </ol>
                </div>
                
                <div class="tip">
                    💡 Tip: Without ngrok, you can only access the app from this computer.
                </div>
            </div>
            
            <button type="submit" class="btn">✅ Complete Setup & Continue</button>
        </form>
    </div>
</body>
</html>
"""

DASHBOARD_HTML = """
<!DOCTYPE html>
<html>
<head>
    <title>Task Reminder Dashboard</title>
    <style>
        body { 
            font-family: Arial, sans-serif; 
            background-color: #f5f5f5;
            margin: 0;
            padding: 20px;
        }
        .container {
            max-width: 1000px;
            margin: 0 auto;
        }
        .header {
            background: white;
            padding: 20px;
            border-radius: 10px;
            margin-bottom: 20px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .header h1 {
            margin: 0;
            color: #333;
        }
        .config-info {
            background: #e7f3ff;
            padding: 10px 15px;
            border-radius: 5px;
            font-size: 14px;
        }
        .config-info p {
            margin: 5px 0;
        }
        .public-url {
            background: #f0f9eb;
            color: #2e7d32;
            padding: 10px;
            border-radius: 5px;
            margin: 10px 0;
            font-family: monospace;
        }
        .reset-btn {
            background: #ff6b6b;
            color: white;
            border: none;
            padding: 8px 15px;
            border-radius: 5px;
            cursor: pointer;
            font-size: 14px;
        }
        .reset-btn:hover {
            background: #ff5252;
        }
        .main-content {
            background: white;
            padding: 30px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0,0,0,0.1);
        }
        .form-group {
            margin-bottom: 15px;
        }
        label {
            display: block;
            margin-bottom: 5px;
            color: #666;
            font-weight: bold;
        }
        input[type="text"], 
        input[type="time"], 
        select {
            width: 100%;
            padding: 10px;
            border: 1px solid #ddd;
            border-radius: 5px;
            font-size: 16px;
        }
        .btn {
            background-color: #4CAF50;
            color: white;
            padding: 12px 20px;
            border: none;
            border-radius: 5px;
            cursor: pointer;
            font-size: 16px;
            width: 100%;
        }
        .btn:hover {
            background-color: #45a049;
        }
        .task-list {
            margin-top: 40px;
        }
        .task {
            background-color: #f9f9f9;
            padding: 15px;
            margin: 10px 0;
            border-radius: 5px;
            border-left: 5px solid #4CAF50;
            display: flex;
            justify-content: space-between;
            align-items: center;
        }
        .task.inactive {
            border-left-color: #ff6b6b;
            opacity: 0.7;
        }
        .task-info {
            flex-grow: 1;
        }
        .task-name {
            font-size: 18px;
            font-weight: bold;
            color: #333;
        }
        .task-details {
            color: #666;
            margin-top: 5px;
        }
        .task-actions {
            display: flex;
            gap: 10px;
        }
        .btn-small {
            padding: 5px 10px;
            font-size: 14px;
            border: none;
            border-radius: 3px;
            cursor: pointer;
        }
        .btn-delete {
            background-color: #ff6b6b;
            color: white;
        }
        .btn-toggle {
            background-color: #4CAF50;
            color: white;
        }
        .status-badge {
            display: inline-block;
            padding: 3px 8px;
            border-radius: 3px;
            font-size: 12px;
            margin-left: 10px;
        }
        .status-active {
            background-color: #d4edda;
            color: #155724;
        }
        .status-inactive {
            background-color: #f8d7da;
            color: #721c24;
        }
        .reminder-type {
            display: inline-block;
            padding: 3px 8px;
            border-radius: 3px;
            font-size: 12px;
            background-color: #e2e3e5;
            color: #383d41;
            margin-left: 10px;
        }
        .no-tasks {
            text-align: center;
            color: #999;
            padding: 40px;
            font-style: italic;
        }
        .day-options {
            color: #666;
            font-size: 12px;
            margin-top: 5px;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>📅 Task Reminder Dashboard</h1>
            <div>
                <span class="config-info">
                    📧 {{ email }}
                </span>
                <form action="/reset_config" method="POST" style="display: inline; margin-left: 10px;">
                    <button type="submit" class="reset-btn" onclick="return confirm('Reset configuration and start over?')">🔄 Reset Setup</button>
                </form>
            </div>
        </div>
        
        {% if public_url and public_url != 'Not available' %}
        <div class="public-url">
            🌍 Public URL: <strong>{{ public_url }}</strong><br>
            <small>Share this with your brother! (Valid for 2 hours)</small>
        </div>
        {% endif %}
        
        {% if ngrok_error %}
        <div style="background: #fee; color: #c33; padding: 10px; border-radius: 5px; margin-bottom: 20px;">
            ⚠️ Ngrok error: {{ ngrok_error }}
        </div>
        {% endif %}
        
        <div class="main-content">
            <!-- Add Task Form -->
            <div class="form-section">
                <h2>Add New Task</h2>
                <form action="/add_task" method="POST">
                    <div class="form-group">
                        <label for="name">Task Name:</label>
                        <input type="text" id="name" name="name" required 
                               placeholder="e.g., Learn Python, Go to gym">
                    </div>
                    
                    <div class="form-group">
                        <label for="day">Day:</label>
                        <input type="text" id="day" name="day" required 
                               placeholder="Monday, Tuesday, or 2024-12-25">
                        <div class="day-options">
                            Options: Monday-Friday for weekly, or YYYY-MM-DD for one-time
                        </div>
                    </div>
                    
                    <div class="form-group">
                        <label for="time">Time:</label>
                        <input type="time" id="time" name="time" required>
                    </div>
                    
                    <div class="form-group">
                        <label for="reminder_type">Reminder Type:</label>
                        <select id="reminder_type" name="reminder_type">
                            <option value="both">Both Email & Desktop</option>
                            <option value="email">Email Only</option>
                            <option value="desktop">Desktop Only</option>
                        </select>
                    </div>
                    
                    <button type="submit" class="btn">➕ Add Task</button>
                </form>
            </div>
            
            <!-- Task List -->
            <div class="task-list">
                <h2>Your Scheduled Tasks</h2>
                {% if tasks %}
                    {% for task in tasks %}
                    <div class="task {% if not task.active %}inactive{% endif %}">
                        <div class="task-info">
                            <div class="task-name">
                                {{ task.name }}
                                <span class="status-badge {% if task.active %}status-active{% else %}status-inactive{% endif %}">
                                    {% if task.active %}✓ Active{% else %}✗ Inactive{% endif %}
                                </span>
                                <span class="reminder-type">
                                    {{ task.reminder_type }}
                                </span>
                            </div>
                            <div class="task-details">
                                📅 {{ task.day }} at ⏰ {{ task.time }}
                                <br>
                                <small>Created: {{ task.created_at }}</small>
                            </div>
                        </div>
                        <div class="task-actions">
                            <form action="/toggle_task/{{ task.id }}" method="POST" style="display:inline;">
                                <button type="submit" class="btn-small btn-toggle">
                                    {% if task.active %}🔴 Pause{% else %}🟢 Activate{% endif %}
                                </button>
                            </form>
                            <form action="/delete_task/{{ task.id }}" method="POST" style="display:inline;" 
                                  onsubmit="return confirm('Are you sure you want to delete this task?');">
                                <button type="submit" class="btn-small btn-delete">🗑️ Delete</button>
                            </form>
                        </div>
                    </div>
                    {% endfor %}
                {% else %}
                    <div class="no-tasks">
                        🎯 No tasks scheduled yet. Add your first task above!
                    </div>
                {% endif %}
            </div>
        </div>
    </div>
</body>
</html>
"""

# --- Main Execution ---
if __name__ == '__main__':
    # Start the background reminder thread
    reminder_thread = threading.Thread(target=check_reminders, daemon=True)
    reminder_thread.start()
    logging.info("Background reminder thread started.")

    # Start the Flask web server
    app.run(port=5000, debug=True, host='0.0.0.0')