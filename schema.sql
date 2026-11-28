-- =====================================================================
-- LePourcent — schéma de la base Supabase
-- À coller une seule fois dans Supabase > SQL Editor > New query > Run
-- =====================================================================

-- ---------- 1. Les actions suivies par le site (CAC 40 pour commencer)
create table if not exists public.actions (
  ticker  text primary key,          -- symbole Yahoo, ex : TTE.PA
  code    text not null,             -- code court affiché, ex : TTE
  nom     text not null,             -- ex : TotalEnergies
  indice  text not null default 'CAC40',
  actif   boolean not null default true
);

-- ---------- 2. Un cours de clôture par action et par jour (historique)
create table if not exists public.cours_jour (
  ticker        text not null references public.actions(ticker) on delete cascade,
  jour          date not null,
  ouverture     numeric(12,4),
  haut          numeric(12,4),
  bas           numeric(12,4),
  cloture       numeric(12,4) not null,
  volume        bigint,
  variation_pct numeric(8,4),        -- % par rapport à la clôture précédente
  primary key (ticker, jour)
);
create index if not exists cours_jour_jour_idx on public.cours_jour (jour);

-- ---------- 3. Cours toutes les 5 minutes du dernier jour (courbe 24 h)
create table if not exists public.cours_intraday (
  ticker  text not null references public.actions(ticker) on delete cascade,
  instant timestamptz not null,
  prix    numeric(12,4) not null,
  primary key (ticker, instant)
);

-- ---------- 4. Actualités (titre + source + lien uniquement)
create table if not exists public.actualites (
  id        bigint generated always as identity primary key,
  ticker    text not null references public.actions(ticker) on delete cascade,
  titre     text not null,
  source    text,
  url       text not null unique,
  publie_le timestamptz not null
);
create index if not exists actualites_ticker_idx on public.actualites (ticker, publie_le desc);

-- ---------- 5. Bilan de chaque semaine (calculé le vendredi soir)
create table if not exists public.bilans_hebdo (
  semaine_debut date not null,       -- le lundi de la semaine
  ticker        text not null references public.actions(ticker) on delete cascade,
  variation_pct numeric(8,4) not null,
  primary key (semaine_debut, ticker)
);

-- ---------- 6. Profil de chaque utilisateur (créé automatiquement à l'inscription)
create table if not exists public.profiles (
  id               uuid primary key references auth.users(id) on delete cascade,
  pseudo           text,
  telegram_chat_id bigint,
  cree_le          timestamptz not null default now()
);

-- ---------- 7. Liste de suivi : quel utilisateur suit quelle action
create table if not exists public.watchlist (
  user_id  uuid not null references auth.users(id) on delete cascade,
  ticker   text not null references public.actions(ticker) on delete cascade,
  ajoute_le timestamptz not null default now(),
  primary key (user_id, ticker)
);

-- ---------- 8. Journal des exécutions du script du soir (évite les doublons)
create table if not exists public.executions (
  jour       date primary key,
  fini_le    timestamptz not null default now(),
  resume     text
);

-- =====================================================================
-- Sécurité (Row Level Security)
--  - les données de marché sont lisibles par tout le monde
--  - chaque utilisateur ne voit et ne modifie que SON profil et SA liste
--  - seul le script (clé service_role) peut écrire les cours et actualités
-- =====================================================================
alter table public.actions        enable row level security;
alter table public.cours_jour     enable row level security;
alter table public.cours_intraday enable row level security;
alter table public.actualites     enable row level security;
alter table public.bilans_hebdo   enable row level security;
alter table public.profiles       enable row level security;
alter table public.watchlist      enable row level security;
alter table public.executions     enable row level security;

create policy "lecture publique" on public.actions        for select using (true);
create policy "lecture publique" on public.cours_jour     for select using (true);
create policy "lecture publique" on public.cours_intraday for select using (true);
create policy "lecture publique" on public.actualites     for select using (true);
create policy "lecture publique" on public.bilans_hebdo   for select using (true);

create policy "mon profil : lire"     on public.profiles for select using (auth.uid() = id);
create policy "mon profil : modifier" on public.profiles for update using (auth.uid() = id);

create policy "ma liste : lire"      on public.watchlist for select using (auth.uid() = user_id);
create policy "ma liste : ajouter"   on public.watchlist for insert with check (auth.uid() = user_id);
create policy "ma liste : retirer"   on public.watchlist for delete using (auth.uid() = user_id);

-- Création automatique du profil quand quelqu'un s'inscrit
create or replace function public.nouveau_profil()
returns trigger language plpgsql security definer set search_path = public as $$
begin
  insert into public.profiles (id, pseudo)
  values (new.id, split_part(new.email, '@', 1));
  return new;
end;
$$;

drop trigger if exists a_l_inscription on auth.users;
create trigger a_l_inscription
  after insert on auth.users
  for each row execute function public.nouveau_profil();

-- =====================================================================
-- Les 40 actions du CAC 40
-- (composition à vérifier sur euronext.com : elle change quelques fois par an)
-- =====================================================================
insert into public.actions (ticker, code, nom) values
  ('AC.PA','AC','Accor'),
  ('AI.PA','AI','Air Liquide'),
  ('AIR.PA','AIR','Airbus'),
  ('MT.AS','MT','ArcelorMittal'),
  ('CS.PA','CS','AXA'),
  ('BNP.PA','BNP','BNP Paribas'),
  ('EN.PA','EN','Bouygues'),
  ('BVI.PA','BVI','Bureau Veritas'),
  ('CAP.PA','CAP','Capgemini'),
  ('CA.PA','CA','Carrefour'),
  ('ACA.PA','ACA','Crédit Agricole'),
  ('BN.PA','BN','Danone'),
  ('DSY.PA','DSY','Dassault Systèmes'),
  ('EDEN.PA','EDEN','Edenred'),
  ('ENGI.PA','ENGI','Engie'),
  ('EL.PA','EL','EssilorLuxottica'),
  ('ERF.PA','ERF','Eurofins Scientific'),
  ('ENX.PA','ENX','Euronext'),
  ('RMS.PA','RMS','Hermès'),
  ('KER.PA','KER','Kering'),
  ('OR.PA','OR','L''Oréal'),
  ('LR.PA','LR','Legrand'),
  ('MC.PA','MC','LVMH'),
  ('ML.PA','ML','Michelin'),
  ('ORA.PA','ORA','Orange'),
  ('RI.PA','RI','Pernod Ricard'),
  ('PUB.PA','PUB','Publicis'),
  ('RNO.PA','RNO','Renault'),
  ('SAF.PA','SAF','Safran'),
  ('SGO.PA','SGO','Saint-Gobain'),
  ('SAN.PA','SAN','Sanofi'),
  ('SU.PA','SU','Schneider Electric'),
  ('GLE.PA','GLE','Société Générale'),
  ('STLAP.PA','STLAP','Stellantis'),
  ('STMPA.PA','STMPA','STMicroelectronics'),
  ('HO.PA','HO','Thales'),
  ('TTE.PA','TTE','TotalEnergies'),
  ('URW.PA','URW','Unibail-Rodamco-Westfield'),
  ('VIE.PA','VIE','Veolia'),
  ('DG.PA','DG','Vinci')
on conflict (ticker) do update set code = excluded.code, nom = excluded.nom;
