"""
Actions sur Gmail : libellés, statut lu, archivage.

Règles de sécurité de ce fichier :
- aucune suppression, aucune mise à la corbeille ;
- seuls des libellés "IA/..." et "IA-PRIO/..." sont ajoutés ou retirés ;
- l'archivage (retrait de INBOX) est limité à une liste blanche de catégories.
"""

import json
from pathlib import Path


LABEL_CATEGORY_PREFIX = "IA/"
LABEL_PRIORITY_PREFIX = "IA-PRIO/"
PRIORITY_LABELS = ("CRITIQUE", "IMPORTANTE")

# Jamais marqués comme lus par le backfill
NEVER_MARK_READ_CATEGORIES = ("A_VERIFIER",)
NEVER_MARK_READ_IMPORTANCE = ("CRITIQUE", "IMPORTANTE")

# Seules ces catégories peuvent quitter la boîte de réception, avec les
# importances indiquées. COMPTES_SERVICES et RESEAUX_SOCIAUX ne sont archivés
# qu'en importance FAIBLE (codes à usage unique, digests, activité sociale) :
# une alerte de sécurité ou une validation de compte reste dans la boîte.
# Élargir cette liste seulement après contrôle de la qualité.
ARCHIVE_RULES = {
    "PUBLICITES": ("NORMALE", "FAIBLE"),
    "NEWSLETTERS": ("NORMALE", "FAIBLE"),
    "COMPTES_SERVICES": ("FAIBLE",),
    "RESEAUX_SOCIAUX": ("FAIBLE",),
}


# LIBELLES

def load_label_cache(service) -> dict:
    """Retourne {nom du libellé: id} pour les libellés existants."""
    response = service.users().labels().list(userId="me").execute()
    return {label["name"]: label["id"] for label in response.get("labels", [])}


def get_label_id(service, name: str, cache: dict) -> str:
    """Retourne l'id d'un libellé, le crée s'il n'existe pas."""
    if name in cache:
        return cache[name]

    label = service.users().labels().create(
        userId="me",
        body={
            "name": name,
            "labelListVisibility": "labelShow",
            "messageListVisibility": "show",
        },
    ).execute()

    cache[name] = label["id"]
    return label["id"]


def label_names(categorie: str, importance: str) -> set:
    """Noms des libellés correspondant à une classification."""
    names = {f"{LABEL_CATEGORY_PREFIX}{categorie}"}

    if importance in PRIORITY_LABELS:
        names.add(f"{LABEL_PRIORITY_PREFIX}{importance}")

    return names


def apply_labels(service, gmail_id: str, categorie: str, importance: str, cache: dict):
    """
    Ajoute des libellés à un mail.
    Le mail reste dans la boîte de réception.
    """
    label_ids = [
        get_label_id(service, name, cache)
        for name in sorted(label_names(categorie, importance))
    ]

    service.users().messages().modify(
        userId="me",
        id=gmail_id,
        body={"addLabelIds": label_ids},
    ).execute()


def update_labels(service, gmail_id: str, old: tuple, new: tuple, cache: dict):
    """
    Remplace les libellés IA d'un mail après une reclassification.
    Ne retire que des libellés IA/... ou IA-PRIO/... connus.
    """
    old_names = label_names(*old)
    new_names = label_names(*new)

    add = [get_label_id(service, n, cache) for n in sorted(new_names - old_names)]
    remove = [cache[n] for n in sorted(old_names - new_names) if n in cache]

    # Libellés identiques (ex. NORMALE -> FAIBLE) : Gmail refuse un appel vide (erreur 400)
    if not add and not remove:
        return

    service.users().messages().modify(
        userId="me",
        id=gmail_id,
        body={"addLabelIds": add, "removeLabelIds": remove},
    ).execute()


# STATUT LU

def should_mark_read(categorie: str, importance: str) -> bool:
    if categorie in NEVER_MARK_READ_CATEGORIES:
        return False
    if importance in NEVER_MARK_READ_IMPORTANCE:
        return False
    return True


def mark_as_read(service, gmail_id: str):
    service.users().messages().modify(
        userId="me",
        id=gmail_id,
        body={"removeLabelIds": ["UNREAD"]},
    ).execute()


def mark_all_read(service, ids: list, backup_file: str):
    """Marque une liste de mails comme lus, par lots de 1000."""

    # Sauvegarde des ids avant modification, pour pouvoir annuler
    Path(backup_file).parent.mkdir(parents=True, exist_ok=True)
    Path(backup_file).write_text(json.dumps(ids), encoding="utf-8")

    for i in range(0, len(ids), 1000):
        service.users().messages().batchModify(
            userId="me",
            body={"ids": ids[i:i + 1000], "removeLabelIds": ["UNREAD"]},
        ).execute()


# ARCHIVAGE

def should_archive(categorie: str, importance: str) -> bool:
    """Liste blanche : seules les catégories listées peuvent être archivées."""
    return importance in ARCHIVE_RULES.get(categorie, ())


def archive_email(service, gmail_id: str):
    """Retire le mail de la boîte de réception (il reste dans Tous les messages)."""
    service.users().messages().modify(
        userId="me",
        id=gmail_id,
        body={"removeLabelIds": ["INBOX"]},
    ).execute()