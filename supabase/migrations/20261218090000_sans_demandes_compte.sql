-- Plus de demandes de compte (parcours d'arrivée, section 6.5 du document de conception).
--
-- La demande était retrouvée par un cookie de l'appareil : un visiteur validé qui revenait sur un autre
-- appareil, un autre navigateur ou après avoir effacé ses cookies ne pouvait plus créer son compte.
-- Pendant la phase de test, le seul filtre est désormais Spotify : seuls les comptes ajoutés par
-- l'administrateur dans le tableau de bord Spotify (User Management) passent la connexion, et leur
-- première connexion crée le joueur. La table des demandes et sa fonction ne servent plus.
--
-- EFFACE la table demandes_compte (avec les adresses e-mail encore gardées : données personnelles qui
-- n'ont plus d'usage). Irréversible. Aucune autre table n'est touchée : les joueurs déjà créés restent.
-- À exécuter APRÈS avoir déployé l'app qui ne lit plus cette table (l'ancienne app en a besoin).
-- Peut être relancé sans risque.

begin;

drop function if exists traiter_demande_compte(uuid, bigint, text, timestamptz);
drop table if exists demandes_compte;

commit;
