-- Migration : deux boosters du jour au choix, « Mon catalogue » et « Catalogue commun » (section 4 du
-- document de conception).
--
-- N'efface aucune donnée. Elle accepte les deux nouveaux types dans boosters.type ; « quotidien » reste
-- accepté pour les boosters déjà ouverts.
-- Rien d'autre à changer : les deux boosters du jour partagent la clé 'quotidien:<jour>', et l'index unique
-- boosters_joueur_cle (joueur_id, cle) refuse déjà un second booster du jour, même ouvert au même instant.
--
-- À lancer AVANT de déployer le code des deux boosters : sans elle, l'ouverture d'un booster du jour échoue.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque.

begin;

alter table boosters drop constraint if exists boosters_type_check;
alter table boosters add constraint boosters_type_check
    check (type in ('quotidien', 'ecoute', 'mon_catalogue', 'catalogue_commun'));

commit;
