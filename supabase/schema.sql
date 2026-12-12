-- Schéma Musytaste pour Supabase.
-- À exécuter une fois dans Supabase : SQL Editor → New query → coller → Run.
-- Peut être relancé sans risque (if not exists / or replace).
--
-- Sécurité : la sécurité au niveau des lignes (RLS) est activée sans aucune règle d'accès.
-- Les clés publiques (anon / publishable) ne peuvent donc rien lire ni écrire.
-- Seule l'app, côté serveur, avec la clé secrète gardée dans les secrets Streamlit, y accède.

create table if not exists joueurs (
    id uuid primary key default gen_random_uuid(),
    spotify_id text not null unique,          -- un compte Spotify = un seul joueur
    nom text,
    cree_le timestamptz not null default now()
);

create table if not exists collection (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    carte_id text not null,
    exemplaires int not null default 1 check (exemplaires >= 1),  -- 1 carte + copies en stock
    premiere_obtention timestamptz not null default now(),
    primary key (joueur_id, carte_id)
);

-- type : mon_catalogue ou catalogue_commun (boosters du jour, un seul des deux par jour : même clé
-- 'quotidien:<jour>', voir plus bas), ecoute, ou quotidien (ancien booster unique, gardé pour l'historique).
create table if not exists boosters (
    id bigint generated always as identity primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    type text not null check (type in ('quotidien', 'ecoute', 'mon_catalogue', 'catalogue_commun')),
    cartes text[] not null,
    ouvert_le timestamptz not null default now()
);
create index if not exists boosters_joueur_type_date on boosters (joueur_id, type, ouvert_le desc);

-- Sessions de connexion : le navigateur garde le jeton, la base seulement son empreinte (SHA-256).
create table if not exists sessions (
    empreinte text primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    cree_le timestamptz not null default now(),
    expire_le timestamptz not null
);

alter table joueurs enable row level security;
alter table collection enable row level security;
alter table boosters enable row level security;
alter table sessions enable row level security;

-- Ajoute une carte à la collection en une seule opération : +1 exemplaire, plafonné à p_max.
-- p_moment : date de première obtention (sert à la pré-maîtrise), gardée si la carte est déjà là.
create or replace function ajouter_carte(p_joueur uuid, p_carte text, p_max int, p_moment timestamptz)
returns void
language sql
set search_path = public
as $$
    insert into collection (joueur_id, carte_id, exemplaires, premiere_obtention)
    values (p_joueur, p_carte, 1, p_moment)
    on conflict (joueur_id, carte_id)
    do update set exemplaires = least(collection.exemplaires + 1, p_max);
$$;

-- Les fonctions sont appelables par tout le monde par défaut : on réserve celle-ci à l'app.
revoke execute on function ajouter_carte(uuid, text, int, timestamptz) from public, anon, authenticated;

-- Catalogue dynamique : artistes, albums et morceaux créés à partir des écoutes des joueurs.
-- Identifiant = identifiant de la source, préfixé (ex. 'spotify:track:…') : un élément n'existe qu'une fois.
-- Traçabilité : « créé par » (premier joueur à l'avoir fait entrer) et « premier tirage »
-- (premier joueur à l'avoir tiré dans un booster, vide jusque-là, figé ensuite).
-- Rareté : tirée au hasard à la création, puis fixe. Compteur de tirages : rend la carte un peu
-- moins probable dans sa rareté à mesure qu'elle est tirée (section 3 du document de conception).
create table if not exists artistes (
    id text primary key,
    nom text not null,
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    tirages bigint not null default 0 check (tirages >= 0),  -- tirages dans les boosters, tous joueurs confondus
    check (premier_tirage_par is null or premier_tirage_le is not null)
);

create table if not exists albums (
    id text primary key,
    nom text not null,
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    tirages bigint not null default 0 check (tirages >= 0),  -- tirages dans les boosters, tous joueurs confondus
    check (premier_tirage_par is null or premier_tirage_le is not null)
);

create table if not exists morceaux (
    id text primary key,
    nom text not null,
    album_id text not null references albums(id),
    duree_ms int,
    isrc text,                                -- code international du morceau, pour le reconnaître entre sources
    rarete text not null check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire')),
    cree_par uuid references joueurs(id) on delete set null,
    cree_le timestamptz not null default now(),
    premier_tirage_par uuid references joueurs(id) on delete set null,
    premier_tirage_le timestamptz,
    tirages bigint not null default 0 check (tirages >= 0),  -- tirages dans les boosters, tous joueurs confondus
    check (premier_tirage_par is null or premier_tirage_le is not null)
);
create index if not exists morceaux_album on morceaux (album_id);

-- Plusieurs artistes par album ou par morceau (collaborations, featurings) : tables de liaison.
-- position 0 = artiste principal.
create table if not exists album_artistes (
    album_id text not null references albums(id) on delete cascade,
    artiste_id text not null references artistes(id),
    position int not null check (position >= 0),
    primary key (album_id, artiste_id)
);
create index if not exists album_artistes_artiste on album_artistes (artiste_id);

create table if not exists morceau_artistes (
    morceau_id text not null references morceaux(id) on delete cascade,
    artiste_id text not null references artistes(id),
    position int not null check (position >= 0),
    primary key (morceau_id, artiste_id)
);
create index if not exists morceau_artistes_artiste on morceau_artistes (artiste_id);

alter table artistes enable row level security;
alter table albums enable row level security;
alter table morceaux enable row level security;
alter table album_artistes enable row level security;
alter table morceau_artistes enable row level security;

-- Note le premier joueur à tirer chaque carte ('artiste:…', 'album:…', 'morceau:…').
-- La garde porte sur la date : même si le joueur est supprimé, la carte ne peut plus être re-marquée.
-- Rend les cartes réellement marquées.
create or replace function marquer_premier_tirage(p_cartes text[], p_joueur uuid, p_moment timestamptz)
returns table (carte_id text)
language sql
set search_path = public
as $$
    with a as (
        update artistes set premier_tirage_par = p_joueur, premier_tirage_le = p_moment
        where 'artiste:' || id = any(p_cartes) and premier_tirage_le is null
        returning 'artiste:' || id as carte
    ), al as (
        update albums set premier_tirage_par = p_joueur, premier_tirage_le = p_moment
        where 'album:' || id = any(p_cartes) and premier_tirage_le is null
        returning 'album:' || id as carte
    ), m as (
        update morceaux set premier_tirage_par = p_joueur, premier_tirage_le = p_moment
        where 'morceau:' || id = any(p_cartes) and premier_tirage_le is null
        returning 'morceau:' || id as carte
    )
    select carte from a union all select carte from al union all select carte from m;
$$;

revoke execute on function marquer_premier_tirage(text[], uuid, timestamptz) from public, anon, authenticated;
grant select, insert, update, delete on artistes, albums, morceaux, album_artistes, morceau_artistes to service_role;
grant execute on function marquer_premier_tirage(text[], uuid, timestamptz) to service_role;

-- +1 au compteur de chaque carte tirée ('artiste:…', 'album:…', 'morceau:…') ; une carte présente
-- deux fois dans la liste compte deux fois. « tirages = tirages + n » est calculé par la base sur
-- la ligne verrouillée : deux boosters ouverts au même moment ne perdent aucun tirage.
create or replace function compter_tirages(p_cartes text[])
returns void
language plpgsql
set search_path = public
as $$
begin
    update artistes t set tirages = t.tirages + n.fois
    from (select c, count(*) as fois from unnest(p_cartes) as c group by c) n
    where n.c like 'artiste:%' and t.id = substr(n.c, length('artiste:') + 1);

    update albums t set tirages = t.tirages + n.fois
    from (select c, count(*) as fois from unnest(p_cartes) as c group by c) n
    where n.c like 'album:%' and t.id = substr(n.c, length('album:') + 1);

    update morceaux t set tirages = t.tirages + n.fois
    from (select c, count(*) as fois from unnest(p_cartes) as c group by c) n
    where n.c like 'morceau:%' and t.id = substr(n.c, length('morceau:') + 1);
end;
$$;

-- Réservée à l'app (clé secrète), comme les autres fonctions.
revoke execute on function compter_tirages(text[]) from public, anon, authenticated;
grant execute on function compter_tirages(text[]) to service_role;

-- Historique d'écoute de chaque joueur : seulement les écoutes valides (30 s ou plus).
-- La maîtrise des cartes est recalculée à partir de cet historique ; elle n'est pas stockée.
-- Spotify rend les 50 dernières écoutes à chaque import : (joueur, morceau, fin) évite les doublons.
create table if not exists ecoutes (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    morceau_id text not null references morceaux(id),
    debut timestamptz not null,
    fin timestamptz not null,
    duree_ecoutee_s real not null check (duree_ecoutee_s >= 0),
    duree_estimee boolean not null default false,  -- Spotify ne donne pas la durée écoutée : elle est estimée
    source text not null,
    confiance text not null,
    importee_le timestamptz not null default now(),
    primary key (joueur_id, morceau_id, fin)
);
create index if not exists ecoutes_joueur_debut on ecoutes (joueur_id, debut);

-- Accès Spotify gardé pour importer les écoutes à chaque visite sans reconnecter Spotify.
-- Le jeton de renouvellement ne donne que les droits demandés (écoutes récentes, lecteur) ;
-- il est supprimé avec le joueur, ou quand Spotify le refuse. Il est chiffré par l'app (« v1:… », clé dans
-- les secrets Streamlit, jamais dans la base) : la base seule ne permet pas de lire les écoutes d'un joueur.
create table if not exists jetons_spotify (
    joueur_id uuid primary key references joueurs(id) on delete cascade,
    jeton_renouvellement text not null,
    dernier_import_le timestamptz,
    maj_le timestamptz not null default now()
);

alter table ecoutes enable row level security;
alter table jetons_spotify enable row level security;
grant select, insert, update, delete on ecoutes, jetons_spotify to service_role;

-- Niveaux des joueurs (section 6 du document de conception) et pseudo.
-- Pseudo : unique sans tenir compte des majuscules (colonne calculée `pseudo_cle`, index unique) ;
-- vide tant que le joueur ne l'a pas choisi. XP totale : gardée sur le joueur pour être lue d'un coup,
-- toujours égale à la somme de son journal `gains_xp`, car seule la fonction gagner_xp modifie les deux.
alter table joueurs add column if not exists pseudo text;
alter table joueurs add column if not exists pseudo_cle text generated always as (lower(pseudo)) stored;
alter table joueurs add column if not exists xp bigint not null default 0 check (xp >= 0);
create unique index if not exists joueurs_pseudo_unique on joueurs (pseudo_cle);

-- Journal des gains d'XP, pour les auditer. `cle` est unique par joueur (ex. 'carte:artiste:…',
-- 'palier:album:…:or', 'booster_quotidien:2026-12-09') : la même XP n'est jamais donnée deux fois.
create table if not exists gains_xp (
    id bigint generated always as identity primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    source text not null check (source in ('booster_quotidien', 'nouvelle_carte', 'palier_maitrise', 'tutoriel', 'apercu')),
    cle text not null,
    montant int not null check (montant > 0 or (source = 'apercu' and montant <> 0)),
    gagne_le timestamptz not null default now(),
    unique (joueur_id, cle)
);

alter table gains_xp enable row level security;
grant select, insert, update, delete on gains_xp to service_role;

-- Enregistre des gains (tableau JSON de {source, cle, montant}) et ajoute à l'XP totale du joueur
-- seulement ceux dont la clé est nouvelle. Une seule transaction : journal et total ne divergent jamais.
-- Rend l'XP totale.
create or replace function gagner_xp(p_joueur uuid, p_gains jsonb, p_moment timestamptz)
returns bigint
language plpgsql
set search_path = public
as $$
declare
    ajout bigint;
    total bigint;
begin
    with nouveaux as (
        insert into gains_xp (joueur_id, source, cle, montant, gagne_le)
        select p_joueur, g->>'source', g->>'cle', (g->>'montant')::int, p_moment
        from jsonb_array_elements(p_gains) as g
        on conflict (joueur_id, cle) do nothing
        returning montant
    )
    select coalesce(sum(montant), 0) into ajout from nouveaux;
    update joueurs set xp = greatest(0, xp + ajout) where id = p_joueur returning xp into total;
    return coalesce(total, 0);
end;
$$;

revoke execute on function gagner_xp(uuid, jsonb, timestamptz) from public, anon, authenticated;
grant execute on function gagner_xp(uuid, jsonb, timestamptz) to service_role;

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

-- Migration 20261219090000_cartes_resistantes.sql.
-- Taps pour retourner chaque carte (section 4.5 : cartes qui résistent), dans l'ordre de `cartes`.
-- Vide pour les boosters ouverts avant cette règle : 1 tap par carte.
alter table boosters add column if not exists taps smallint[] not null default '{}' check (1 <= all (taps));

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

-- Réglages modifiés par l'administrateur (écran « Réglages du jeu ») : appliqués par l'app
-- par-dessus config/reglages.json, qui reste la référence par défaut.
-- Un seul administrateur, enregistré ici et désigné aussi par le secret ADMIN_JOUEUR_ID de l'app.
-- La ligne s'ajoute à la main dans le SQL Editor (voir docs/SETUP.md) : l'app ne peut pas la changer.
create table if not exists administrateur (
    seul boolean primary key default true check (seul),  -- une seule ligne possible
    joueur_id uuid not null references joueurs(id) on delete cascade
);

-- Valeur modifiée de chaque réglage, par chemin (ex. 'boosters.quotidien.par_jour').
-- Pas de ligne : la valeur de reglages.json s'applique.
create table if not exists reglages_modifies (
    chemin text primary key,
    valeur jsonb not null,
    modifie_par uuid references joueurs(id) on delete set null,
    modifie_le timestamptz not null default now()
);

-- Historique de toutes les modifications : jamais modifié ni vidé par l'app.
create table if not exists historique_reglages (
    id bigint generated always as identity primary key,
    chemin text not null,
    ancienne_valeur jsonb,
    nouvelle_valeur jsonb,
    retour_au_defaut boolean not null default false,
    auteur uuid references joueurs(id) on delete set null,
    modifie_le timestamptz not null default now()
);

alter table administrateur enable row level security;
alter table reglages_modifies enable row level security;
alter table historique_reglages enable row level security;

-- L'app lit ces tables mais n'y écrit que par modifier_reglages : l'historique suit toujours les valeurs,
-- et un autre joueur que l'administrateur ne peut rien changer, même par erreur du code.
revoke all on administrateur, reglages_modifies, historique_reglages from public, anon, authenticated, service_role;
grant select on administrateur, reglages_modifies, historique_reglages to service_role;

-- Applique des modifications et les inscrit dans l'historique, en une seule transaction.
-- p_modifs : [{chemin, ancienne, nouvelle, retour_au_defaut}] ; retour_au_defaut efface la valeur modifiée.
-- security definer : la fonction écrit avec les droits de son propriétaire, l'app n'ayant que la lecture.
create or replace function modifier_reglages(p_auteur uuid, p_modifs jsonb, p_moment timestamptz)
returns void
language plpgsql
security definer
set search_path = public
as $$
declare
    m jsonb;
begin
    if not exists (select 1 from administrateur where joueur_id = p_auteur) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    for m in select * from jsonb_array_elements(p_modifs) loop
        if (m->>'retour_au_defaut')::boolean then
            delete from reglages_modifies where chemin = m->>'chemin';
        else
            insert into reglages_modifies (chemin, valeur, modifie_par, modifie_le)
            values (m->>'chemin', m->'nouvelle', p_auteur, p_moment)
            on conflict (chemin) do update
                set valeur = excluded.valeur, modifie_par = excluded.modifie_par, modifie_le = excluded.modifie_le;
        end if;
        insert into historique_reglages (chemin, ancienne_valeur, nouvelle_valeur, retour_au_defaut, auteur, modifie_le)
        values (m->>'chemin', m->'ancienne', m->'nouvelle', (m->>'retour_au_defaut')::boolean, p_auteur, p_moment);
    end loop;
end;
$$;

revoke execute on function modifier_reglages(uuid, jsonb, timestamptz) from public, anon, authenticated;
grant execute on function modifier_reglages(uuid, jsonb, timestamptz) to service_role;

-- Droits explicites pour l'app (rôle service_role, utilisé avec la clé secrète).
-- Certains projets Supabase ne donnent plus ces droits automatiquement sur les nouvelles tables.
grant usage on schema public to service_role;
grant select, insert, update, delete on joueurs, collection, boosters, sessions to service_role;
grant usage, select on all sequences in schema public to service_role;
grant execute on function ajouter_carte(uuid, text, int, timestamptz) to service_role;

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

-- Parcours d'arrivée : étape atteinte par chaque joueur (ne recule jamais, sauf par l'outil d'aperçu).
-- Ajoutée avec la valeur par défaut « termine » : tous les joueurs déjà inscrits la reçoivent.
-- Le défaut devient ensuite « compte_valide » pour les joueurs créés après la migration.
alter table joueurs add column if not exists etape_parcours text not null default 'termine'
    check (etape_parcours in ('compte_valide', 'carte_expliquee', 'termine'));
alter table joueurs alter column etape_parcours set default 'compte_valide';

-- Pas de table des demandes de compte : supprimée par la migration 20261218090000_sans_demandes_compte.sql.
-- Pendant la phase de test, seuls les comptes Spotify ajoutés par l'administrateur chez Spotify
-- (User Management) peuvent se connecter ; leur première connexion crée le joueur.

-- Nouvelle source d'XP : la fenêtre explicative du parcours (clé unique 'tutoriel:carte_expliquee').
alter table gains_xp drop constraint if exists gains_xp_source_check;
alter table gains_xp add constraint gains_xp_source_check
    check (source in ('booster_quotidien', 'nouvelle_carte', 'palier_maitrise', 'tutoriel', 'apercu'));
-- Fin du bloc du parcours d'arrivée.

-- Boosters offerts par l'administrateur à tous les joueurs (migration 20261217090000_boosters_offerts.sql).
create table if not exists boosters_offerts (
    id bigint generated always as identity primary key,
    joueur_id uuid not null references joueurs(id) on delete cascade,
    offert_le timestamptz not null default now()
);
create index if not exists boosters_offerts_joueur on boosters_offerts (joueur_id, id);

alter table boosters_offerts enable row level security;
-- L'app lit ; seule offrir_booster_a_tous écrit, après avoir vérifié l'administrateur.
revoke all on boosters_offerts from public, anon, authenticated, service_role;
grant select on boosters_offerts to service_role;

-- Un booster offert à chaque joueur inscrit. Rend le nombre de joueurs servis.
-- security definer : la fonction écrit avec les droits de son propriétaire, l'app n'ayant que la lecture.
create or replace function offrir_booster_a_tous(p_admin uuid, p_moment timestamptz)
returns int
language plpgsql
security definer
set search_path = public
as $$
declare
    v_nombre int;
begin
    if not exists (select 1 from administrateur where joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    insert into boosters_offerts (joueur_id, offert_le)
    select id, p_moment from joueurs;
    get diagnostics v_nombre = row_count;
    return v_nombre;
end;
$$;

revoke execute on function offrir_booster_a_tous(uuid, timestamptz) from public, anon, authenticated;
grant execute on function offrir_booster_a_tous(uuid, timestamptz) to service_role;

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

-- Booster offert à un seul joueur (section 4.1 du document de conception), migration 20261221090000_booster_offert_a_un_joueur.sql.
-- Même booster offert que pour tous (table boosters_offerts), depuis la section « Joueurs » de l'onglet Administrateur.
-- security definer : la fonction écrit avec les droits de son propriétaire, l'app n'ayant que la lecture.
-- Rend l'identifiant du don.
create or replace function offrir_booster(p_admin uuid, p_joueur uuid, p_moment timestamptz)
returns bigint
language plpgsql
security definer
set search_path = public
as $$
declare
    v_id bigint;
begin
    if not exists (select 1 from administrateur where joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    if not exists (select 1 from joueurs where id = p_joueur) then
        raise exception 'Musytaste : joueur inconnu.' using errcode = 'P0002';
    end if;
    insert into boosters_offerts (joueur_id, offert_le) values (p_joueur, p_moment) returning id into v_id;
    return v_id;
end;
$$;

revoke execute on function offrir_booster(uuid, uuid, timestamptz) from public, anon, authenticated;
grant execute on function offrir_booster(uuid, uuid, timestamptz) to service_role;
-- Fin du bloc du booster offert à un joueur.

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

-- Fenêtre « Gain de niveau » : dernier niveau annoncé au joueur, noté quand il ferme la fenêtre.
-- Ajoutée sans valeur par défaut : null pour les joueurs déjà inscrits (pas d'annonce rétroactive) ;
-- 1 ensuite pour les nouveaux joueurs. Migration 20261225090000_niveau_annonce.sql.
alter table joueurs add column if not exists niveau_annonce int check (niveau_annonce >= 1);
alter table joueurs alter column niveau_annonce set default 1;

-- Récapitulatif d'absence : « dernière visite » et réservation par l'onglet qui l'affiche.
-- Migration 20261226090000_recapitulatif_absence.sql (même bloc).
alter table joueurs add column if not exists recap_vu_jusqu_au timestamptz;
alter table joueurs add column if not exists recap_jeton text;
alter table joueurs add column if not exists recap_borne timestamptz;
alter table joueurs add column if not exists recap_pris_le timestamptz;

-- Réserve le récapitulatif pour l'onglet p_jeton. La ligne du joueur est verrouillée (for update) : deux
-- onglets qui arrivent en même temps passent l'un après l'autre, le second trouve la réservation du premier.
create or replace function prendre_recapitulatif(
    p_joueur uuid, p_jeton text, p_borne timestamptz, p_maintenant timestamptz, p_bail_s int
)
returns timestamptz
language plpgsql
set search_path = public
as $$
declare
    v joueurs%rowtype;
begin
    select * into v from joueurs where id = p_joueur for update;
    if not found then
        return null;
    end if;
    if v.recap_vu_jusqu_au is null then
        -- Premier passage : le repère est posé, rien n'est montré.
        update joueurs set recap_vu_jusqu_au = p_borne, recap_jeton = null, recap_borne = null, recap_pris_le = null
            where id = p_joueur;
        return null;
    end if;
    if v.recap_jeton is not null and v.recap_jeton <> p_jeton
       and v.recap_pris_le > p_maintenant - make_interval(secs => p_bail_s) then
        return null;  -- un autre onglet l'affiche
    end if;
    update joueurs
        set recap_jeton = p_jeton, recap_borne = greatest(p_borne, v.recap_vu_jusqu_au), recap_pris_le = p_maintenant
        where id = p_joueur;
    return v.recap_vu_jusqu_au;
end;
$$;

-- Le récapitulatif réservé par p_jeton a été vu. Faux si un autre onglet a repris la réservation.
create or replace function clore_recapitulatif(p_joueur uuid, p_jeton text)
returns boolean
language plpgsql
set search_path = public
as $$
begin
    update joueurs
        set recap_vu_jusqu_au = greatest(recap_vu_jusqu_au, recap_borne),
            recap_jeton = null, recap_borne = null, recap_pris_le = null
        where id = p_joueur and recap_jeton = p_jeton;
    return found;
end;
$$;

-- Import fait pendant la visite : le repère avance, sauf si un récapitulatif est réservé (il garde sa période).
create or replace function avancer_recapitulatif(p_joueur uuid, p_moment timestamptz)
returns void
language sql
set search_path = public
as $$
    update joueurs set recap_vu_jusqu_au = greatest(recap_vu_jusqu_au, p_moment)
        where id = p_joueur and recap_vu_jusqu_au is not null and recap_jeton is null;
$$;

revoke execute on function prendre_recapitulatif(uuid, text, timestamptz, timestamptz, int) from public, anon, authenticated;
revoke execute on function clore_recapitulatif(uuid, text) from public, anon, authenticated;
revoke execute on function avancer_recapitulatif(uuid, timestamptz) from public, anon, authenticated;
grant execute on function prendre_recapitulatif(uuid, text, timestamptz, timestamptz, int) to service_role;
grant execute on function clore_recapitulatif(uuid, text) to service_role;
grant execute on function avancer_recapitulatif(uuid, timestamptz) to service_role;
-- Fin du bloc du récapitulatif d'absence.

-- Booster d'écoute : minutes vers le prochain booster, boosters gagnés, import en une transaction.
-- Migration 20261227090000_booster_ecoute.sql (même bloc).
alter table joueurs add column if not exists ecoute_secondes int not null default 0 check (ecoute_secondes >= 0);
alter table joueurs add column if not exists ecoute_tranche_debut timestamptz;
alter table joueurs add column if not exists ecoute_version int not null default 0;

create table if not exists boosters_ecoute (
    joueur_id uuid not null references joueurs(id) on delete cascade,
    numero int not null check (numero >= 1),
    debut timestamptz not null,               -- début de la première écoute de la tranche
    fin timestamptz not null,                 -- fin de l'écoute qui a complété la tranche
    jour date not null,                       -- jour de jeu de « fin » (plafond de boosters par jour)
    gagne_le timestamptz not null default now(),
    primary key (joueur_id, numero)
);
alter table boosters_ecoute enable row level security;  -- seul le service (clé secrète) y accède
revoke all on boosters_ecoute from public, anon, authenticated;
grant select, insert on boosters_ecoute to service_role;

-- Enregistre l'import d'un joueur : écoutes nouvelles, minutes vers le prochain booster et boosters gagnés.
-- La ligne du joueur est verrouillée (for update) : deux imports au même moment passent l'un après l'autre.
-- Si un autre import est passé depuis la lecture de l'app (version différente) ou si une écoute était déjà là,
-- rien n'est enregistré : l'erreur « Musytaste : import concurrent » fait refaire le calcul.
-- Rend le nombre d'écoutes ajoutées.
create or replace function enregistrer_ecoutes_et_boosters(
    p_joueur uuid, p_ecoutes jsonb, p_moment timestamptz, p_version int, p_secondes int,
    p_tranche_debut timestamptz, p_boosters jsonb
)
returns int
language plpgsql
set search_path = public
as $$
declare
    v_version int;
    v_ajoutees int;
begin
    select ecoute_version into v_version from joueurs where id = p_joueur for update;
    if not found or v_version <> p_version then
        raise exception 'Musytaste : import concurrent.' using errcode = 'P0003';
    end if;

    insert into ecoutes (joueur_id, morceau_id, debut, fin, duree_ecoutee_s, duree_estimee, source, confiance, importee_le)
    select p_joueur, e->>'morceau_id', (e->>'debut')::timestamptz, (e->>'fin')::timestamptz,
           (e->>'duree_ecoutee_s')::real, coalesce((e->>'duree_estimee')::boolean, false), e->>'source',
           e->>'confiance', p_moment
    from jsonb_array_elements(coalesce(p_ecoutes, '[]'::jsonb)) as e
    on conflict (joueur_id, morceau_id, fin) do nothing;
    get diagnostics v_ajoutees = row_count;
    if v_ajoutees < jsonb_array_length(coalesce(p_ecoutes, '[]'::jsonb)) then
        raise exception 'Musytaste : import concurrent.' using errcode = 'P0003';
    end if;

    update joueurs
        set ecoute_secondes = p_secondes, ecoute_tranche_debut = p_tranche_debut, ecoute_version = ecoute_version + 1
        where id = p_joueur;

    insert into boosters_ecoute (joueur_id, numero, debut, fin, jour, gagne_le)
    select p_joueur, (b->>'numero')::int, (b->>'debut')::timestamptz, (b->>'fin')::timestamptz,
           (b->>'jour')::date, p_moment
    from jsonb_array_elements(coalesce(p_boosters, '[]'::jsonb)) as b;

    return v_ajoutees;
end;
$$;

revoke execute on function enregistrer_ecoutes_et_boosters(uuid, jsonb, timestamptz, int, int, timestamptz, jsonb)
    from public, anon, authenticated;
grant execute on function enregistrer_ecoutes_et_boosters(uuid, jsonb, timestamptz, int, int, timestamptz, jsonb)
    to service_role;
-- Fin du bloc du booster d'écoute.
