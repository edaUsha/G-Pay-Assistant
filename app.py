
import os
import math
import asyncio

from flask import (Flask,render_template,request,redirect,url_for,session,jsonify)

from ledger import (init_mock_databases,run_rule_based_checks,execute_transfer_db,create_user,get_user,update_user_password)

from ai_agent.agent import process_message

from transaction_service import (create_pending_transaction,get_pending_transaction,confirm_transaction,verify_otp,update_transaction,execute_pending_transaction)
from werkzeug.security import (
    check_password_hash,
    generate_password_hash, 
)
import hmac
import os
from dotenv import load_dotenv

load_dotenv()
# --------------------------------------------------
# FLASK CONFIGURATION
# --------------------------------------------------

app = Flask(__name__)

app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")

if not app.config["SECRET_KEY"]:
    raise RuntimeError("Flask SECRET_KEY is not configured.")

app.config.update(
    SESSION_COOKIE_HTTPONLY=True, #Prevents JavaScript from reading the session cookie.
    SESSION_COOKIE_SAMESITE="Lax", #Provides protection against some cross-site cookie attacks.
    SESSION_COOKIE_SECURE=False, #Restricts cookies to HTTPS when enabled.
    PERMANENT_SESSION_LIFETIME=1800 #Sets a 30-minute permanent-session lifetime.
)

# Transaction security thresholds (INR)
CONFIRMATION_LIMIT = 25000
OTP_LIMIT = 100000

# Verify that the SQLite database is initialized.
init_mock_databases()


# --------------------------------------------------
# HOME AND AUTHENTICATION
# --------------------------------------------------

@app.route('/')
def root():
    if 'user_id' in session:
        return redirect(url_for('home_menu'))

    return render_template(
        'index.html',
        screen='desktop_6'
    )


@app.route('/register-screen')
def register_screen():
    """Render the account creation screen."""

    return render_template(
        'index.html',
        screen='register'
    )


@app.route('/register', methods=['POST'])
def handle_registration():
    """Create a new user account in SQLite."""

    reg_user = request.form.get(
        'reg_username', ''
    ).strip().upper()

    reg_pass = request.form.get(
        'reg_password', ''
    ).strip()

    if not reg_user or not reg_pass:
        return render_template(
            'index.html',
            screen='desktop_6',
            msg_error="Fields cannot be blank."
        )

    success, message = create_user(
        user_id=reg_user,
        password=reg_pass,
        initial_balance=1000.00,
        currency='INR'
    )

    if not success:
        return render_template(
            'index.html',
            screen='desktop_6',
            msg_error=message
        )

    return render_template(
        'index.html',
        screen='desktop_6',
        msg_success="Profile Created! You can now log in."
    )


@app.route('/login', methods=['POST'])
def login_auth():
    """Authenticate an existing user."""

    username = request.form.get(
        'username', ''
    ).strip().upper()

    password = request.form.get(
        'password', ''
    ).strip()

    user = get_user(username)

    if not user:
        return render_template(
            'index.html',
            screen='desktop_6',
            msg_error="Invalid Credentials. Try Again."
        )

    stored_password = str(user['password'])

    # Detect existing Werkzeug password hashes.
    is_hashed = stored_password.startswith(
        ('scrypt:', 'pbkdf2:')
    )

    if is_hashed:
        password_valid = check_password_hash(
            stored_password, password
        )
    else:
        # Support existing accounts during migration.
        password_valid = hmac.compare_digest(
            stored_password, password
        )

        if password_valid:
            new_hash = generate_password_hash(password)
            update_user_password(username, new_hash)

    if password_valid:
        session.clear()
        session['user_id'] = username

        return redirect(url_for('home_menu'))

    return render_template(
        'index.html',
        screen='desktop_6',
        msg_error="Invalid Credentials. Try Again."
    )


@app.route('/home')
def home_menu():
    if 'user_id' not in session:
        return redirect(url_for('root'))

    return render_template(
        'index.html',
        screen='desktop_1'
    )


@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('root'))


# --------------------------------------------------
# PAYMENT AND BALANCE SCREENS
# --------------------------------------------------

@app.route('/pay-screen')
def pay_screen():
    if 'user_id' not in session:
        return redirect(url_for('root'))

    return render_template(
        'index.html',
        screen='desktop_2'
    )


@app.route('/check-balance')
def check_balance():
    if 'user_id' not in session:
        return redirect(url_for('root'))

    user = get_user(session['user_id'])

    if not user:
        session.clear()
        return redirect(url_for('root'))

    return render_template(
        'index.html',
        screen='desktop_7',
        balance_val=f"{user['balance']:,.2f}",
        currency_val=user['currency']
    )


# --------------------------------------------------
# PROCESS PAYMENT
# --------------------------------------------------

@app.route('/process-payment', methods=['POST'])
def process_payment():
    if 'user_id' not in session:
        return redirect(url_for('root'))

    sender_id = session['user_id']

    receiver_id = request.form.get(
        'receiver_id', ''
    ).strip().upper()

    try:
        amount = float(
            request.form.get('amount', 0)
        )
    except (ValueError, TypeError):
        return render_template(
            'index.html',
            screen='desktop_5'
        )

    if not math.isfinite(amount) or amount <= 0:
        return render_template(
            'index.html',
            screen='desktop_5'
        )

    # Validate sender, receiver and available balance.
    rule_status, rule_msg = run_rule_based_checks(
        sender_id,
        receiver_id,
        amount
    )

    if rule_status == "REJECT":

        if rule_msg == "NOT ENOUGH BALANCE":
            return render_template(
                'index.html',
                screen='desktop_5'
            )

        elif rule_msg == "INVALID RECIPIENT":
            return render_template(
                'index.html',
                screen='desktop_4'
            )

        return render_template(
            'index.html',
            screen='desktop_5'
        )

    # ----------------------------------------------
    # BELOW ₹25,000: DIRECT EXECUTION
    # ----------------------------------------------

    if amount < CONFIRMATION_LIMIT:

        try:
            execute_transfer_db(
                sender_id,
                receiver_id,
                amount
            )

            return render_template(
                'index.html',
                screen='desktop_3',
                receiver=receiver_id
            )

        except Exception:
            app.logger.exception(
                "Direct payment execution failed"
            )

            return render_template(
                'index.html',
                screen='desktop_12'
            )

    # ----------------------------------------------
    # ₹25,000 AND ABOVE: CREATE PENDING TRANSACTION
    # ----------------------------------------------

    try:
        transaction_id = create_pending_transaction(
            sender_id,
            receiver_id,
            amount
        )

    except Exception:
        app.logger.exception(
            "Unable to create pending transaction"
        )

        return render_template(
            'index.html',
            screen='desktop_12'
        )

    session['pending_transaction_id'] = transaction_id

    # ₹25,000 to ₹1,00,000:
    # One confirmation required.

    if amount <= OTP_LIMIT:
        return render_template(
            'index.html',
            screen='desktop_14',
            receiver=receiver_id,
            amount=amount
        )

    # Above ₹1,00,000:
    # First confirmation followed by OTP.

    return render_template(
        'index.html',
        screen='desktop_15',
        receiver=receiver_id,
        amount=amount
    )


# --------------------------------------------------
# FIRST PAYMENT CONFIRMATION
# --------------------------------------------------

@app.route('/confirm-payment', methods=['POST'])
def confirm_payment():
    if 'user_id' not in session:
        return redirect(url_for('root'))

    transaction_id = session.get(
        'pending_transaction_id'
    )

    sender_id = session['user_id']

    transaction = get_pending_transaction(
        transaction_id,
        sender_id
    )

    if not transaction:
        session.pop('pending_transaction_id', None)

        return redirect(
            url_for('pay_screen')
        )

    action = request.form.get('action')

    # ----------------------------------------------
    # CANCEL PAYMENT
    # ----------------------------------------------

    if action == "cancel":

        update_transaction(
            transaction_id,
            status="cancelled"
        )

        session.pop('pending_transaction_id', None)

        return render_template(
            'index.html',
            screen='desktop_12'
        )

    if action != "confirm":
        return redirect(url_for('pay_screen'))

    if transaction['status'] != 'awaiting_first_confirmation':
        return redirect(url_for('pay_screen'))

    amount = transaction['amount']

    # Recheck recipient and balance before confirmation.
    rule_status, rule_msg = run_rule_based_checks(
        sender_id,
        transaction['receiver'],
        amount
    )

    if rule_status == "REJECT":

        update_transaction(
            transaction_id,
            status="rejected"
        )

        session.pop('pending_transaction_id', None)

        if rule_msg == "NOT ENOUGH BALANCE":
            return render_template(
                'index.html',
                screen='desktop_5'
            )

        return render_template(
            'index.html',
            screen='desktop_4'
        )

    # ----------------------------------------------
    # PROCESS FIRST CONFIRMATION
    # ----------------------------------------------

    success, message = confirm_transaction(
        transaction_id,
        sender_id
    )

    if not success:
        app.logger.warning(
            "Payment confirmation failed: %s",
            message
        )

        return redirect(url_for('pay_screen'))

    # ----------------------------------------------
    # ABOVE ₹1,00,000: OTP REQUIRED
    # ----------------------------------------------

    if amount > OTP_LIMIT:

        return render_template(
            'index.html',
            screen='desktop_17',
            receiver=transaction['receiver'],
            amount=amount
        )

    # ----------------------------------------------
    # ₹25,000 TO ₹1,00,000:
    # ATOMIC PAYMENT EXECUTION
    # ----------------------------------------------

    try:
        result = execute_pending_transaction(
            transaction_id,
            sender_id
        )

        session.pop('pending_transaction_id', None)

        return render_template(
            'index.html',
            screen='desktop_3',
            receiver=result['receiver']
        )

    except Exception:
        app.logger.exception(
            "Confirmed payment execution failed"
        )

        # The atomic execution function rolls back
        # all database changes if execution fails.
        return render_template(
            'index.html',
            screen='desktop_12'
        )


# --------------------------------------------------
# OTP VERIFICATION
# --------------------------------------------------

@app.route('/verify-otp', methods=['POST'])
def verify_otp_route():

    if 'user_id' not in session:
        return redirect(url_for('root'))

    transaction_id = session.get(
        'pending_transaction_id'
    )

    sender_id = session['user_id']

    transaction = get_pending_transaction(
        transaction_id,
        sender_id
    )

    if not transaction or transaction['status'] != 'awaiting_otp':

        session.pop('pending_transaction_id', None)

        return redirect(
            url_for('pay_screen')
        )

    entered_otp = request.form.get(
        'otp', ''
    ).strip()

    if not entered_otp.isdigit() or len(entered_otp) != 6:

        return render_template(
            'index.html',
            screen='desktop_17',
            receiver=transaction['receiver'],
            amount=transaction['amount'],
            otp_error="Enter a valid six-digit OTP."
        )

    success, message = verify_otp(
        transaction_id,
        sender_id,
        entered_otp
    )

    # IMPORTANT:
    # Fetch the transaction again because OTP verification
    # may have changed its status to expired or locked.

    updated_transaction = get_pending_transaction(
        transaction_id,
        sender_id
    )

    if not success:

        if not updated_transaction:
            session.pop('pending_transaction_id', None)

            return redirect(
                url_for('pay_screen')
            )

        if updated_transaction['status'] in [
            'otp_expired',
            'otp_locked'
        ]:

            session.pop('pending_transaction_id', None)

            return render_template(
                'index.html',
                screen='desktop_12'
            )

        return render_template(
            'index.html',
            screen='desktop_17',
            receiver=updated_transaction['receiver'],
            amount=updated_transaction['amount'],
            otp_error=message
        )

    # OTP verified successfully.
    # Do not execute the payment yet.
    # The user must provide final confirmation.

    return render_template(
        'index.html',
        screen='desktop_18',
        receiver=updated_transaction['receiver'],
        amount=updated_transaction['amount']
    )


# --------------------------------------------------
# FINAL CONFIRMATION AFTER OTP
# --------------------------------------------------

@app.route('/execute-payment', methods=['POST'])
def execute_payment():

    if 'user_id' not in session:
        return redirect(url_for('root'))

    transaction_id = session.get(
        'pending_transaction_id'
    )

    sender_id = session['user_id']

    transaction = get_pending_transaction(
        transaction_id,
        sender_id
    )

    if not transaction or transaction['status'] != 'otp_verified':

        session.pop('pending_transaction_id', None)

        return redirect(
            url_for('pay_screen')
        )

    action = request.form.get('action')

    # ----------------------------------------------
    # USER CANCELS FINAL CONFIRMATION
    # ----------------------------------------------

    if action == "cancel":

        update_transaction(
            transaction_id,
            status="cancelled"
        )

        session.pop('pending_transaction_id', None)

        return render_template(
            'index.html',
            screen='desktop_12'
        )

    if action != "confirm":
        return redirect(url_for('pay_screen'))

    # ----------------------------------------------
    # ATOMIC PAYMENT EXECUTION
    # ----------------------------------------------

    try:

        result = execute_pending_transaction(
            transaction_id,
            sender_id
        )

        session.pop('pending_transaction_id', None)

        return render_template(
            'index.html',
            screen='desktop_3',
            receiver=result['receiver']
        )

    except ValueError as error:

        app.logger.warning(
            "Payment validation failed: %s",
            error
        )

        # Keep the OTP-verified transaction available
        # for a retry if execution failed due to balance
        # or another correctable validation issue.

        return render_template(
            'index.html',
            screen='desktop_5'
            if str(error) == "NOT ENOUGH BALANCE"
            else 'desktop_12'
        )

    except Exception:

        app.logger.exception(
            "Final payment execution failed"
        )

        return render_template(
            'index.html',
            screen='desktop_12'
        )


# --------------------------------------------------
# AI ASSISTANT
# --------------------------------------------------

@app.route('/assistant')
def assistant_screen():

    if 'user_id' not in session:
        return redirect(url_for('root'))

    return render_template(
        'index.html',
        screen='desktop_8'
    )


@app.route('/assistant/chat', methods=['POST'])
def assistant_chat():

    if 'user_id' not in session:
        return jsonify({
            "success": False,
            "message": "Please log in first."
        }), 401

    data = request.get_json(silent=True) or {}

    prompt = data.get("message", "").strip()

    if not prompt:
        return jsonify({
            "success": False,
            "message": "Please enter a message."
        }), 400

    authenticated_user_id = session['user_id']

    # Maintain payment context between chat messages.
    assistant_state = session.get('assistant_state', {})

    try:

        answer = asyncio.run(
            process_message(
                prompt,
                authenticated_user_id,
                assistant_state
            )
        )

        # Save the updated payment state.
        if assistant_state:
            session['assistant_state'] = assistant_state
        else:
            session.pop('assistant_state', None)

        session.modified = True

        return jsonify({
            "success": True,
            "response": answer
        })

    except Exception:

        app.logger.exception(
            "AI assistant request failed"
        )

        return jsonify({
            "success": False,
            "message": "The assistant is temporarily unavailable."
        }), 500


# --------------------------------------------------
# START FLASK
# --------------------------------------------------

if __name__ == '__main__':

    app.run(
        debug=True,
        port=5000
    )
