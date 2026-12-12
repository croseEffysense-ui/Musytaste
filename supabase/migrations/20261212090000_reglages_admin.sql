-- Migration : réglages du jeu modifiables en direct par l'administrateur (écran « Réglages du jeu »).
--
-- N'efface rien : joueurs, collections, boosters, XP, Vinyles, historique d'écoute et catalogue sont gardés.
-- Crée trois tables vides (administrateur, reglages_modifies, historique_reglages) et la fonction
-- modifier_reglages. Sans ligne dans reglages_modifies, le jeu garde les valeurs de config/reglages.json.
--
-- Après la migration, enregistrer l'administrateur (voir docs/SETUP.md, section 7) :
--   insert into administrateur (joueur_id) values ('<identifiant du joueur>')
--   on conflict (seul) do update set joueur_id = excluded.joueur_id;
--
-- Peut être lancée avant ou après le déploiement du code : sans ces tables, l'app garde reglages.json.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans le schéma Musytaste à jour (migration des Vinyles faite).
do $$
begin
    if to_regclass('public.joueurs') is null then
        raise exception 'Base inattendue : tables Musytaste absentes. Migration annulée.';
    end if;
    if to_regclass('public.mouvements_vinyles') is null then
        raise exception 'Migration des Vinyles (20261211090000_vinyles.sql) pas encore faite. Migration annulée.';
    end if;
end $$;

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
create index if not exists historique_reglages_date on historique_reglages (id desc);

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

commit;
