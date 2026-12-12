-- Migration : booster offert à un seul joueur (section 4.1 du document de conception).
--
-- N'efface aucune donnée. Elle ajoute la fonction offrir_booster, qui offre un booster à un joueur
-- (table boosters_offerts, déjà utilisée par offrir_booster_a_tous) après avoir vérifié l'administrateur.
-- Peut être lancée avant ou après le déploiement du code : sans elle, seul le don à un joueur échoue, avec un message.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans les boosters offerts (20261217090000_boosters_offerts.sql).
do $$
begin
    if to_regclass('public.boosters_offerts') is null or to_regclass('public.administrateur') is null then
        raise exception 'Migration 20261217090000_boosters_offerts.sql pas encore faite. Migration annulée.';
    end if;
end $$;

-- Booster offert à un seul joueur (section 4.1 du document de conception), migration 20261221090000_booster_offert_a_un_joueur.sql.
-- Même booster offert que pour tous (table boosters_offerts), depuis la section « Joueurs » de l'onglet Administrateur.
-- security definer : la fonction écrit avec les droits de son propriétaire, l'app n'ayant que la lecture.
-- Rend l'identifiant du don.
create or replace function offrir_booster(p_admin uuid, p_joueur uuid, p_moment timestamptz)
returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    v_id bigint;
begin
    if not exists (select 1 from administrateur where joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    if not exists (select 1 from joueurs where id = p_joueur) then
        raise exception 'Musytaste : joueur inconnu.' using errcode = 'P0002';
    end if;
    insert into boosters_offerts (joueur_id, offert_le) values (p_joueur, p_moment) returning id into v_id;
    return v_id;
end;
$$;

revoke execute on function offrir_booster(uuid, uuid, timestamptz) from public, anon, authenticated;
grant execute on function offrir_booster(uuid, uuid, timestamptz) to service_role;
-- Fin du bloc du booster offert à un joueur.

commit;
