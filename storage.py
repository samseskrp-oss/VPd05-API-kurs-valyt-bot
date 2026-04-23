import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Optional


def utc_now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Trip:
    id: int
    user_id: int
    title: str
    from_country: str
    to_country: str
    from_currency: str
    to_currency: str
    rate_home_to_dest: float
    balance_home: float
    balance_dest: float
    is_active: int
    created_at: str


class Storage:
    def __init__(self, db_path: str = "bot.db") -> None:
        self.conn = sqlite3.connect(db_path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_user_id INTEGER UNIQUE NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS trips (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                from_country TEXT NOT NULL,
                to_country TEXT NOT NULL,
                from_currency TEXT NOT NULL,
                to_currency TEXT NOT NULL,
                rate_home_to_dest REAL NOT NULL,
                balance_home REAL NOT NULL DEFAULT 0,
                balance_dest REAL NOT NULL DEFAULT 0,
                is_active INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );

            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trip_id INTEGER NOT NULL,
                amount_dest REAL NOT NULL,
                amount_home REAL NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(trip_id) REFERENCES trips(id)
            );

            CREATE TABLE IF NOT EXISTS pending_conversions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tg_user_id INTEGER NOT NULL,
                trip_id INTEGER NOT NULL,
                amount_dest REAL NOT NULL,
                amount_home REAL NOT NULL,
                created_at TEXT NOT NULL,
                handled INTEGER NOT NULL DEFAULT 0
            );
            """
        )
        self.conn.commit()

    def ensure_user(self, tg_user_id: int) -> int:
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM users WHERE tg_user_id = ?", (tg_user_id,))
        row = cur.fetchone()
        if row:
            return int(row["id"])
        cur.execute(
            "INSERT INTO users (tg_user_id, created_at) VALUES (?, ?)",
            (tg_user_id, utc_now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def create_trip(
        self,
        tg_user_id: int,
        title: str,
        from_country: str,
        to_country: str,
        from_currency: str,
        to_currency: str,
        rate_home_to_dest: float,
        balance_home: float,
        balance_dest: float,
    ) -> int:
        user_id = self.ensure_user(tg_user_id)
        cur = self.conn.cursor()
        cur.execute("UPDATE trips SET is_active = 0 WHERE user_id = ?", (user_id,))
        cur.execute(
            """
            INSERT INTO trips (
                user_id, title, from_country, to_country, from_currency, to_currency,
                rate_home_to_dest, balance_home, balance_dest, is_active, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                user_id,
                title,
                from_country,
                to_country,
                from_currency.upper(),
                to_currency.upper(),
                rate_home_to_dest,
                balance_home,
                balance_dest,
                utc_now(),
            ),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def get_active_trip(self, tg_user_id: int) -> Optional[Trip]:
        user_id = self.ensure_user(tg_user_id)
        cur = self.conn.cursor()
        cur.execute(
            "SELECT * FROM trips WHERE user_id = ? AND is_active = 1 ORDER BY id DESC LIMIT 1",
            (user_id,),
        )
        row = cur.fetchone()
        return self._row_to_trip(row) if row else None

    def get_trips(self, tg_user_id: int) -> list[Trip]:
        user_id = self.ensure_user(tg_user_id)
        cur = self.conn.cursor()
        cur.execute("SELECT * FROM trips WHERE user_id = ? ORDER BY id DESC", (user_id,))
        return [self._row_to_trip(r) for r in cur.fetchall()]

    def switch_trip(self, tg_user_id: int, trip_id: int) -> bool:
        user_id = self.ensure_user(tg_user_id)
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id))
        if not cur.fetchone():
            return False
        cur.execute("UPDATE trips SET is_active = 0 WHERE user_id = ?", (user_id,))
        cur.execute("UPDATE trips SET is_active = 1 WHERE id = ?", (trip_id,))
        self.conn.commit()
        return True

    def update_rate(self, tg_user_id: int, trip_id: int, new_rate: float) -> bool:
        user_id = self.ensure_user(tg_user_id)
        cur = self.conn.cursor()
        cur.execute("SELECT id FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id))
        if not cur.fetchone():
            return False
        cur.execute("UPDATE trips SET rate_home_to_dest = ? WHERE id = ?", (new_rate, trip_id))
        self.conn.commit()
        return True

    def add_pending_conversion(
        self, tg_user_id: int, trip_id: int, amount_dest: float, amount_home: float
    ) -> int:
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO pending_conversions (tg_user_id, trip_id, amount_dest, amount_home, created_at, handled)
            VALUES (?, ?, ?, ?, ?, 0)
            """,
            (tg_user_id, trip_id, amount_dest, amount_home, utc_now()),
        )
        self.conn.commit()
        return int(cur.lastrowid)

    def get_pending_conversion(self, pending_id: int, tg_user_id: int) -> Optional[sqlite3.Row]:
        cur = self.conn.cursor()
        cur.execute(
            """
            SELECT * FROM pending_conversions
            WHERE id = ? AND tg_user_id = ? AND handled = 0
            """,
            (pending_id, tg_user_id),
        )
        return cur.fetchone()

    def mark_pending_handled(self, pending_id: int) -> None:
        cur = self.conn.cursor()
        cur.execute("UPDATE pending_conversions SET handled = 1 WHERE id = ?", (pending_id,))
        self.conn.commit()

    def apply_expense(self, trip_id: int, amount_dest: float, amount_home: float) -> None:
        cur = self.conn.cursor()
        cur.execute(
            """
            INSERT INTO expenses (trip_id, amount_dest, amount_home, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (trip_id, amount_dest, amount_home, utc_now()),
        )
        cur.execute(
            """
            UPDATE trips
            SET balance_dest = balance_dest - ?, balance_home = balance_home - ?
            WHERE id = ?
            """,
            (amount_dest, amount_home, trip_id),
        )
        self.conn.commit()

    def get_expenses(self, trip_id: int, limit: int = 20) -> list[sqlite3.Row]:
        cur = self.conn.cursor()
        cur.execute(
            """
            SELECT * FROM expenses
            WHERE trip_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (trip_id, limit),
        )
        return cur.fetchall()

    def get_trip_by_id(self, tg_user_id: int, trip_id: int) -> Optional[Trip]:
        user_id = self.ensure_user(tg_user_id)
        cur = self.conn.cursor()
        cur.execute("SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id))
        row = cur.fetchone()
        return self._row_to_trip(row) if row else None

    @staticmethod
    def _row_to_trip(row: sqlite3.Row) -> Trip:
        return Trip(
            id=int(row["id"]),
            user_id=int(row["user_id"]),
            title=str(row["title"]),
            from_country=str(row["from_country"]),
            to_country=str(row["to_country"]),
            from_currency=str(row["from_currency"]),
            to_currency=str(row["to_currency"]),
            rate_home_to_dest=float(row["rate_home_to_dest"]),
            balance_home=float(row["balance_home"]),
            balance_dest=float(row["balance_dest"]),
            is_active=int(row["is_active"]),
            created_at=str(row["created_at"]),
        )
