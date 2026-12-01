
import sqlite3
import uuid
import math
from pathlib import Path
from datetime import datetime, timezone
from werkzeug.security import generate_password_hash

# Central SQLite database
PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = PROJECT_ROOT / "data" / "pending_transactions.db"


def get_connection():
    """Create a connection to the application's SQLite database."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


def init_mock_databases():
    """
    Initialize the SQLite database connection.

    The migration script has already created the required tables.
    This function deliberately does not seed or overwrite user data.
    """
    with get_connection() as conn:
        required_tables = ["users", "transactions", "pending_transactions"]

        for table in required_tables:
            result = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table' AND name = ?
                """,
                (table,)
            ).fetchone()

            if not result:
                raise RuntimeError(
                    f"Required SQLite table '{table}' does not exist."
                )

    print("[SYSTEM LOG]: SQLite database initialized successfully.")


def get_user(user_id):
    """Retrieve a user's account details from SQLite."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT user_id, balance, currency, password
            FROM users
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

    return dict(row) if row else None

def update_user_password(user_id, hashed_password):
    """Update a user's stored password hash."""

    with get_connection() as conn:
        cursor = conn.execute(
            """
            UPDATE users
            SET password = ?
            WHERE user_id = ?
            """,
            (hashed_password, user_id)
        )

    return cursor.rowcount == 1

def create_user(user_id, password, initial_balance=1000.00, currency="INR"):
    """Create a new user account with a securely hashed password."""

    if not user_id or not password:
        return False, "User ID and password cannot be blank."

    if not math.isfinite(float(initial_balance)) or initial_balance < 0:
        return False, "Invalid initial balance."

    hashed_password = generate_password_hash(password)

    try:
        with get_connection() as conn:
            conn.execute(
                """
                INSERT INTO users (user_id, balance, currency, password)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, initial_balance, currency, hashed_password)
            )

        return True, "User account created successfully."

    except sqlite3.IntegrityError:
        return False, "User ID already exists."


def run_rule_based_checks(sender_id, receiver_id, amount):
    """
    Validate sender, receiver, amount and available balance.

    Returns:
        ("PASS", "SUCCESS")
        or
        ("REJECT", error_message)
    """
    try:
        amount = float(amount)
    except (ValueError, TypeError):
        return "REJECT", "INVALID AMOUNT"

    if not math.isfinite(amount) or amount <= 0:
        return "REJECT", "INVALID AMOUNT"

    if sender_id == receiver_id:
        return "REJECT", "INVALID TRANSACTION"

    with get_connection() as conn:
        sender = conn.execute(
            "SELECT balance FROM users WHERE user_id = ?",
            (sender_id,)
        ).fetchone()

        if not sender:
            return "REJECT", "SENDER_NOT_FOUND"

        if sender["balance"] < amount:
            return "REJECT", "NOT ENOUGH BALANCE"

        receiver = conn.execute(
            "SELECT user_id FROM users WHERE user_id = ?",
            (receiver_id,)
        ).fetchone()

        if not receiver:
            return "REJECT", "INVALID RECIPIENT"

    return "PASS", "SUCCESS"


def execute_transfer_db(sender_id, receiver_id, amount):
    """
    Execute a transfer atomically.

    Balance deduction, balance addition and transaction recording
    all succeed together or are rolled back together.

    Returns the completed transaction ID.
    """
    try:
        amount = float(amount)
    except (ValueError, TypeError):
        raise ValueError("Invalid transaction amount.")

    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("Transaction amount must be positive and finite.")

    if sender_id == receiver_id:
        raise ValueError("Self-transfers are not allowed.")

    transaction_id = str(uuid.uuid4())
    timestamp = datetime.now(timezone.utc).isoformat()

    conn = get_connection()

    try:
        # Acquire a write lock before checking balances.
        conn.execute("BEGIN IMMEDIATE")

        sender = conn.execute(
            "SELECT balance FROM users WHERE user_id = ?",
            (sender_id,)
        ).fetchone()

        if not sender:
            raise ValueError("Sender account does not exist.")

        receiver = conn.execute(
            "SELECT user_id FROM users WHERE user_id = ?",
            (receiver_id,)
        ).fetchone()

        if not receiver:
            raise ValueError("Receiver account does not exist.")

        if sender["balance"] < amount:
            raise ValueError("NOT ENOUGH BALANCE")

        # Deduct money only if sufficient balance remains.
        result = conn.execute(
            """
            UPDATE users
            SET balance = balance - ?
            WHERE user_id = ? AND balance >= ?
            """,
            (amount, sender_id, amount)
        )

        if result.rowcount != 1:
            raise ValueError("Balance update failed.")

        # Credit receiver.
        result = conn.execute(
            """
            UPDATE users
            SET balance = balance + ?
            WHERE user_id = ?
            """,
            (amount, receiver_id)
        )

        if result.rowcount != 1:
            raise ValueError("Receiver balance update failed.")

        # Record completed transaction.
        conn.execute(
            """
            INSERT INTO transactions (
                transaction_id,
                timestamp,
                sender,
                receiver,
                sent_amount,
                sent_currency,
                received_amount,
                received_currency,
                exchange_rate
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                transaction_id,
                timestamp,
                sender_id,
                receiver_id,
                amount,
                "INR",
                amount,
                "INR",
                1.0
            )
        )

        conn.commit()

        return transaction_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def get_transaction_history(user_id, limit=5):
    """Retrieve the latest completed transactions involving a user."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM transactions
            WHERE sender = ? OR receiver = ?
            ORDER BY timestamp DESC
            LIMIT ?
            """,
            (user_id, user_id, limit)
        ).fetchall()

    return [dict(row) for row in rows]
