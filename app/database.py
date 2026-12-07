import sqlite3
from pathlib import Path
from contextlib import contextmanager
from classifier import CATEGORIES


# CREATION DE LA STRUCTURE DE LA BASE
def init_database(db_path: str):
    """
    Crée la base SQLite et ses trois tables si elles n'existent pas.
    """

    # Crée le dossier parent si nécessaire.
    database_path = Path(db_path)
    database_path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(database_path)

    try:
        # Active les clés étrangères SQLite.
        connection.execute("PRAGMA foreign_keys = ON")

        connection.executescript("""

            -- TABLE 1 : EMAILS

            CREATE TABLE IF NOT EXISTS emails (

                gmail_id TEXT PRIMARY KEY,

                thread_id TEXT,

                sender TEXT,

                subject TEXT,

                received_at TEXT,

                labels_json TEXT,

                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            );


            -- TABLE 2 : CLASSIFICATIONS

            CREATE TABLE IF NOT EXISTS classifications (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                gmail_id TEXT NOT NULL UNIQUE,

                categorie TEXT NOT NULL,

                importance TEXT NOT NULL,

                action TEXT NOT NULL,

                model TEXT NOT NULL,

                review_status TEXT NOT NULL DEFAULT 'PENDING',

                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (gmail_id)
                    REFERENCES emails(gmail_id)
                    ON DELETE CASCADE,

                CHECK (importance IN (
                    'CRITIQUE',
                    'IMPORTANTE',
                    'NORMALE',
                    'FAIBLE'
                )),

                CHECK (action IN (
                    'CONSERVER',
                    'ARCHIVER',
                    'PROPOSER_SUPPRESSION',
                    'A_VERIFIER'
                )),

                CHECK (review_status IN (
                    'PENDING',
                    'APPROVED',
                    'REJECTED',
                    'EXECUTED'
                ))
            );



            -- TABLE 3 : HISTORIQUE DES ACTIONS

            CREATE TABLE IF NOT EXISTS action_logs (

                id INTEGER PRIMARY KEY AUTOINCREMENT,

                gmail_id TEXT NOT NULL,

                action_type TEXT NOT NULL,

                status TEXT NOT NULL,

                details TEXT,

                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (gmail_id)
                    REFERENCES emails(gmail_id)
                    ON DELETE CASCADE
            );


            -- INDEX POUR ACCELERER LES RECHERCHES

            CREATE INDEX IF NOT EXISTS idx_emails_received
            ON emails(received_at);

            CREATE INDEX IF NOT EXISTS idx_classifications_category
            ON classifications(categorie);

            CREATE INDEX IF NOT EXISTS idx_classifications_action
            ON classifications(action);

            CREATE INDEX IF NOT EXISTS idx_action_logs_gmail
            ON action_logs(gmail_id);

        """)

        connection.commit()

    finally:
        connection.close()


# CONNEXION A LA BASE
@contextmanager
def get_connection(db_path: str):
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


# ENREGISTRER UN EMAIL
def save_email(
    db_path: str,
    gmail_id: str,
    thread_id: str,
    sender: str,
    subject: str,
    received_at: str,
    labels_json: str,
):
    """
    Enregistre un email.
    Si son identifiant existe déjà, actualise ses métadonnées.
    """

    with get_connection(db_path) as connection:

        connection.execute("""
            INSERT INTO emails (
                gmail_id,
                thread_id,
                sender,
                subject,
                received_at,
                labels_json
            )
            VALUES (?, ?, ?, ?, ?, ?)

            ON CONFLICT(gmail_id) DO UPDATE SET
                thread_id = excluded.thread_id,
                sender = excluded.sender,
                subject = excluded.subject,
                received_at = excluded.received_at,
                labels_json = excluded.labels_json
        """, (
            gmail_id,
            thread_id,
            sender,
            subject,
            received_at,
            labels_json
        ))



# ENREGISTRER UNE CLASSIFICATION

def save_classification(
    db_path: str,
    gmail_id: str,
    categorie: str,
    importance: str,
    action: str,
    model: str,
):
    """
    Enregistre une classification.

    Une classification déjà examinée par l'utilisateur
    ne sera pas écrasée par une nouvelle analyse.
    """

    if categorie not in CATEGORIES:
        raise ValueError("Catégorie non autorisée.")

    if importance not in [
        "CRITIQUE", "IMPORTANTE", "NORMALE", "FAIBLE"
    ]:
        raise ValueError("Importance non autorisée.")

    if action not in [
        "CONSERVER", "ARCHIVER",
        "PROPOSER_SUPPRESSION", "A_VERIFIER"
    ]:
        raise ValueError("Action non autorisée.")

    with get_connection(db_path) as connection:

        connection.execute("""
            INSERT INTO classifications (
                gmail_id,
                categorie,
                importance,
                action,
                model
            )
            VALUES (?, ?, ?, ?, ?)

            ON CONFLICT(gmail_id) DO UPDATE SET
                categorie = excluded.categorie,
                importance = excluded.importance,
                action = excluded.action,
                model = excluded.model,
                created_at = CURRENT_TIMESTAMP

            WHERE classifications.review_status = 'PENDING'
        """, (
            gmail_id,
            categorie,
            importance,
            action,
            model
        ))


# ENREGISTRER UNE ACTION
def log_action(
    db_path: str,
    gmail_id: str,
    action_type: str,
    status: str,
    details: str = None,
):
    """
    Ajoute une entrée dans l'historique des actions.
    """

    with get_connection(db_path) as connection:

        connection.execute("""
            INSERT INTO action_logs (
                gmail_id,
                action_type,
                status,
                details
            )
            VALUES (?, ?, ?, ?)
        """, (
            gmail_id,
            action_type,
            status,
            details
        ))


def get_email(db_path: str, gmail_id: str):
    with get_connection(db_path) as connection:
        row = connection.execute(
            """
            SELECT *
            FROM emails
            WHERE gmail_id = ?
            """,
            (gmail_id,)
        ).fetchone()

        return dict(row) if row else None


def get_classification(db_path: str, gmail_id: str):
    with get_connection(db_path) as connection:
        row = connection.execute(
            """
            SELECT *
            FROM classifications
            WHERE gmail_id = ?
            """,
            (gmail_id,)
        ).fetchone()

        return dict(row) if row else None


def get_pending_classifications(db_path: str, limit: int = 50):
    with get_connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT
                e.gmail_id,
                e.sender,
                e.subject,
                e.received_at,
                c.categorie,
                c.importance,
                c.action,
                c.review_status
            FROM emails e
            INNER JOIN classifications c
                ON e.gmail_id = c.gmail_id
            WHERE c.review_status = 'PENDING'
            ORDER BY e.received_at ASC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()

        return [dict(row) for row in rows]


def get_action_logs(db_path: str, gmail_id: str):
    with get_connection(db_path) as connection:
        rows = connection.execute(
            """
            SELECT *
            FROM action_logs
            WHERE gmail_id = ?
            ORDER BY created_at DESC
            """,
            (gmail_id,)
        ).fetchall()

        return [dict(row) for row in rows]

def count_emails(db_path: str):
    with get_connection(db_path) as connection:
        row = connection.execute(
            "SELECT COUNT(*) AS total FROM emails"
        ).fetchone()

        return row["total"]

def get_all_classified(db_path: str):
    with get_connection(db_path) as connection:
        rows = connection.execute(
            "SELECT gmail_id, categorie, importance FROM classifications"
        ).fetchall()
        return [dict(row) for row in rows]