-- Migration : statistiques du joueur (section 6.6 du document de conception).
--
-- Ne touche à aucune donnée de jeu (joueurs, collections, boosters, XP, Vinyles) : seulement aux valeurs des
-- réglages modifiées par l'administrateur (table reglages_modifies). Le nombre de cartes des boosters, la
-- recharge et la réserve du booster d'écoute, les échanges par jour et la taille de la liste de souhaits
-- deviennent des statistiques du joueur (progression.statistiques de config/reglages.json). Elle :
--   - recopie chaque valeur modifiée « boosters.<type>.emplacements » en « boosters.<type>.garanties », en ne
--     gardant que les emplacements à taux propres (les emplacements au taux standard sont désormais déduits
--     du nombre de cartes, statistique du joueur) ; une valeur « garanties » déjà présente n'est pas écrasée ;
--   - retire les valeurs modifiées des réglages disparus du fichier (emplacements, cartes par booster des
--     joueurs, recharge et réserve du booster d'écoute, échanges par jour, liste de souhaits).
-- Chaque changement est inscrit dans historique_reglages (auteur vide : la migration), avec l'ancienne
-- valeur : rien n'est perdu, et l'écran « Réglages du jeu » le montre.
-- Sans cette migration, le jeu fonctionne aussi : ces valeurs sont ignorées (réglages par défaut) et l'écran
-- d'administration le signale. Elle peut être lancée avant ou après le déploiement du code.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque : une seconde fois, il n'y a plus rien à recopier ni à retirer.

begin;

-- Statistiques du joueur, migration 20261224090000_statistiques_du_joueur.sql.
-- 1. Emplacements → garanties (les emplacements à taux propres, dans leur ordre).
with anciennes as (
    select
        regexp_replace(r.chemin, '\.emplacements$', '.garanties') as chemin,
        coalesce((
            select jsonb_agg(e.valeur order by e.position)
            from jsonb_array_elements(r.valeur) with ordinality as e(valeur, position)
            where e.valeur -> 'taux' <> '"standard"'::jsonb
        ), '[]'::jsonb) as valeur,
        r.modifie_par
    from reglages_modifies r
    where r.chemin like 'boosters.%.emplacements'
), recopiees as (
    insert into reglages_modifies (chemin, valeur, modifie_par, modifie_le)
    select chemin, valeur, modifie_par, now() from anciennes
    on conflict (chemin) do nothing
    returning chemin, valeur
)
insert into historique_reglages (chemin, ancienne_valeur, nouvelle_valeur, retour_au_defaut, auteur)
select chemin, null, valeur, false, null from recopiees;

-- 2. Réglages disparus du fichier : retirés, leur ancienne valeur gardée dans l'historique.
with retirees as (
    delete from reglages_modifies
    where chemin like 'boosters.%.emplacements'
       or chemin in (
           'boosters.mon_catalogue.cartes', 'boosters.catalogue_commun.cartes', 'boosters.ecoute.cartes',
           'boosters.ecoute.minutes_par_booster', 'boosters.ecoute.reserve_max_non_reclames',
           'echanges.par_jour', 'echanges.liste_souhaits_max'
       )
    returning chemin, valeur
)
insert into historique_reglages (chemin, ancienne_valeur, nouvelle_valeur, retour_au_defaut, auteur)
select chemin, valeur, null, true, null from retirees;

commit;
