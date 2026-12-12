-- Migration : droits de l'app sur la table du booster d'écoute (complète 20261227090000_booster_ecoute.sql).
--
-- Sans elle, l'app (rôle service_role) ne peut ni lire ni remplir boosters_ecoute : l'onglet Administrateur
-- affiche « Accès refusé » et le booster d'écoute n'apparaît pas. N'efface aucune donnée ; peut être relancée.

begin;

do $$
begin
    if to_regclass('public.boosters_ecoute') is null then
        raise exception 'Table boosters_ecoute absente : lancer d''abord 20261227090000_booster_ecoute.sql. Migration annulée.';
    end if;
end $$;

revoke all on boosters_ecoute from public, anon, authenticated;
grant select, insert on boosters_ecoute to service_role;

commit;
