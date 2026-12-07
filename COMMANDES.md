# Agent Gmail : aide-mémoire des commandes

Toutes les commandes se lancent dans **PowerShell**, depuis le dossier du projet :

```
cd "<dossier-du-projet>"
```

Chaque commande a la même forme :

```
docker compose run --rm gmail-agent python main.py <COMMANDE> <OPTIONS>
```

Docker Desktop doit être ouvert. Ollama démarre tout seul avec la commande.

---

## 1. Commandes du programme

| Commande | Ce qu'elle fait | Modifie Gmail ? |
|---|---|---|
| `help` | affiche la liste des commandes | non |
| `sync [N]` | classe les N derniers mails (défaut 50) et pose les libellés `IA/...` | ajoute des libellés seulement |
| `reclassify --dry` | montre les changements de classification, n'écrit rien | non |
| `reclassify` | reclasse les mails déjà traités et met à jour les libellés | libellés `IA/...` seulement |
| `reclassify PUBLICITES` | idem, limité à une catégorie | libellés seulement |
| `markread-all` | passe TOUS les mails non lus en lu (sauvegarde des ids avant) | oui : statut lu |
| `migrate --dry` | montre comment les anciens mails seront rangés dans les 12 nouvelles catégories | non |
| `migrate` | applique la migration : change la catégorie en base et les libellés `IA/...` dans Gmail | libellés `IA/...` seulement |
| `serve` | tri automatique en continu des nouveaux mails (lancé par Docker, voir section 2 ter) | libellés et archivage |
| `status` | état de l'agent : âge des jetons, dernière activité, erreurs | non |
| `backfill [N]` | classe, libelle, marque lu et ARCHIVE les anciens mails (défaut 200) | oui : libellés, lu, archivage |
| `report [ACTION] [N]` | liste les N dernières actions d'un type (défaut ARCHIVE, 50) | non |
| `auth COMPTE` | ré-autorise un compte (jeton valable 7 jours de plus) | non |

Actions utilisables avec `report` : `ARCHIVE`, `LABEL`, `MARK_READ`, `RECLASSIFY`, `PROCESS` (erreurs).

## 2. Exemples

```
# Aide
docker compose run --rm gmail-agent python main.py help

# Trier les 50 derniers mails (libellés seulement)
docker compose run --rm gmail-agent python main.py sync 50

# Aperçu des changements après une modification du prompt
docker compose run --rm gmail-agent python main.py reclassify --dry

# Appliquer ces changements
docker compose run --rm gmail-agent python main.py reclassify

# Ne revoir que les publicités
docker compose run --rm gmail-agent python main.py reclassify PUBLICITES --dry

# Tout passer en lu (une seule fois)
docker compose run --rm gmail-agent python main.py markread-all

# Ranger les anciens mails (par paliers de 200)
docker compose run --rm gmail-agent python main.py backfill 200

# Voir ce qui vient d'être archivé (à faire après chaque backfill)
docker compose run --rm gmail-agent python main.py report ARCHIVE 100

# Voir les erreurs
docker compose run --rm gmail-agent python main.py report PROCESS 50

# Ré-autoriser un seul compte
docker compose run --rm --service-ports gmail-agent python main.py auth VOTRE_COMPTE
```

`backfill` reprend là où il s'est arrêté : relance la même commande pour continuer.

## 2 bis. Règles par expéditeur

Le fichier `config\sender_rules.yaml` contient des règles qui passent **avant** Qwen (résultat immédiat et identique à chaque fois). Pour un expéditeur récurrent mal classé, ajoute une règle plutôt que de modifier le prompt :

```yaml
  - match: strava            # texte cherché dans l'expéditeur
    categorie: RESEAUX_SOCIAUX
    importance: FAIBLE
```

Pas besoin de reconstruire l'image : le dossier `config` est monté dans le conteneur.

## 2 ter. Agent en continu (`serve`)

`serve` tourne en arrière-plan dans Docker : toutes les 10 minutes, il trie les mails reçus
dans les 7 derniers jours sur les deux comptes (classification, libellé `IA/...`, archivage
selon la même liste blanche que le backfill). Les mails archivés restent **non lus**.

| Besoin | Commande |
|---|---|
| Démarrer / recréer l'agent | `docker compose up -d` |
| Voir ce qu'il fait en direct | `docker compose logs -f gmail-agent` (Ctrl+C pour quitter les logs, l'agent continue) |
| État (jetons, dernière activité, erreurs) | `docker compose run --rm gmail-agent python main.py status` |
| Arrêter | `docker compose stop gmail-agent` |
| Redémarrer après une modification du code ou du prompt | `docker compose restart gmail-agent` |

**Arrête l'agent avant** `backfill`, `reclassify`, `migrate` ou `markread-all`
(`docker compose stop gmail-agent`), puis redémarre-le après (`docker compose up -d`) :
deux traitements en même temps se disputeraient Ollama et la base SQLite.

**Renouvellement du jeton** : `reauth.bat` fonctionne agent allumé, rien à arrêter.
L'agent prend le nouveau jeton au passage suivant.

**Alertes** : si un jeton expire ou approche de l'expiration (6 jours), l'agent écrit dans
`data\reports\ALERTE_JETON.txt` (au plus une fois toutes les 12 h) et, si tu as renseigné
`NTFY_TOPIC=<un-nom-long-et-aléatoire>` dans `.env`, envoie une notification via ntfy.sh
(application ntfy sur ton téléphone, abonnée au même nom). La notification ne contient
aucune donnée de mail.

**Après une longue interruption** (ordinateur éteint plus de 7 jours) : les mails plus anciens
que 7 jours ne sont pas vus par `serve`, rattrape-les avec `backfill`.

## 3. Test du classifieur (sans toucher à Gmail)

```
docker compose run --rm gmail-agent python test_classifier.py
docker compose run --rm gmail-agent python test_database.py
```

À relancer après chaque modification du prompt dans `classifier.py`.

## 4. Chaque semaine : renouveler les jetons

Double-clique sur **`reauth.bat`** (ou lance les deux commandes `auth`).

1. Une URL s'affiche : copie-la dans ton navigateur.
2. Connecte-toi avec le **bon compte** (un par un).
3. À l'écran "application non vérifiée" : Avancé, puis continuer, puis autoriser.
4. Rappel à mettre dans ton agenda : **tous les 6 jours**.

Quand le jeton est expiré, le tri ne plante pas : il écrit dans `data\reports\ALERTE_JETON.txt` et passe au compte suivant.

## 5. Où sont les fichiers

| Fichier | Contenu |
|---|---|
| `data\accounts\<compte>\database.sqlite` | classifications et journal de toutes les actions |
| `data\accounts\<compte>\token.json` | jeton d'accès (ne jamais partager) |
| `data\accounts\<compte>\authorized_at.txt` | date de la dernière autorisation |
| `data\reports\unread_<compte>.json` | ids des mails qui étaient non lus avant `markread-all` |
| `data\reports\ALERTE_JETON.txt` | alertes de jeton expiré |

## 6. Annuler une erreur

- **Un mail archivé à tort** : dans Gmail, ouvre le libellé `IA/...` concerné, sélectionne le mail, "Déplacer vers la boîte de réception".
- **Un mauvais libellé** : corrige-le à la main dans Gmail, puis note le cas pour le prompt.
- **Mails repassés en non lu** : il n'existe pas encore de commande d'annulation. Les ids sont dans `unread_<compte>.json`, on peut en écrire une si besoin.
- **Rien n'est jamais supprimé ni mis à la corbeille** par cet agent.

## 7. Dépannage

| Message | Cause probable | Solution |
|---|---|---|
| `Jeton expiré pour ...` | jeton de 7 jours expiré | lancer `reauth.bat` |
| `ImportError` / `cannot import name` | un fichier `.py` n'est pas à jour | vérifier l'import cité dans le message et le fichier concerné |
| `Erreur de communication avec Ollama` | Ollama arrêté ou modèle absent | `docker compose up -d ollama`, puis `docker exec -it gmail-ollama ollama list` pour voir si `qwen3:4b` est présent |
| `port is already allocated` (8080) | un ancien conteneur `gmail-agent` créé avant la mise à jour garde encore le port | `docker compose up -d` (recrée le conteneur sans port), puis relancer `auth` |
| L'agent ne trie plus | Ollama arrêté, jeton expiré, ou conteneur arrêté | `main.py status`, `docker compose logs --tail 50 gmail-agent`, `ALERTE_JETON.txt` |
| Erreur après l'autorisation dans le navigateur | redirection OAuth | copier le message exact et l'URL de redirection |

## 8. Ordre de première utilisation

1. `reauth.bat`
2. `sync 50`
3. Corriger le prompt, puis `test_classifier.py`
4. `reclassify --dry`, puis `reclassify`
5. Contrôle visuel des libellés dans Gmail
6. `markread-all`
7. `backfill 200`, puis `report ARCHIVE 100`, puis contrôle dans Gmail
8. `backfill 500`, puis paliers plus gros
