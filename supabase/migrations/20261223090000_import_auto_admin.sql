-- Migration : import automatique des écoutes et outils de l'administrateur (journal des cartes créées).
--
-- N'efface aucune donnée. Elle :
--   - ajoute la colonne joueurs.import_auto (le joueur peut suspendre l'import de ses écoutes ; activé par défaut) ;
--   - ajoute les fonctions journal_cartes_creees et totaux_creations, réservées à l'administrateur (table
--     `administrateur`), lues par la section « Journal des cartes créées » de l'onglet Administrateur ;
--   - ajoute des index sur la date de création et le créateur des cartes, pour ce journal.
-- La suspension de la création de cartes est un réglage du jeu (catalogue.creation_cartes_active) : elle
-- passe par la fonction modifier_reglages existante (administrateur vérifié, historique avec auteur et date).
-- Le jeton de renouvellement Spotify (table jetons_spotify) est désormais chiffré par l'app ; les jetons
-- déjà gardés en clair sont réécrits chiffrés au prochain import, sans action du joueur.
-- À lancer avant (ou juste après) le déploiement du code : sans elle, l'import automatique et le journal
-- affichent « base injoignable ou migration à appliquer ».
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Import automatique des écoutes et journal des cartes créées, migration 20261223090000_import_auto_admin.sql.
-- Choix du joueur : ses écoutes sont importées automatiquement (true) ou pas (false). La liaison Spotify
-- reste en place quand l'import est suspendu. Supprimé avec la ligne du joueur (section 7.3).
alter table joueurs add column if not exists import_auto boolean not null default true;

create index if not exists artistes_cree_le on artistes (cree_le desc);
create index if not exists albums_cree_le on albums (cree_le desc);
create index if not exists morceaux_cree_le on morceaux (cree_le desc);
create index if not exists artistes_cree_par on artistes (cree_par);
create index if not exists albums_cree_par on albums (cree_par);
create index if not exists morceaux_cree_par on morceaux (cree_par);

-- Cartes créées retenues par les filtres (tous facultatifs ; période : p_du compris, p_au exclu).
-- Utilisée seulement par les deux fonctions suivantes, qui vérifient l'administrateur.
create or replace function cartes_creees_filtrees(
    p_joueur uuid, p_categorie text, p_rarete text, p_du timestamptz, p_au timestamptz
)
returns table (categorie_carte text, id_carte text, nom_carte text, rarete_carte text, createur_id uuid,
               creee_le timestamptz)
language sql
stable
set search_path = public
as $$
    select c.categorie_carte, c.id_carte, c.nom_carte, c.rarete_carte, c.createur_id, c.creee_le
    from (
        select 'artiste'::text as categorie_carte, a.id as id_carte, a.nom as nom_carte, a.rarete as rarete_carte,
               a.cree_par as createur_id, a.cree_le as creee_le
        from artistes a
        union all
        select 'album', b.id, b.nom, b.rarete, b.cree_par, b.cree_le from albums b
        union all
        select 'morceau', m.id, m.nom, m.rarete, m.cree_par, m.cree_le from morceaux m
    ) c
    where (p_joueur is null or c.createur_id = p_joueur)
      and (p_categorie is null or c.categorie_carte = p_categorie)
      and (p_rarete is null or c.rarete_carte = p_rarete)
      and (p_du is null or c.creee_le >= p_du)
      and (p_au is null or c.creee_le < p_au);
$$;

revoke execute on function cartes_creees_filtrees(uuid, text, text, timestamptz, timestamptz)
    from public, anon, authenticated;

-- Journal : une page de cartes créées, la plus récente d'abord, avec le pseudo (sinon le nom Spotify) du
-- créateur ; créateur vide : « joueur supprimé ». Réservé à l'administrateur.
create or replace function journal_cartes_creees(
    p_admin uuid, p_joueur uuid default null, p_categorie text default null, p_rarete text default null,
    p_du timestamptz default null, p_au timestamptz default null, p_limite int default 50, p_decalage int default 0
)
returns table (categorie_carte text, id_carte text, nom_carte text, rarete_carte text, createur_id uuid,
               createur text, creee_le timestamptz)
language plpgsql
stable
security definer
set search_path = public
as $$
begin
    if not exists (select 1 from administrateur a where a.joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    return query
        select f.categorie_carte, f.id_carte, f.nom_carte, f.rarete_carte, f.createur_id,
               coalesce(j.pseudo, j.nom), f.creee_le
        from cartes_creees_filtrees(p_joueur, p_categorie, p_rarete, p_du, p_au) f
        left join joueurs j on j.id = f.createur_id
        order by f.creee_le desc nulls last, f.categorie_carte, f.id_carte
        limit greatest(p_limite, 0) offset greatest(p_decalage, 0);
end;
$$;

revoke execute on function journal_cartes_creees(uuid, uuid, text, text, timestamptz, timestamptz, int, int)
    from public, anon, authenticated;
grant execute on function journal_cartes_creees(uuid, uuid, text, text, timestamptz, timestamptz, int, int)
    to service_role;

-- Totaux du journal : cartes créées par joueur, pour les mêmes filtres. Réservé à l'administrateur.
create or replace function totaux_creations(
    p_admin uuid, p_joueur uuid default null, p_categorie text default null, p_rarete text default null,
    p_du timestamptz default null, p_au timestamptz default null
)
returns table (createur_id uuid, createur text, cartes bigint)
language plpgsql
stable
security definer
set search_path = public
as $$
begin
    if not exists (select 1 from administrateur a where a.joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    return query
        select f.createur_id, coalesce(j.pseudo, j.nom), count(*)
        from cartes_creees_filtrees(p_joueur, p_categorie, p_rarete, p_du, p_au) f
        left join joueurs j on j.id = f.createur_id
        group by f.createur_id, j.pseudo, j.nom
        order by count(*) desc, coalesce(j.pseudo, j.nom);
end;
$$;

revoke execute on function totaux_creations(uuid, uuid, text, text, timestamptz, timestamptz)
    from public, anon, authenticated;
grant execute on function totaux_creations(uuid, uuid, text, text, timestamptz, timestamptz) to service_role;
-- Fin du bloc de l'import automatique et du journal des cartes créées.

commit;
