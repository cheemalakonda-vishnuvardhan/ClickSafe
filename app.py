from flask import Flask, render_template, request, redirect, url_for, session
import json
import random
import os
import socket
import threading
import webbrowser
from datetime import datetime

app = Flask(__name__)
app.secret_key = 'clicksafe_secret_key' # For session management

# File paths
SCENARIOS_FILE = os.path.join(os.path.dirname(__file__), 'scenarios.json')
RESULTS_FILE = os.path.join(os.path.dirname(__file__), 'results.json')
GAME_DATA_DIR = os.path.join(os.path.dirname(__file__), 'data')

def load_json(file_path):
    """Load JSON data from a file."""
    if not os.path.exists(file_path):
        return {}
    with open(file_path, 'r') as f:
        data = json.load(f)

    if isinstance(data, list):
        return {"history": data}
    if not isinstance(data, dict):
        return {}
    return data

def load_questions_json(file_path):
    """Load JSON questions from a file, always returning a list."""
    if not os.path.exists(file_path):
        return []
    try:
        with open(file_path, 'r') as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
        return []
    except (json.JSONDecodeError, IOError):
        return []

def save_json(file_path, data):
    """Save data to a JSON file."""
    with open(file_path, 'w') as f:
        json.dump(data, f, indent=4)

def is_full_test_unlocked(username):
    """Check if the user has completed all core modules with >= 60 score."""
    try:
        with open("users.json", "r") as f:
            users_data = json.load(f)
            user = users_data.get(username, {})
    except (FileNotFoundError, json.JSONDecodeError):
        return False

    required_module_names = [
        'Password Security', 'Email Phishing', 'SMS Scam', 'Call Fraud',
        'Website Safety', 'Malicious Link Detection', 'Download Safety',
        'Public WiFi Risk', 'UPI / OTP Fraud', 'Social Media Privacy',
        'Privacy Protection'
    ]
    completed_modules = set()
    for h in user.get("history", []):
        if safe_int(h.get("score", 0)) >= 60:
            completed_modules.add(h.get("module"))
            
    for req in required_module_names:
        if req not in completed_modules:
            return False
    return True

def default_user_profile():
    """Return a safe default profile for a user."""
    return {
        "history": [],
        "scores": {},
        "total": 0,
        "correct": 0
    }


def safe_int(value):
    """Convert a value to a safe integer, defaulting to 0."""
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0


def normalize_user_profile(user_profile):
    """Ensure a user profile has the expected shape and safe numeric fields."""
    if not isinstance(user_profile, dict):
        return default_user_profile()

    history = user_profile.get("history", [])
    if not isinstance(history, list):
        history = []

    scores = user_profile.get("scores", {})
    if not isinstance(scores, dict):
        scores = {}

    total = safe_int(user_profile.get("total", 0))
    correct = safe_int(user_profile.get("correct", 0))

    if total < 0 or correct < 0:
        return default_user_profile()

    normalized = dict(user_profile)
    normalized["history"] = history
    normalized["scores"] = scores
    normalized["total"] = total
    normalized["correct"] = correct

    return normalized


def sync_user_session(username):
    """Initialize session user profile for the current user."""
    username = (username or '').strip()
    if not username:
        return {}

    session.pop('current_module', None)
    session.pop('current_questions', None)
    session.pop('current_index', None)
    session['current_user'] = username
    session['username'] = username
    session['user_data'] = {
        "modules": {},
        "history": [],
        "scores": {},
        "total": 0,
        "correct": 0,
        "percentage": 0
    }
    return session['user_data']


def save_user_result(module, score):
    """Save a module result to the current user's session history and users.json."""
    username = session.get('current_user')
    if not username:
        return

    # Update session profile
    user_profile = normalize_user_profile(session.get('user_data', {}))
    user_profile['history'].append({
        "module": module,
        "score": score,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    user_profile['scores'][module] = score

    total = user_profile['total']
    correct = user_profile['correct']
    percentage = (correct / total) * 100 if total > 0 else 0

    session['user_data'] = {
        "modules": session.get('user_data', {}).get('modules', {}),
        "history": user_profile['history'],
        "scores": user_profile['scores'],
        "total": total,
        "correct": correct,
        "percentage": percentage
    }

    # Save to users.json (as requested)
    mode_raw = session.get('current_mode', 'quiz')
    if mode_raw == 'quiz':
        mode = 'Tech Check'
    else:
        mode = 'Scenario Play'

    users_file = "users.json"
    try:
        with open(users_file, "r") as f:
            users = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        users = {}
        
    if username not in users:
        users[username] = {"history": []}
        
    user = users[username]
    if "history" not in user:
        user["history"] = []
        
    new_session = {
        "username": username,
        "module": module,
        "mode": mode,
        "score": score
    }
    
    user["history"].append(new_session)
    
    if module == 'Full Cyber Test':
        user["full_test"] = {
            "score": score,
            "passed": score >= 60
        }
    
    with open(users_file, "w") as f:
        json.dump(users, f, indent=4)

def verify_game_answer(scenario, user_choice):
    """Verify game mode answer against correct answer."""
    if not scenario:
        return False
    
    # Get correct answer - use 'answer' field
    correct_answer = scenario.get('answer', '').strip().lower()
    is_safe_correct = scenario.get('is_safe', False)
    
    user_choice_lower = user_choice.strip().lower()
    
    # Match user choice against correct answer
    if user_choice_lower == correct_answer:
     
        return True
    
    # Fallback: check against is_safe value
    if user_choice_lower in ['safe', 'yes']:
        return is_safe_correct
    elif user_choice_lower in ['unsafe', 'scam', 'no']:
        return not is_safe_correct
    
    return False

def validate_password_rule(password, rule):
    """Validate password against the given rule."""
    import re
    
    # Parse the rule string
    rule_lower = rule.lower()
    
    # Check length requirements
    length_match = re.search(r'at least (\d+) characters?', rule_lower)
    if length_match:
        min_length = int(length_match.group(1))
        if len(password) < min_length:
            return False
    
    # Check for uppercase
    if 'uppercase' in rule_lower or 'upper case' in rule_lower:
        if not re.search(r'[A-Z]', password):
            return False
    
    # Check for lowercase
    if 'lowercase' in rule_lower or 'lower case' in rule_lower:
        if not re.search(r'[a-z]', password):
            return False
    
    # Check for numbers
    if 'number' in rule_lower or 'numeric' in rule_lower:
        if not re.search(r'\d', password):
            return False
    
    # Check for special characters
    if 'special character' in rule_lower or 'symbol' in rule_lower:
        if not re.search(r'[!@#$%^&*()_+\-=\[\]{};\':"\\|,.<>\/?]', password):
            return False
    
    # Check for no common words
    if 'no common words' in rule_lower:
        common_words = ['password', '123456', 'qwerty', 'admin', 'letmein', 'welcome', 'monkey', 'dragon', 'password1']
        password_lower = password.lower()
        for word in common_words:
            if word in password_lower:
                return False
    
    # Check for no personal information (basic check)
    if 'no personal' in rule_lower or 'no birth' in rule_lower or 'no name' in rule_lower:
        # This is a simple check - in real app would be more sophisticated
        personal_patterns = [r'\b\d{4}\b', r'\b\d{2}/\d{2}/\d{4}\b']  # years, dates
        for pattern in personal_patterns:
            if re.search(pattern, password):
                return False
    
    # Check for no sequential characters
    if 'no sequential' in rule_lower:
        for i in range(len(password) - 2):
            if ord(password[i]) + 1 == ord(password[i+1]) and ord(password[i+1]) + 1 == ord(password[i+2]):
                return False
            if ord(password[i]) - 1 == ord(password[i+1]) and ord(password[i+1]) - 1 == ord(password[i+2]):
                return False
    
    # Check for no dictionary words (basic check)
    if 'no dictionary' in rule_lower:
        dictionary_words = ['apple', 'banana', 'house', 'car', 'dog', 'cat', 'sun', 'moon', 'water', 'fire']
        password_lower = password.lower()
        for word in dictionary_words:
            if word in password_lower:
                return False
    
    # Check for no patterns (basic check)
    if 'no common patterns' in rule_lower:
        # Check for repeated characters
        if re.search(r'(.)\1{2,}', password):
            return False
    
    return True


def normalize_text(value):
    """Normalize text for safe comparisons."""
    return str(value or '').strip().lower()


def normalize_quiz_questions(questions):
    """
    Validate and normalize quiz questions.
    Rules:
    - Must have non-empty question
    - Must have at least 2 options
    - Correct answer must map to one option (trim/case-insensitive)
    - Must have non-empty explanation
    Invalid questions are skipped.
    """
    if not isinstance(questions, list):
        return []

    normalized_questions = []
    for q in questions:
        if not isinstance(q, dict):
            continue

        question_text = str(q.get('question', '')).strip()
        explanation = str(q.get('explanation', '')).strip()
        options_raw = q.get('options', [])
        if not question_text or not explanation or not isinstance(options_raw, list):
            continue

        options = [str(opt).strip() for opt in options_raw if str(opt).strip()]
        if len(options) < 2:
            continue

        correct_raw = q.get('correct', q.get('answer', ''))
        correct_norm = normalize_text(correct_raw)
        if not correct_norm:
            continue

        matched_correct = None
        for opt in options:
            if normalize_text(opt) == correct_norm:
                matched_correct = opt
                break

        if matched_correct is None:
            # Skip broken question where answer doesn't match options.
            continue

        random.shuffle(options)

        normalized_questions.append({
            "question": question_text,
            "options": options,
            "correct": matched_correct,
            "answer": matched_correct,
            "explanation": explanation
        })

    return normalized_questions


def normalize_module_label(module_name):
    """Convert module id or raw label into a clean display name."""
    if not module_name:
        return "Assessment"

    labels = {
        "password": "Password Security",
        "email": "Email Phishing",
        "sms": "SMS Scam",
        "call": "Call Fraud",
        "website": "Website Safety",
        "link": "Link Detection",
        "download": "Download Safety",
        "wifi": "WiFi Safety",
        "upi": "UPI / OTP Fraud",
        "social": "Social Media Safety",
        "full_cyber_test": "Cyber Resilience",
    }

    key = str(module_name).strip().lower()
    return labels.get(key, str(module_name).replace('_', ' ').title())


def generate_suggestions(module_name):
    """Return a list of smart recommendations based on the module type."""
    key = normalize_text(str(module_name or ''))

    if "password" in key:
        return [
            "Use strong passwords with symbols, numbers, and uppercase letters.",
            "Avoid repeating passwords across accounts.",
            "Enable password managers and multi-factor authentication."
        ]

    if "email" in key:
        return [
            "Verify sender details before clicking any links.",
            "Avoid suspicious attachments or unknown requests.",
            "Hover over URLs to confirm the address before opening."
        ]

    if "wifi" in key:
        return [
            "Avoid public WiFi for sensitive tasks.",
            "Use a VPN when you must connect on public networks.",
            "Keep your router and devices updated."
        ]

    if "upi" in key or "otp" in key:
        return [
            "Never share OTPs or approve requests from unknown sources.",
            "Confirm the payee before authorizing any transaction.",
            "Use official banking apps and avoid suspicious payment links."
        ]

    if "social" in key:
        return [
            "Avoid sharing security codes or personal data online.",
            "Validate friend requests and unknown messages carefully.",
            "Keep privacy settings tight and limit sensitive posts."
        ]

    if "sms" in key or "call" in key:
        return [
            "Never trust urgent requests for money or credentials.",
            "Verify the sender by calling back on an official number.",
            "Ignore messages asking for OTPs, passwords, or account details."
        ]

    if "website" in key or "link" in key or "download" in key:
        return [
            "Verify website domains and avoid cloned pages.",
            "Do not download attachments or files from untrusted sources.",
            "Keep browser protections enabled and update regularly."
        ]

    return [
        "Review the weak areas and apply the recommendations above.",
        "Stay alert for suspicious links, attachments, and requests.",
        "Use multi-factor authentication whenever it is available."
    ]


def compute_weak_areas(results):
    """Group wrong answers by module or topic."""
    weak_areas = {}
    for item in results:
        if not item.get('is_correct'):
            module_key = item.get('module') or 'General'
            weak_areas[module_key] = weak_areas.get(module_key, 0) + 1
    return weak_areas


def motivational_message(score):
    if score >= 85:
        return "Excellent work — your security instincts are strong."
    if score >= 60:
        return "Solid performance. Focus on weak areas to level up."
    if score >= 35:
        return "A good start. Review the guidance below and tighten your defenses."
    return "Need improvement. Study the weak areas and practice safer choices."


def _build_suggestions(weak_areas):
    """Build a flat list of safety suggestions based on weak area keys."""
    if not weak_areas:
        return ["Great job! Keep following security best practices."]

    suggestions = []
    seen = set()
    for key in weak_areas:
        kl = key.lower()
        if 'password' in kl and 'password' not in seen:
            suggestions.append("Use strong passwords with uppercase, numbers and symbols")
            seen.add('password')
        if 'email' in kl and 'email' not in seen:
            suggestions.append("Verify sender emails and avoid suspicious links")
            seen.add('email')
        if ('upi' in kl or 'otp' in kl) and 'upi' not in seen:
            suggestions.append("Never share OTP or approve unknown payment requests")
            seen.add('upi')
        if 'wifi' in kl and 'wifi' not in seen:
            suggestions.append("Avoid public WiFi or use VPN")
            seen.add('wifi')
        if 'social' in kl and 'social' not in seen:
            suggestions.append("Avoid sharing personal or sensitive information")
            seen.add('social')
        if ('sms' in kl or 'call' in kl) and 'sms' not in seen:
            suggestions.append("Never trust urgent requests for money or credentials")
            seen.add('sms')
        if ('website' in kl or 'link' in kl or 'download' in kl) and 'web' not in seen:
            suggestions.append("Verify website domains and avoid untrusted downloads")
            seen.add('web')
        if 'privacy' in kl and 'privacy' not in seen:
            suggestions.append("Review privacy settings and limit personal data exposure")
            seen.add('privacy')
    if not suggestions:
        suggestions.append("Review the weak areas and apply safe cybersecurity practices.")
    return suggestions


@app.route('/')
def splash():
    """Root splash screen route."""
    print('[DEBUG] route / -> splash page')
    return render_template('splash.html')

@app.route('/dashboard')
def dashboard():
    """Dashboard page route."""
    username = session.get('username') or session.get('current_user')
    if not username:
        return redirect('/robot_intro')

    users_file = "users.json"
    try:
        with open(users_file, "r") as f:
            users = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        users = {}

    if username not in users:
        users[username] = {"history": []}
        with open(users_file, "w") as f:
            json.dump(users, f, indent=4)

    user = users[username]
    if "history" not in user:
        user["history"] = []

    session_count = len(user["history"])

    if session_count > 0:
        highest_score = max(h["score"] for h in user["history"])
        avg_score = sum(h["score"] for h in user["history"]) // session_count
    else:
        highest_score = 0
        avg_score = 0

    recent_history = user["history"][-5:][::-1]

    insights = []
    if highest_score >= 80:
        insights.append("Excellent performance in cyber awareness")
    if avg_score < 50:
        insights.append("You need improvement across modules")
    if session_count >= 5:
        insights.append("Good consistency in training")

    leaderboard = []
    for uname, data in users.items():
        history = data.get("history", [])
        if history:
            highest = max(h["score"] for h in history)
        else:
            highest = 0
        leaderboard.append({
            "username": uname,
            "score": highest
        })

    leaderboard = sorted(leaderboard, key=lambda x: x["score"], reverse=True)

    modules = [
        {'id': 'password', 'name': 'Password Security'},
        {'id': 'email', 'name': 'Email Phishing'},
        {'id': 'sms', 'name': 'SMS Scam'},
        {'id': 'call', 'name': 'Call Fraud'},
        {'id': 'website', 'name': 'Website Safety'},
        {'id': 'link', 'name': 'Malicious Link Detection'},
        {'id': 'download', 'name': 'Download Safety'},
        {'id': 'wifi', 'name': 'Public WiFi Risk'},
        {'id': 'upi', 'name': 'UPI / OTP Fraud'},
        {'id': 'social', 'name': 'Social Media Privacy'},
        {'id': 'privacy', 'name': 'Privacy Protection'},
        {'id': 'full_cyber_test', 'name': 'Full Cyber Test'}
    ]

    full_test_passed = user.get("full_test", {}).get("passed", False)

    return render_template(
        'dashboard.html', 
        modules=modules, 
        session_count=session_count,
        highest_score=highest_score,
        avg_score=avg_score,
        recent_history=recent_history,
        insights=insights,
        leaderboard=leaderboard,
        full_test_passed=full_test_passed
    )

def select_scenarios_for_game(questions_list, count):
    """Select balanced scenarios for game mode (50% safe, 50% unsafe)."""
    safe_items = [q for q in questions_list if q.get('is_safe') is True]
    unsafe_items = [q for q in questions_list if q.get('is_safe') is False]
    selected = []
    half = count // 2

    if safe_items:
        selected += random.sample(safe_items, min(len(safe_items), half))
    if unsafe_items:
        selected += random.sample(unsafe_items, min(len(unsafe_items), half))

    remaining = count - len(selected)
    if remaining > 0:
        leftover = [q for q in questions_list if q not in selected]
        if leftover:
            selected += random.sample(leftover, min(len(leftover), remaining))

    random.shuffle(selected)
    return selected


def generate_scenarios(module_name, type_mode='quiz'):
    """Load scenarios for a specific module."""
    if type_mode == 'quiz':
        quiz_file_map = {
            'password': 'password_quiz.json',
            'email': 'email_quiz.json',
            'sms': 'sms_quiz.json',
            'upi': 'upi_quiz.json',
            'call': 'call_quiz.json',
            'social': 'social_quiz.json',
            'website': 'website_quiz.json',
            'wifi': 'wifi_quiz.json',
            'download': 'download_quiz.json',
            'privacy': 'privacy_quiz.json'
        }
        quiz_filename = quiz_file_map.get(module_name)
        if quiz_filename:
            quiz_file = os.path.join(GAME_DATA_DIR, quiz_filename)
            quiz_scenarios = load_questions_json(quiz_file)
            return quiz_scenarios

    if type_mode == 'game':
        game_file_map = {
            'password': 'password_game.json',
            'email': 'email_game.json',
            'sms': 'sms_game.json',
            'call': 'call_game.json',
            'website': 'website_game.json',
            'wifi': 'wifi_game.json',
            'download': 'download_game.json',
            'upi': 'upi_game.json',
            'social': 'social_media_game.json',
            'privacy': 'privacy_game.json'
        }
        game_filename = game_file_map.get(module_name)
        game_file = os.path.join(GAME_DATA_DIR, game_filename) if game_filename else None
        if game_file:
            game_scenarios = load_questions_json(game_file)
            return game_scenarios

    if type_mode == 'game' and module_name in ['password', 'email', 'sms']:
        game_file = os.path.join(GAME_DATA_DIR, f'{module_name}_game.json')
        game_scenarios = load_questions_json(game_file)
        return game_scenarios

    data = load_json(SCENARIOS_FILE)
    scenarios = []
    if type_mode == 'quiz':
        quiz_data = data.get('quiz')
        if isinstance(quiz_data, dict):
            scenarios = quiz_data.get(module_name, [])
        else:
            scenarios = data.get(module_name, [])
    else:
        scenarios = data.get(module_name, [])

    if not isinstance(scenarios, list):
        scenarios = []

    print(f"[DEBUG] generate_scenarios: {module_name} ({type_mode}) has {len(scenarios)} scenarios")
    # Ensure each scenario has required fields
    for scenario in scenarios:
        if isinstance(scenario, dict) and 'is_safe' not in scenario and 'answer' in scenario:
            # Infer is_safe from answer if not present
            answer = str(scenario['answer']).lower()
            scenario['is_safe'] = answer in ['safe', 'yes', 'true', 'legit']
    return scenarios





@app.route('/module/<name>')
def module(name):
    """Module simulation route."""
    type_mode = request.args.get('type', 'quiz')  # quiz or game
    print(f"[DEBUG] route /module/{name}?type={type_mode}")

    if name == 'full_cyber_test':
        username = session.get('current_user') or session.get('username')
        if not username or not is_full_test_unlocked(username):
            return render_template("locked.html", message="Complete at least one Tech Check or Scenario Play in each module with 60% to unlock Full Cyber Test.")

        all_questions = []
        valid_modules = [
            'password', 'email', 'sms', 'call', 'website', 
            'link', 'download', 'wifi', 'upi', 'social', 'privacy'
        ]
        
        for mod_name in valid_modules:
            quiz_qs = generate_scenarios(mod_name, 'quiz')
            if quiz_qs: all_questions.extend(quiz_qs)
            game_qs = generate_scenarios(mod_name, 'game')
            if game_qs: all_questions.extend(game_qs)

        if all_questions:
            selected_questions = random.sample(all_questions, min(20, len(all_questions)))
        else:
            selected_questions = []

        session['current_questions'] = selected_questions
        session['current_module'] = name
        session['current_mode'] = 'game'

        return render_template(
            'game.html',
            module_name=name,
            questions=selected_questions,
            mode='game',
            scenarios=selected_questions
        )
    else:
        scenario_play_modules = ['password', 'email', 'sms', 'call', 'website', 'wifi', 'download', 'upi', 'social', 'privacy']
        if type_mode == 'game' and name in scenario_play_modules:
            all_scenarios = generate_scenarios(name, type_mode)
            if not all_scenarios:
                selected_questions = []
            else:
                selected_questions = random.sample(all_scenarios, min(10, len(all_scenarios)))
            session['password_game'] = selected_questions if name == 'password' else session.get('password_game')
            session['email_game'] = selected_questions if name == 'email' else session.get('email_game')
            session['sms_game'] = selected_questions if name == 'sms' else session.get('sms_game')

            session['current_questions'] = selected_questions
            session['current_module'] = name
            session['current_mode'] = type_mode

            return render_template(
                'game.html',
                module_name=name,
                questions=selected_questions,
                mode=type_mode,
                scenarios=selected_questions
            )

    # ISOLATED PASSWORD GAME LOGIC
    if name == 'password' and type_mode == 'game':
        all_scenarios = generate_scenarios(name, type_mode)
        selected_questions = random.sample(all_scenarios, min(10, len(all_scenarios)))
        session['password_game'] = selected_questions
        session['password_index'] = 0
        session['password_score'] = 0
        print(f"[DEBUG] Started new password game with {len(selected_questions)} scenarios")
    # ISOLATED EMAIL GAME LOGIC
    elif name == 'email' and type_mode == 'game':
        all_scenarios = generate_scenarios(name, type_mode)
        selected_questions = random.sample(all_scenarios, min(10, len(all_scenarios)))
        session['email_game'] = selected_questions
        session['email_index'] = 0
        session['email_score'] = 0
        print(f"[DEBUG] Started new email game with {len(selected_questions)} scenarios")
    # ISOLATED SMS GAME LOGIC
    elif name == 'sms' and type_mode == 'game':
        all_scenarios = generate_scenarios(name, type_mode)
        selected_questions = random.sample(all_scenarios, min(10, len(all_scenarios)))
        session['sms_game'] = selected_questions
        session['sms_index'] = 0
        session['sms_score'] = 0
        print(f"[DEBUG] Started new SMS game with {len(selected_questions)} scenarios")
    # ISOLATED CALL GAME LOGIC
    elif name == 'call' and type_mode == 'game':
        # Call game: select 10 random call scenarios
        all_scenarios = generate_scenarios(name, type_mode)
        
        # Start new game if not active
        if 'call_game' not in session:
            # Select 10 random call scenarios
            selected = random.sample(all_scenarios, min(10, len(all_scenarios)))
            session['call_game'] = selected
            session['call_index'] = 0
            session['call_score'] = 0
            print(f"[DEBUG] Started new call game with {len(selected)} scenarios")
        
        # Get full game scenarios for template display
        selected_questions = session['call_game']
    # ISOLATED WEBSITE GAME LOGIC
    elif name == 'website' and type_mode == 'game':
        # Website game: select 10 random website scenarios
        all_scenarios = generate_scenarios(name, type_mode)
        
        # Start new game if not active
        if 'website_game' not in session:
            # Select 10 random website scenarios
            selected = random.sample(all_scenarios, min(10, len(all_scenarios)))
            session['website_game'] = selected
            session['website_index'] = 0
            session['website_score'] = 0
            print(f"[DEBUG] Started new website game with {len(selected)} scenarios")
        
        # Get all game scenarios for JavaScript handling
        selected_questions = session['website_game']
    # ISOLATED LINK GAME LOGIC
    elif name == 'link' and type_mode == 'game':
        # Link game: select 10 random link scenarios
        all_scenarios = generate_scenarios(name, type_mode)
        
        # Start new game if not active
        if 'link_game' not in session:
            # Select 10 random link scenarios
            selected = random.sample(all_scenarios, min(10, len(all_scenarios)))
            session['link_game'] = selected
            session['link_index'] = 0
            session['link_score'] = 0
            print(f"[DEBUG] Started new link game with {len(selected)} scenarios")
        
        # Get all game scenarios for JavaScript handling
        selected_questions = session['link_game']
    # ISOLATED UPI GAME LOGIC
    elif name == 'upi' and type_mode == 'game':
        # UPI game: select 10 random UPI scenarios
        all_scenarios = generate_scenarios(name, type_mode)
        
        # Start new game if not active
        if 'upi_game' not in session:
            # Select 10 random UPI scenarios
            selected = random.sample(all_scenarios, min(10, len(all_scenarios)))
            session['upi_game'] = selected
            session['upi_index'] = 0
            session['upi_score'] = 0
            print(f"[DEBUG] Started new UPI game with {len(selected)} scenarios")
        
        # Get full game scenarios for template display
        selected_questions = session['upi_game']
    else:
        # Generate scenarios from JSON for specific module
        selected_questions = generate_scenarios(name, type_mode)

        # If no scenarios, show empty state
        if not selected_questions:
            selected_questions = []
        elif type_mode == 'quiz' and name in ['password', 'email', 'sms', 'upi', 'call', 'social', 'website', 'wifi', 'download', 'privacy']:
            valid_quiz_questions = normalize_quiz_questions(selected_questions)
            selected_questions = random.sample(valid_quiz_questions, min(10, len(valid_quiz_questions)))
        # For other game modes, balance safe/unsafe
        elif type_mode == 'game':
            selected_questions = select_scenarios_for_game(selected_questions, min(10, len(selected_questions)))

    # Store in session for verification
    session['current_questions'] = selected_questions
    session['current_module'] = name
    session['current_mode'] = type_mode

    if type_mode == 'game' and name in ['password', 'email', 'sms']:
        return render_template(
            'game.html',
            module_name=name,
            questions=selected_questions,
            mode=type_mode,
            scenarios=selected_questions
        )

    return render_template(
        'module.html',
        module_name=name,
        questions=selected_questions,
        mode=type_mode,
        scenarios=selected_questions
    )

@app.route("/certificate")
def certificate():
    """Render the PDF generation certificate page."""
    username = session.get('current_user') or session.get('username')
    if not username:
        return redirect(url_for('login'))
        
    users_file = "users.json"
    try:
        with open(users_file, "r") as f:
            users_data = json.load(f)
            user = users_data.get(username, {})
    except (FileNotFoundError, json.JSONDecodeError):
        user = {}

    score = user.get("full_test", {}).get("score", 0)

    return render_template("certificate.html",
        username=username,
        score=score,
        date=datetime.now().strftime("%d-%m-%Y")
    )

@app.route('/validate_password', methods=['POST'])
def validate_password():
    """Validate password for password game (isolated to password module only)."""
    data = request.get_json()
    password = data.get('password', '')
    
    # Check if password game is active
    if 'password_game' not in session or 'password_index' not in session:
        return {"correct": False, "message": "No active password game"}
    
    game_scenarios = session['password_game']
    current_index = session['password_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    rule = scenario.get('rule', '')
    
    # Validate password against rule
    correct = validate_password_rule(password, rule)
    
    if correct:
        # Increase score and move to next
        session['password_score'] = session.get('password_score', 0) + 10
        session['password_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['password_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['password_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "Password Security",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("Password Security", score)
            
            # Update user data
            if 'user_data' not in session:
                session['user_data'] = {"modules": {}}
            if 'password' not in session['user_data']['modules']:
                session['user_data']['modules']['password'] = {}
            session['user_data']['modules']['password']['game_done'] = True
            
            # Clear password game session
            session.pop('password_game', None)
            session.pop('password_index', None)
            session.pop('password_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/validate_email', methods=['POST'])
def validate_email():
    """Validate email game answer (isolated to email module only)."""
    data = request.get_json()
    user_answer = data.get('answer', '')
    
    # Check if email game is active
    if 'email_game' not in session or 'email_index' not in session:
        return {"correct": False, "message": "No active email game"}
    
    game_scenarios = session['email_game']
    current_index = session['email_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    correct_answer = scenario.get('answer', '')
    
    # Check if answer matches
    if user_answer and correct_answer:
        correct = user_answer.strip().lower() == str(correct_answer).strip().lower()
    else:
        correct = False
    
    if correct:
        # Increase score and move to next
        session['email_score'] = session.get('email_score', 0) + 10
        session['email_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['email_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['email_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "Email Phishing",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("Email Phishing", score)
            
            # Clear email game session
            session.pop('email_game', None)
            session.pop('email_index', None)
            session.pop('email_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/validate_sms', methods=['POST'])
def validate_sms():
    """Validate SMS game answer (isolated to SMS module only)."""
    data = request.get_json()
    user_answer = data.get('answer', '')
    
    # Check if SMS game is active
    if 'sms_game' not in session or 'sms_index' not in session:
        return {"correct": False, "message": "No active SMS game"}
    
    game_scenarios = session['sms_game']
    current_index = session['sms_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    correct_answer = scenario.get('answer', '')
    
    # Check if answer matches
    if user_answer and correct_answer:
        correct = user_answer.strip().lower() == str(correct_answer).strip().lower()
    else:
        correct = False
    
    if correct:
        # Increase score and move to next
        session['sms_score'] = session.get('sms_score', 0) + 10
        session['sms_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['sms_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['sms_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "SMS Scam",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("SMS Scam", score)
            
            # Clear SMS game session
            session.pop('sms_game', None)
            session.pop('sms_index', None)
            session.pop('sms_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/validate_call', methods=['POST'])
def validate_call():
    """Validate call game answer (isolated to call module only)."""
    data = request.get_json()
    user_answer = data.get('answer', '')
    
    # Check if call game is active
    if 'call_game' not in session or 'call_index' not in session:
        return {"correct": False, "message": "No active call game"}
    
    game_scenarios = session['call_game']
    current_index = session['call_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    correct_answer = scenario.get('answer', '')
    
    # Check if answer matches
    if user_answer and correct_answer:
        correct = user_answer.strip().lower() == str(correct_answer).strip().lower()
    else:
        correct = False
    
    if correct:
        # Increase score and move to next
        session['call_score'] = session.get('call_score', 0) + 10
        session['call_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['call_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['call_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "Call Fraud",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("Call Fraud", score)
            
            # Clear call game session
            session.pop('call_game', None)
            session.pop('call_index', None)
            session.pop('call_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/validate_website', methods=['POST'])
def validate_website():
    """Validate website game answer (isolated to website module only)."""
    data = request.get_json()
    user_index = data.get('answer', '')
    
    # Check if website game is active
    if 'website_game' not in session or 'website_index' not in session:
        return {"correct": False, "message": "No active website game"}
    
    game_scenarios = session['website_game']
    current_index = session['website_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    options = scenario.get("options", [])
    correct_answer = scenario.get("answer")
    
    try:
        selected_option = options[int(user_index)]
    except:
        selected_option = ""
    
    if selected_option.strip().lower() == str(correct_answer).strip().lower():
        session['website_score'] = session.get('website_score', 0) + 10
        session['website_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['website_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['website_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "Website Safety",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("Website Safety", score)
            
            # Clear website game session
            session.pop('website_game', None)
            session.pop('website_index', None)
            session.pop('website_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/validate_link', methods=['POST'])
def validate_link():
    """Validate link game answer (isolated to link module only)."""
    data = request.get_json()
    question_type = data.get('type', 'unknown')
    
    # Check if link game is active
    if 'link_game' not in session or 'link_index' not in session:
        return {"correct": False, "message": "No active link game"}
    
    game_scenarios = session['link_game']
    current_index = session['link_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    correct_answer = scenario.get("answer", "")
    
    correct = False
    
    if question_type == 'input':
        # Input type: compare user input with answer
        user_input = data.get('answer', '').strip().lower()
        correct_answer_lower = str(correct_answer).strip().lower()
        correct = user_input == correct_answer_lower
    elif question_type in ['spot', 'choose']:
        # Button type: compare selected option with correct answer
        user_index = data.get('answer', '')
        options = scenario.get("options", [])
        try:
            selected_option = options[int(user_index)]
        except:
            selected_option = ""
        
        if selected_option.strip().lower() == str(correct_answer).strip().lower():
            correct = True
    
    if correct:
        session['link_score'] = session.get('link_score', 0) + 10
        session['link_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['link_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['link_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "Link Detection",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("Link Detection", score)
            
            # Clear link game session
            session.pop('link_game', None)
            session.pop('link_index', None)
            session.pop('link_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/validate_upi', methods=['POST'])
def validate_upi():
    """Validate UPI game answer (isolated to UPI module only)."""
    data = request.get_json()
    user_index = data.get('answer', '')
    
    # Check if UPI game is active
    if 'upi_game' not in session or 'upi_index' not in session:
        return {"correct": False, "message": "No active UPI game"}
    
    game_scenarios = session['upi_game']
    current_index = session['upi_index']
    
    # Check if game is completed
    if current_index >= len(game_scenarios):
        return {"correct": False, "message": "Game already completed"}
    
    # Get current scenario
    scenario = game_scenarios[current_index]
    options = scenario.get("options", [])
    correct_answer = scenario.get("answer")
    
    try:
        selected_option = options[int(user_index)]
    except:
        selected_option = ""
    
    if selected_option.strip().lower() == str(correct_answer).strip().lower():
        session['upi_score'] = session.get('upi_score', 0) + 10
        session['upi_index'] = current_index + 1
        
        # Check if game is complete (all 10 scenarios done)
        if session['upi_index'] >= len(game_scenarios):
            # Game complete - save result
            score = session['upi_score']
            results_data = load_json(RESULTS_FILE)
            if 'history' not in results_data:
                results_data['history'] = []
            
            new_result = {
                "module": "UPI / OTP Fraud",
                "score": score,
                "risk": "Low Risk ✅" if score >= 70 else "Medium Risk ⚡" if score >= 40 else "High Risk ⚠️",
                "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            }
            results_data['history'].append(new_result)
            save_json(RESULTS_FILE, results_data)
            save_user_result("UPI / OTP Fraud", score)
            
            # Clear UPI game session
            session.pop('upi_game', None)
            session.pop('upi_index', None)
            session.pop('upi_score', None)
            
            return {"correct": True, "complete": True, "score": score}
        else:
            return {"correct": True, "next": True}
    else:
        return {"correct": False}

@app.route('/submit', methods=['POST'])
def submit():
    """Handle quiz mode submission and calculate score."""
    if 'current_questions' not in session or 'current_module' not in session:
        return redirect(url_for('dashboard'))

    questions = session['current_questions']
    module_name = session['current_module']
    user_answers = request.form

    total = 0
    correct = 0
    weak_areas = {}

    for i, q in enumerate(questions):
        if not q or not isinstance(q, dict):
            continue
        if 'correct' not in q and 'answer' not in q:
            continue

        user_ans = user_answers.get(f'q_{i}', '').strip()
        correct_ans = str(q.get('answer', q.get('correct', ''))).strip()
        is_correct = bool(user_ans and correct_ans and normalize_text(user_ans) == normalize_text(correct_ans))

        total += 1
        if is_correct:
            correct += 1
        else:
            mod_key = normalize_module_label(q.get('module', module_name))
            weak_areas[mod_key] = weak_areas.get(mod_key, 0) + 1

    wrong = total - correct
    score = int((correct / total) * 100) if total > 0 else 0

    suggestions = _build_suggestions(weak_areas)

    if score <= 40:
        risk = "High Risk ⚠️"
    elif score <= 70:
        risk = "Medium Risk ⚡"
    else:
        risk = "Low Risk ✅"

    module_label = normalize_module_label(module_name)

    # Update user data
    if 'user_data' not in session:
        session['user_data'] = {"modules": {}}
    if 'modules' not in session['user_data']:
        session['user_data']['modules'] = {}
    if module_name not in session['user_data']['modules']:
        session['user_data']['modules'][module_name] = {}
    session['user_data']['modules'][module_name]['quiz_score'] = score
    session['user_data']['modules'][module_name]['quiz_done'] = True

    save_user_result(module_label, score)

    persistent_results = load_json(RESULTS_FILE)
    if 'history' not in persistent_results:
        persistent_results['history'] = []
    persistent_results['history'].append({
        "module": module_label,
        "score": score,
        "risk": risk,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    save_json(RESULTS_FILE, persistent_results)

    session.pop('current_questions', None)
    session.pop('current_module', None)

    return render_template(
        'result.html',
        score=score,
        total=total,
        correct=correct,
        wrong=wrong,
        weak_areas=weak_areas,
        suggestions=suggestions,
        module=module_label,
        mode='quiz',
        risk=risk
    )


@app.route('/submit_game_result', methods=['POST'])
def submit_game_result():
    """Handle game mode submission from scenario play (game.html and module.html endGame)."""
    module_name = request.form.get('module', '')
    score_raw = safe_int(request.form.get('score', '0'))
    total = safe_int(request.form.get('total_questions', '10'))
    if total <= 0:
        total = 10

    module_label = normalize_module_label(module_name)

    # Each correct answer = 10 points
    correct = max(0, score_raw // 10) if score_raw > 0 else 0
    if correct > total:
        correct = total
    wrong = total - correct
    score_pct = int((correct / total) * 100) if total > 0 else 0

    weak_areas = {}
    if wrong > 0:
        weak_areas[module_label] = wrong

    suggestions = _build_suggestions(weak_areas)

    if score_pct <= 40:
        risk = "High Risk ⚠️"
    elif score_pct <= 70:
        risk = "Medium Risk ⚡"
    else:
        risk = "Low Risk ✅"

    if 'user_data' not in session:
        session['user_data'] = {"modules": {}}
    if 'modules' not in session['user_data']:
        session['user_data']['modules'] = {}
    if module_name not in session['user_data']['modules']:
        session['user_data']['modules'][module_name] = {}
    session['user_data']['modules'][module_name]['game_done'] = True

    save_user_result(module_label, score_pct)

    persistent_results = load_json(RESULTS_FILE)
    if 'history' not in persistent_results:
        persistent_results['history'] = []
    persistent_results['history'].append({
        "module": module_label,
        "score": score_pct,
        "risk": risk,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    save_json(RESULTS_FILE, persistent_results)

    session.pop('current_questions', None)
    session.pop('current_module', None)

    return render_template(
        'result.html',
        score=score_pct,
        total=total,
        correct=correct,
        wrong=wrong,
        weak_areas=weak_areas,
        suggestions=suggestions,
        module=module_label,
        mode='game',
        risk=risk
    )


@app.route('/submit_game', methods=['POST'])
def submit_game():
    """Handle game mode submission from module page (module.html) via fetch."""
    data = request.get_json() or {}
    module_name = data.get('module', '')
    score = safe_int(data.get('score', 0))

    module_label = normalize_module_label(module_name)

    if score <= 40:
        risk = "High Risk ⚠️"
    elif score <= 70:
        risk = "Medium Risk ⚡"
    else:
        risk = "Low Risk ✅"

    if 'user_data' not in session:
        session['user_data'] = {"modules": {}}
    if 'modules' not in session['user_data']:
        session['user_data']['modules'] = {}
    if module_name not in session['user_data']['modules']:
        session['user_data']['modules'][module_name] = {}
    session['user_data']['modules'][module_name]['game_done'] = True

    save_user_result(module_label, score)

    persistent_results = load_json(RESULTS_FILE)
    if 'history' not in persistent_results:
        persistent_results['history'] = []
    persistent_results['history'].append({
        "module": module_label,
        "score": score,
        "risk": risk,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })
    save_json(RESULTS_FILE, persistent_results)

    return {"status": "ok", "redirect": "/dashboard"}

@app.route('/history')
def history():
    """History page route."""
    history_data = session.get('user_data', {}).get('history', [])
    return render_template('history.html', history=history_data)

@app.route('/performance/<module>')
def performance(module):
    user_data = session.get('user_data', {})
    module_data = user_data.get('modules', {}).get(module, {})
    quiz_score = module_data.get('quiz_score', 'Not taken')
    quiz_done = module_data.get('quiz_done', False)
    game_done = module_data.get('game_done', False)
    return render_template('performance.html', module=module, quiz_score=quiz_score, quiz_done=quiz_done, game_done=game_done)

@app.route('/robot_intro', methods=['GET', 'POST'])
def robot_intro():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        if username:
            sync_user_session(username)
            return redirect('/dashboard')
        return redirect('/robot_intro')
    return render_template('robot_intro.html')

@app.route('/result')
def result():
    """Result page route for game mode (via GET redirect)."""
    score = request.args.get('score', 0, type=int)
    module = request.args.get('module', 'Unknown')
    mode = request.args.get('mode', 'game')
    total = request.args.get('total', 10, type=int)
    module_label = normalize_module_label(module)

    correct = max(0, score // 10) if score > 0 else 0
    if correct > total:
        correct = total
    wrong = total - correct
    score_pct = int((correct / total) * 100) if total > 0 else 0

    if score_pct <= 40:
        risk = "High Risk ⚠️"
    elif score_pct <= 70:
        risk = "Medium Risk ⚡"
    else:
        risk = "Low Risk ✅"

    weak_areas = {}
    if wrong > 0:
        weak_areas[module_label] = wrong

    suggestions = _build_suggestions(weak_areas)

    return render_template(
        'result.html',
        score=score_pct,
        total=total,
        correct=correct,
        wrong=wrong,
        weak_areas=weak_areas,
        suggestions=suggestions,
        module=module_label,
        mode=mode,
        risk=risk
    )

@app.route('/reset')
def reset():
    """Reset the history by clearing results.json."""
    save_json(RESULTS_FILE, {'history': []})
    return redirect(url_for('history'))

def get_available_port(preferred_port=5000):
    """Use the preferred port when available, otherwise fall back safely."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if sock.connect_ex(("127.0.0.1", preferred_port)) != 0:
            return preferred_port
    return 5001


def open_browser(port):
    """Open the local Flask app after the server has had time to start."""
    webbrowser.open(f"http://127.0.0.1:{port}")


if __name__ == '__main__':
    port = get_available_port(5000)
    debug_mode = True

    # In debug mode, only open the browser from the reloader child process.
    should_open_browser = not debug_mode or os.environ.get("WERKZEUG_RUN_MAIN") == "true"
    if should_open_browser:
        threading.Timer(1.5, open_browser, args=(port,)).start()

    app.run(host='127.0.0.1', port=port, debug=debug_mode)
