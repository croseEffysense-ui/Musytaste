-- Migration : abandon du catalogue fictif, catalogue dynamique construit à partir des écoutes.
--
-- ⚠️ EFFACE toutes les données des joueurs : comptes, sessions (tout le monde est déconnecté),
-- collections et boosters ouverts. L'ancien catalogue fictif n'existait que dans le code.
-- Après cette migration, le catalogue est vide : il se remplit à la première connexion d'un joueur.
--
-- Avant de lancer : vérifier qu'on vise la bonne base (voir la requête de contrôle dans la demande de fusion).
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.

begin;

-- Garde-fou : refuse de tourner sur une base qui n'a pas le schéma Musytaste.
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.collection') is null
       or to_regclass('public.boosters') is null or to_regclass('public.sessions') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
end $$;

-- Réinitialisation. « cascade » vide aussi les tables qui pointent vers joueurs : si la migration
-- est relancée, le catalogue dynamique (artistes, albums, morceaux, liaisons) est donc vidé aussi.
truncate table collection, boosters, sessions, joueurs restart identity cascade;

-- Catalogue dynamique : artistes, albums et morceaux créés à partir des écoutes des joueurs.
-- Identifiant = identifiant de la source, préfixé (ex. 'spotify:track:…') : un élément n'existe qu'une fois.
-- Traçabilité : « créé par » (premier joueur à l'avoir fait entrer) et « premier tirage »
-- (premier joueur à l'avoir tiré dans un booster, vide jusque-là, figé ensuite).
create table if not exists artistes (
    id text primary key,
    nom text not null,
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    check (premier_tirage_par is null or premier_tirage_le is not null)
);

create table if not exists albums (
    id text primary key,
    nom text not null,
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    check (premier_tirage_par is null or premier_tirage_le is not null)
);

create table if not exists morceaux (
    id text primary key,
    nom text not null,
    album_id text not null references albums(id),
    duree_ms int,
    isrc text,                                -- code international du morceau, pour le reconnaître entre sources
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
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

commit;
