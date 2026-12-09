-- Vérifications de la base Musytaste, en lecture seule : aucune requête ne modifie de donnée.
-- SQL Editor : sélectionner UNE requête à la fois, puis Run (sinon seul le dernier résultat s'affiche).

-- 1. Taille des tables
select relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) taille
from pg_stat_user_tables where schemaname = 'public' order by pg_total_relation_size(relid) desc;

-- 2. Index peu ou pas utilisés (compteurs depuis le dernier redémarrage de la base)
select relname, indexrelname, idx_scan, pg_size_pretty(pg_relation_size(indexrelid)) taille
from pg_stat_user_indexes where schemaname = 'public' order by idx_scan;

-- 3. Parcours complets de tables
select relname, seq_scan, seq_tup_read, idx_scan from pg_stat_user_tables
where schemaname = 'public' order by seq_tup_read desc;

-- 4. Requêtes les plus coûteuses
select calls, round(total_exec_time::numeric) total_ms, round(mean_exec_time::numeric, 2) moy_ms, rows, left(query, 120)
from pg_stat_statements order by total_exec_time desc limit 20;

-- 5. XP différente de la somme du journal (attendu : aucune ligne)
select j.id, j.xp, coalesce(sum(g.montant), 0) journal from joueurs j left join gains_xp g on g.joueur_id = j.id
group by j.id having j.xp <> coalesce(sum(g.montant), 0);

-- 6. Vinyles différents de la somme du journal (attendu : aucune ligne)
select j.id, j.vinyles, coalesce(sum(m.montant), 0) journal from joueurs j left join mouvements_vinyles m on m.joueur_id = j.id
group by j.id having j.vinyles <> coalesce(sum(m.montant), 0);

-- 7. Compteurs de tirages différents des boosters enregistrés (attendu : aucune ligne)
with b as (select c, count(*) n from boosters, unnest(cartes) c group by c),
cat as (select 'artiste:' || id c, tirages from artistes union all select 'album:' || id, tirages from albums
        union all select 'morceau:' || id, tirages from morceaux)
select cat.c, cat.tirages, coalesce(b.n, 0) dans_boosters from cat left join b using (c) where cat.tirages <> coalesce(b.n, 0);

-- 8. Fonctions de la base (après les migrations de décembre 2026 : une seule ajouter_carte, une seule ouvrir_booster)
select oid::regprocedure from pg_proc where pronamespace = 'public'::regnamespace order by 1;

-- 9. Droits réels des rôles publics (voir docs/SETUP.md, points connus)
select grantee, table_name, string_agg(privilege_type, ', ') from information_schema.role_table_grants
where table_schema = 'public' and grantee in ('anon', 'authenticated') group by 1, 2 order by 2;

-- 10. RLS activée sur chaque table (attendu : true partout)
select relname, relrowsecurity from pg_class where relnamespace = 'public'::regnamespace and relkind = 'r' order by 1;

-- 11. Sessions expirées
select count(*) filter (where expire_le < now()) expirees, count(*) total from sessions;

-- 12. Cartes des collections absentes du catalogue (attendu : aucune ligne)
select c.joueur_id, c.carte_id from collection c
where not exists (select 1 from artistes where 'artiste:' || id = c.carte_id)
  and not exists (select 1 from albums where 'album:' || id = c.carte_id)
  and not exists (select 1 from morceaux where 'morceau:' || id = c.carte_id);

-- 13. Contraintes ajoutées sans vérification des anciennes lignes (attendu : aucune ligne)
select conrelid::regclass, conname from pg_constraint
where connamespace = 'public'::regnamespace and not convalidated;
