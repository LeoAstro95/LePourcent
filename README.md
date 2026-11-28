# LePourcent

Suivi des actions du CAC 40 : ma liste, classement du jour, Top & Flop de la semaine,
et un rapport Telegram chaque soir de semaine vers 17h45.

## Comment ça marche

```
GitHub Actions (17h45, lun → ven)
  └─ scripts/maj_soir.py
       ├─ Yahoo Finance (yfinance) → clôtures + cours 5 min
       ├─ Google News (RSS)        → titres d'articles
       ├─ Supabase (base de données)
       └─ Telegram                 → rapport à chaque utilisateur
Site web (étape 2) ──lit──> Supabase
```

## Étape 1 — mise en place (à faire une fois)

### 1. Supabase
1. Crée un compte sur https://supabase.com puis **New project**
   (nom : `lepourcent`, région : **West EU (Paris)**, note bien le mot de passe de la base).
2. Menu **SQL Editor** → **New query** → colle tout `supabase/schema.sql` → **Run**.
   Tu dois voir `Success`. Dans **Table Editor**, la table `actions` contient 40 lignes.
3. Menu **Project Settings → API Keys** : note
   - l'**URL du projet** (`https://xxxx.supabase.co`, dans *Data API*) ;
   - la **clé secrète** (*secret key*, ou *service_role* dans l'onglet *Legacy API keys*).
   ⚠️ Cette clé donne tous les droits : elle va **uniquement** dans les secrets GitHub,
   jamais dans le code ni dans le site.

### 2. Bot Telegram
1. Dans Telegram, écris à **@BotFather** → `/newbot` → nom `LePourcent` → garde le **token**.
2. Envoie un message quelconque à ton nouveau bot.
3. Ouvre `https://api.telegram.org/bot<TOKEN>/getUpdates` dans ton navigateur
   et note le nombre après `"chat":{"id":` → c'est ton **chat_id**.

### 3. GitHub
1. Crée un dépôt `lepourcent` et envoie-y tous ces fichiers (en gardant le dossier `.github`).
2. **Settings → Secrets and variables → Actions → New repository secret**, crée :
   | Nom | Valeur |
   |---|---|
   | `SUPABASE_URL` | l'URL du projet |
   | `SUPABASE_SERVICE_KEY` | la clé secrète |
   | `TELEGRAM_BOT_TOKEN` | le token du bot |

### 4. Importer l'historique
Onglet **Actions** → **Import historique (1 an)** → **Run workflow**.
À la fin, le journal affiche `OK : … cours journaliers`. Si une action est signalée
« sans données », son symbole Yahoo est à corriger dans la table `actions`.

### 5. Créer ton compte et ta liste
1. Supabase → **Authentication → Users → Add user → Create new user**
   (ton e-mail + un mot de passe, coche *Auto Confirm User*).
2. **SQL Editor**, remplace l'e-mail et le chat_id puis **Run** :

```sql
update public.profiles
set telegram_chat_id = 123456789
where id = (select id from auth.users where email = 'ton@email.fr');

insert into public.watchlist (user_id, ticker)
select u.id, t
from auth.users u, unnest(array['TTE.PA', 'AIR.PA', 'MC.PA']) as t
where u.email = 'ton@email.fr';
```

(Plus tard, le site permettra d'ajouter/retirer des actions et de relier Telegram tout seul.)

### 6. Tester
Onglet **Actions** → **Mise à jour du soir** → **Run workflow** (case « Forcer » cochée).
Tu dois recevoir le rapport sur Telegram en 1 à 2 minutes.

Ensuite tout est automatique : chaque soir de semaine vers 17h45.
GitHub peut lancer la tâche avec quelques minutes de retard, c'est normal.

## Bon à savoir
- **Jours fériés de la Bourse** : le script voit qu'il n'y a pas de cotation et n'envoie rien.
- **Vendredi** : le rapport contient en plus le bilan de la semaine et le Top/Flop 3 du CAC 40.
- **yfinance** n'est pas une API officielle : parfait pour démarrer, mais à remplacer par
  un fournisseur payant (EODHD, Twelve Data…) avant d'ouvrir le site au public.
  Seul `commun.py → telecharger()` sera à modifier.
- **Actualités** : on stocke seulement le titre, la source et le lien de chaque article.
