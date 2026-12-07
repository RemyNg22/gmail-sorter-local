
import json
import yaml

from gmail_client import get_gmail_service
from gmail_reader import get_latest_emails
from database import (
    init_database,
    save_email,
    get_email,
    count_emails,
)


def main():

    # 1. Charger la configuration
    with open("/app/config/accounts.yaml", "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    account = next(
        account for account in config["accounts"]
        if account["id"] == "perso"
    )

    db_path = account["database"]

    # 2. Initialiser la base SQLite
    init_database(db_path)

    # 3. Se connecter à Gmail
    service = get_gmail_service(account)

    # 4. Récupérer 5 emails
    emails = get_latest_emails(service, limit=50)

    print(f"\nEmails récupérés : {len(emails)}")

    # 5. Enregistrer les emails dans SQLite
    for email in emails:

        save_email(
            db_path=db_path,
            gmail_id=email["gmail_id"],
            thread_id=email["thread_id"],
            sender=email["sender"],
            subject=email["subject"],
            received_at=email["received_at"],
            labels_json=json.dumps(email["labels"])
        )

    print("Enregistrement SQLite : terminé")

    # 6. Vérifier les enregistrements
    verified = 0

    for email in emails:
        stored_email = get_email(
            db_path,
            email["gmail_id"]
        )

        if stored_email is not None:
            verified += 1

    print(f"Emails vérifiés dans SQLite : {verified}/{len(emails)}")

    if verified != len(emails):
        raise RuntimeError("Certains emails n'ont pas été enregistrés.")

    total = count_emails(db_path)

    print(f"Total d'emails dans SQLite : {total}")

    print("\nSYNCHRONISATION REUSSIE")


if __name__ == "__main__":
    main()
