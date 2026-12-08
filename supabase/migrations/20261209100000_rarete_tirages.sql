-- Migration : toutes les raretés pour les cartes du catalogue, compteur de tirages par carte,
-- et réinitialisation des collections.
--
-- ⚠️ EFFACE les collections et les boosters ouverts de tous les joueurs (irréversible).
-- Garde : joueurs, sessions, accès Spotify, historique d'écoute et éléments du catalogue.
-- Chaque artiste, album et morceau reçoit une nouvelle rareté tirée au hasard, son compteur de
-- tirages repart de 0 et son « premier tirage » est effacé.
--
-- À lancer avant de déployer le code qui lit la colonne `tirages`.
-- Tout se fait dans une seule transaction : en cas d'erreur, rien n'est modifié.
-- Relancer la migration refait une réinitialisation complète.

begin;

-- Garde-fou : refuse de tourner sur une base sans le schéma Musytaste à jour (migration de la maîtrise faite).
do $$
begin
    if to_regclass('public.joueurs') is null or to_regclass('public.collection') is null
       or to_regclass('public.boosters') is null or to_regclass('public.morceaux') is null
       or to_regclass('public.ecoutes') is null then
        raise exception 'Base inattendue : tables Musytaste absentes ou migration de la maîtrise pas faite. Migration annulée.';
    end if;
end $$;

-- Réinitialisation des collections. Pas de « cascade » : aucune autre table ne dépend de celles-ci.
truncate table collection, boosters restart identity;

-- Toutes les raretés sont possibles pour les artistes, albums et morceaux.
-- Compteur de tirages : nombre de fois où la carte a été tirée dans un booster, tous joueurs confondus.
alter table artistes drop constraint if exists artistes_rarete_check;
alter table artistes add constraint artistes_rarete_check
    check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire'));
alter table artistes add column if not exists tirages bigint not null default 0 check (tirages >= 0);

alter table albums drop constraint if exists albums_rarete_check;
alter table albums add constraint albums_rarete_check
    check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire'));
alter table albums add column if not exists tirages bigint not null default 0 check (tirages >= 0);

alter table morceaux drop constraint if exists morceaux_rarete_check;
alter table morceaux add constraint morceaux_rarete_check
    check (rarete in ('commune', 'peu_commune', 'rare', 'epique', 'legendaire'));
alter table morceaux add column if not exists tirages bigint not null default 0 check (tirages >= 0);

-- Nouvelle rareté au hasard pour chaque élément, avec les poids de `catalogue.rarete_creation`
-- dans config/reglages.json : Commune 50, Peu commune 28, Rare 14, Épique 6, Légendaire 2 (bornes cumulées).
-- Le compteur et le « premier tirage » repartent de zéro.
update artistes a set
    rarete = case when t.r < 0.50 then 'commune' when t.r < 0.78 then 'peu_commune'
                  when t.r < 0.92 then 'rare' when t.r < 0.98 then 'epique' else 'legendaire' end,
    tirages = 0, premier_tirage_par = null, premier_tirage_le = null
from (select id, random() as r from artistes) t
where a.id = t.id;

update albums a set
    rarete = case when t.r < 0.50 then 'commune' when t.r < 0.78 then 'peu_commune'
                  when t.r < 0.92 then 'rare' when t.r < 0.98 then 'epique' else 'legendaire' end,
    tirages = 0, premier_tirage_par = null, premier_tirage_le = null
from (select id, random() as r from albums) t
where a.id = t.id;

update morceaux a set
    rarete = case when t.r < 0.50 then 'commune' when t.r < 0.78 then 'peu_commune'
                  when t.r < 0.92 then 'rare' when t.r < 0.98 then 'epique' else 'legendaire' end,
    tirages = 0, premier_tirage_par = null, premier_tirage_le = null
from (select id, random() as r from morceaux) t
where a.id = t.id;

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

commit;
