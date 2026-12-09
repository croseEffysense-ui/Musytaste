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
-- p_moment : date de première obtention (sert à la pré-maîtrise), gardée si la carte est déjà là.
create or replace function ajouter_carte(p_joueur uuid, p_carte text, p_max int, p_moment timestamptz)
returns void
language sql
set search_path = public
as $$
    insert into collection (joueur_id, carte_id, exemplaires, premiere_obtention)
    values (p_joueur, p_carte, 1, p_moment)
    on conflict (joueur_id, carte_id)
    do update set exemplaires = least(collection.exemplaires + 1, p_max);
$$;

-- Les fonctions sont appelables par tout le monde par défaut : on réserve celle-ci à l'app.
revoke execute on function ajouter_carte(uuid, text, int, timestamptz) from public, anon, authenticated;

-- Catalogue dynamique : artistes, albums et morceaux créés à partir des écoutes des joueurs.
-- Identifiant = identifiant de la source, préfixé (ex. 'spotify:track:…') : un élément n'existe qu'une fois.
-- Traçabilité : « créé par » (premier joueur à l'avoir fait entrer) et « premier tirage »
-- (premier joueur à l'avoir tiré dans un booster, vide jusque-là, figé ensuite).
-- Rareté : tirée au hasard à la création, puis fixe. Compteur de tirages : rend la carte un peu
-- moins probable dans sa rareté à mesure qu'elle est tirée (section 3 du document de conception).
create table if not exists artistes (
    id text primary key,
    nom text not null,
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    tirages bigint not null default 0 check (tirages >= 0),  -- tirages dans les boosters, tous joueurs confondus
    check (premier_tirage_par is null or premier_tirage_le is not null)
);

create table if not exists albums (
    id text primary key,
    nom text not null,
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    tirages bigint not null default 0 check (tirages >= 0),  -- tirages dans les boosters, tous joueurs confondus
    check (premier_tirage_par is null or premier_tirage_le is not null)
);

create table if not exists morceaux (
    id text primary key,
    nom text not null,
    album_id text not null references albums(id),
    duree_ms int,
    isrc text,                                -- code international du morceau, pour le reconnaître entre sources
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    tirages bigint not null default 0 check (tirages >= 0),  -- tirages dans les boosters, tous joueurs confondus
    check (premier_tirage_par is null or premier_tirage_le is not null)
);
create index if not exists morceaux_album on morceaux (album_id);

-- Plusieurs artistes par album ou par morceau (collaborations, featurings) : tables de liaison.
-- position 0 = artiste principal.
create table if not exists album_artistes (
    album_id text not null references albums(id) on delete cascade,
    artiste_id text not null references artistes(id),
    position int not null check (position >= 0),
    primary key (album_id, artiste_id)
);
create index if not exists album_artistes_artiste on album_artistes (artiste_id);

create table if not exists morceau_artistes (
    morceau_id text not null references morceaux(id) on delete cascade,
    artiste_id text not null references artistes(id),
    position int not null check (position >= 0),
    primary key (morceau_id, artiste_id)
);
create index if not exists morceau_artistes_artiste on morceau_artistes (artiste_id);

alter table artistes enable row level security;
alter table albums enable row level security;
alter table morceaux enable row level security;
alter table album_artistes enable row level security;
alter table morceau_artistes enable row level security;

-- Note le premier joueur à tirer chaque carte ('artiste:…', 'album:…', 'morceau:…').
-- La garde porte sur la date : même si le joueur est supprimé, la carte ne peut plus être re-marquée.
-- Rend les cartes réellement marquées.
create or replace function marquer_premier_tirage(p_cartes text[], p_joueur uuid, p_moment timestamptz)
returns table (carte_id text)
language sql
set search_path = public
as $$
    with a as (
        update artistes set premier_tirage_par = p_joueur, premier_tirage_le = p_moment
        where 'artiste:' || id = any(p_cartes) and premier_tirage_le is null
        returning 'artiste:' || id as carte
    ), al as (
        update albums set premier_tirage_par = p_joueur, premier_tirage_le = p_moment
        where 'album:' || id = any(p_cartes) and premier_tirage_le is null
        returning 'album:' || id as carte
    ), m as (
        update morceaux set premier_tirage_par = p_joueur, premier_tirage_le = p_moment
        where 'morceau:' || id = any(p_cartes) and premier_tirage_le is null
        returning 'morceau:' || id as carte
    )
    select carte from a union all select carte from al union all select carte from m;
$$;

revoke execute on function marquer_premier_tirage(text[], uuid, timestamptz) from public, anon, authenticated;
grant select, insert, update, delete on artistes, albums, morceaux, album_artistes, morceau_artistes to service_role;
grant execute on function marquer_premier_tirage(text[], uuid, timestamptz) to service_role;

-- +1 au compteur de chaque carte tirée ('artiste:…', 'album:…', 'morceau:…') ; une carte présente
-- deux fois dans la liste compte deux fois. « tirages = tirages + n » est calculé par la base sur
-- la ligne verrouillée : deux boosters ouverts au même moment ne perdent aucun tirage.
create or replace function compter_tirages(p_cartes text[])
returns void
language plpgsql
set search_path = public
as $$
begin
    update artistes t set tirages = t.tirages + n.fois
    from (select c, count(*) as fois from unnest(p_cartes) as c group by c) n
    where n.c like 'artiste:%' and t.id = substr(n.c, length('artiste:') + 1);

    update albums t set tirages = t.tirages + n.fois
    from (select c, count(*) as fois from unnest(p_cartes) as c group by c) n
    where n.c like 'album:%' and t.id = substr(n.c, length('album:') + 1);

    update morceaux t set tirages = t.tirages + n.fois
    from (select c, count(*) as fois from unnest(p_cartes) as c group by c) n
    where n.c like 'morceau:%' and t.id = substr(n.c, length('morceau:') + 1);
end;
$$;

-- Réservée à l'app (clé secrète), comme les autres fonctions.
revoke execute on function compter_tirages(text[]) from public, anon, authenticated;
grant execute on function compter_tirages(text[]) to service_role;

-- Historique d'écoute de chaque joueur : seulement les écoutes valides (30 s ou plus).
-- La maîtrise des cartes est recalculée à partir de cet historique ; elle n'est pas stockée.
-- Spotify rend les 50 dernières écoutes à chaque import : (joueur, morceau, fin) évite les doublons.
create table if not exists ecoutes (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    morceau_id text not null references morceaux(id),
    debut timestamptz not null,
    fin timestamptz not null,
    duree_ecoutee_s real not null check (duree_ecoutee_s >= 0),
    duree_estimee boolean not null default false,  -- Spotify ne donne pas la durée écoutée : elle est estimée
    source text not null,
    confiance text not null,
    importee_le timestamptz not null default now(),
    primary key (joueur_id, morceau_id, fin)
);
create index if not exists ecoutes_joueur_debut on ecoutes (joueur_id, debut);

-- Accès Spotify gardé pour importer les écoutes à chaque visite sans reconnecter Spotify.
-- Le jeton de renouvellement ne donne que les droits demandés (écoutes récentes, lecteur) ;
-- il est supprimé avec le joueur, ou quand Spotify le refuse.
create table if not exists jetons_spotify (
    joueur_id uuid primary key references joueurs(id) on delete cascade,
    jeton_renouvellement text not null,
    dernier_import_le timestamptz,
    maj_le timestamptz not null default now()
);

alter table ecoutes enable row level security;
alter table jetons_spotify enable row level security;
grant select, insert, update, delete on ecoutes, jetons_spotify to service_role;

-- Niveaux des joueurs (section 6 du document de conception) et pseudo.
-- Pseudo : unique sans tenir compte des majuscules (colonne calculée `pseudo_cle`, index unique) ;
-- vide tant que le joueur ne l'a pas choisi. XP totale : gardée sur le joueur pour être lue d'un coup,
-- toujours égale à la somme de son journal `gains_xp`, car seule la fonction gagner_xp modifie les deux.
alter table joueurs add column if not exists pseudo text;
alter table joueurs add column if not exists pseudo_cle text generated always as (lower(pseudo)) stored;
alter table joueurs add column if not exists xp bigint not null default 0 check (xp >= 0);
create unique index if not exists joueurs_pseudo_unique on joueurs (pseudo_cle);

-- Journal des gains d'XP, pour les auditer. `cle` est unique par joueur (ex. 'carte:artiste:…',
-- 'palier:album:…:or', 'booster_quotidien:2026-12-09') : la même XP n'est jamais donnée deux fois.
create table if not exists gains_xp (
    id bigint generated always as identity primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    source text not null check (source in ('booster_quotidien', 'nouvelle_carte', 'palier_maitrise', 'apercu')),
    cle text not null,
    montant int not null check (montant > 0 or (source = 'apercu' and montant <> 0)),
    gagne_le timestamptz not null default now(),
    unique (joueur_id, cle)
);

alter table gains_xp enable row level security;
grant select, insert, update, delete on gains_xp to service_role;

-- Enregistre des gains (tableau JSON de {source, cle, montant}) et ajoute à l'XP totale du joueur
-- seulement ceux dont la clé est nouvelle. Une seule transaction : journal et total ne divergent jamais.
-- Rend l'XP totale.
create or replace function gagner_xp(p_joueur uuid, p_gains jsonb, p_moment timestamptz)
returns bigint
language plpgsql
set search_path = public
as $$
declare
    ajout bigint;
    total bigint;
begin
    with nouveaux as (
        insert into gains_xp (joueur_id, source, cle, montant, gagne_le)
        select p_joueur, g->>'source', g->>'cle', (g->>'montant')::int, p_moment
        from jsonb_array_elements(p_gains) as g
        on conflict (joueur_id, cle) do nothing
        returning montant
    )
    select coalesce(sum(montant), 0) into ajout from nouveaux;
    update joueurs set xp = greatest(0, xp + ajout) where id = p_joueur returning xp into total;
    return coalesce(total, 0);
end;
$$;

revoke execute on function gagner_xp(uuid, jsonb, timestamptz) from public, anon, authenticated;
grant execute on function gagner_xp(uuid, jsonb, timestamptz) to service_role;

-- Droits explicites pour l'app (rôle service_role, utilisé avec la clé secrète).
-- Certains projets Supabase ne donnent plus ces droits automatiquement sur les nouvelles tables.
grant usage on schema public to service_role;
grant select, insert, update, delete on joueurs, collection, boosters, sessions to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function ajouter_carte(uuid, text, int, timestamptz) to service_role;
