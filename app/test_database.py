import sqlite3
import tempfile
from pathlib import Path

from database import (
    init_database,
    save_email,
    save_classification,
    log_action,
    get_email,
    get_classification,
    get_pending_classifications,
    get_action_logs,
)

def run_test():

    print("\n===== TEST COMPLET SQLITE =====\n")

    with tempfile.TemporaryDirectory() as temp_dir:

        db_path = str(Path(temp_dir) / "test.sqlite")

        # 1. Initialisation
        init_database(db_path)
        print("1. Initialisation de la base : OK")

        # 2. Enregistrement d'un email
        save_email(
            db_path=db_path,
            gmail_id="TEST_001",
            thread_id="THREAD_001",
            sender="edf@example.com",
            subject="Facture EDF",
            received_at="2026-11-12T10:00:00",
            labels_json='["INBOX"]',
        )

        print("2. Enregistrement d'un email : OK")

        # 3. Mise à jour du même email
        save_email(
            db_path=db_path,
            gmail_id="TEST_001",
            thread_id="THREAD_001",
            sender="edf@example.com",
            subject="Facture EDF mise à jour",
            received_at="2026-11-12T10:00:00",
            labels_json='["INBOX", "IMPORTANT"]',
        )

        with sqlite3.connect(db_path) as connection:

            count = connection.execute(
                "SELECT COUNT(*) FROM emails"
            ).fetchone()[0]

            subject = connection.execute(
                "SELECT subject FROM emails WHERE gmail_id = ?",
                ("TEST_001",)
            ).fetchone()[0]

            assert count == 1
            assert subject == "Facture EDF mise à jour"

        print("3. Mise à jour sans doublon : OK")

        # 4. Enregistrement d'une classification
        save_classification(
            db_path=db_path,
            gmail_id="TEST_001",
            categorie="FACTURES_ABONNEMENTS",
            importance="IMPORTANTE",
            action="CONSERVER",
            model="qwen3:4b",
        )

        print("4. Enregistrement d'une classification : OK")

        # 5. Enregistrement dans l'historique
        log_action(
            db_path=db_path,
            gmail_id="TEST_001",
            action_type="CLASSIFICATION",
            status="SUCCESS",
            details="Classification de test",
        )

        print("5. Enregistrement dans l'historique : OK")

        # 6. Protection d'une décision utilisateur
        with sqlite3.connect(db_path) as connection:

            connection.execute("""
                UPDATE classifications
                SET review_status = 'REJECTED'
                WHERE gmail_id = ?
            """, ("TEST_001",))

            connection.commit()

        # On tente de remplacer la classification.
        save_classification(
            db_path=db_path,
            gmail_id="TEST_001",
            categorie="PUBLICITES",
            importance="FAIBLE",
            action="PROPOSER_SUPPRESSION",
            model="qwen3:4b",
        )

        with sqlite3.connect(db_path) as connection:

            result = connection.execute("""
                SELECT categorie, importance, action, review_status
                FROM classifications
                WHERE gmail_id = ?
            """, ("TEST_001",)).fetchone()

            assert result == (
                "FACTURES_ABONNEMENTS",
                "IMPORTANTE",
                "CONSERVER",
                "REJECTED",
            )

        print("6. Protection de la décision utilisateur : OK")

        # 7. Vérification d'une catégorie invalide
        try:

            save_classification(
                db_path=db_path,
                gmail_id="TEST_001",
                categorie="CATEGORIE_INVENTEE",
                importance="NORMALE",
                action="CONSERVER",
                model="qwen3:4b",
            )

            raise AssertionError(
                "Une catégorie invalide a été acceptée."
            )

        except ValueError:
            print("7. Rejet d'une catégorie invalide : OK")

                # 8. Récupération d'un email
        email = get_email(db_path, "TEST_001")

        assert email is not None
        assert email["subject"] == "Facture EDF mise à jour"

        print("8. Lecture d'un email : OK")

        # 9. Récupération de sa classification
        classification = get_classification(db_path, "TEST_001")

        assert classification is not None
        assert classification["categorie"] == "FACTURES_ABONNEMENTS"
        assert classification["importance"] == "IMPORTANTE"

        print("9. Lecture d'une classification : OK")

        # 10. Récupération des classifications en attente
        pending = get_pending_classifications(db_path)

        assert len(pending) == 0

        print("10. Lecture des classifications en attente : OK")

        # 11. Récupération de l'historique
        logs = get_action_logs(db_path, "TEST_001")

        assert len(logs) == 1
        assert logs[0]["action_type"] == "CLASSIFICATION"

        print("11. Lecture de l'historique : OK")

        print("\n===== BILAN =====")
        print("Tous les tests sont réussis.")


if __name__ == "__main__":
    run_test()