-- Migration : historique d'écoute, maîtrise des cartes et import Spotify à chaque visite.
--
-- N'efface aucune donnée : elle ajoute deux tables (ecoutes, jetons_spotify) et une version
-- de la fonction ajouter_carte qui reçoit la date d'obtention.
-- L'ancienne fonction ajouter_carte (3 paramètres) est gardée : l'app déjà en ligne continue de
-- marcher pendant la mise à jour. Elle pourra être supprimée plus tard.
-- Peut être relancée sans risque. Tout se fait dans une seule transaction.

begin;

-- Garde-fou : refuse de tourner sur une base qui n'a pas le schéma Musytaste avec le catalogue dynamique.
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.collection') is null
       or to_regclass('public.morceaux') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
end $$;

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

revoke execute on function ajouter_carte(uuid, text, int, timestamptz) from public, anon, authenticated;
grant execute on function ajouter_carte(uuid, text, int, timestamptz) to service_role;

commit;
