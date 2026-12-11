-- Migration : suivi des joueurs pour l'administrateur (boosters ouverts, dernière connexion, cartes créées).
--
-- N'efface aucune donnée. Elle :
--   - ajoute la colonne joueurs.derniere_connexion, remplie pour les joueurs existants avec la date de leur
--     dernière session ouverte (approximation : une session dure 30 jours) ;
--   - ajoute la fonction liste_joueurs, lue par la section « Joueurs » de l'onglet Administrateur.
-- À lancer avant (ou juste après) le déploiement du code : sans elle, le tableau des joueurs ne s'affiche pas.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace ; la date n'est remplie que si elle est vide).

begin;

-- Suivi des joueurs pour l'administrateur (section « Joueurs » de l'onglet Administrateur),
-- migration 20261222090000_suivi_des_joueurs.sql.
-- Dernière connexion : dernière ouverture de l'app (reconnu par le cookie) ou connexion Spotify, écrite par l'app.
-- Donnée personnelle : supprimée avec la ligne du joueur (section 7.3).
alter table joueurs add column if not exists derniere_connexion timestamptz;

-- Tous les joueurs, du plus ancien au plus récent, avec leurs compteurs, en une seule requête :
-- cartes de la collection, cartes créées (artistes, albums et morceaux entrés par ses écoutes),
-- boosters ouverts (tous types : du jour, offerts, de test).
create or replace function liste_joueurs()
returns table (
    id uuid, pseudo text, nom text, xp bigint, cartes bigint, cartes_creees bigint, boosters_ouverts bigint,
    inscrit_le timestamptz, derniere_connexion timestamptz
)
language sql
stable
set search_path = public
as $$
    select
        j.id, j.pseudo, j.nom, j.xp,
        (select count(*) from collection c where c.joueur_id = j.id),
        (select count(*) from artistes a where a.cree_par = j.id)
            + (select count(*) from albums a where a.cree_par = j.id)
            + (select count(*) from morceaux m where m.cree_par = j.id),
        (select count(*) from boosters b where b.joueur_id = j.id),
        j.cree_le, j.derniere_connexion
    from joueurs j
    order by j.cree_le, j.id;
$$;

revoke execute on function liste_joueurs() from public, anon, authenticated;
grant execute on function liste_joueurs() to service_role;
-- Fin du bloc du suivi des joueurs.

-- Joueurs déjà inscrits : leur dernière session ouverte, faute de mieux.
update joueurs j set derniere_connexion = s.derniere
from (select joueur_id, max(cree_le) as derniere from sessions group by joueur_id) s
where s.joueur_id = j.id and j.derniere_connexion is null;

commit;
