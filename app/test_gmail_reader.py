
import yaml

from gmail_client import get_gmail_service
from gmail_reader import get_latest_emails


def main():

    # Charger la configuration
    with open("/app/config/accounts.yaml", "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    # Sélectionner le compte A
    account = next(
        account for account in config["accounts"]
        if account["id"] == "perso"
    )

    # Connexion Gmail
    service = get_gmail_service(account)

    # Récupérer uniquement 5 emails
    emails = get_latest_emails(service, limit=5)

    print(f"\nNombre d'emails récupérés : {len(emails)}\n")

    for email in emails:
        print("-----------------------------------")
        print(f"ID : {email['gmail_id']}")
        print(f"Expéditeur : {email['sender']}")
        print(f"Objet : {email['subject']}")
        print(f"Date : {email['received_at']}")
        print(f"Libellés : {email['labels']}")

    print("\nTEST DE LECTURE GMAIL TERMINE")


if __name__ == "__main__":
    main()
