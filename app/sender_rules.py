"""
Règles par expéditeur, appliquées AVANT le modèle.

Une règle correspond à un expéditeur connu et récurrent (Strava, Apple...).
Elle donne toujours le même résultat, instantanément, sans appeler Qwen.
Les règles se modifient dans config/sender_rules.yaml, sans toucher au code.
"""

import os
import yaml

from classifier import CATEGORIES, IMPORTANCES, determine_action


def load_rules(path: str) -> list:
    """Charge et valide les règles. Retourne [] si le fichier n'existe pas."""
    if not os.path.exists(path):
        return []

    with open(path, "r", encoding="utf-8") as file:
        data = yaml.safe_load(file) or {}

    rules = []

    for number, rule in enumerate(data.get("rules") or [], start=1):
        match = str(rule.get("match", "")).strip().lower()

        if not match:
            raise ValueError(f"sender_rules.yaml, règle {number} : 'match' manquant")

        if rule.get("categorie") not in CATEGORIES:
            raise ValueError(
                f"sender_rules.yaml, règle {number} : catégorie invalide "
                f"({rule.get('categorie')})"
            )

        if rule.get("importance") not in IMPORTANCES:
            raise ValueError(
                f"sender_rules.yaml, règle {number} : importance invalide "
                f"({rule.get('importance')})"
            )

        rules.append({
            "match": match,
            "subject_contains": [
                str(word).lower() for word in (rule.get("subject_contains") or [])
            ],
            "categorie": rule["categorie"],
            "importance": rule["importance"],
        })

    return rules


def classify_by_rule(rules: list, sender: str, subject: str):
    """Retourne la classification de la première règle qui correspond, sinon None."""
    sender = (sender or "").lower()
    subject = (subject or "").lower()

    for rule in rules:
        if rule["match"] not in sender:
            continue

        if rule["subject_contains"] and not any(
            word in subject for word in rule["subject_contains"]
        ):
            continue

        return {
            "categorie": rule["categorie"],
            "importance": rule["importance"],
            "action": determine_action(rule["categorie"], rule["importance"]),
        }

    return None