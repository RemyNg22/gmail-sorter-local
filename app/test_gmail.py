
import yaml

from gmail_client import get_gmail_service


def main():

    # Lecture de la configuration
    with open("/app/config/accounts.yaml", "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)

    # Sélection du compte perso
    account = next(
        account for account in config["accounts"]
        if account["id"] == "perso"
    )

    print(f"Compte attendu : {account['email']}")

    # Authentification Google
    service = get_gmail_service(account)

    # Récupération du profil Gmail
    profile = service.users().getProfile(
        userId="me"
    ).execute()

    connected_email = profile["emailAddress"]

    print(f"Compte connecté : {connected_email}")

    # Vérification
    if connected_email.lower() == account["email"].lower():
        print("\nAUTHENTIFICATION REUSSIE")
    else:
        raise ValueError(
            "Le compte Gmail connecté ne correspond pas au compte configuré."
        )


if __name__ == "__main__":
    main()
