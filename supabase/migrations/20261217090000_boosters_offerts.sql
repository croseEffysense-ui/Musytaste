-- Boosters offerts par l'administrateur à tous les joueurs (écran « Réglages du jeu »).
-- Chaque joueur reçoit un booster du jour de plus, à ouvrir quand il veut, sans changer son booster
-- du jour ni son compte à rebours. Ouvert, il est enregistré dans `boosters` avec la clé
-- 'offert:<id>' : l'index unique (joueur_id, cle) empêche de l'ouvrir deux fois.
--
-- N'efface rien. À exécuter AVANT de déployer l'app qui l'utilise. Peut être relancé sans risque.

begin;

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

commit;
