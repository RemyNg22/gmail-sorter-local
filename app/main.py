import os
import sys
import json
import re
import signal
import threading
import time
import requests
import yaml
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from gmail_client import get_gmail_service, TokenExpiredError
from gmail_reader import list_message_ids, get_email_metadata, get_email_content
from gmail_labeler import (
    load_label_cache,
    apply_labels,
    should_mark_read,
    mark_as_read,
    should_archive,
    archive_email,
    mark_all_read,
    update_labels,
)
from database import (
    init_database,
    save_email,
    save_classification,
    get_classification,
    get_action_logs,
    get_all_classified,
    get_connection,
    log_action,
)
from classifier import classify_email, determine_action, CATEGORIES
from sender_rules import load_rules, classify_by_rule

CONFIG_PATH = os.getenv("CONFIG_PATH", "/app/config/accounts.yaml")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3:4b")

# Migration des anciennes catégories (21) vers les nouvelles (12).
# Les anciennes catégories absentes de ce tableau (EPARGNE_PLACEMENTS, CREDITS_ASSURANCES,
# LOGEMENT_IMMOBILIER, RENDEZ_VOUS, FORMATION) étaient peu fiables : Qwen les reclasse.
OLD_TO_NEW = {
    "BANQUE_COMPTES": "BANQUE_FINANCE",
    "FACTURES_ENERGIE": "FACTURES_ABONNEMENTS",
    "FACTURES_TELECOM": "FACTURES_ABONNEMENTS",
    "ACHATS_COMMANDES": "ACHATS_LIVRAISONS",
    "LIVRAISONS_RETOURS": "ACHATS_LIVRAISONS",
    "ADMIN_FISCAL": "ADMINISTRATIF",
    "ADMIN_SANTE": "ADMINISTRATIF",
    "TRAVAIL": "CARRIERE",
    "SECURITE_COMPTES": "COMPTES_SERVICES",
    "NOTIFICATIONS": "COMPTES_SERVICES",
}

# Catégories toujours valides mais mal remplies (pubs de voyage) : revérifiées une fois.
RECHECK_ONCE = ("VOYAGES_TRANSPORTS",)

USAGE = """
Commandes disponibles :
  sync [N]                 classe et libelle les N derniers mails (défaut 50)
  backfill [N]             classe, libelle, marque lu et ARCHIVE les anciens mails (défaut 200)
  reclassify [CATEGORIE] [--dry]   reclasse les mails déjà traités (--dry = aperçu sans rien écrire)
  markread-all             passe tous les mails non lus en lu (ids sauvegardés avant)
  migrate [--dry]          range les anciens mails dans les 12 nouvelles catégories
  serve                    tri automatique en continu des nouveaux mails (lancé par Docker)
  status                   état de l'agent : jetons, dernière activité, erreurs
  report [ACTION] [N]      liste les dernières actions (ARCHIVE, LABEL, MARK_READ, RECLASSIFY...)
  auth COMPTE              ré-autorise un compte (identifiant défini dans accounts.yaml)
  help                     affiche cette aide
"""


# Dossier des rapports et alertes (modifiable pour les tests)
REPORTS_DIR = Path(os.getenv("REPORTS_PATH", "/data/reports"))

# Mails examinés : on exclut la corbeille, le spam, les envoyés et les brouillons
LIST_QUERY = "-in:trash -in:spam -in:sent -in:drafts"

# Réglages de serve (modifiables dans docker-compose.yml)
INTERVAL_SECONDS = int(os.getenv("SERVE_INTERVAL_MIN", "60")) * 60
WINDOW_DAYS = int(os.getenv("SERVE_WINDOW_DAYS", "7"))
MAX_ERRORS = 3           # un mail en échec 3 fois n'est plus retenté
TOKEN_WARN_DAYS = 6      # alerte avant l'expiration à 7 jours
ALERT_EVERY_HOURS = 12   # une alerte au plus toutes les 12 h


def load_accounts():
    with open(CONFIG_PATH, "r", encoding="utf-8") as file:
        config = yaml.safe_load(file)
    return [a for a in config["accounts"] if a.get("enabled")]


_RULES = None


def get_rules():
    """Charge config/sender_rules.yaml une seule fois."""
    global _RULES
    if _RULES is None:
        path = os.path.join(os.path.dirname(CONFIG_PATH), "sender_rules.yaml")
        _RULES = load_rules(path)
    return _RULES


def classify_one(service, email: dict):
    """Classe un mail : règles par expéditeur d'abord, puis Qwen."""

    # 1. Expéditeur connu : résultat immédiat, sans lire le corps ni appeler Qwen
    result = classify_by_rule(get_rules(), email["sender"], email["subject"])
    if result:
        return result

    content = get_email_content(service, email["gmail_id"])

    # 2. Les liens de suivi consomment des centaines de tokens : on garde
    # seulement leur domaine (strava.com, apple.com...), qui indique la marque.
    content = re.sub(r"\s+", " ", content).strip()
    content = re.sub(r"https?://([^/\s?#]+)\S*", r"[\1]", content)
    content = re.sub(r"(\[[^\]]+\])(?: \1)+", r"\1", content)

    # Beaucoup de publicités sont des images sans texte : on classe
    # alors à partir de l'expéditeur, de l'objet et des signaux Gmail.
    if not content:
        content = "(corps du message vide ou composé uniquement d'images)"

    gmail_cat = next(
        (l.replace("CATEGORY_", "") for l in email["labels"]
         if l.startswith("CATEGORY_")),
        "AUCUNE",
    )

    email_text = (
        f"Expéditeur : {email['sender']}\n"
        f"Objet : {email['subject']}\n"
        f"Catégorie Gmail : {gmail_cat}\n"
        f"Lien de désinscription : "
        f"{'oui' if email['has_unsubscribe'] else 'non'}\n\n"
        f"Contenu :\n{content[:1500]}"
    )

    return classify_email(email_text, signals=email)


def has_log(db_path: str, gmail_id: str, action_type: str) -> bool:
    return any(
        log["action_type"] == action_type and log["status"] == "SUCCESS"
        for log in get_action_logs(db_path, gmail_id)
    )


def safe_log(db_path, gmail_id, action_type, status, details=None):
    """Journalise une erreur sans jamais faire planter le programme."""
    try:
        log_action(db_path, gmail_id, action_type, status, details)
    except Exception as error:
        print(f"(journal impossible pour {gmail_id} : {error})")


def write_alert(message: str):
    path = REPORTS_DIR / "ALERTE_JETON.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as file:
        file.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")


def sync_account(account: dict, limit: int, backfill: bool = False):
    print(f"\n===== COMPTE : {account['email']} =====")

    db_path = account["database"]
    init_database(db_path)
    service = get_gmail_service(account)
    label_cache = load_label_cache(service)

    ids = list_message_ids(service, limit=limit, query=LIST_QUERY)
    print(f"Emails à examiner : {len(ids)}")

    stats = Counter()

    for gmail_id in ids:
        # En backfill, on saute les mails entièrement traités
        if backfill and has_log(db_path, gmail_id, "BACKFILL"):
            stats["déjà traités"] += 1
            continue

        try:
            email = get_email_metadata(service, gmail_id)

            save_email(
                db_path=db_path,
                gmail_id=gmail_id,
                thread_id=email["thread_id"],
                sender=email["sender"],
                subject=email["subject"],
                received_at=email["received_at"],
                labels_json=json.dumps(email["labels"]),
            )

            # Classification
            classification = get_classification(db_path, gmail_id)

            if classification is None:
                result = classify_one(service, email)

                save_classification(
                    db_path=db_path,
                    gmail_id=gmail_id,
                    categorie=result["categorie"],
                    importance=result["importance"],
                    action=result["action"],
                    model=MODEL,
                )
                classification = result
                stats["classés"] += 1
                print(
                    f"{email['subject'][:50]} | {result['categorie']} | "
                    f"{result['importance']} | {result['action']}"
                )

            # Libellé
            if not has_log(db_path, gmail_id, "LABEL"):
                apply_labels(
                    service, gmail_id,
                    classification["categorie"],
                    classification["importance"],
                    label_cache,
                )
                log_action(db_path, gmail_id, "LABEL", "SUCCESS",
                           f"{classification['categorie']} / {classification['importance']}")
                stats["libellés posés"] += 1

            # Marquer comme lu et archiver (backfill uniquement)
            if backfill:
                if ("UNREAD" in email["labels"]
                        and should_mark_read(classification["categorie"],
                                             classification["importance"])):
                    mark_as_read(service, gmail_id)
                    log_action(db_path, gmail_id, "MARK_READ", "SUCCESS", "était non lu")
                    stats["marqués lus"] += 1

                # Jamais d'archivage d'un mail suivi par une étoile
                if ("INBOX" in email["labels"]
                        and "STARRED" not in email["labels"]
                        and should_archive(classification["categorie"],
                                           classification["importance"])):
                    archive_email(service, gmail_id)
                    log_action(db_path, gmail_id, "ARCHIVE", "SUCCESS",
                               f"{classification['categorie']} / {classification['importance']}")
                    stats["archivés"] += 1

                log_action(db_path, gmail_id, "BACKFILL", "SUCCESS")

        except Exception as error:
            stats["erreurs"] += 1
            safe_log(db_path, gmail_id, "PROCESS", "ERROR", str(error))
            print(f"ERREUR sur {gmail_id} : {error}")

    print(f"Bilan {account['id']} : {dict(stats)}")


def cmd_sync(limit: int, backfill: bool = False):
    for account in load_accounts():
        try:
            sync_account(account, limit, backfill)
        except TokenExpiredError as error:
            print(f"ALERTE : {error}")
            write_alert(str(error))


def cmd_auth(account_id: str):
    account = next(a for a in load_accounts() if a["id"] == account_id)
    # Nouvelle autorisation, valable 7 jours de plus. L'ancien jeton reste en place
    # jusqu'à la réussite : l'agent en cours d'exécution n'est pas interrompu.
    get_gmail_service(account, interactive=True, force=True)
    print(f"Authentification OK pour {account['email']}")


def cmd_markread_all():
    for account in load_accounts():
        try:
            service = get_gmail_service(account)
        except TokenExpiredError as error:
            print(f"ALERTE : {error}")
            write_alert(str(error))
            continue

        ids = list_message_ids(service, limit=100000, query="is:unread -in:trash -in:spam")
        print(f"{account['email']} : {len(ids)} non lus")
        mark_all_read(service, ids, f"/data/reports/unread_{account['id']}.json")
        print("Terminé")


def cmd_reclassify(only_category=None, dry_run=False):
    for account in load_accounts():
        print(f"\n===== COMPTE : {account['email']} =====")
        try:
            service = get_gmail_service(account)
        except TokenExpiredError as error:
            print(f"ALERTE : {error}")
            write_alert(str(error))
            continue

        db_path = account["database"]
        label_cache = load_label_cache(service)
        stats = Counter()

        for row in get_all_classified(db_path):
            if only_category and row["categorie"] != only_category:
                continue

            try:
                email = get_email_metadata(service, row["gmail_id"])
                result = classify_one(service, email)

                old = (row["categorie"], row["importance"])
                new = (result["categorie"], result["importance"])

                if old == new:
                    stats["inchangés"] += 1
                    continue

                print(f"{email['subject'][:45]} | {old[0]}/{old[1]} -> {new[0]}/{new[1]}")
                stats["modifiés"] += 1

                if dry_run:
                    continue

                save_classification(
                    db_path=db_path,
                    gmail_id=row["gmail_id"],
                    categorie=result["categorie"],
                    importance=result["importance"],
                    action=result["action"],
                    model=MODEL,
                )
                update_labels(service, row["gmail_id"], old, new, label_cache)
                log_action(db_path, row["gmail_id"], "RECLASSIFY", "SUCCESS",
                           f"{old} -> {new}")

            except Exception as error:
                stats["erreurs"] += 1
                print(f"ERREUR sur {row['gmail_id']} : {error}")

        print(f"Bilan {account['id']} : {dict(stats)}")


def cmd_migrate(dry_run: bool = False):
    """
    Migre les mails classés avec une ancienne catégorie vers les nouvelles :
    correspondance directe quand elle est évidente, Qwen sinon.
    Les anciens libellés Gmail IA/... sont retirés des mails, jamais supprimés
    (supprime-les toi-même dans Gmail une fois vides).
    """
    for account in load_accounts():
        print(f"\n===== COMPTE : {account['email']} =====")

        try:
            service = get_gmail_service(account)
        except TokenExpiredError as error:
            print(f"ALERTE : {error}")
            write_alert(str(error))
            continue

        db_path = account["database"]
        label_cache = load_label_cache(service)
        stats = Counter()

        for row in get_all_classified(db_path):
            gmail_id = row["gmail_id"]
            old_cat = row["categorie"]
            importance = row["importance"]

            valid = old_cat in CATEGORIES
            recheck = valid and old_cat in RECHECK_ONCE and not has_log(db_path, gmail_id, "MIGRATE")

            if valid and not recheck:
                stats["déjà à jour"] += 1
                continue

            try:
                if old_cat in OLD_TO_NEW:
                    method = "directe"
                    new = (OLD_TO_NEW[old_cat], importance)
                else:
                    method = "Qwen"
                    email = get_email_metadata(service, gmail_id)
                    result = classify_one(service, email)
                    new = (result["categorie"], result["importance"])
                    print(f"{email['subject'][:45]} | {old_cat}/{importance} -> {new[0]}/{new[1]}")

                if new == (old_cat, importance):
                    if not dry_run:
                        log_action(db_path, gmail_id, "MIGRATE", "SUCCESS", "inchangé")
                    stats["inchangés"] += 1
                    continue

                if dry_run:
                    stats[f"à migrer ({method})"] += 1
                    continue

                # Gmail d'abord : si l'étape suivante échoue, une relance corrige.
                update_labels(service, gmail_id, (old_cat, importance), new, label_cache)
                save_classification(
                    db_path=db_path,
                    gmail_id=gmail_id,
                    categorie=new[0],
                    importance=new[1],
                    action=determine_action(new[0], new[1]),
                    model=MODEL,
                )
                log_action(db_path, gmail_id, "MIGRATE", "SUCCESS",
                           f"{old_cat}/{importance} -> {new[0]}/{new[1]}")
                stats[f"migrés ({method})"] += 1

            except Exception as error:
                stats["erreurs"] += 1
                print(f"ERREUR sur {gmail_id} : {error}")

        print(f"Bilan {account['id']} : {dict(stats)}")


def cmd_report(action_type: str = "ARCHIVE", limit: int = 50):
    """Liste les dernières actions d'un type donné, par compte."""
    for account in load_accounts():
        print(f"\n===== COMPTE : {account['email']} =====")

        with get_connection(account["database"]) as connection:
            rows = connection.execute(
                """
                SELECT e.subject, e.sender, l.details, l.created_at
                FROM action_logs l
                JOIN emails e ON e.gmail_id = l.gmail_id
                WHERE l.action_type = ?
                ORDER BY l.created_at DESC
                LIMIT ?
                """,
                (action_type, limit),
            ).fetchall()

        for row in rows:
            print(
                f"{row['created_at']} | {(row['subject'] or '')[:45]} | "
                f"{(row['sender'] or '')[:30]} | {row['details']}"
            )

        print(f"{len(rows)} ligne(s) pour {action_type}")


STOP = threading.Event()


def log(message: str):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def notify(message: str):
    """Notification push optionnelle via ntfy.sh (variable NTFY_TOPIC dans .env)."""
    topic = os.getenv("NTFY_TOPIC", "").strip()
    if not topic:
        return

    try:
        requests.post(
            f"https://ntfy.sh/{topic}",
            data=message.encode("utf-8"),
            headers={"Title": "Agent Gmail"},
            timeout=10,
        )
    except Exception as error:
        log(f"(notification impossible : {error})")


def alert(key: str, detail: str):
    """
    Écrit l'alerte dans le fichier ALERTE_JETON.txt et envoie une notification,
    au plus une fois toutes les 12 heures par type d'alerte.
    Le détail reste dans le fichier : la notification ne contient aucune donnée de mail.
    """
    stamp = REPORTS_DIR / f".alert_{key}"

    try:
        REPORTS_DIR.mkdir(parents=True, exist_ok=True)
        if stamp.exists() and time.time() - stamp.stat().st_mtime < ALERT_EVERY_HOURS * 3600:
            return
        stamp.touch()
    except OSError:
        pass

    write_alert(detail)
    notify("Jeton Gmail expiré ou bientôt expiré : lance reauth.bat")
    log(f"ALERTE : {detail}")


def token_age_days(account: dict):
    """Âge de l'autorisation en jours, ou None si la date est inconnue."""
    path = Path(account["token_file"]).parent / "authorized_at.txt"

    try:
        authorized = datetime.fromisoformat(path.read_text(encoding="utf-8").strip())
        return (datetime.now(timezone.utc) - authorized).total_seconds() / 86400
    except Exception:
        return None


def serve_process(service, account: dict, gmail_id: str, label_cache: dict):
    """
    Traite un nouveau mail : classification, libellé, archivage prudent.
    Retourne "skip", "archivé" ou "conservé".
    """
    db_path = account["database"]

    logs = get_action_logs(db_path, gmail_id)
    done = {entry["action_type"] for entry in logs if entry["status"] == "SUCCESS"}
    errors = sum(1 for entry in logs if entry["status"] == "ERROR")

    # Déjà traité par serve ou par un backfill, ou en échec répété : on ne le retouche pas.
    # Ainsi un mail que tu remets toi-même en boîte de réception n'est jamais ré-archivé.
    if "AUTO" in done or "BACKFILL" in done or errors >= MAX_ERRORS:
        return "skip"

    email = get_email_metadata(service, gmail_id)

    save_email(
        db_path=db_path,
        gmail_id=gmail_id,
        thread_id=email["thread_id"],
        sender=email["sender"],
        subject=email["subject"],
        received_at=email["received_at"],
        labels_json=json.dumps(email["labels"]),
    )

    classification = get_classification(db_path, gmail_id)

    if classification is None:
        result = classify_one(service, email)
        save_classification(
            db_path=db_path,
            gmail_id=gmail_id,
            categorie=result["categorie"],
            importance=result["importance"],
            action=result["action"],
            model=MODEL,
        )
        classification = result

    categorie = classification["categorie"]
    importance = classification["importance"]

    if "LABEL" not in done:
        apply_labels(service, gmail_id, categorie, importance, label_cache)
        log_action(db_path, gmail_id, "LABEL", "SUCCESS", f"{categorie} / {importance}")

    # Même liste blanche que le backfill ; jamais un mail suivi par une étoile.
    # Le mail archivé reste non lu : il ne compte pas dans la boîte de réception
    # mais reste visible dans son libellé IA/...
    archived = (
        "INBOX" in email["labels"]
        and "STARRED" not in email["labels"]
        and should_archive(categorie, importance)
    )

    if archived:
        archive_email(service, gmail_id)
        log_action(db_path, gmail_id, "ARCHIVE", "SUCCESS", f"{categorie} / {importance}")

    log_action(db_path, gmail_id, "AUTO", "SUCCESS",
               f"{categorie} / {importance}" + (" / archivé" if archived else ""))

    outcome = "archivé" if archived else "conservé"
    log(f"{email['subject'][:50]} | {categorie} | {importance} | {outcome}")
    return outcome


def serve_cycle(account: dict):
    """Un passage sur un compte : traite les nouveaux mails des derniers jours."""
    db_path = account["database"]
    init_database(db_path)

    try:
        service = get_gmail_service(account)
    except TokenExpiredError as error:
        alert(f"token_{account['id']}", str(error))
        return

    age = token_age_days(account)
    if age is not None and age >= TOKEN_WARN_DAYS:
        alert(
            f"expiry_{account['id']}",
            f"Jeton de {account['email']} autorisé il y a {age:.1f} jours : "
            f"relancer reauth.bat avant l'expiration (7 jours).",
        )

    label_cache = load_label_cache(service)
    ids = list_message_ids(
        service,
        limit=200,
        query=f"newer_than:{WINDOW_DAYS}d {LIST_QUERY}",
    )

    stats = Counter()

    # Du plus ancien au plus récent
    for gmail_id in reversed(ids):
        if STOP.is_set():
            break

        try:
            outcome = serve_process(service, account, gmail_id, label_cache)

            if outcome != "skip":
                stats[outcome] += 1

        except RuntimeError as error:
            # Ollama indisponible : pas de la faute du mail, on réessaiera au prochain cycle
            if str(error).startswith("Erreur de communication avec Ollama"):
                log("Ollama indisponible : nouvel essai au prochain cycle")
                break

            stats["erreurs"] += 1
            safe_log(db_path, gmail_id, "PROCESS", "ERROR", str(error))
            log(f"ERREUR sur {gmail_id} : {error}")

        except Exception as error:
            stats["erreurs"] += 1
            safe_log(db_path, gmail_id, "PROCESS", "ERROR", str(error))
            log(f"ERREUR sur {gmail_id} : {error}")

    if stats:
        log(f"{account['id']} : {dict(stats)}")


def cmd_serve():
    """Tri automatique en continu des nouveaux mails, sur tous les comptes."""

    def request_stop(signum, frame):
        STOP.set()
        log("Arrêt demandé : fin du mail en cours...")

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    log(
        f"Agent démarré : un passage toutes les {INTERVAL_SECONDS // 60} min, "
        f"mails des {WINDOW_DAYS} derniers jours, modèle {MODEL}"
    )

    while not STOP.is_set():
        for account in load_accounts():
            if STOP.is_set():
                break

            try:
                serve_cycle(account)
            except Exception as error:
                # Réseau coupé, Gmail indisponible... : on réessaie au prochain cycle
                log(f"ERREUR sur le compte {account['id']} : {error}")

        STOP.wait(INTERVAL_SECONDS)

    log("Agent arrêté.")


def cmd_status():
    """Affiche l'état de l'agent : jetons, dernière activité, erreurs récentes."""
    for account in load_accounts():
        print(f"\n===== {account['email']} =====")

        age = token_age_days(account)
        if age is None:
            print("Jeton : date d'autorisation inconnue (relance reauth.bat pour la renseigner)")
        else:
            print(f"Jeton : autorisé il y a {age:.1f} jours (à renouveler avant 7 jours)")

        if not os.path.exists(account["database"]):
            print("Pas encore de base de données.")
            continue

        with get_connection(account["database"]) as connection:
            def one(sql):
                return connection.execute(sql).fetchone()["n"]

            total = one("SELECT COUNT(*) AS n FROM classifications")
            last = connection.execute(
                "SELECT MAX(created_at) AS d FROM action_logs WHERE action_type = 'AUTO'"
            ).fetchone()["d"]
            archived = one(
                "SELECT COUNT(*) AS n FROM action_logs WHERE action_type = 'ARCHIVE' "
                "AND created_at > datetime('now', '-1 day')"
            )
            errors = one(
                "SELECT COUNT(*) AS n FROM action_logs WHERE status = 'ERROR' "
                "AND created_at > datetime('now', '-1 day')"
            )

        print(f"Mails classés : {total}")
        print(f"Dernier mail traité par serve : {last or 'jamais'} (heure UTC)")
        print(f"Dernières 24 h : {archived} archivés, {errors} erreurs")


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "sync"

    if command == "sync":
        cmd_sync(int(sys.argv[2]) if len(sys.argv) > 2 else 50)
    elif command == "backfill":
        cmd_sync(int(sys.argv[2]) if len(sys.argv) > 2 else 200, backfill=True)
    elif command == "auth":
        cmd_auth(sys.argv[2])
    elif command == "markread-all":
        cmd_markread_all()
    elif command == "reclassify":
        args = sys.argv[2:]
        dry = "--dry" in args
        only = next((a for a in args if a != "--dry"), None)
        cmd_reclassify(only, dry)
    elif command == "migrate":
        cmd_migrate("--dry" in sys.argv[2:])
    elif command == "serve":
        cmd_serve()
    elif command == "status":
        cmd_status()
    elif command == "report":
        cmd_report(
            sys.argv[2] if len(sys.argv) > 2 else "ARCHIVE",
            int(sys.argv[3]) if len(sys.argv) > 3 else 50,
        )
    elif command == "help":
        print(USAGE)
    else:
        print(f"Commande inconnue : {command}")
        print(USAGE)
        sys.exit(1)