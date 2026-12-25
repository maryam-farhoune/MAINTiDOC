# Bot Telegram MaintiDoc (livrable L4.1)

## Mise en place

1. Créer un bot avec **@BotFather** (`/newbot`), copier le jeton dans `.env` : `TELEGRAM_BOT_TOKEN=...`
2. Lancer l'API : `uvicorn maintidoc.api.main:app --port 8000`
3. Lancer le bot : `python -m maintidoc.bot.telegram_bot` (ou `docker compose --profile app --profile bot up -d`)

## Lier son compte

Le bot ne fait confiance à aucun identifiant envoyé par l'utilisateur :

1. Obtenir un code : `POST /api/messaging/link-code` avec l'en-tête `X-User-Id` (valable 10 min, signé HMAC).
2. Envoyer au bot : `/start <code>`.
3. Le lien « compte Telegram → identité » est stocké côté serveur (`data/bot_accounts.json`).

Un compte non lié ne peut utiliser que `/start` et `/help`.

## Commandes

| Commande | Exemple | Effet |
|---|---|---|
| `/ask` | `/ask Seuil de l'alarme A01 de la PCN-65 ?` | Réponse sourcée (document, page) |
| photo + légende | photo du panneau, légende « que signifie ce voyant ? » | Analyse VLM + recherche documentaire |
| `/history` | `/history P-101` | Interventions de l'équipement |
| `/tickets` | `/tickets C-202` | Tickets ouverts |
| `/create_ticket` | `/create_ticket P-101 vibrations côté accouplement` | Brouillon + boutons Approuver / Annuler |
| `/approve` | | Crée le ticket du brouillon affiché |
| `/cancel` | | Annule le brouillon en attente |

## Sécurité

| Contrôle | Où |
|---|---|
| Identité liée par code signé et expirant | `maintidoc/bot/linking.py` |
| Droits vérifiés par l'API, pas par le bot | rôle lecteur → « Action refusée » |
| Approbation unique : les boutons disparaissent après un clic | `telegram_bot.py` |
| Limite : 10 demandes par minute et par compte | `BotService` |
| Jeton du bot uniquement dans `.env` | `.env.example` |
