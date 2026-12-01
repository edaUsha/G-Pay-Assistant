
import sqlite3
import uuid
import time
import secrets
import hashlib
import hmac
import os

from pathlib import Path
from datetime import datetime, timezone

from dotenv import load_dotenv

# --------------------------------------------------
# DATABASE CONFIGURATION
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = PROJECT_ROOT / "data" / "pending_transactions.db"

OTP_EXPIRY_SECONDS = 120
MAX_OTP_ATTEMPTS = 3


load_dotenv()

SECRET_KEY = os.environ.get("G_PAY_SECRET_KEY")

if not SECRET_KEY:
    raise RuntimeError("G_PAY_SECRET_KEY is not configured.")


def get_connection():
    """Create a connection to the shared SQLite database."""

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(
        DB_PATH,
        timeout=10
    )

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


# --------------------------------------------------
# DATABASE INITIALIZATION
# --------------------------------------------------

def init_transaction_db():
    """Create the pending transactions table if necessary."""

    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS pending_transactions (
                transaction_id TEXT PRIMARY KEY,
                sender TEXT NOT NULL,
                receiver TEXT NOT NULL,
                amount REAL NOT NULL,
                status TEXT NOT NULL,
                otp_hash TEXT,
                otp_expiry REAL,
                otp_attempts INTEGER DEFAULT 0,
                created_at REAL NOT NULL
            )
        """)


# --------------------------------------------------
# CREATE AND RETRIEVE TRANSACTIONS
# --------------------------------------------------

def create_pending_transaction(sender_id, receiver_id, amount):
    """Create a new pending transaction."""

    amount = float(amount)

    if amount <= 0 or amount != amount or amount == float("inf"):
        raise ValueError("Invalid transaction amount.")

    if sender_id == receiver_id:
        raise ValueError("Self-transfers are not allowed.")

    transaction_id = uuid.uuid4().hex

    with get_connection() as conn:
        conn.execute("""
            INSERT INTO pending_transactions (
                transaction_id,
                sender,
                receiver,
                amount,
                status,
                otp_hash,
                otp_expiry,
                otp_attempts,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            transaction_id,
            sender_id,
            receiver_id,
            amount,
            "awaiting_first_confirmation",
            None,
            None,
            0,
            time.time()
        ))

    return transaction_id


def get_pending_transaction(transaction_id, sender_id):
    """Retrieve a transaction belonging to its sender."""

    if not transaction_id:
        return None

    with get_connection() as conn:
        row = conn.execute("""
            SELECT *
            FROM pending_transactions
            WHERE transaction_id = ? AND sender = ?
        """, (
            transaction_id,
            sender_id
        )).fetchone()

    return dict(row) if row else None


def get_pending_transaction_by_id(transaction_id):
    """Retrieve a transaction by its ID."""

    if not transaction_id:
        return None

    with get_connection() as conn:
        row = conn.execute("""
            SELECT *
            FROM pending_transactions
            WHERE transaction_id = ?
        """, (transaction_id,)).fetchone()

    return dict(row) if row else None


# --------------------------------------------------
# UPDATE TRANSACTION
# --------------------------------------------------

def update_transaction(transaction_id, **fields):
    """Update permitted transaction fields."""

    allowed_fields = {
        "status",
        "otp_hash",
        "otp_expiry",
        "otp_attempts"
    }

    if not fields or not set(fields).issubset(allowed_fields):
        raise ValueError("Invalid transaction fields.")

    assignments = ", ".join(
        f"{field} = ?" for field in fields
    )

    values = list(fields.values()) + [transaction_id]

    with get_connection() as conn:
        cursor = conn.execute(
            f"""
            UPDATE pending_transactions
            SET {assignments}
            WHERE transaction_id = ?
            """,
            values
        )

    return cursor.rowcount == 1


# --------------------------------------------------
# OTP GENERATION
# --------------------------------------------------

def _create_otp_hash(otp):
    """Create an HMAC hash of the OTP."""

    return hmac.new(
        SECRET_KEY.encode(),
        otp.encode(),
        hashlib.sha256
    ).hexdigest()


def _write_simulated_otp(transaction_id, otp):
    """Write OTP to a local development-only log."""

    otp_log_path = DB_PATH.parent / "simulated_otp.log"

    with open(otp_log_path, "a", encoding="utf-8") as log:
        log.write(
            f"Transaction: {transaction_id} | OTP: {otp}\n"
        )


def generate_otp(transaction_id):
    """Generate an OTP for a transaction awaiting confirmation."""

    otp = f"{secrets.randbelow(1000000):06d}"
    otp_hash = _create_otp_hash(otp)

    conn = get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            UPDATE pending_transactions
            SET
                otp_hash = ?,
                otp_expiry = ?,
                otp_attempts = 0,
                status = 'awaiting_otp'
            WHERE transaction_id = ?
              AND status = 'awaiting_first_confirmation'
              AND amount > 100000
        """, (
            otp_hash,
            time.time() + OTP_EXPIRY_SECONDS,
            transaction_id
        ))

        if cursor.rowcount != 1:
            conn.rollback()
            return False

        conn.commit()

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()

    _write_simulated_otp(transaction_id, otp)

    return True


# --------------------------------------------------
# OTP VERIFICATION
# --------------------------------------------------

def verify_otp(transaction_id, sender_id, entered_otp):
    """Verify OTP and safely update the transaction state."""

    if not isinstance(entered_otp, str):
        return False, "Invalid OTP."

    conn = get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        transaction = conn.execute("""
            SELECT *
            FROM pending_transactions
            WHERE transaction_id = ? AND sender = ?
        """, (
            transaction_id,
            sender_id
        )).fetchone()

        if not transaction:
            conn.rollback()
            return False, "Transaction not found."

        if transaction["status"] != "awaiting_otp":
            conn.rollback()
            return False, "OTP verification is not currently available."

        if time.time() > transaction["otp_expiry"]:
            conn.execute("""
                UPDATE pending_transactions
                SET status = 'otp_expired', otp_hash = NULL
                WHERE transaction_id = ?
                  AND status = 'awaiting_otp'
            """, (transaction_id,))

            conn.commit()

            return False, "OTP expired. Please start a new transaction."

        if transaction["otp_attempts"] >= MAX_OTP_ATTEMPTS:
            conn.execute("""
                UPDATE pending_transactions
                SET status = 'otp_locked', otp_hash = NULL
                WHERE transaction_id = ?
                  AND status = 'awaiting_otp'
            """, (transaction_id,))

            conn.commit()

            return False, "Maximum OTP attempts exceeded."

        entered_hash = _create_otp_hash(entered_otp)

        if not hmac.compare_digest(
            entered_hash,
            transaction["otp_hash"]
        ):
            attempts = transaction["otp_attempts"] + 1

            if attempts >= MAX_OTP_ATTEMPTS:
                conn.execute("""
                    UPDATE pending_transactions
                    SET
                        otp_attempts = ?,
                        otp_hash = NULL,
                        status = 'otp_locked'
                    WHERE transaction_id = ?
                """, (
                    attempts,
                    transaction_id
                ))

                conn.commit()

                return False, "Maximum OTP attempts exceeded."

            conn.execute("""
                UPDATE pending_transactions
                SET otp_attempts = ?
                WHERE transaction_id = ?
            """, (
                attempts,
                transaction_id
            ))

            conn.commit()

            remaining = MAX_OTP_ATTEMPTS - attempts

            return False, (
                f"Incorrect OTP. {remaining} attempts remaining."
            )

        conn.execute("""
            UPDATE pending_transactions
            SET
                otp_hash = NULL,
                otp_expiry = NULL,
                status = 'otp_verified'
            WHERE transaction_id = ?
              AND status = 'awaiting_otp'
        """, (transaction_id,))

        conn.commit()

        return True, "OTP verified successfully."

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# --------------------------------------------------
# FIRST CONFIRMATION
# --------------------------------------------------

def confirm_transaction(transaction_id, sender_id):
    """
    Process the first confirmation.

    ₹25,000 to ₹1,00,000:
        Move to confirmed.

    Above ₹1,00,000:
        Generate OTP.
    """

    transaction = get_pending_transaction(
        transaction_id,
        sender_id
    )

    if not transaction:
        return False, "Transaction not found."

    if transaction["status"] != "awaiting_first_confirmation":
        return False, "Transaction cannot be confirmed in its current state."

    amount = transaction["amount"]

    if amount < 25000:
        return False, "This transaction does not require confirmation."

    if amount > 100000:
        if not generate_otp(transaction_id):
            return False, "Unable to generate OTP."

        return True, "OTP generated. Verification is required."

    conn = get_connection()

    try:
        conn.execute("BEGIN IMMEDIATE")

        cursor = conn.execute("""
            UPDATE pending_transactions
            SET status = 'confirmed'
            WHERE transaction_id = ?
              AND sender = ?
              AND status = 'awaiting_first_confirmation'
              AND amount >= 25000
              AND amount <= 100000
        """, (
            transaction_id,
            sender_id
        ))

        if cursor.rowcount != 1:
            conn.rollback()
            return False, "Transaction state changed. Please try again."

        conn.commit()

        return True, "Payment confirmed. Ready for execution."

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# --------------------------------------------------
# ATOMIC PAYMENT EXECUTION
# --------------------------------------------------

def execute_pending_transaction(transaction_id, sender_id):
    """
    Execute a confirmed pending transaction atomically.

    The following operations happen in ONE SQLite transaction:

    1. Verify transaction ownership and status.
    2. Validate sender and receiver.
    3. Check available balance.
    4. Deduct sender balance.
    5. Credit receiver balance.
    6. Insert completed transaction.
    7. Mark pending transaction as completed.

    If any operation fails, everything is rolled back.
    """

    conn = get_connection()

    try:
        # Acquire write lock before checking transaction state.
        conn.execute("BEGIN IMMEDIATE")

        transaction = conn.execute("""
            SELECT *
            FROM pending_transactions
            WHERE transaction_id = ? AND sender = ?
        """, (
            transaction_id,
            sender_id
        )).fetchone()

        if not transaction:
            raise ValueError("Transaction not found.")

        status = transaction["status"]
        amount = float(transaction["amount"])
        receiver_id = transaction["receiver"]

        # Only explicitly authorized states can execute.
        if status not in ("confirmed", "otp_verified"):
            raise ValueError(
                f"Transaction cannot execute from status: {status}"
            )

        # Enforce the correct confirmation level.
        if status == "confirmed" and not (25000 <= amount <= 100000):
            raise ValueError("Invalid confirmation state for this amount.")

        if status == "otp_verified" and amount <= 100000:
            raise ValueError("OTP verification is not valid for this amount.")

        if not math_is_valid_amount(amount):
            raise ValueError("Invalid transaction amount.")

        if sender_id == receiver_id:
            raise ValueError("Self-transfers are not allowed.")

        # Check sender.
        sender = conn.execute("""
            SELECT balance, currency
            FROM users
            WHERE user_id = ?
        """, (sender_id,)).fetchone()

        if not sender:
            raise ValueError("Sender account does not exist.")

        # Check receiver.
        receiver = conn.execute("""
            SELECT user_id, currency
            FROM users
            WHERE user_id = ?
        """, (receiver_id,)).fetchone()

        if not receiver:
            raise ValueError("Receiver account does not exist.")

        if sender["currency"] != "INR" or receiver["currency"] != "INR":
            raise ValueError("Only INR transactions are supported.")

        if sender["balance"] < amount:
            raise ValueError("NOT ENOUGH BALANCE")

        # Deduct sender balance.
        result = conn.execute("""
            UPDATE users
            SET balance = balance - ?
            WHERE user_id = ?
              AND balance >= ?
        """, (
            amount,
            sender_id,
            amount
        ))

        if result.rowcount != 1:
            raise ValueError("Sender balance update failed.")

        # Credit receiver balance.
        result = conn.execute("""
            UPDATE users
            SET balance = balance + ?
            WHERE user_id = ?
        """, (
            amount,
            receiver_id
        ))

        if result.rowcount != 1:
            raise ValueError("Receiver balance update failed.")

        # Use the pending transaction ID as the completed transaction ID.
        timestamp = datetime.now(timezone.utc).isoformat()

        conn.execute("""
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
        """, (
            transaction_id,
            timestamp,
            sender_id,
            receiver_id,
            amount,
            "INR",
            amount,
            "INR",
            1.0
        ))

        # Mark pending transaction completed.
        result = conn.execute("""
            UPDATE pending_transactions
            SET status = 'completed'
            WHERE transaction_id = ?
              AND sender = ?
              AND status = ?
        """, (
            transaction_id,
            sender_id,
            status
        ))

        if result.rowcount != 1:
            raise ValueError("Unable to update transaction status.")

        # Commit all changes together.
        conn.commit()

        return {
            "success": True,
            "transaction_id": transaction_id,
            "sender": sender_id,
            "receiver": receiver_id,
            "amount": amount,
            "currency": "INR",
            "status": "completed",
            "message": "Payment completed successfully."
        }

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


def math_is_valid_amount(amount):
    """Check that an amount is finite and positive."""

    return (
        isinstance(amount, (int, float))
        and amount > 0
        and amount == amount
        and amount != float("inf")
        and amount != float("-inf")
    )


# --------------------------------------------------
# INITIALIZE DATABASE
# --------------------------------------------------

init_transaction_db()
