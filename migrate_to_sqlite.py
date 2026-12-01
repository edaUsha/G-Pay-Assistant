
import sqlite3
import pandas as pd
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"

DB_PATH = DATA_DIR / "pending_transactions.db"
USERS_CSV = DATA_DIR / "users.csv"
TRANSACTIONS_CSV = DATA_DIR / "transactions.csv"


def migrate():

    if not USERS_CSV.exists() or not TRANSACTIONS_CSV.exists():
        raise FileNotFoundError("Required CSV files are missing.")

    users_df = pd.read_csv(USERS_CSV)
    transactions_df = pd.read_csv(TRANSACTIONS_CSV)

    if users_df["user_id"].duplicated().any():
        raise ValueError("Duplicate user IDs found.")

    if not {"user_id", "balance", "currency", "password"}.issubset(users_df.columns):
        raise ValueError("Unexpected users.csv structure.")

    required_txn_columns = {
        "timestamp", "transaction_id", "sender", "receiver",
        "sent_amount", "sent_currency", "received_amount",
        "received_currency", "exchange_rate"
    }

    if not required_txn_columns.issubset(transactions_df.columns):
        raise ValueError("Unexpected transactions.csv structure.")

    with sqlite3.connect(DB_PATH) as conn:

        conn.execute("PRAGMA foreign_keys = ON")

        # Account table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id TEXT PRIMARY KEY,
                balance REAL NOT NULL CHECK(balance >= 0),
                currency TEXT NOT NULL,
                password TEXT NOT NULL
            )
        """)

        # Completed transaction table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transactions (
                transaction_id TEXT PRIMARY KEY,
                timestamp TEXT NOT NULL,
                sender TEXT NOT NULL,
                receiver TEXT NOT NULL,
                sent_amount REAL NOT NULL,
                sent_currency TEXT NOT NULL,
                received_amount REAL NOT NULL,
                received_currency TEXT NOT NULL,
                exchange_rate REAL NOT NULL,
                FOREIGN KEY(sender) REFERENCES users(user_id),
                FOREIGN KEY(receiver) REFERENCES users(user_id)
            )
        """)

        # Pending transaction table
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

        # Preserve existing records; do not overwrite existing SQLite data.
        if conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:

            for row in users_df.to_dict(orient="records"):
                conn.execute("""
                    INSERT INTO users
                    (user_id, balance, currency, password)
                    VALUES (?, ?, ?, ?)
                """, (
                    row["user_id"],
                    float(row["balance"]),
                    row["currency"],
                    str(row["password"])
                ))

        if conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0:

            for row in transactions_df.to_dict(orient="records"):
                conn.execute("""
                    INSERT INTO transactions (
                        transaction_id, timestamp, sender, receiver,
                        sent_amount, sent_currency, received_amount,
                        received_currency, exchange_rate
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    str(row["transaction_id"]),
                    str(row["timestamp"]),
                    row["sender"],
                    row["receiver"],
                    float(row["sent_amount"]),
                    row["sent_currency"],
                    float(row["received_amount"]),
                    row["received_currency"],
                    float(row["exchange_rate"])
                ))

    print("SQLite migration completed.")

    with sqlite3.connect(DB_PATH) as conn:
        print("\nMigrated users:")
        for row in conn.execute(
            "SELECT user_id, balance, currency FROM users"
        ):
            print(row)

        print("\nCompleted transactions:",
              conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0])

        print("Pending transactions:",
              conn.execute("SELECT COUNT(*) FROM pending_transactions").fetchone()[0])


if __name__ == "__main__":
    migrate()
