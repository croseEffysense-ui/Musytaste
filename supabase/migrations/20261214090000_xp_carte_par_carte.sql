-- Migration : XP gagnée carte par carte à l'ouverture d'un booster (section 6.1 du document de conception).
--
-- N'efface aucune donnée. Elle :
--   - crée la table xp_reservee : XP des cartes d'un booster, mise de côté à l'ouverture, donnée quand
--     le joueur retourne chaque carte ;
--   - crée la fonction crediter_xp_reservee, qui donne cette XP (gains_xp) ;
--   - crée une nouvelle fonction ouvrir_booster à 10 paramètres (p_xp_reservee en plus). L'ancienne
--     (9 paramètres) est GARDÉE pour que l'app déjà en ligne continue de marcher pendant la mise à jour.
--     Elle est supprimée par 20261214100000_nettoyage_xp_carte_par_carte.sql.
--
-- À lancer AVANT de déployer le code qui appelle ouvrir_booster avec p_xp_reservee.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans la remise en ordre de décembre (ouvrir_booster à 9 paramètres).
do $$
begin
    if to_regclass('public.gains_xp') is null or to_regclass('public.boosters') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
    if to_regprocedure('public.ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb)') is null then
        raise exception 'Migration 20261213090000_base_de_donnees.sql pas encore faite. Migration annulée.';
    end if;
end $$;

-- XP des cartes de booster mise de côté (section 6.1 du document de conception) : calculée à l'ouverture,
-- dans la même transaction que le booster, et donnée quand le joueur retourne la carte
-- (crediter_xp_reservee), ou plus tard s'il ne la retourne pas. Une ligne par gain : une carte peut avoir
-- celui de nouvelle carte et ceux de ses paliers de maîtrise. La ligne disparaît quand le gain entre dans
-- gains_xp : il n'est jamais donné deux fois.
create table if not exists xp_reservee (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    booster_id bigint not null references boosters(id) on delete cascade,
    position smallint not null check (position >= 0),
    source text not null check (source in ('nouvelle_carte', 'palier_maitrise')),
    cle text not null,
    montant int not null check (montant > 0),
    reservee_le timestamptz not null default now(),
    primary key (joueur_id, cle)
);
create index if not exists xp_reservee_booster on xp_reservee (booster_id, position);

alter table xp_reservee enable row level security;
grant select, insert, update, delete on xp_reservee to service_role;

-- Donne l'XP mise de côté pour les cartes p_positions du booster p_booster (toutes si p_positions est null) :
-- les lignes quittent xp_reservee et entrent dans gains_xp (gagner_xp), dans la même transaction.
-- Relancée, elle ne trouve plus rien à donner. Rend l'XP totale du joueur.
create or replace function crediter_xp_reservee(
    p_joueur uuid, p_booster bigint, p_positions int[], p_moment timestamptz
)
returns bigint
language plpgsql
set search_path = public
as $$
declare
    v_gains jsonb;
begin
    with prises as (
        delete from xp_reservee
        where joueur_id = p_joueur and booster_id = p_booster
          and (p_positions is null or position = any(p_positions))
        returning source, cle, montant
    )
    select coalesce(jsonb_agg(jsonb_build_object('source', source, 'cle', cle, 'montant', montant)), '[]'::jsonb)
    into v_gains from prises;
    return gagner_xp(p_joueur, v_gains, p_moment);
end;
$$;

revoke execute on function crediter_xp_reservee(uuid, bigint, int[], timestamptz) from public, anon, authenticated;
grant execute on function crediter_xp_reservee(uuid, bigint, int[], timestamptz) to service_role;
-- Fin du bloc de l'XP mise de côté.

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
-- Rend {booster_id, mouvements, premiers_tirages, xp, xp_reservee}, ou null si ce booster (p_cle) est déjà enregistré.
create or replace function ouvrir_booster(
    p_joueur uuid, p_type text, p_cle text, p_cartes text[], p_max int,
    p_valeurs jsonb, p_bonus int, p_moment timestamptz, p_gains_xp jsonb, p_xp_reservee jsonb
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
begin
    perform 1 from joueurs where id = p_joueur for update nowait;

    insert into boosters (joueur_id, type, cle, cartes, ouvert_le)
    values (p_joueur, p_type, p_cle, p_cartes, p_moment)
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
        'xp_reservee', v_reservee
    );
end;
$$;

revoke execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb)
    from public, anon, authenticated;
grant execute on function ouvrir_booster(uuid, text, text, text[], int, jsonb, int, timestamptz, jsonb, jsonb) to service_role;

-- L'API de Supabase relit la liste des fonctions (nouvelle version d'ouvrir_booster, crediter_xp_reservee).
notify pgrst, 'reload schema';

commit;
