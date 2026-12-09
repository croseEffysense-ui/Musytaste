-- Migration : niveaux des joueurs (XP et journal des gains) et pseudo.
--
-- N'efface rien : joueurs, collections, boosters, historique d'écoute et catalogue sont gardés.
-- Les joueurs existants démarrent à 0 XP et sans pseudo. À leur prochaine visite, l'app leur
-- donne l'XP des cartes qu'ils possèdent et des paliers déjà atteints, puis leur demande un pseudo.
--
-- À lancer avant de déployer le code qui lit les colonnes `pseudo` et `xp`.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans le schéma Musytaste à jour (migration des raretés faite).
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.collection') is null
       or to_regclass('public.ecoutes') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
    if not exists (select 1 from information_schema.columns
                   where table_schema = 'public' and table_name = 'artistes' and column_name = 'tirages') then
        raise exception 'Migration des raretés (20261209100000_rarete_tirages.sql) pas encore faite. Migration annulée.';
    end if;
end $$;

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
    source text not null check (source in ('booster_quotidien', 'nouvelle_carte', 'palier_maitrise', 'apercu')),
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

commit;
