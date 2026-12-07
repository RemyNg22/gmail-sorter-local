import json
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from datetime import datetime, timezone
from google.auth.exceptions import RefreshError


SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify"
]

CREDENTIALS_FILE = Path("/credentials/credentials.json")


class TokenExpiredError(Exception):
    pass


def get_gmail_service(account: dict, interactive: bool = False, force: bool = False):
    token_path = Path(account["token_file"])
    token_path.parent.mkdir(parents=True, exist_ok=True)

    credentials = None

    # force=True : on ignore le jeton actuel (ré-autorisation), mais on ne le supprime pas,
    # pour que l'agent en cours d'exécution continue de fonctionner jusqu'au nouveau jeton.
    if token_path.exists() and not force:
        credentials = Credentials.from_authorized_user_file(
            str(token_path), SCOPES
        )

    if not credentials or not credentials.valid:
        renewed = False

        if credentials and credentials.expired and credentials.refresh_token:
            try:
                credentials.refresh(Request())
                renewed = True
            except RefreshError:
                pass  # jeton expiré ou révoqué

        if not renewed:
            if not interactive:
                raise TokenExpiredError(
                    f"Jeton expiré pour {account['email']} : "
                    f"lancer main.py auth {account['id']}"
                )

            if not CREDENTIALS_FILE.exists():
                raise FileNotFoundError(
                    f"Fichier OAuth introuvable : {CREDENTIALS_FILE}"
                )

            flow = InstalledAppFlow.from_client_secrets_file(
                str(CREDENTIALS_FILE), SCOPES
            )
            credentials = flow.run_local_server(
                host="localhost",
                bind_addr="0.0.0.0",
                port=8080,
                open_browser=False,
            )

            (token_path.parent / "authorized_at.txt").write_text(
                datetime.now(timezone.utc).isoformat(), encoding="utf-8"
            )

        token_path.write_text(credentials.to_json(), encoding="utf-8")

    return build("gmail", "v1", credentials=credentials)