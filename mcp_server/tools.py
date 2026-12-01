
import math

from ledger import (
    get_user,
    get_transaction_history as fetch_transaction_history,
    run_rule_based_checks,
    execute_transfer_db
)

from transaction_service import (
    create_pending_transaction,
    confirm_transaction,
    get_pending_transaction,
    verify_otp,
    execute_pending_transaction
)


# --------------------------------------------------
# CHECK BALANCE
# --------------------------------------------------

def check_balance(user_id: str):
    """Retrieve the authenticated user's account balance."""

    user = get_user(user_id)

    if not user:
        return {
            "success": False,
            "message": "User not found."
        }

    return {
        "success": True,
        "user_id": user_id,
        "balance": float(user["balance"]),
        "currency": user["currency"]
    }


# --------------------------------------------------
# TRANSACTION HISTORY
# --------------------------------------------------

def get_transaction_history(user_id: str, limit: int = 5):
    """Retrieve recent transactions involving the authenticated user."""

    user = get_user(user_id)

    if not user:
        return {
            "success": False,
            "message": "User not found."
        }

    try:
        limit = int(limit)
    except (TypeError, ValueError):
        limit = 5

    limit = max(1, min(limit, 20))

    transactions = fetch_transaction_history(
        user_id,
        limit
    )

    return {
        "success": True,
        "user_id": user_id,
        "transactions": transactions
    }


# --------------------------------------------------
# CREATE PAYMENT
# --------------------------------------------------

def create_payment(receiver_id: str, amount: float, user_id: str):
    """
    Initiate a payment for the authenticated user.

    Below ₹25,000:
        Execute immediately.

    ₹25,000 and above:
        Create a pending transaction requiring confirmation.
    """

    # Validate amount.
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return {
            "success": False,
            "message": "Invalid payment amount."
        }

    if not math.isfinite(amount) or amount <= 0:
        return {
            "success": False,
            "message": "Payment amount must be positive and valid."
        }

    # Validate recipient.
    if not isinstance(receiver_id, str) or not receiver_id.strip():
        return {
            "success": False,
            "message": "Please provide a valid recipient."
        }

    receiver_id = receiver_id.strip().upper()

    # Validate sender, recipient and balance.
    status, message = run_rule_based_checks(
        user_id,
        receiver_id,
        amount
    )

    if status != "PASS":
        return {
            "success": False,
            "message": message
        }

    # ----------------------------------------------
    # BELOW ₹25,000: DIRECT EXECUTION
    # ----------------------------------------------

    if amount < 25000:

        try:
            transaction_id = execute_transfer_db(
                user_id,
                receiver_id,
                amount
            )

            return {
                "success": True,
                "status": "completed",
                "transaction_id": transaction_id,
                "receiver": receiver_id,
                "amount": amount,
                "currency": "INR",
                "message": "Payment completed successfully."
            }

        except Exception:
            return {
                "success": False,
                "message": "Payment could not be completed."
            }

    # ----------------------------------------------
    # ₹25,000 AND ABOVE: PENDING TRANSACTION
    # ----------------------------------------------

    try:
        transaction_id = create_pending_transaction(
            user_id,
            receiver_id,
            amount
        )

        return {
            "success": True,
            "status": "awaiting_first_confirmation",
            "transaction_id": transaction_id,
            "receiver": receiver_id,
            "amount": amount,
            "currency": "INR",
            "next_action": "confirm_payment",
            "message": "Payment requires your confirmation."
        }

    except Exception:
        return {
            "success": False,
            "message": "Unable to initiate payment."
        }


# --------------------------------------------------
# FIRST CONFIRMATION
# --------------------------------------------------

def confirm_payment(transaction_id: str, user_id: str):
    """
    Process the user's first confirmation.

    ₹25,000–₹1,00,000:
        Confirm and execute atomically.

    Above ₹1,00,000:
        Generate OTP and wait for verification.
    """

    transaction = get_pending_transaction(
        transaction_id,
        user_id
    )

    if not transaction:
        return {
            "success": False,
            "message": "Transaction not found."
        }

    if transaction["status"] != "awaiting_first_confirmation":
        return {
            "success": False,
            "status": transaction["status"],
            "message": "Transaction is not awaiting confirmation."
        }

    success, message = confirm_transaction(
        transaction_id,
        user_id
    )

    if not success:
        return {
            "success": False,
            "message": message
        }

    # Retrieve the updated transaction.
    transaction = get_pending_transaction(
        transaction_id,
        user_id
    )

    if not transaction:
        return {
            "success": False,
            "message": "Transaction not found."
        }

    # ----------------------------------------------
    # ABOVE ₹1,00,000: OTP REQUIRED
    # ----------------------------------------------

    if transaction["status"] == "awaiting_otp":

        return {
            "success": True,
            "status": "awaiting_otp",
            "transaction_id": transaction_id,
            "receiver": transaction["receiver"],
            "amount": transaction["amount"],
            "next_action": "verify_payment_otp",
            "message": "Confirmation received. OTP verification is required."
        }

    # ----------------------------------------------
    # ₹25,000–₹1,00,000: ATOMIC EXECUTION
    # ----------------------------------------------

    if transaction["status"] == "confirmed":

        try:
            result = execute_pending_transaction(
                transaction_id,
                user_id
            )

            return {
                **result,
                "next_action": None
            }

        except Exception:
            return {
                "success": False,
                "status": "confirmed",
                "transaction_id": transaction_id,
                "message": (
                    "Payment was confirmed but execution failed. "
                    "You can retry using execute_payment."
                ),
                "next_action": "execute_payment"
            }

    return {
        "success": False,
        "status": transaction["status"],
        "message": "Unexpected transaction state."
    }


# --------------------------------------------------
# VERIFY PAYMENT OTP
# --------------------------------------------------

def verify_payment_otp(
    transaction_id: str,
    entered_otp: str,
    user_id: str
):
    """Verify OTP for the authenticated user's pending payment."""

    if not isinstance(entered_otp, str):
        return {
            "success": False,
            "message": "Invalid OTP."
        }

    if not entered_otp.isdigit() or len(entered_otp) != 6:
        return {
            "success": False,
            "message": "Enter a valid six-digit OTP."
        }

    success, message = verify_otp(
        transaction_id,
        user_id,
        entered_otp
    )

    transaction = get_pending_transaction(
        transaction_id,
        user_id
    )

    if not transaction:
        return {
            "success": False,
            "message": "Transaction not found.",
            "status": "not_found"
        }

    if not success:
        return {
            "success": False,
            "message": message,
            "status": transaction["status"]
        }

    return {
        "success": True,
        "transaction_id": transaction_id,
        "status": transaction["status"],
        "receiver": transaction["receiver"],
        "amount": transaction["amount"],
        "next_action": "final_confirm_payment",
        "message": (
            "OTP verified successfully. "
            "Final payment confirmation is required."
        )
    }


# --------------------------------------------------
# FINAL CONFIRMATION AFTER OTP
# --------------------------------------------------

def final_confirm_payment(transaction_id: str, user_id: str):
    """
    Process the user's final confirmation after OTP verification.

    Payment executes only when the transaction is in otp_verified state.
    """

    transaction = get_pending_transaction(
        transaction_id,
        user_id
    )

    if not transaction:
        return {
            "success": False,
            "message": "Transaction not found."
        }

    if transaction["status"] != "otp_verified":
        return {
            "success": False,
            "status": transaction["status"],
            "message": "OTP verification and final confirmation are required."
        }

    if transaction["amount"] <= 100000:
        return {
            "success": False,
            "message": "Final OTP confirmation is not applicable to this payment."
        }

    try:
        result = execute_pending_transaction(
            transaction_id,
            user_id
        )

        return {
            **result,
            "message": "Final confirmation received. Payment completed successfully."
        }

    except Exception:
        return {
            "success": False,
            "status": "otp_verified",
            "transaction_id": transaction_id,
            "message": (
                "Final confirmation was received, but payment execution failed."
            )
        }


# --------------------------------------------------
# RETRY CONFIRMED PAYMENT
# --------------------------------------------------

def execute_payment(transaction_id: str, user_id: str):
    """
    Retry execution of an already-confirmed mid-tier payment.

    This function cannot execute an unconfirmed payment.
    """

    transaction = get_pending_transaction(
        transaction_id,
        user_id
    )

    if not transaction:
        return {
            "success": False,
            "message": "Transaction not found."
        }

    if transaction["status"] != "confirmed":
        return {
            "success": False,
            "status": transaction["status"],
            "message": "Only confirmed payments can be retried."
        }

    if not (25000 <= transaction["amount"] <= 100000):
        return {
            "success": False,
            "message": "This retry operation is only for mid-tier payments."
        }

    try:
        return execute_pending_transaction(
            transaction_id,
            user_id
        )

    except Exception:
        return {
            "success": False,
            "status": transaction["status"],
            "transaction_id": transaction_id,
            "message": "Payment execution failed. Please try again."
        }
