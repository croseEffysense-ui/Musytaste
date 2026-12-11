-- Migration : suppression du compte joueur (section 7.3 du document de conception).
--
-- N'efface aucune donnée. Elle :
--   - ajoute la table comptes_supprimes (rappels pour l'administrateur : une date, rien sur le joueur) ;
--   - ajoute les fonctions supprimer_compte (le joueur, avec sa session), supprimer_joueur_par_admin
--     (l'administrateur), leur cœur commun supprimer_joueur_et_donnees et effacer_rappels_suppression ;
--   - retire à l'app (service_role) le droit de supprimer une ligne de joueurs : seules ces fonctions le peuvent ;
--   - ajoute un index sur collection (carte_id), pour savoir vite si un autre joueur possède une carte ;
--   - remplace ouvrir_booster (même signature, l'app en ligne continue de marcher) : elle attend une
--     suppression en cours et refuse une carte qui vient d'être retirée du catalogue.
--
-- Peut être lancée avant ou après le déploiement du code : l'app d'avant n'utilise rien de ce qui change.
-- Sans elle, la suppression de compte échoue avec un message, et le reste du jeu marche.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans les cartes qui résistent (20261219090000_cartes_resistantes.sql).
do $$
begin
    if to_regprocedure('public.ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb, smallint[])') is null
       or to_regclass('public.administrateur') is null then
        raise exception 'Migration 20261219090000_cartes_resistantes.sql pas encore faite. Migration annulée.';
    end if;
end $$;

-- Suppression d'un compte joueur (section 7.3 du document de conception), migration 20261220090000_suppression_compte.sql.
-- Les données personnelles partent avec la ligne du joueur (clés étrangères « on delete cascade ») ;
-- « créé par », « premier tirage » et l'auteur des réglages deviennent vides (« on delete set null »),
-- affichés « joueur supprimé ». Les compteurs de tirages ne changent pas.
-- Seules deux fonctions suppriment un joueur : supprimer_compte (le joueur lui-même, avec sa session) et
-- supprimer_joueur_par_admin (l'administrateur). L'app n'a plus le droit de supprimer une ligne de joueurs.

-- Rappels pour l'administrateur : retirer le compte de la liste des utilisateurs autorisés chez Spotify.
-- Seulement la date : rien n'est gardé sur le joueur supprimé.
create table if not exists comptes_supprimes (
    id bigint generated always as identity primary key,
    supprime_le timestamptz not null default now()
);

alter table comptes_supprimes enable row level security;
-- L'app lit ; seules les fonctions de suppression écrivent, effacer_rappels_suppression vide.
revoke all on comptes_supprimes from public, anon, authenticated, service_role;
grant select on comptes_supprimes to service_role;

-- Qui possède encore une carte : la clé primaire de collection commence par le joueur, pas par la carte.
create index if not exists collection_carte on collection (carte_id);

revoke delete on joueurs from service_role;

-- Cœur commun aux deux fonctions de suppression, qui seules peuvent l'appeler. Une seule transaction.
-- Cartes créées par le joueur : retirées seulement si plus personne n'en a besoin. Une carte est gardée si
-- un autre joueur la possède ou l'a écoutée (points de maîtrise ou de pré-maîtrise : une écoute en donne
-- au morceau, à son album et à ses artistes), ou si une carte gardée y est liée. Ordre : morceaux, albums,
-- puis artistes, chacun gardant ce dont les précédents ont besoin (album d'un morceau, artistes crédités).
-- Rend {cartes_retirees, cartes_gardees}.
create or replace function supprimer_joueur_et_donnees(p_joueur uuid, p_confirmation text, p_moment timestamptz)
returns jsonb
language plpgsql
set search_path = public
as $$
declare
    v_cle text;
    v_artistes text[];
    v_albums text[];
    v_morceaux text[];
    v_retirees int := 0;
    v_n int;
begin
    -- Ligne du joueur verrouillée sans attente, comme dans ouvrir_booster : refus s'il ouvre un booster.
    select coalesce(pseudo_cle, 'supprimer') into v_cle from joueurs where id = p_joueur for update nowait;
    if not found then
        raise exception 'Musytaste : joueur inconnu.' using errcode = 'P0002';
    end if;
    if exists (select 1 from administrateur where joueur_id = p_joueur) then
        raise exception 'Musytaste : compte administrateur, suppression refusée.' using errcode = '42501';
    end if;
    if v_cle <> lower(trim(coalesce(p_confirmation, ''))) then
        raise exception 'Musytaste : confirmation incorrecte.' using errcode = '22023';
    end if;
    -- Verrou exclusif du catalogue : attend la fin des ouvertures de booster en cours (verrou partagé), puis
    -- les bloque jusqu'à la fin. Une carte tirée au même moment par un autre joueur est donc vue, et gardée.
    perform pg_advisory_xact_lock(hashtext('musytaste:catalogue'));

    -- Cartes créées par le joueur, lues avant que « créé par » ne soit vidé.
    select coalesce(array_agg(id), '{}') into v_artistes from artistes where cree_par = p_joueur;
    select coalesce(array_agg(id), '{}') into v_albums from albums where cree_par = p_joueur;
    select coalesce(array_agg(id), '{}') into v_morceaux from morceaux where cree_par = p_joueur;

    -- Le joueur et toutes ses données personnelles : collection, boosters, XP, Vinyles, écoutes, accès
    -- Spotify, sessions, boosters offerts (cascade). « Créé par » et « premier tirage » deviennent vides.
    delete from joueurs where id = p_joueur;

    -- Ses cartes que plus personne n'utilise. Ses propres cartes et écoutes sont déjà effacées :
    -- celles qui restent sont celles des autres joueurs.
    delete from morceaux m
    where m.id = any(v_morceaux)
      and not exists (select 1 from collection c where c.carte_id = 'morceau:' || m.id)
      and not exists (select 1 from ecoutes e where e.morceau_id = m.id);
    get diagnostics v_n = row_count;
    v_retirees := v_retirees + v_n;

    delete from albums a
    where a.id = any(v_albums)
      and not exists (select 1 from collection c where c.carte_id = 'album:' || a.id)
      and not exists (select 1 from morceaux m where m.album_id = a.id);
    get diagnostics v_n = row_count;
    v_retirees := v_retirees + v_n;

    delete from artistes ar
    where ar.id = any(v_artistes)
      and not exists (select 1 from collection c where c.carte_id = 'artiste:' || ar.id)
      and not exists (select 1 from album_artistes l where l.artiste_id = ar.id)
      and not exists (select 1 from morceau_artistes l where l.artiste_id = ar.id);
    get diagnostics v_n = row_count;
    v_retirees := v_retirees + v_n;

    insert into comptes_supprimes (supprime_le) values (p_moment);
    return jsonb_build_object(
        'cartes_retirees', v_retirees,
        'cartes_gardees', cardinality(v_artistes) + cardinality(v_albums) + cardinality(v_morceaux) - v_retirees
    );
end;
$$;

revoke execute on function supprimer_joueur_et_donnees(uuid, text, timestamptz)
    from public, anon, authenticated, service_role;

-- Le joueur supprime son propre compte. p_session : empreinte (SHA-256) du jeton de son cookie ; elle doit
-- ouvrir une session valide de ce joueur. Un autre joueur ne peut donc pas supprimer ce compte.
-- security definer : la fonction supprime avec les droits de son propriétaire, l'app ne le peut plus.
create or replace function supprimer_compte(p_joueur uuid, p_session text, p_confirmation text, p_moment timestamptz)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
begin
    if not exists (
        select 1 from sessions where empreinte = p_session and joueur_id = p_joueur and expire_le > now()
    ) then
        raise exception 'Musytaste : session invalide, suppression refusée.' using errcode = '42501';
    end if;
    return supprimer_joueur_et_donnees(p_joueur, p_confirmation, p_moment);
end;
$$;

revoke execute on function supprimer_compte(uuid, text, text, timestamptz) from public, anon, authenticated;
grant execute on function supprimer_compte(uuid, text, text, timestamptz) to service_role;

-- L'administrateur supprime un joueur (onglet Administrateur, section « Joueurs »), avec les mêmes règles.
-- Il ne peut pas supprimer son propre compte (refusé par supprimer_joueur_et_donnees).
create or replace function supprimer_joueur_par_admin(p_admin uuid, p_joueur uuid, p_confirmation text, p_moment timestamptz)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
begin
    if not exists (select 1 from administrateur where joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    return supprimer_joueur_et_donnees(p_joueur, p_confirmation, p_moment);
end;
$$;

revoke execute on function supprimer_joueur_par_admin(uuid, uuid, text, timestamptz) from public, anon, authenticated;
grant execute on function supprimer_joueur_par_admin(uuid, uuid, text, timestamptz) to service_role;

-- L'administrateur a retiré les comptes supprimés de la liste Spotify : les rappels sont effacés.
create or replace function effacer_rappels_suppression(p_admin uuid)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    if not exists (select 1 from administrateur where joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    delete from comptes_supprimes;
end;
$$;

revoke execute on function effacer_rappels_suppression(uuid) from public, anon, authenticated;
grant execute on function effacer_rappels_suppression(uuid) to service_role;
-- Fin du bloc de la suppression de compte.

-- Ouvre un booster en une seule transaction : enregistre le booster, ajoute ses cartes à la collection
-- (+1 exemplaire, plafonné à p_max), crédite ses Vinyles, augmente le compteur de tirages de chaque carte,
-- note le premier joueur à tirer chaque carte et enregistre les gains d'XP p_gains_xp (gagner_xp).
-- XP des cartes : celle encore de côté d'un booster précédent (cartes jamais retournées) est d'abord
-- donnée ; celle des cartes de ce booster (p_xp_reservee : tableau de {position, source, cle, montant})
-- est mise de côté dans xp_reservee, sauf les clés déjà dans gains_xp ou déjà de côté. Elle sera donnée
-- quand le joueur retournera chaque carte (crediter_xp_reservee).
-- Une coupure ne peut donc plus laisser un booster enregistré sans ses tirages, son premier tirage ou son XP.
-- Un seul booster à la fois par joueur : la ligne du joueur est verrouillée sans attente ; si une autre
-- ouverture la tient déjà, la fonction échoue tout de suite (erreur 55P03) et rien n'est enregistré.
-- Doublon : carte déjà possédée au moment de son ajout ; elle rapporte p_valeurs->carte (lu dans
-- config/reglages.json par l'app). p_bonus : bonus tiré par l'app, 0 s'il n'y en a pas.
-- p_taps : nombre de taps pour retourner chaque carte (section 4.5), tiré par l'app et gardé avec le booster ;
-- absent (app d'avant les cartes qui résistent) : tableau vide, soit 1 tap par carte.
-- Suppression de compte (section 7.3) : après la ligne du joueur, verrou consultatif « catalogue » partagé.
-- Une suppression en cours (verrou exclusif) est attendue ; une carte qu'elle a retirée du catalogue
-- annule alors tout (erreur « Musytaste : carte retirée ») : l'app tire un nouveau booster.
-- Rend {booster_id, mouvements, premiers_tirages, xp, xp_reservee, taps}, ou null si ce booster (p_cle) est déjà enregistré.
create or replace function ouvrir_booster(
    p_joueur uuid, p_type text, p_cle text, p_cartes text[], p_max int,
    p_valeurs jsonb, p_bonus int, p_moment timestamptz, p_gains_xp jsonb, p_xp_reservee jsonb,
    p_taps smallint[] default '{}'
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
    v_restes jsonb;
    v_reservee jsonb;
    v_retiree text;
begin
    perform 1 from joueurs where id = p_joueur for update nowait;

    perform pg_advisory_xact_lock_shared(hashtext('musytaste:catalogue'));
    select c into v_retiree from unnest(p_cartes) as c
    where not (
        (c like 'artiste:%' and exists (select 1 from artistes where id = substr(c, length('artiste:') + 1)))
        or (c like 'album:%' and exists (select 1 from albums where id = substr(c, length('album:') + 1)))
        or (c like 'morceau:%' and exists (select 1 from morceaux where id = substr(c, length('morceau:') + 1)))
    )
    limit 1;
    if v_retiree is not null then
        raise exception 'Musytaste : carte retirée du catalogue (%).', v_retiree using errcode = 'P0002';
    end if;

    insert into boosters (joueur_id, type, cle, cartes, taps, ouvert_le)
    values (p_joueur, p_type, p_cle, p_cartes, coalesce(p_taps, '{}'), p_moment)
    on conflict (joueur_id, cle) do nothing
    returning id into v_booster;
    if v_booster is null then
        return null;
    end if;

    -- Cartes d'un booster précédent jamais retournées : leur XP est donnée avant d'ouvrir celui-ci.
    with prises as (
        delete from xp_reservee where joueur_id = p_joueur returning source, cle, montant
    )
    select coalesce(jsonb_agg(jsonb_build_object('source', source, 'cle', cle, 'montant', montant)), '[]'::jsonb)
    into v_restes from prises;
    perform gagner_xp(p_joueur, v_restes, p_moment);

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

    with reservees as (
        insert into xp_reservee (joueur_id, booster_id, position, source, cle, montant, reservee_le)
        select p_joueur, v_booster, (r->>'position')::int, r->>'source', r->>'cle', (r->>'montant')::int, p_moment
        from jsonb_array_elements(coalesce(p_xp_reservee, '[]'::jsonb)) as r
        where (r->>'montant')::int > 0
          and not exists (select 1 from gains_xp g where g.joueur_id = p_joueur and g.cle = r->>'cle')
        on conflict (joueur_id, cle) do nothing
        returning position, source, cle, montant
    )
    select coalesce(jsonb_agg(jsonb_build_object(
        'position', position, 'source', source, 'cle', cle, 'montant', montant
    ) order by position), '[]'::jsonb)
    into v_reservee from reservees;

    return jsonb_build_object(
        'booster_id', v_booster, 'mouvements', v_mouvements, 'premiers_tirages', v_premiers, 'xp', v_xp,
        'xp_reservee', v_reservee, 'taps', to_jsonb(coalesce(p_taps, '{}'))
    );
end;
$$;

revoke execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb, smallint[])
    from public, anon, authenticated;
grant execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb, smallint[]) to service_role;

commit;
