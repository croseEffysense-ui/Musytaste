-- Migration : Vinyles, la monnaie du jeu (solde des joueurs, journal des mouvements, ouverture
-- d'un booster en une seule opération).
--
-- N'efface rien : joueurs, collections, boosters, XP, historique d'écoute et catalogue sont gardés.
-- Les joueurs existants démarrent à 0 Vinyle ; les doublons déjà tirés ne rapportent rien après coup.
-- Les boosters déjà ouverts gardent une clé vide.
--
-- À lancer avant de déployer le code qui appelle ouvrir_booster et lit la colonne `vinyles`.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans le schéma Musytaste à jour (migration des niveaux faite).
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.collection') is null
       or to_regclass('public.boosters') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
    if to_regclass('public.gains_xp') is null then
        raise exception 'Migration des niveaux (20261210090000_niveaux_joueurs.sql) pas encore faite. Migration annulée.';
    end if;
end $$;

-- Vinyles, la monnaie du jeu (sections 2.2 et 4.2 du document de conception).
-- Solde : gardé sur le joueur pour être lu d'un coup (bandeau), jamais négatif (contrainte), toujours
-- égal à la somme de son journal `mouvements_vinyles`, car seules les fonctions ouvrir_booster et
-- mouvementer_vinyles modifient les deux, dans la même transaction.
alter table joueurs add column if not exists vinyles bigint not null default 0
    constraint joueurs_vinyles_positif check (vinyles >= 0);

-- Clé d'un booster, unique par joueur (ex. 'quotidien:2026-12-11', 'apercu:<uuid>') : un booster
-- relancé n'est pas enregistré deux fois. Vide pour les boosters ouverts avant les Vinyles.
alter table boosters add column if not exists cle text;
create unique index if not exists boosters_joueur_cle on boosters (joueur_id, cle);

-- Journal des mouvements de Vinyles, pour les auditer. `cle` est unique par joueur
-- (ex. 'booster:42:doublon:3', 'booster:42:bonus') : les mêmes Vinyles ne sont jamais donnés deux fois.
create table if not exists mouvements_vinyles (
    id bigint generated always as identity primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    source text not null check (source in ('doublon', 'bonus_booster', 'apercu', 'fabrication')),
    cle text not null,
    montant int not null check (
        (source in ('doublon', 'bonus_booster') and montant > 0)
        or (source = 'fabrication' and montant < 0)
        or (source = 'apercu' and montant <> 0)
    ),
    booster_id bigint references boosters(id) on delete set null,
    carte_id text,
    cree_le timestamptz not null default now(),
    unique (joueur_id, cle)
);
create index if not exists mouvements_vinyles_joueur on mouvements_vinyles (joueur_id, id);

alter table mouvements_vinyles enable row level security;
grant select, insert, update, delete on mouvements_vinyles to service_role;

-- Ouvre un booster en une seule transaction : enregistre le booster, ajoute ses cartes à la collection
-- (+1 exemplaire, plafonné à p_max) et crédite ses Vinyles.
-- Un seul booster à la fois par joueur : la ligne du joueur est verrouillée sans attente ; si une autre
-- ouverture la tient déjà, la fonction échoue tout de suite (erreur 55P03) et rien n'est enregistré.
-- Doublon : carte déjà possédée au moment de son ajout ; elle rapporte p_valeurs->carte (lu dans
-- config/reglages.json par l'app). p_bonus : bonus tiré par l'app, 0 s'il n'y en a pas.
-- Rend {booster_id, mouvements}, ou null si ce booster (p_cle) est déjà enregistré.
create or replace function ouvrir_booster(
    p_joueur uuid, p_type text, p_cle text, p_cartes text[], p_max int,
    p_valeurs jsonb, p_bonus int, p_moment timestamptz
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

    return jsonb_build_object('booster_id', v_booster, 'mouvements', v_mouvements);
end;
$$;

revoke execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz)
    from public, anon, authenticated;
grant execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz) to service_role;

-- Enregistre des mouvements (tableau JSON de {source, cle, montant, booster_id, carte_id}) et les ajoute
-- au solde, seulement ceux dont la clé est nouvelle. Si le solde devenait négatif, la contrainte
-- joueurs_vinyles_positif annule tout. Sert au débit (fabrication) et aux outils d'aperçu. Rend le solde.
create or replace function mouvementer_vinyles(p_joueur uuid, p_mouvements jsonb, p_moment timestamptz)
returns bigint
language plpgsql
set search_path = public
as $$
declare
    ajout bigint;
    total bigint;
begin
    with nouveaux as (
        insert into mouvements_vinyles (joueur_id, source, cle, montant, booster_id, carte_id, cree_le)
        select p_joueur, m->>'source', m->>'cle', (m->>'montant')::int, (m->>'booster_id')::bigint,
               m->>'carte_id', p_moment
        from jsonb_array_elements(p_mouvements) as m
        on conflict (joueur_id, cle) do nothing
        returning montant
    )
    select coalesce(sum(montant), 0) into ajout from nouveaux;
    update joueurs set vinyles = vinyles + ajout where id = p_joueur returning vinyles into total;
    return coalesce(total, 0);
end;
$$;

revoke execute on function mouvementer_vinyles(uuid, jsonb, timestamptz) from public, anon, authenticated;
grant execute on function mouvementer_vinyles(uuid, jsonb, timestamptz) to service_role;

commit;
