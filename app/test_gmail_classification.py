
import os
import yaml
from collections import Counter

from gmail_client import get_gmail_service
from gmail_reader import get_latest_emails, get_email_content
from database import (
    init_database,
    save_email,
    save_classification,
)
from classifier import classify_email


def main():

    # 1. Charger la configuration
    with open("/app/config/accounts.yaml", "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    account = next(
        account for account in config["accounts"]
        if account["id"] == "perso"
    )

    db_path = account["database"]

    # 2. Initialiser SQLite
    init_database(db_path)

    # 3. Connexion Gmail
    service = get_gmail_service(account)

    # 4. Récupération des 5 derniers emails
    emails = get_latest_emails(service, limit=5)

    print(f"\nEmails récupérés : {len(emails)}")

    categories = Counter()
    successful = 0
    skipped = 0

    # 5. Traitement individuel
    for index, email in enumerate(emails, start=1):

        print(f"\nTraitement {index}/{len(emails)}...")

        # Enregistrer les métadonnées
        save_email(
            db_path=db_path,
            gmail_id=email["gmail_id"],
            thread_id=email["thread_id"],
            sender=email["sender"],
            subject=email["subject"],
            received_at=email["received_at"],
            labels_json=__import__("json").dumps(email["labels"])
        )

        # Extraire le contenu
        content = get_email_content(
            service,
            email["gmail_id"]
        )

        if not content.strip():
            print("Contenu vide : classification ignorée")
            skipped += 1
            continue

        gmail_cat = next(
            (l.replace("CATEGORY_", "") for l in email["labels"] if l.startswith("CATEGORY_")),
            "AUCUNE",
        )

        # Préparer les informations pour Qwen
        email_text = (
            f"Expéditeur : {email['sender']}\n"
            f"Objet : {email['subject']}\n"
            f"Catégorie Gmail : {gmail_cat}\n"
            f"Lien de désinscription : {'oui' if email['has_unsubscribe'] else 'non'}\n\n"
            f"Contenu :\n{content[:3000]}"
        )

        # Classification locale
        result = classify_email(email_text, signals=email)

        # Enregistrer la classification
        save_classification(
            db_path=db_path,
            gmail_id=email["gmail_id"],
            categorie=result["categorie"],
            importance=result["importance"],
            action=result["action"],
            model=os.getenv("OLLAMA_MODEL", "qwen3:4b")
        )

        successful += 1
        categories[result["categorie"]] += 1

        print(
            f"Objet : {email['subject']} | "
            f"Catégorie : {result['categorie']} | "
            f"Importance : {result['importance']} | "
            f"Action proposée : {result['action']}"
        )

    # 6. Bilan
    print("\n===== BILAN CLASSIFICATION =====")
    print(f"Emails traités : {successful}")
    print(f"Emails ignorés : {skipped}")

    print("\nRépartition des catégories :")

    for category, count in categories.items():
        print(f"{category} : {count}")

    print("\nCLASSIFICATION TERMINEE")


if __name__ == "__main__":
    main()
