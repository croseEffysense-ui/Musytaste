-- Migration : remise en ordre de la base (analyse de décembre 2026).
--
-- N'efface aucune donnée de jeu : joueurs, collections, boosters, XP, Vinyles, écoutes et catalogue sont gardés.
-- Elle :
--   - remplace l'ouverture d'un booster par une version qui fait tout en une transaction (cartes, Vinyles,
--     compteurs de tirages, premier tirage, XP) : nouvelle fonction ouvrir_booster à 9 paramètres ;
--     l'ancienne (8 paramètres) est GARDÉE pour que l'app déjà en ligne continue de marcher pendant la
--     mise à jour. Elle est supprimée par 20261213100000_nettoyage_apres_deploiement.sql ;
--   - supprime l'ancienne fonction ajouter_carte à 3 paramètres, plus utilisée depuis la maîtrise ;
--   - supprime l'index historique_reglages_date, doublon de la clé primaire ;
--   - ajoute un index sur les clés étrangères qui n'en avaient pas (suppression d'un joueur, purge des sessions) ;
--   - contrôle le format des identifiants de carte ('artiste:…', 'album:…', 'morceau:…') dans les collections
--     et le journal des Vinyles. Les lignes déjà présentes ne sont vérifiées que si elles sont toutes valides ;
--     sinon un avertissement (NOTICE) est affiché et seules les nouvelles lignes sont contrôlées.
--
-- À lancer AVANT de déployer le code qui appelle ouvrir_booster avec p_gains_xp.
-- Verrous : la création des index bloque brièvement les écritures sur chaque table (quelques millisecondes
-- avec les volumes actuels). Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if exists / if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans le schéma Musytaste à jour (migration des réglages faite).
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.collection') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
    if to_regclass('public.historique_reglages') is null then
        raise exception 'Migration des réglages (20261212090000_reglages_admin.sql) pas encore faite. Migration annulée.';
    end if;
end $$;

-- Ouvre un booster en une seule transaction : enregistre le booster, ajoute ses cartes à la collection
-- (+1 exemplaire, plafonné à p_max), crédite ses Vinyles, augmente le compteur de tirages de chaque carte,
-- note le premier joueur à tirer chaque carte et enregistre les gains d'XP p_gains_xp (gagner_xp).
-- Une coupure ne peut donc plus laisser un booster enregistré sans ses tirages, son premier tirage ou son XP.
-- Un seul booster à la fois par joueur : la ligne du joueur est verrouillée sans attente ; si une autre
-- ouverture la tient déjà, la fonction échoue tout de suite (erreur 55P03) et rien n'est enregistré.
-- Doublon : carte déjà possédée au moment de son ajout ; elle rapporte p_valeurs->carte (lu dans
-- config/reglages.json par l'app). p_bonus : bonus tiré par l'app, 0 s'il n'y en a pas.
-- Rend {booster_id, mouvements, premiers_tirages, xp}, ou null si ce booster (p_cle) est déjà enregistré.
create or replace function ouvrir_booster(
    p_joueur uuid, p_type text, p_cle text, p_cartes text[], p_max int,
    p_valeurs jsonb, p_bonus int, p_moment timestamptz, p_gains_xp jsonb
)
returns jsonb
language plpgsql
set search_path = public
as $$
declare
    v_booster bigint;
    v_carte text;
    v_avant int;
    v_valeur int;
    v_position int := 0;
    v_total bigint := 0;
    v_mouvements jsonb := '[]'::jsonb;
    v_mouvement jsonb;
    v_premiers jsonb;
    v_xp bigint;
begin
    perform 1 from joueurs where id = p_joueur for update nowait;

    insert into boosters (joueur_id, type, cle, cartes, ouvert_le)
    values (p_joueur, p_type, p_cle, p_cartes, p_moment)
    on conflict (joueur_id, cle) do nothing
    returning id into v_booster;
    if v_booster is null then
        return null;
    end if;

    foreach v_carte in array p_cartes loop
        select exemplaires into v_avant from collection where joueur_id = p_joueur and carte_id = v_carte;
        insert into collection (joueur_id, carte_id, exemplaires, premiere_obtention)
        values (p_joueur, v_carte, 1, p_moment)
        on conflict (joueur_id, carte_id)
        do update set exemplaires = least(collection.exemplaires + 1, p_max);
        v_valeur := coalesce((p_valeurs->>v_carte)::int, 0);
        if v_avant is not null and v_valeur > 0 then
            v_mouvement := jsonb_build_object(
                'source', 'doublon', 'cle', 'booster:' || v_booster || ':doublon:' || v_position,
                'montant', v_valeur, 'carte_id', v_carte
            );
            v_mouvements := v_mouvements || v_mouvement;
        end if;
        v_position := v_position + 1;
    end loop;

    if p_bonus > 0 then
        v_mouvements := v_mouvements || jsonb_build_object(
            'source', 'bonus_booster', 'cle', 'booster:' || v_booster || ':bonus', 'montant', p_bonus
        );
    end if;

    insert into mouvements_vinyles (joueur_id, source, cle, montant, booster_id, carte_id, cree_le)
    select p_joueur, m->>'source', m->>'cle', (m->>'montant')::int, v_booster, m->>'carte_id', p_moment
    from jsonb_array_elements(v_mouvements) as m;
    select coalesce(sum((m->>'montant')::int), 0) into v_total from jsonb_array_elements(v_mouvements) as m;
    update joueurs set vinyles = vinyles + v_total where id = p_joueur;

    perform compter_tirages(p_cartes);
    select coalesce(jsonb_agg(t.carte_id), '[]'::jsonb) into v_premiers
    from marquer_premier_tirage(p_cartes, p_joueur, p_moment) as t;
    v_xp := gagner_xp(p_joueur, coalesce(p_gains_xp, '[]'::jsonb), p_moment);

    return jsonb_build_object(
        'booster_id', v_booster, 'mouvements', v_mouvements, 'premiers_tirages', v_premiers, 'xp', v_xp
    );
end;
$$;

revoke execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb)
    from public, anon, authenticated;
grant execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb) to service_role;

-- Intégrité et index (analyse de la base, décembre 2026).
-- Ancienne fonction remplacée par la version qui reçoit la date d'obtention : plus appelée.
drop function if exists ajouter_carte(uuid, text, int);

-- Doublon de la clé primaire de historique_reglages (un index se parcourt dans les deux sens).
drop index if exists historique_reglages_date;

-- Index des clés étrangères : sans eux, supprimer un joueur (ou un booster) parcourt toute la table liée.
-- Partiels quand la colonne est souvent vide. Les autres clés étrangères sont déjà en tête d'un index.
create index if not exists artistes_cree_par on artistes (cree_par) where cree_par is not null;
create index if not exists artistes_premier_tirage_par on artistes (premier_tirage_par) where premier_tirage_par is not null;
create index if not exists albums_cree_par on albums (cree_par) where cree_par is not null;
create index if not exists albums_premier_tirage_par on albums (premier_tirage_par) where premier_tirage_par is not null;
create index if not exists morceaux_cree_par on morceaux (cree_par) where cree_par is not null;
create index if not exists morceaux_premier_tirage_par on morceaux (premier_tirage_par) where premier_tirage_par is not null;
create index if not exists ecoutes_morceau on ecoutes (morceau_id);
create index if not exists mouvements_vinyles_booster on mouvements_vinyles (booster_id) where booster_id is not null;
create index if not exists sessions_joueur on sessions (joueur_id);

-- Format des identifiants de carte : catégorie du catalogue, deux-points, identifiant de l'élément.
-- « not valid » : contrôle les nouvelles lignes tout de suite ; les lignes déjà là sont vérifiées
-- ensuite, seulement si aucune n'est invalide (sinon un avertissement, et la migration continue).
alter table collection drop constraint if exists collection_carte_id_format;
alter table collection add constraint collection_carte_id_format
    check (carte_id ~ '^(artiste|album|morceau):.+') not valid;
alter table mouvements_vinyles drop constraint if exists mouvements_vinyles_carte_id_format;
alter table mouvements_vinyles add constraint mouvements_vinyles_carte_id_format
    check (carte_id is null or carte_id ~ '^(artiste|album|morceau):.+') not valid;
do $$
begin
    if exists (select 1 from collection where carte_id !~ '^(artiste|album|morceau):.+') then
        raise notice 'Musytaste : identifiants de carte invalides dans collection, anciennes lignes non vérifiées.';
    else
        alter table collection validate constraint collection_carte_id_format;
    end if;
    if exists (select 1 from mouvements_vinyles where carte_id !~ '^(artiste|album|morceau):.+') then
        raise notice 'Musytaste : identifiants de carte invalides dans mouvements_vinyles, anciennes lignes non vérifiées.';
    else
        alter table mouvements_vinyles validate constraint mouvements_vinyles_carte_id_format;
    end if;
end $$;
-- Fin du bloc d'intégrité.

-- L'API de Supabase relit la liste des fonctions (nouvelle version d'ouvrir_booster).
notify pgrst, 'reload schema';

commit;
