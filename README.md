# Gmail Sorter Local : tri de boîte Gmail par IA locale

>  **Le projet officiel est [MailSortr AI](https://github.com/RemyNg22/MailSortr-AI)**
> (multi-fournisseurs, interface, maintenu). Ce dépôt n'en est que le **prototype**.
>
> **EN:** Prototype of [MailSortr AI](https://github.com/RemyNg22/MailSortr-AI), the official project.
> A local AI agent (Ollama + Qwen) that sorts a Gmail inbox: one label per category, archives
> low-value mail, never deletes anything. Gmail only, French prompt, AI-assisted code, not maintained.

Un agent qui trie votre boîte Gmail avec un modèle d'IA **qui tourne sur votre ordinateur**
(Ollama + `qwen3:4b`). Le contenu de vos mails n'est envoyé à aucun service d'IA externe.

## Statut de ce dépôt

- **Prototype de test**, conservé comme référence : il a servi de base au projet officiel.
- **Développé avec l'assistance d'une IA** (génération et relecture du code par un modèle de langage,
  puis essais sur de vraies boîtes par l'auteur). Relisez le code avant de lui donner accès à vos mails.
- **Non maintenu** : pas de mises à jour, pas de support, pas de contributions attendues.
  Pour un usage réel, utilisez [MailSortr AI](https://github.com/RemyNg22/MailSortr-AI).
- Gmail uniquement, prompt et catégories en français, installation via Docker.
  Lisez la section [Limites](#limites) avant de l'utiliser sur une boîte importante.

## Ce que fait l'agent

- Classe chaque mail dans **une des 12 catégories** (banque, factures, achats, administratif,
  carrière, voyages, personnel, comptes/services, réseaux sociaux, newsletters, publicités, à vérifier)
  avec une importance (critique, importante, normale, faible).
- Pose un libellé Gmail `IA/<catégorie>` et un libellé de priorité.
- **Archive** (sort de la boîte de réception) seulement ce qui est sans risque : publicités,
  newsletters, notifications et réseaux sociaux de faible importance. Jamais un mail étoilé.
  Les mails archivés restent **non lus** et visibles dans leur libellé.
- Peut passer tous les anciens mails en « lu » (les ids sont sauvegardés avant, pour pouvoir annuler).
- Tourne en continu (`serve`) : les nouveaux mails sont triés toutes les 10 minutes.
- **Ne supprime jamais rien** : aucun appel de suppression ou de corbeille dans le code.

Principe de sécurité : le modèle *propose* une catégorie, le code Python *décide* (règles par
expéditeur, garde-fous, liste blanche d'archivage).

## Prérequis

- Windows, macOS ou Linux avec [Docker Desktop](https://www.docker.com/products/docker-desktop/)
- Un compte Google et environ 10 Go de disque (images Docker + modèle)
- Une machine pas trop lente : sans carte graphique NVIDIA, comptez plusieurs dizaines de secondes
  par mail (30 à 45 s mesurées sur un PC sans GPU) ; à vérifier sur votre machine.

## Installation

### 1. Récupérer le projet

```
git clone https://github.com/RemyNg22/gmail-sorter-local.git
cd gmail-sorter-local
```

### 2. Créer votre accès Gmail (une seule fois)

Vous devez créer **votre propre** accès OAuth : aucun identifiant n'est fourni avec le projet.

1. Allez sur <https://console.cloud.google.com/> et créez un projet.
2. *API et services → Bibliothèque* : activez **Gmail API**.
3. *API et services → Écran de consentement OAuth* : type **Externe**, laissez le statut
   **Test**, puis ajoutez votre adresse Gmail dans **Utilisateurs test**.
4. *Identifiants → Créer des identifiants → ID client OAuth*, type **Application de bureau**.
5. Téléchargez le fichier JSON, renommez-le **`credentials.json`** et placez-le dans le dossier
   `credentials/`.

Les écrans de Google changent parfois : si un libellé diffère, suivez l'esprit des étapes.

> **Jeton de 7 jours.** En statut « Test », Google fait expirer l'autorisation au bout de 7 jours.
> Il faut la renouveler chaque semaine avec `reauth.bat` (voir plus bas). Passer en « Production »
> demande une vérification Google pour ce type d'accès (`gmail.modify`) ; les conditions actuelles
> n'ont pas été vérifiées, consultez la documentation Google.

### 3. Configurer vos comptes

```
copy config\accounts.example.yaml config\accounts.yaml
copy .env.example .env
```

Éditez `config\accounts.yaml` : indiquez votre adresse et un identifiant court (ex. `perso`).

### 4. Démarrer et télécharger le modèle

```
docker compose up -d ollama
docker exec -it gmail-ollama ollama pull qwen3:4b
docker compose build
```

### 5. Autoriser Gmail

```
reauth.bat perso
```

(ou `docker compose run --rm -p 127.0.0.1:8080:8080 gmail-agent python main.py auth perso`)

Une URL s'affiche : ouvrez-la, connectez-vous avec le bon compte, passez l'écran « application non
vérifiée » (*Paramètres avancés → continuer*) et autorisez.

### 6. Premier essai prudent

```
docker compose run --rm gmail-agent python main.py sync 20
```

Ouvrez Gmail : seuls des libellés `IA/...` ont été ajoutés. Si le résultat vous convient :

```
docker compose run --rm gmail-agent python main.py backfill 200        # classe, libelle, ARCHIVE
docker compose run --rm gmail-agent python main.py report ARCHIVE 100  # vérifier ce qui a été archivé
docker compose up -d                                                   # tri automatique en continu
```

Toutes les commandes sont décrites dans [COMMANDES.md](COMMANDES.md).

## Personnaliser

- **Règles par expéditeur** : `config/sender_rules.yaml` (résultat immédiat, avant le modèle).
- **Catégories et prompt** : pour l'instant dans `app/classifier.py` (pas encore un simple fichier
  de configuration). Après modification : `python test_classifier.py`, puis `reclassify --dry`.

## Confidentialité

- Le contenu des mails est analysé uniquement par Ollama, en local.
- Seule exception **optionnelle** : si vous renseignez `NTFY_TOPIC`, un message générique
  (« jeton expiré ») est envoyé via le service tiers ntfy.sh. Il ne contient aucune donnée de mail.
- Jetons, base de données et identifiants restent dans `credentials/` et `data/`, exclus du dépôt.

## Limites

- Gmail uniquement ; Outlook et autres boîtes ne sont pas gérés.
- Prompt et catégories en français, non configurables sans toucher au code.
- Un modèle de 4 milliards de paramètres se trompe : vérifiez avec `report`, corrigez avec des règles.
- Jeton à renouveler tous les 7 jours (mode Test de Google).
- Rattraper une très grosse boîte (dizaines de milliers de mails) peut prendre des jours sur CPU.
- Aucune garantie : vous utilisez l'outil sous votre responsabilité. Testez d'abord avec `sync 20`.

## Annuler

- Mail archivé à tort : dans Gmail, ouvrez le libellé `IA/...`, sélectionnez-le, « Déplacer vers la
  boîte de réception ».
- Rien n'est jamais supprimé.

## Licence

Aucune licence n'est fournie : ce code est publié pour consultation et référence. Sans licence,
tous droits restent réservés à l'auteur ; pour un code réutilisable sous licence libre, voir le
dépôt officiel [MailSortr AI](https://github.com/RemyNg22/MailSortr-AI).