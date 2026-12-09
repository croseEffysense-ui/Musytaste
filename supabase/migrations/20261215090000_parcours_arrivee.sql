-- Migration : parcours d'arrivée (section 6.5 du document de conception).
--
-- N'efface aucune donnée. Elle :
--   - ajoute joueurs.etape_parcours. Les joueurs déjà inscrits sont placés à l'étape finale (« termine ») :
--     ils ne repassent pas par le parcours. Les nouveaux joueurs commencent à « compte_valide » ;
--   - crée la table demandes_compte (adresse e-mail du compte Spotify, à valider par l'administrateur) ;
--   - crée la fonction traiter_demande_compte, seule à pouvoir valider ou refuser une demande,
--     et seulement pour l'administrateur ;
--   - accepte la source d'XP « tutoriel » dans gains_xp.
--
-- À lancer AVANT de déployer le code du parcours d'arrivée.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Peut être relancée sans risque (if not exists / or replace).

begin;

-- Garde-fou : refuse de tourner sur une base sans la table administrateur (migration des réglages).
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.gains_xp') is null
            or to_regclass('public.administrateur') is null then
        raise exception 'Migration 20261212090000_reglages_admin.sql pas encore faite. Migration annulée.';
    end if;
end $$;

-- Parcours d'arrivée : étape atteinte par chaque joueur (ne recule jamais, sauf par l'outil d'aperçu).
-- Ajoutée avec la valeur par défaut « termine » : tous les joueurs déjà inscrits la reçoivent.
-- Le défaut devient ensuite « compte_valide » pour les joueurs créés après la migration.
alter table joueurs add column if not exists etape_parcours text not null default 'termine'
    check (etape_parcours in ('compte_valide', 'carte_expliquee', 'termine'));
alter table joueurs alter column etape_parcours set default 'compte_valide';

-- Demandes de compte : en mode développement, Spotify n'accepte que les comptes ajoutés à la main par
-- l'administrateur. Le visiteur laisse l'adresse e-mail de son compte Spotify ; elle ne sert qu'à cette
-- validation, n'est lue que par l'écran d'administration, et elle est effacée dès que la demande est
-- refusée ou que le compte joueur est créé. La demande est supprimée avec le compte (on delete cascade).
-- Le visiteur est reconnu par un jeton gardé dans un cookie ; la base n'en garde que l'empreinte.
create table if not exists demandes_compte (
    id bigint generated always as identity primary key,
    empreinte text not null unique,
    email text check (email is null or (email = lower(email) and length(email) <= 254)),
    statut text not null default 'en_attente' check (statut in ('en_attente', 'validee', 'refusee')),
    joueur_id uuid references joueurs(id) on delete cascade,
    cree_le timestamptz not null default now(),
    traitee_le timestamptz
);
-- Une adresse n'a qu'une demande en cours (en attente, ou validée sans compte encore créé).
create unique index if not exists demandes_compte_email on demandes_compte (email)
    where email is not null and statut <> 'refusee' and joueur_id is null;
create index if not exists demandes_compte_joueur on demandes_compte (joueur_id) where joueur_id is not null;
create index if not exists demandes_compte_attente on demandes_compte (id) where statut = 'en_attente';

alter table demandes_compte enable row level security;

-- L'app crée les demandes et les rattache au compte, mais ne change jamais leur statut elle-même :
-- seule traiter_demande_compte le fait, après avoir vérifié l'administrateur.
revoke all on demandes_compte from public, anon, authenticated, service_role;
grant select, delete on demandes_compte to service_role;
grant insert (empreinte, email, cree_le) on demandes_compte to service_role;
grant update (empreinte, email, joueur_id) on demandes_compte to service_role;

-- Valide ou refuse une demande en attente. Un refus efface l'adresse.
-- security definer : la fonction écrit le statut avec les droits de son propriétaire.
create or replace function traiter_demande_compte(p_admin uuid, p_demande bigint, p_statut text, p_moment timestamptz)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    if not exists (select 1 from administrateur where joueur_id = p_admin) then
        raise exception 'Musytaste : ce joueur n''est pas l''administrateur des réglages.' using errcode = '42501';
    end if;
    if p_statut not in ('validee', 'refusee') then
        raise exception 'Musytaste : statut de demande inconnu (%).', p_statut;
    end if;
    update demandes_compte
    set statut = p_statut,
        traitee_le = p_moment,
        email = case when p_statut = 'refusee' then null else email end
    where id = p_demande and statut = 'en_attente';
end;
$$;

revoke execute on function traiter_demande_compte(uuid, bigint, text, timestamptz) from public, anon, authenticated;
grant execute on function traiter_demande_compte(uuid, bigint, text, timestamptz) to service_role;

-- Nouvelle source d'XP : la fenêtre explicative du parcours (clé unique 'tutoriel:carte_expliquee').
alter table gains_xp drop constraint if exists gains_xp_source_check;
alter table gains_xp add constraint gains_xp_source_check
    check (source in ('booster_quotidien', 'nouvelle_carte', 'palier_maitrise', 'tutoriel', 'apercu'));

commit;
