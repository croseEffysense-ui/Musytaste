-- Migration : fenêtre « Gain de niveau » (section 6.3 du document de conception).
--
-- N'efface aucune donnée. Elle ajoute joueurs.niveau_annonce, le dernier niveau annoncé au joueur par la
-- fenêtre « Gain de niveau » (noté quand il la ferme : une seule annonce par montée de niveau, même après
-- un rechargement).
--   - Joueurs déjà inscrits : la colonne reste vide (null). À leur prochaine visite, l'app y écrit leur
--     niveau actuel sans rien annoncer (pas d'annonce rétroactive des niveaux déjà atteints).
--   - Nouveaux joueurs : 1 par défaut, toutes leurs montées de niveau sont annoncées.
--
-- À lancer AVANT de déployer le code de la fenêtre (sans la colonne, l'app n'annonce rien, sans erreur).
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists ; la valeur par défaut est simplement réécrite).

begin;

-- Garde-fou : refuse de tourner sur une base sans la table des joueurs.
do $$
begin
    if to_regclass('public.joueurs') is null then
        raise exception 'Table joueurs absente : lancer d''abord supabase/schema.sql. Migration annulée.';
    end if;
end $$;

-- Ajoutée sans valeur par défaut : les joueurs déjà inscrits reçoivent null.
alter table joueurs add column if not exists niveau_annonce int check (niveau_annonce >= 1);
-- Puis 1 par défaut pour les joueurs créés après la migration.
alter table joueurs alter column niveau_annonce set default 1;

commit;
