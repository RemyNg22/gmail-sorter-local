
import yaml

from gmail_client import get_gmail_service
from gmail_reader import get_latest_emails, get_email_content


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

    # Récupérer 5 emails
    emails = get_latest_emails(service, limit=5)

    print(f"\nEmails récupérés : {len(emails)}")

    successful = 0
    empty = 0

    # Extraire le contenu de chaque email
    for email in emails:

        content = get_email_content(
            service,
            email["gmail_id"]
        )

        assert isinstance(content, str)
        assert len(content) <= 12000

        if content.strip():
            successful += 1
        else:
            empty += 1

        # Ne jamais afficher le contenu réel
        print(
            f"Email traité : longueur = {len(content)} caractères"
        )

    print("\n===== BILAN =====")
    print(f"Contenus extraits : {successful}")
    print(f"Contenus vides : {empty}")
    print("Limite de 12 000 caractères : respectée")
    print("Aucun contenu affiché dans le terminal")

    print("\nTEST EXTRACTION TERMINE")


if __name__ == "__main__":
    main()
