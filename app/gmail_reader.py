
from datetime import datetime, timezone
import base64
from html.parser import HTMLParser


def list_message_ids(service, limit=50, query="-in:trash -in:spam"):
    ids = []
    page_token = None

    while len(ids) < limit:
        response = service.users().messages().list(
            userId="me",
            maxResults=min(500, limit - len(ids)),
            q=query,
            pageToken=page_token,
        ).execute()

        ids += [m["id"] for m in response.get("messages", [])]
        page_token = response.get("nextPageToken")

        if not page_token:
            break

    return ids[:limit]


def get_email_metadata(service, gmail_id):
    details = service.users().messages().get(
        userId="me",
        id=gmail_id,
        format="metadata",
        metadataHeaders=["From", "Subject", "Date", "List-Unsubscribe", "Precedence"],
    ).execute()

    headers = details.get("payload", {}).get("headers", [])
    email_headers = {h["name"].lower(): h["value"] for h in headers}

    received_at = datetime.fromtimestamp(
        int(details["internalDate"]) / 1000, tz=timezone.utc
    ).isoformat()

    return {
        "gmail_id": details["id"],
        "thread_id": details["threadId"],
        "sender": email_headers.get("from", ""),
        "subject": email_headers.get("subject", ""),
        "received_at": received_at,
        "labels": details.get("labelIds", []),
        "has_unsubscribe": "list-unsubscribe" in email_headers,
        "precedence": email_headers.get("precedence", ""),
    }


def get_latest_emails(service, limit=50):
    return [get_email_metadata(service, i) for i in list_message_ids(service, limit)]


class HTMLTextExtractor(HTMLParser):

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.text_parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):

        if tag in ("script", "style"):
            self.skip_depth += 1
            return

        if tag in ("p", "div", "br", "li", "tr", "h1", "h2", "h3"):
            self.text_parts.append("\n")

    def handle_endtag(self, tag):

        if tag in ("script", "style") and self.skip_depth > 0:
            self.skip_depth -= 1
            return

        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3"):
            self.text_parts.append("\n")

    def handle_data(self, data):

        if self.skip_depth == 0:
            self.text_parts.append(data)

    def get_text(self):
        return "\n".join(
            line.strip()
            for line in "".join(self.text_parts).splitlines()
            if line.strip()
        )



def extract_email_parts(payload, plain_parts, html_parts):
    """
    Récupère récursivement les parties texte et HTML.
    Ignore les pièces jointes.
    """

    # Ignorer les pièces jointes
    if payload.get("filename"):
        return

    disposition = payload.get("headers", [])

    if any(
        h.get("name", "").lower() == "content-disposition"
        and "attachment" in h.get("value", "").lower()
        for h in disposition
    ):
        return

    # Parcourir les parties imbriquées
    if "parts" in payload:
        for part in payload["parts"]:
            extract_email_parts(part, plain_parts, html_parts)

    mime_type = payload.get("mimeType", "")
    body_data = payload.get("body", {}).get("data")

    if not body_data:
        return

    decoded = base64.urlsafe_b64decode(
        body_data
    ).decode("utf-8", errors="replace")

    if mime_type == "text/plain":
        plain_parts.append(decoded)

    elif mime_type == "text/html":
        html_parts.append(decoded)


def get_email_content(service, gmail_id):
    """
    Récupère le contenu textuel d'un email.
    Ne stocke jamais le contenu dans SQLite.
    """

    message = service.users().messages().get(
        userId="me",
        id=gmail_id,
        format="full"
    ).execute()

    payload = message.get("payload", {})

    plain_parts = []
    html_parts = []

    extract_email_parts(
        payload,
        plain_parts,
        html_parts
    )

    # Priorité au texte brut
    if plain_parts:
        content = "\n".join(plain_parts)

    # Sinon, conversion du HTML
    elif html_parts:
        parser = HTMLTextExtractor()

        for html_content in html_parts:
            parser.feed(html_content)

        content = parser.get_text()

    else:
        content = ""

    return content.strip()[:12000]
