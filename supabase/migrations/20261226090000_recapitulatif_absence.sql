-- Migration : récapitulatif d'absence (section 2.3 du document de conception).
--
-- N'efface aucune donnée. Elle ajoute à joueurs :
--   - recap_vu_jusqu_au : jusqu'où le joueur a vu son dernier récapitulatif (« dernière visite ») ;
--   - recap_jeton, recap_borne, recap_pris_le : la réservation de l'onglet qui l'affiche en ce moment.
-- Et trois fonctions, réservées au service :
--   - prendre_recapitulatif : réserve le récapitulatif pour un onglet et rend le début de sa période (null :
--     premier passage, où le repère est seulement posé, ou récapitulatif tenu par un autre onglet) ;
--   - clore_recapitulatif : le récapitulatif a été vu, le repère passe à sa borne ;
--   - avancer_recapitulatif : import fait pendant la visite, déjà annoncé, le repère avance.
-- La date d'import des écoutes (ecoutes.importee_le) existe déjà depuis 20261208180000_historique_maitrise.sql.
--
-- Joueurs déjà inscrits : colonnes vides ; à leur prochaine visite, le repère est posé sans rien afficher.
-- À lancer AVANT de déployer le code du récapitulatif (sans les fonctions, l'app n'affiche rien, sans erreur).
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié. Peut être relancée sans risque.

begin;

-- Garde-fou : refuse de tourner sur une base sans les tables des joueurs et des écoutes.
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.ecoutes') is null then
        raise exception 'Tables joueurs ou ecoutes absentes : lancer d''abord supabase/schema.sql. Migration annulée.';
    end if;
end $$;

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

commit;
