-- Migration : suppression de l'ancienne fonction ouvrir_booster (8 paramètres).
--
-- À lancer APRÈS le déploiement du code qui appelle ouvrir_booster avec p_gains_xp
-- (migration 20261213090000_base_de_donnees.sql déjà faite). Avant, l'app en ligne l'utilise encore.
-- N'efface aucune donnée. Une seule transaction. Peut être relancée sans risque.

begin;

-- Garde-fou : la nouvelle version doit exister, sinon plus aucun booster ne pourrait s'ouvrir.
do $$
begin
    if to_regprocedure('public.ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb)') is null then
        raise exception 'Migration 20261213090000_base_de_donnees.sql pas encore faite. Migration annulée.';
    end if;
end $$;

drop function if exists ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz);

notify pgrst, 'reload schema';

commit;
