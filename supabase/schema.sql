-- Schéma Musytaste pour Supabase.
-- À exécuter une fois dans Supabase : SQL Editor → New query → coller → Run.
-- Peut être relancé sans risque (if not exists / or replace).
--
-- Sécurité : la sécurité au niveau des lignes (RLS) est activée sans aucune règle d'accès.
-- Les clés publiques (anon / publishable) ne peuvent donc rien lire ni écrire.
-- Seule l'app, côté serveur, avec la clé secrète gardée dans les secrets Streamlit, y accède.

create table if not exists joueurs (
    id uuid primary key default gen_random_uuid(),
    spotify_id text not null unique,          -- un compte Spotify = un seul joueur
    nom text,
    cree_le timestamptz not null default now()
);

create table if not exists collection (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    carte_id text not null,
    exemplaires int not null default 1 check (exemplaires >= 1),  -- 1 carte + copies en stock
    premiere_obtention timestamptz not null default now(),
    primary key (joueur_id, carte_id)
);

create table if not exists boosters (
    id bigint generated always as identity primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    type text not null check (type in ('quotidien', 'ecoute')),
    cartes text[] not null,
    ouvert_le timestamptz not null default now()
);
create index if not exists boosters_joueur_type_date on boosters (joueur_id, type, ouvert_le desc);

-- Sessions de connexion : le navigateur garde le jeton, la base seulement son empreinte (SHA-256).
create table if not exists sessions (
    empreinte text primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    cree_le timestamptz not null default now(),
    expire_le timestamptz not null
);

alter table joueurs enable row level security;
alter table collection enable row level security;
alter table boosters enable row level security;
alter table sessions enable row level security;

-- Ajoute une carte à la collection en une seule opération : +1 exemplaire, plafonné à p_max.
create or replace function ajouter_carte(p_joueur uuid, p_carte text, p_max int)
returns void
language sql
set search_path = public
as $$
    insert into collection (joueur_id, carte_id, exemplaires)
    values (p_joueur, p_carte, 1)
    on conflict (joueur_id, carte_id)
    do update set exemplaires = least(collection.exemplaires + 1, p_max);
$$;

-- Les fonctions sont appelables par tout le monde par défaut : on réserve celle-ci à l'app.
revoke execute on function ajouter_carte(uuid, text, int) from public, anon, authenticated;

-- Droits explicites pour l'app (rôle service_role, utilisé avec la clé secrète).
-- Certains projets Supabase ne donnent plus ces droits automatiquement sur les nouvelles tables.
grant usage on schema public to service_role;
grant select, insert, update, delete on joueurs, collection, boosters, sessions to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function ajouter_carte(uuid, text, int) to service_role;
