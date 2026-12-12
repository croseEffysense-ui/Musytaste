-- Migration : booster d'écoute (sections 4.1 et 8 du document de conception).
--
-- N'efface aucune donnée. Elle ajoute à joueurs :
--   - ecoute_secondes : secondes d'écoute acquises vers le prochain booster d'écoute (report compris) ;
--   - ecoute_tranche_debut : début de la première écoute de la tranche en cours ;
--   - ecoute_version : augmente à chaque import (deux imports au même moment ne comptent pas deux fois).
-- Une table boosters_ecoute : un booster d'écoute gagné par ligne (numéro, tranche d'écoute, jour de jeu).
-- Il est ouvert quand la table boosters a sa clé « ecoute:<numero> » (unique par joueur).
-- Une fonction, réservée au service :
--   - enregistrer_ecoutes_et_boosters : écoutes, minutes et boosters gagnés en une seule transaction.
--
-- Joueurs déjà inscrits : 0 minute, aucun booster d'écoute ; les écoutes déjà importées ne comptent pas.
-- À lancer AVANT de déployer le code du booster d'écoute (l'import passe par la nouvelle fonction).
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié. Peut être relancée sans risque.

begin;

-- Garde-fou : refuse de tourner sur une base sans les tables des joueurs, des écoutes et des boosters.
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.ecoutes') is null
       or to_regclass('public.boosters') is null then
        raise exception 'Tables joueurs, ecoutes ou boosters absentes : lancer d''abord supabase/schema.sql. Migration annulée.';
    end if;
end $$;

alter table joueurs add column if not exists ecoute_secondes int not null default 0 check (ecoute_secondes >= 0);
alter table joueurs add column if not exists ecoute_tranche_debut timestamptz;
alter table joueurs add column if not exists ecoute_version int not null default 0;

create table if not exists boosters_ecoute (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    numero int not null check (numero >= 1),
    debut timestamptz not null,               -- début de la première écoute de la tranche
    fin timestamptz not null,                 -- fin de l'écoute qui a complété la tranche
    jour date not null,                       -- jour de jeu de « fin » (plafond de boosters par jour)
    gagne_le timestamptz not null default now(),
    primary key (joueur_id, numero)
);
alter table boosters_ecoute enable row level security;  -- seul le service (clé secrète) y accède
revoke all on boosters_ecoute from public, anon, authenticated;
grant select, insert on boosters_ecoute to service_role;

-- Enregistre l'import d'un joueur : écoutes nouvelles, minutes vers le prochain booster et boosters gagnés.
-- La ligne du joueur est verrouillée (for update) : deux imports au même moment passent l'un après l'autre.
-- Si un autre import est passé depuis la lecture de l'app (version différente) ou si une écoute était déjà là,
-- rien n'est enregistré : l'erreur « Musytaste : import concurrent » fait refaire le calcul.
-- Rend le nombre d'écoutes ajoutées.
create or replace function enregistrer_ecoutes_et_boosters(
    p_joueur uuid, p_ecoutes jsonb, p_moment timestamptz, p_version int, p_secondes int,
    p_tranche_debut timestamptz, p_boosters jsonb
)
returns int
language plpgsql
set search_path = public
as $$
declare
    v_version int;
    v_ajoutees int;
begin
    select ecoute_version into v_version from joueurs where id = p_joueur for update;
    if not found or v_version <> p_version then
        raise exception 'Musytaste : import concurrent.' using errcode = 'P0003';
    end if;

    insert into ecoutes (joueur_id, morceau_id, debut, fin, duree_ecoutee_s, duree_estimee, source, confiance, importee_le)
    select p_joueur, e->>'morceau_id', (e->>'debut')::timestamptz, (e->>'fin')::timestamptz,
           (e->>'duree_ecoutee_s')::real, coalesce((e->>'duree_estimee')::boolean, false), e->>'source',
           e->>'confiance', p_moment
    from jsonb_array_elements(coalesce(p_ecoutes, '[]'::jsonb)) as e
    on conflict (joueur_id, morceau_id, fin) do nothing;
    get diagnostics v_ajoutees = row_count;
    if v_ajoutees < jsonb_array_length(coalesce(p_ecoutes, '[]'::jsonb)) then
        raise exception 'Musytaste : import concurrent.' using errcode = 'P0003';
    end if;

    update joueurs
        set ecoute_secondes = p_secondes, ecoute_tranche_debut = p_tranche_debut, ecoute_version = ecoute_version + 1
        where id = p_joueur;

    insert into boosters_ecoute (joueur_id, numero, debut, fin, jour, gagne_le)
    select p_joueur, (b->>'numero')::int, (b->>'debut')::timestamptz, (b->>'fin')::timestamptz,
           (b->>'jour')::date, p_moment
    from jsonb_array_elements(coalesce(p_boosters, '[]'::jsonb)) as b;

    return v_ajoutees;
end;
$$;

revoke execute on function enregistrer_ecoutes_et_boosters(uuid, jsonb, timestamptz, int, int, timestamptz, jsonb)
    from public, anon, authenticated;
grant execute on function enregistrer_ecoutes_et_boosters(uuid, jsonb, timestamptz, int, int, timestamptz, jsonb)
    to service_role;

commit;
