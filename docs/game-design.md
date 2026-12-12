# Musytaste – Document de conception du jeu de cartes (v3)

Version du 2026-12-18. Version partagée avec l'équipe : https://claude.ai/artifact/MkpnzpvbDcp6fqh7QkJxTH
Ce fichier est la référence des règles du jeu dans le dépôt. Tous les chiffres sont repris dans `config/reglages.json` (valeurs par défaut), que l'administrateur peut surcharger en direct depuis la section « Réglages du jeu » de l'onglet Administrateur : les chiffres en jeu peuvent donc différer de ceux de ce document (voir section 9).

## 1. Synthèse

Le jeu combine une collection à sets (concept A) et des « cartes vivantes » dont la maîtrise monte avec l'écoute réelle (concept C), avec des échanges entre amis. L'avatar évolutif est hors périmètre pour l'instant. Pas de monétisation à ce stade, sans engagement à n'en jamais ajouter.

| Sujet | Décision |
| --- | --- |
| Concept | Collection à sets (A) + maîtrise liée à l'écoute (C) + échanges entre amis |
| Catalogue | 10 catégories de cartes ; catalogue construit dynamiquement à partir des écoutes réelles des joueurs (artistes, albums, morceaux pour l'instant) |
| Boosters | Horaires, au choix, 1 par créneau de recharge (24 h au niveau 1, section 6.6) : « Mon catalogue » (5 cartes parmi celles que le joueur a écoutées) ou « Catalogue commun » (8 cartes, tout le catalogue). Écoute : 2 cartes toutes les 120 min d'écoute valide, 3 par jour au plus, réserve de 2. Chiffres du niveau 1 : ils s'améliorent avec le niveau (section 6.6) |
| Statistiques du joueur | Cartes par booster, recharge et réserve (boosters horaires : 1 par 24 h, réserve de 1 au niveau 1, 2 au niveau 10, 3 au niveau 30 ; booster d'écoute : 120 min d'écoute par booster, 3 par jour au plus), échanges par jour, liste de souhaits, cartes créées par jour (50 au niveau 1), chance d'obtenir une carte à sa création (5 % au niveau 1) : une valeur par niveau (paliers), lue par une seule fonction, consultable dans l'onglet « Niveau » de l'écran Compte (section 6.6) |
| Tirage | Ton écoute 45 %, Affinité 25 %, Écoute ami 18 %, Découverte 12 % |
| Doublons | Vinyles + 10 % du seuil de maîtrise suivant + copie gardée en stock (5 max par carte) |
| Vinyles | Monnaie gagnée en jouant : doublons et petit bonus aléatoire dans les boosters ; sert à fabriquer des cartes |
| Échanges | Entre amis mutuels, copies en stock seulement, 1 contre 1 à rareté égale ; légendaires 1 fois par semaine |
| Progression | Niveaux 1 à 50, XP totale = 6 × (N − 1)^2,6 ; collection permanente + saisons de 10 semaines |
| Données d'écoute | Spotify visé ; stratégie multi-sources (Android, Last.fm, export RGPD, API Spotify) |
| Compte | Un compte de la source d'écoute ne peut être lié qu'à un seul compte joueur |
| Développement | Dépôt GitHub public, Claude sur un PC distant, vérification sur téléphone via un aperçu web protégé |

**Point bloquant.** La politique développeur de Spotify interdit les fonctionnalités de jeu et limite le mode développement à 5 utilisateurs. Le jeu ne doit pas dépendre de l'API Spotify pour son lancement public (section 7).

## 2. Les cartes

### 2.1 Catégories

| Catégorie | Exemples | Rareté habituelle | Source |
| --- | --- | --- | --- |
| Morceaux | Un titre précis | Toutes (tirée au hasard) | Automatique |
| Artistes | Solo ou groupe | Toutes (tirée au hasard) | Automatique |
| Albums | LP, EP | Toutes (tirée au hasard) | Automatique |
| Genres | Shoegaze, afrobeat | Peu commune | Automatique |
| Labels | Un label indé | Rare | Automatique |
| Producteurs et ingés son | — | Rare | Automatique |
| Salles de concert | Une salle mythique | Rare → Épique | Liste curée |
| Festivals | — | Épique | Liste curée |
| Moments historiques | Un concert légendaire | Épique → Légendaire | Liste curée |
| Objets cultes | Une platine, un Walkman | Épique → Légendaire | Liste curée |

- Une carte Morceau n'est tirable que si le joueur l'a écoutée ou si elle dépasse un seuil de popularité (pas encore appliqué : dépend des réserves de tirage, section 3).
- Une musique absente du catalogue devient une carte créée à la volée à partir des métadonnées de la source d'écoute (section 2.6).
- **Rareté des cartes créées** : un artiste, un album ou un morceau peut avoir n'importe quelle rareté. Elle est tirée au hasard à son entrée dans le catalogue (Commune 50 %, Peu commune 28 %, Rare 14 %, Épique 6 %, Légendaire 2 %, `catalogue.rarete_creation`), puis ne change plus.

### 2.2 Raretés

| Rareté | Taux sur un emplacement standard | Valeur d'un doublon (Vinyles) | Coût de fabrication (Vinyles) |
| --- | --- | --- | --- |
| Commune | 62 % | 5 | 40 |
| Peu commune | 25 % | 15 | 100 |
| Rare | 9 % | 50 | 400 |
| Épique | 3,5 % | 200 | 1 600 |
| Légendaire | 0,5 % | 800 | 6 400 |

Les Vinyles sont la monnaie du jeu, gagnée uniquement en jouant : par les doublons (tableau ci-dessus) et par le bonus de booster (section 4.2). Ils servent à fabriquer des cartes (pas encore codé).

- **Solde** : gardé sur le joueur, jamais négatif. Chaque mouvement est enregistré (joueur, montant, source, date, booster et carte concernés) pour l'audit ; le solde est toujours égal à la somme de ces mouvements.
- **Fabrication** : coûte 8 fois la valeur d'un doublon de la même rareté. Une dépense refusée faute de Vinyles ne retire rien.

### 2.3 Maîtrise

| Palier | Artiste | Morceau | Album, label, genre, producteur |
| --- | --- | --- | --- |
| Vierge | 0 (à l'obtention) | 0 | 0 |
| Bronze | 5 pts | 5 pts | 5 pts |
| Argent | 10 pts | 10 pts | 15 pts |
| Or | 50 pts | 20 pts | 60 pts |
| Platine | 150 pts | 50 pts | 180 pts |
| Holo | 500 pts | 100 pts | 500 pts |

Ces seuils sont ceux d'une carte **Commune**. Plus une carte est rare, plus ses paliers demandent de points : les seuils sont multipliés selon la rareté, puis arrondis à l'entier supérieur (`maitrise.multiplicateur_rarete`).

| Rareté | Multiplicateur | Artiste (Bronze / Argent / Or / Platine / Holo) | Morceau | Album, label, genre, producteur |
| --- | --- | --- | --- | --- |
| Commune | ×1 | 5 / 10 / 50 / 150 / 500 | 5 / 10 / 20 / 50 / 100 | 5 / 15 / 60 / 180 / 500 |
| Peu commune | ×1,25 | 7 / 13 / 63 / 188 / 625 | 7 / 13 / 25 / 63 / 125 | 7 / 19 / 75 / 225 / 625 |
| Rare | ×1,5 | 8 / 15 / 75 / 225 / 750 | 8 / 15 / 30 / 75 / 150 | 8 / 23 / 90 / 270 / 750 |
| Épique | ×2 | 10 / 20 / 100 / 300 / 1 000 | 10 / 20 / 40 / 100 / 200 | 10 / 30 / 120 / 360 / 1 000 |
| Légendaire | ×3 | 15 / 30 / 150 / 450 / 1 500 | 15 / 30 / 60 / 150 / 300 | 15 / 45 / 180 / 540 / 1 500 |

La façon de gagner des points ne change pas selon la rareté.

- **Artiste** : 1 pt par écoute valide d'un de ses morceaux, featurings compris (tous les artistes crédités sur le morceau).
- **Morceau** : 1 pt par écoute dépassant 50 % de sa durée.
- **Album** : 1 pt par morceau distinct écouté, +10 pts pour l'album écouté en entier dans une session (bonus pas encore codé : la notion de session d'écoute reste à définir, section 11).
- **Label, genre, producteur** : 1 pt par écoute d'un artiste ou morceau rattaché.
- **Salle, festival** : 1 pt par écoute d'un artiste qui s'y est produit.
- **Moments historiques, objets cultes** : pas de maîtrise par l'écoute ; ils montent via les sets et les missions.
- **Pré-maîtrise** : l'écoute d'une entité dont le joueur n'a pas la carte est stockée, puis appliquée à l'obtention, plafonnée à Or (le seuil Or de la rareté de la carte). C'est la date de l'écoute qui compte : une écoute faite avant l'obtention reste de la pré-maîtrise, même si elle est importée après. Les points gagnés après l'obtention s'ajoutent sans plafond.
- **Écran Collection** : l'écran d'accueil. De haut en bas : la section « Boosters », puis deux sections repliables, avec leur nombre de cartes : « Ma collection », ouverte, et « À obtenir », fermée ; tout en bas, la section « Aides ». Une carte « à obtenir » est une carte que le joueur n'a pas, mais sur laquelle il a déjà des points de pré-maîtrise ; sans aucun point, elle n'apparaît pas. Dès qu'il l'obtient, elle passe dans « Ma collection » avec sa pré-maîtrise appliquée. Sous la dernière section, « À découvrir : N » donne le nombre de cartes du catalogue entier.
  - **Section Boosters** : choix du booster horaire (section 4.1), ouverture, retournement des cartes, avance rapide, XP et Vinyles gagnés. Titre « Boosters (N) », N étant le nombre de boosters à ouvrir (1 tant que le booster horaire n'est pas ouvert, puisqu'un seul des deux s'ouvre). Ouverte s'il y a un booster à ouvrir ou des cartes à retourner, fermée pendant l'attente du suivant (compte à rebours à l'intérieur). Le joueur peut la replier ou la déplier ; elle reprend son état par défaut quand son état change.
  - **Filtres** : trois lignes de boutons-icônes en haut de « Ma collection », chacune tenant sur la largeur d'un téléphone : « Type » (∞ Tous, puis l'icône Artiste, Album, Morceau) ; « Rareté » (∞ Toutes, puis C, U, R, E, L, chaque lettre dans la couleur de sa rareté) ; « Palier » (∞ Tous, puis une pastille de la couleur de chaque palier, de Vierge à Holo). Sur une ligne, un seul choix à la fois (« Tous » par défaut), signalé par un contour épais ; chaque bouton est nommé au survol et pour les lecteurs d'écran. Les lignes se combinent (Albums + Épique + Or : les albums épiques au palier Or). Type et Rareté s'appliquent aussi à « À obtenir », dont le titre rappelle ces deux filtres (« À obtenir · Albums, Épique (2) ») ; le Palier non, ces cartes n'en ayant pas encore. Le palier d'une carte possédée sans aucun point est Vierge. Le choix est gardé pendant la visite, y compris en passant par l'écran Compte.
  - **Onglets de « Ma collection »** : sous les filtres, quatre boutons côte à côte (même sur téléphone), chacun avec son nombre de cartes possédées (filtres compris) : « Toutes » (par défaut) ; « Créations » : les cartes que le joueur a lui-même fait entrer dans le catalogue par ses écoutes (« Créé par », section 2.6) ; « Écoutes » : les cartes qu'il a écoutées, créations comprises (même périmètre que le booster « Mon catalogue », section 4.1) ; « Bac » : les cartes qu'il n'a jamais écoutées, venues de l'écoute des autres joueurs (le catalogue public, appelé à devenir « le Bac »). « Créations » est donc incluse dans « Écoutes », et « Écoutes » et « Bac » se partagent toute la collection. Les filtres Type et Rareté s'appliquent dans chaque onglet ; « Possédées : X / Y » compte les cartes de l'onglet dans tout le catalogue (Y) et celles que le joueur possède (X). Le choix est gardé pendant la visite, comme les filtres. « À obtenir » n'en dépend pas.
  - **Compteurs** : « Possédées : X / Y » sous les filtres, où X est le nombre de cartes du joueur et Y le nombre de cartes du catalogue qui passent les filtres. Avec un palier choisi, seules les cartes possédées en ont un : le compteur devient « Au palier Or : X sur N possédées » (N : possédées qui passent Type et Rareté). Les nombres des titres de sections et des onglets suivent aussi les filtres ; « À découvrir » non.
  - **Type de la carte** : son icône est dans une pastille ronde, teintée et cerclée de la couleur de rareté, et son nom (« Album ») est écrit sur une petite gommette blanche liserée de cette couleur, en bas de la carte, au-dessus de la jauge. Sur une carte « à obtenir », les deux restent visibles : type et rareté sont déjà dévoilés.
  - **Textes trop longs** : dans « Ma collection », le nom, l'album, l'artiste et les phares tiennent chacun sur une ligne. Un texte trop long pour sa ligne défile lentement (environ 30 px/s), avec une pause au début et à la fin ; un texte court ne bouge pas. Si le téléphone demande moins d'animations, il est seulement coupé par « … ». Une carte hors de l'écran arrête son défilement.
  - **Couleur du nom** : le nom d'une carte prend la couleur de son palier de maîtrise (Vierge : gris-blanc, gris en thème clair ; Bronze, Argent, Or, Platine ; Holo : dégradé irisé qui glisse lentement, immobile si le téléphone demande moins d'animations). Une carte pas encore obtenue a le même gris-blanc que Vierge. Il n'y a plus de médaille de palier sur la carte. Ces couleurs sont distinctes de celles des raretés (contour et icône) et lisibles en thème clair comme en thème sombre (palette `PALETTE_PALIERS` de `interface.py`).
  - **Jauge de maîtrise** : chaque carte porte une jauge par dixièmes, jamais vide dès le premier point, avec un texte au centre. La partie remplie et le texte prennent la couleur du palier visé : le palier suivant (Bronze pour une carte pas encore obtenue, Holo au dernier palier). Le texte est un pourcentage (1 % dès le premier point, 100 % seulement quand la jauge est pleine), jamais un nombre de points. Dans « Ma collection », c'est le chemin vers le palier suivant (100 % au dernier palier) ; dans « À obtenir », la part du plafond de pré-maîtrise (Or) déjà atteinte.
  - **Gommettes** : petits autocollants rétro, de travers, posés dans un coin à l'intérieur de la carte. « New » (orange, en haut à droite) : la carte vient d'entrer dans la collection avec le booster ouvert. « ×2 », « ×3 »… (sombre, en haut à droite, dans la collection) : le nombre d'exemplaires possédés, s'il y en a plusieurs. « 1er » (dorée, en haut à gauche) : le joueur est le premier de tous les joueurs à avoir tiré cette carte (section 2.6). Dans un booster, elle n'apparaît que dans celui de ce premier tirage : retirée plus tard, même par ce joueur, la carte ne la porte plus. Dans la collection, elle reste sur les cartes dont le joueur a été le premier tireur. Les gommettes des deux coins peuvent se cumuler ; une bande leur est réservée en haut de la carte, pour qu'elles ne recouvrent jamais l'icône ni le nom. Leur taille se règle à un seul endroit (`TAILLE_GOMMETTES`, `interface.py`).
  - **Dos des cartes** : avant d'être retournée, une carte montre un égaliseur sur fond nuit (sept barres en dégradé turquoise → bleu → violet, avec leur reflet, « ● REC » en haut et « MUSYTASTE » en bas), dessiné par l'app (`DOS_CARTE`, `composant_booster.py`). Ce dos est le même pour toutes les raretés : il ne trahit pas la carte. La carte des Vinyles gagnés garde son propre dos (icône des Vinyles). Les fissures et la lueur d'une carte qui résiste (section 4.5) s'affichent par-dessus.
  - **Ouverture d'un booster** : les cartes ont le même rendu que dans la collection (jauge de maîtrise comprise) et restent dans leur case, quelle que soit la longueur des noms, l'écran ou le moment du retournement ; un texte trop long est tronqué par « … ».
  - **Album et morceau phares** : sous le nom d'une carte artiste du joueur, l'album puis le morceau de cet artiste qui ont le plus de points de maîtrise dans sa collection. Seules comptent les cartes qu'il possède, avec au moins un point : la pré-maîtrise d'une carte non possédée ne compte pas, sinon son nom, masqué ailleurs, serait dévoilé. Un album compte pour chaque artiste crédité sur l'album ; un morceau pour chaque artiste crédité, featurings compris. À égalité de points : la carte la plus rare, puis l'ordre alphabétique. Sans album (ou morceau) avec des points, la ligne n'est pas affichée. Une ligne chacun, tronquée par « … ». Le calcul est fait une fois pour toute la grille (`collection.phares_des_artistes`).
  - **Masquage** : contour, couleur et nom de la rareté, et icône du type restent visibles ; le nom de la carte, de son album et de son artiste sont remplacés par « ??? », en blanc-gris (sans palier), sans album ni morceau phare. Fond rayé et cadenas. Au toucher, une fiche réduite donne la catégorie, la rareté et les points déjà gagnés, sans nom, liens ni provenance.
  - **Ordre** : points de pré-maîtrise décroissants, puis rareté décroissante. Jamais par nom : l'ordre dévoilerait une partie du nom caché.
  - **Cartes liées** : dans la fiche d'une carte, les cartes liées que le joueur n'a pas sont masquées de la même façon (avec ou sans points) et placées après les siennes.
  - **Aucune fuite** : le masquage est fait avant l'affichage ; ni le vrai nom ni l'identifiant de la source d'écoute n'est envoyé au navigateur (texte, info-bulle, attribut ou lien).
  - **Aides** : section repliable fermée, tout en bas : légende des raretés (pastille de couleur et nom : contour et icône de la carte), légende des paliers (chaque nom de palier écrit dans sa couleur, de Vierge à Holo : couleur du nom de la carte ; une carte pas encore obtenue est gris-blanc comme Vierge) avec la lecture de la jauge, « Touchez une carte pour voir… », et les paliers de maîtrise (Vierge à Holo) avec, pour chaque type de carte, les points à atteindre pour une carte Commune, le multiplicateur de chaque rareté, l'XP gagnée à chaque palier et la façon de gagner des points. Tous les chiffres sont lus dans les réglages.
  - **Visiteur sans compte** : un écran à part, sans bandeau ni navigation, avec le booster de démo (cartes fictives) et « Relier mon compte Spotify ». Les sections de la Collection apparaissent ensuite une à une (parcours d'arrivée, section 6.5).
  - **Récapitulatif d'absence** (`musytaste/recapitulatif.py`) : quand le joueur revient, une fenêtre « Pendant votre absence » résume ce qui s'est passé depuis sa dernière visite. Elle s'ouvre une fois l'import automatique tenté (chiffres complets), jamais pendant le parcours d'arrivée, et passe avant la fenêtre « Gain de niveau » (section 6.3), qui attend qu'elle soit fermée.
    - **Dernière visite** : le moment jusqu'où le joueur a vu son dernier récapitulatif (`joueurs.recap_vu_jusqu_au`). La période va de ce repère à l'instant du calcul (la « borne »), pris après l'import et l'XP. Au premier passage, le repère est seulement posé. Un import fait pendant la visite, déjà annoncé par un message bref, fait avancer le repère.
    - **Un seul onglet, rien de perdu** : l'onglet qui affiche le récapitulatif le réserve en base (fonction SQL `prendre_recapitulatif`) ; un autre onglet ou appareil ne le montre pas. Fermé, le repère passe à sa borne (`clore_recapitulatif`) : ce qui arrive après ira dans le suivant. Jamais fermé (onglet quitté), la réservation expire au bout de 10 min et il revient à la visite suivante, avec la même période.
    - **Écoutes** : c'est la date d'import qui compte, pas la date d'écoute (`ecoutes.importee_le`) : une écoute importée en retard compte dans la période où elle arrive. La maîtrise à la dernière visite est recalculée avec les écoutes importées et les cartes obtenues jusqu'au repère.
    - **Cartes créées** par ses écoutes pendant la période : celles qu'il possède ont le rendu de « Ma collection », avec la gommette « New ». Les autres restent masquées (règle du masquage) et sont résumées : une carte masquée par type et rareté, avec une gommette « ×N » en haut à gauche (« 3 morceaux communs » : une carte morceau commune masquée « ×3 »).
    - **Cartes qui ont progressé** : cartes possédées à la dernière visite et au retour, dont les points ont augmenté. Sous chacune, la progression gagnée sur la jauge : différence entre le pourcentage affiché aujourd'hui et à la dernière visite (« +12 % », au moins 1 % dès qu'un point est gagné). Palier changé : le nouveau palier, dans sa couleur (« ⬆ Argent », « ⬆ Or · +2 paliers »), sans pourcentage, la jauge repartant d'un autre seuil. Dernier palier déjà atteint : « ✓ Holo ». Une carte obtenue pendant l'absence n'y est pas. Les cartes « à obtenir » qui progressent sont seulement comptées (« 🔒 4 cartes à obtenir progressent »), sans rien en dévoiler.
    - **Ordre et limite** : changement de palier d'abord, puis rareté, puis plus forte progression ; jamais par nom. Au plus `RECAP_CARTES_MAX` (8, `interface.py`) cartes par section, deux lignes sur téléphone ; le reste est compté, avec un bouton « Voir toutes mes créations » ou « Voir toutes mes écoutes » vers l'onglet de « Ma collection ».
    - **XP** : l'XP de la période liée à ces cartes (paliers de maîtrise, nouvelles cartes), avec sa répartition. L'XP d'un booster ouvert sur un autre appareil n'en fait pas partie.
    - **Ce qui vous attend** : boosters horaires prêts et réserve, temps avant la prochaine recharge, boosters offerts, boosters d'écoute prêts (et réserve) avec ceux gagnés pendant l'absence (« 🎵 2 boosters d'écoute gagnés pendant votre absence »), et un bouton « Ouvrir mes boosters » vers la section Boosters.
    - **Quand l'ouvrir** : fenêtre complète s'il s'est passé quelque chose (écoute importée, carte créée ou qui progresse, XP). Sinon, fenêtre réduite si l'import est suspendu, à relier ou impossible (le message seul, et seulement si l'absence a duré au moins l'intervalle entre deux imports : un rechargement ne le répète pas), ou si un booster horaire est devenu prêt ou un booster d'écoute a été gagné pendant l'absence. Sinon, après une absence d'au moins `catalogue.recapitulatif_absence_minutes` (15 min), fenêtre du retour : « 🎧 Rien de nouveau depuis votre dernière visite », une invitation à écouter de la musique, puis « Ce qui vous attend » : le joueur retrouve à chaque visite où il en est. Sinon (simple rechargement), aucune fenêtre. Si l'import a échoué, la fenêtre complète le dit aussi.
    - **Onglet resté ouvert** (navigateur du téléphone) : revenir sur l'onglet ne relance pas l'app. La première action après au moins `recapitulatif_absence_minutes` sans rien faire compte comme une nouvelle visite : import des écoutes tout de suite, puis récapitulatif.
    - **Sur téléphone** : la grille reprend celle de « Ma collection » (4 colonnes) ; le contenu défile, les boutons restent visibles dessous.
    - **Outil d'aperçu** « Simuler une absence » (onglet Administrateur) : des écoutes fictives arrivent comme pendant une absence, puis le récapitulatif est recalculé comme à une nouvelle visite.
  - **Administrateur** : la section repliable « Toutes les cartes (administrateur) », fermée, montre tout le catalogue avec les noms. Elle est dans la section « Catalogue » de l'onglet Administrateur, pas dans la collection. La section repliable « Liste des joueurs », fermée, dans la section « Joueurs », y montre aussi le tableau des joueurs inscrits (pseudo, nom Spotify, niveau, cartes possédées, cartes créées, boosters ouverts tous types confondus, dernière connexion, date d'inscription ; la dernière connexion est la dernière ouverture de l'app ou connexion Spotify) permet d'offrir un booster à un joueur (section 4.1) et d'en supprimer un (section 7.3).
- **Calcul** : la maîtrise est recalculée à partir de l'historique d'écoute du joueur (section 2.6) et de la date d'obtention de chaque carte ; elle n'est pas stockée. Points par écoute : `maitrise.points` ; part du morceau à dépasser : `maitrise.morceau_part_ecoutee_min_pct`.
- **Pas encore appliqués** : plafond de maîtrise par carte et par jour, et limite de 3 écoutes d'un même morceau par heure (section 8)  ; bonus de maîtrise des doublons (section 4.2).

### 2.4 Attributs d'une carte

| Attribut | Rôle |
| --- | --- |
| Identifiant, catégorie, nom | Identité |
| Rareté | Fixe, règle la probabilité de tirage |
| Compteur de tirages | Global, tous joueurs ; baisse un peu le poids de la carte dans sa rareté (section 3) |
| Maîtrise (palier, points) | Propre au joueur, évolue avec l'écoute |
| Liens vers d'autres entités | Maîtrise croisée, sets, réserve Affinité |
| Données descriptives (année, pays, genre) | Affichage et filtres |
| Origine (booster, échange, fabrication, set) | Historique |
| Date d'obtention, numéro personnel | Attachement |
| Copies en stock (0 à 5) | Matière des échanges |
| Lien profond vers la source d'écoute | Écouter la carte en un tap |

### 2.5 Sets

| Type | Exemple | Taille | Création |
| --- | --- | --- | --- |
| Découverte | « Les bases du jazz » | 8–12 | Curés, débloqués tôt |
| Personnels | « Discographie de [artiste écouté] » | Variable | Générés automatiquement |
| Thématiques | « Labels de la soul » | 10–20 | Curés |
| Saisonniers | « Été 2027 » | 15 | Curés, durée limitée |
| Maîtrise | « 5 artistes en Or » | 5 | Objectif de maîtrise |

Avec un catalogue de plusieurs millions de cartes, la satisfaction vient des sets finis et atteignables, pas du catalogue complet.

### 2.6 Construction du catalogue et traçabilité

Le catalogue fictif de départ est abandonné. Le catalogue est vide au lancement et se construit avec les écoutes des joueurs.

- **Quand** : à la connexion Spotify, puis automatiquement à chaque ouverture de l'app, sur n'importe quelle page et sans action du joueur, au plus toutes les 15 min (`catalogue.import_intervalle_minutes`, modifiable par l'administrateur), l'app récupère ses écoutes récentes (50 au plus, `catalogue.ecoutes_importees_max`) et ne garde que les écoutes valides (30 s ou plus, section 8). L'import se fait après l'affichage de la page, qui ne l'attend pas ; un message discret annonce les écoutes importées. Le détail de l'accès Spotify (liaison unique, renouvellement, erreurs) est en section 7.2. Limite : si le joueur écoute plus de 50 morceaux entre deux imports, les plus anciens ne sont pas vus.
- **Suspension par le joueur** : dans la section « Plateforme » de l'écran Compte, l'interrupteur « Importer mes écoutes automatiquement » (activé par défaut) suspend l'import. Ses écoutes ne sont plus lues ; son compte Spotify reste relié, et l'import reprend dès qu'il réactive l'interrupteur. Le choix est gardé en base (`joueurs.import_auto`) et respecté par tout import, y compris un futur import planifié.
- **Création de cartes suspendue par l'administrateur** : un interrupteur de l'onglet Administrateur (réglage `catalogue.creation_cartes_active`, vrai par défaut) arrête la création de cartes à partir des écoutes. Pendant la suspension, aucun artiste, album ni morceau n'entre dans le catalogue ; les écoutes des morceaux déjà présents sont gardées dans l'historique et font toujours monter la maîtrise et la pré-maîtrise ; celles de morceaux nouveaux sont ignorées (rien n'est gardé pour plus tard). Chaque changement est enregistré dans l'historique des réglages (auteur et date). Les joueurs voient une ligne discrète dans « Plateforme ».
- **Cartes créées par jour** (statistique du joueur `cartes_creees_par_jour`, section 6.6 : 50 au niveau 1, 75 au niveau 10, 100 au niveau 25, 150 au niveau 40) : nombre maximum de cartes (artistes, albums, morceaux) qu'un joueur fait entrer dans le catalogue par jour de jeu. Les écoutes sont traitées une par une, en tout ou rien : une écoute dont les cartes nouvelles dépasseraient le plafond est ignorée en entier (ni catalogue, ni historique) ; une écoute qui ne crée rien de nouveau passe toujours. L'écoute ignorée sera reprise si Spotify la renvoie encore à un import suivant (le lendemain par exemple) ; sinon elle est perdue. Le message d'import le signale. L'interrupteur de l'administrateur reste prioritaire : création suspendue, aucune carte n'est créée, quel que soit le plafond.
- **Chance d'obtenir une carte à sa création** (statistique `chance_obtenir_creation_pct` : 5 % au niveau 1, 10 % au niveau 10, 15 % au niveau 25, 20 % au niveau 40) : quand une écoute du joueur fait entrer une carte dans le catalogue, il a cette chance de la recevoir aussitôt dans sa collection, hors de tout booster (tirage pour chaque carte créée par lui ; une carte créée au même moment par un autre joueur ne compte pas). Elle rapporte l'XP d'une nouvelle carte (section 6.1) ; elle n'est pas un doublon et ne donne pas de Vinyles. Le message d'import annonce les cartes obtenues.
- **Journal des cartes créées** : l'administrateur consulte les cartes créées (date, créateur, type, nom, rareté), la plus récente d'abord, filtrées par joueur, type, rareté et période, par pages, avec les totaux par joueur et un export CSV. Réservé à l'administrateur, vérifié par l'app et par la base.
- **Historique** : les écoutes valides sont aussi gardées dans l'historique du joueur, qui fait monter la maîtrise (section 2.3). Une écoute importée deux fois (même morceau, même fin d'écoute) ne compte qu'une fois.
- **Quoi** : pour chaque écoute, le morceau, son album et tous leurs artistes. Catégories concernées pour l'instant : Artiste, Album, Morceau.
- **Pas de doublon** : un élément est identifié par l'identifiant de sa source (ex. `spotify:track:…`). Un élément déjà présent n'est pas recréé, même s'il vient d'un autre joueur. L'ISRC du morceau est gardé pour reconnaître plus tard un même morceau entre deux sources.
- **Relations** : un morceau appartient à un album ; un album et un morceau ont un ou plusieurs artistes, rangés dans l'ordre (le premier est l'artiste principal). Les featurings sont donc reliés à l'artiste invité, ce qui servira à la maîtrise Artiste (section 2.3) et à la réserve Affinité.
- **Rareté** : tirée au hasard à la création selon les poids de `catalogue.rarete_creation`, puis enregistrée et fixe. Un élément déjà présent garde la rareté tirée à son entrée, quel que soit le joueur qui l'importe ensuite.
- **Compteur de tirages** : nombre de fois où la carte a été tirée dans un booster, tous joueurs confondus (+2 si elle sort deux fois dans le même booster). Il est augmenté par la base elle-même, donc juste même si deux joueurs ouvrent un booster au même moment. Le booster de démonstration ne compte pas.
- **Créé par** : le joueur qui a fait entrer l'élément dans le catalogue, et la date. Si son compte est supprimé, la carte affiche « joueur supprimé » (section 7.3). Sert à la traçabilité et à l'onglet « Créations » de « Ma collection » (section 2.3) ; le booster « Mon catalogue » ne s'en sert pas (il prend les cartes que le joueur a écoutées, section 3).
- **Premier tirage** : le premier joueur qui l'a tiré dans un booster, et la date. Vide tant que personne ne l'a tiré, puis figé (même si ce joueur supprime son compte : la carte affiche alors « joueur supprimé », et personne ne peut la marquer à sa place). L'app le signale par une gommette dorée « 1er », de travers dans le coin haut gauche de la carte (« 1er tirage du jeu » au survol) : dans le booster de ce premier tirage seulement, puis dans la collection du joueur qui l'a tirée en premier. Le booster de démonstration sans compte ne compte pas.

## 3. Tirage lié à l'écoute

Pour chaque carte : on tire la rareté, puis la réserve, puis la carte.

**Périmètre du booster.** Chaque booster tire dans un périmètre ; les réserves ci-dessous le **filtrent**, elles ne le remplacent pas.

| Booster | Périmètre |
| --- | --- |
| « Mon catalogue » | Cartes que le joueur a écoutées : pour chaque écoute valide de son historique, le morceau, son album et tous ses artistes (featurings compris), quelle que soit la part du morceau écoutée |
| « Catalogue commun », écoute | Tout le catalogue tirable (le « catalogue public » : aucune carte n'est privée), y compris les cartes déjà écoutées par le joueur |

Une réserve se calcule à l'intérieur du périmètre : pour « Mon catalogue », Écoute ami devient « mes cartes écoutées aussi par mes amis », Découverte devient « tout le périmètre ». Seule la réserve Ton écoute est branchée, pour le booster d'écoute : chaque carte y est tirée avec sa part (45 %), sinon dans tout le périmètre (repli des réserves pas encore codées : Écoute ami sans ami → Affinité → Découverte). Pour les boosters horaires, la carte est tirée dans tout le périmètre, avec l'usure.

| Réserve | Contenu | Part |
| --- | --- | --- |
| Ton écoute | Booster horaire : 7 derniers jours (pas encore branché). Booster d'écoute : les écoutes de la tranche qui l'a donné (section 4.1) : leurs morceaux, albums et artistes | 45 % |
| Affinité | Entités liées à ton écoute (genre, label, producteur, artistes proches) | 25 % |
| Écoute ami | Entités écoutées par tes amis ces 7 derniers jours | 18 % |
| Découverte | Tout le catalogue tirable | 12 % |

Parts identiques pour les deux boosters. La part Écoute ami reste toujours supérieure à la part Découverte.

- **Repli** : réserve sans carte de la rareté tirée → Affinité, puis Découverte. La rareté n'est jamais réduite.
- **Périmètre sans la rareté tirée** (`booster.reserve_de_repli`) : 1. le périmètre à la rareté tirée ; 2. tout le catalogue à cette rareté (« Mon catalogue » se replie sur le catalogue commun ; l'app signale « N cartes tirées hors de votre catalogue ») ; 3. tout le catalogue, à la rareté supérieure la plus proche qui a des cartes ; 4. dernier recours, seulement si le catalogue n'a ni cette rareté ni mieux : n'importe quelle carte. La rareté n'est donc jamais réduite tant que le catalogue en a de quoi, et l'app ne plante jamais. Les garanties de rareté (section 4.1) restent tenues.
- **Doublons dans un booster** : permis (une carte peut sortir deux fois), même dans un petit périmètre.
- **Catalogue vide** : pas de booster, le booster horaire reste disponible et l'app explique que le catalogue se construit avec les écoutes.
- **Usure** : à l'intérieur de sa rareté, une carte souvent tirée (tous joueurs confondus) devient moins probable. Son poids vaut `plancher + (1 − plancher) × 0,5^(tirages ÷ demi_vie)` (`tirage.usure` : demi-vie 50 tirages, plancher 0,25). Une carte jamais tirée pèse 1 ; après 50 tirages 0,625 ; après 100, 0,44 ; après 200, 0,30 ; elle ne descend jamais sous 0,25. La rareté de la carte ne change pas, ni l'ordre du tirage : seule la carte choisie dans la réserve est concernée. Exemple : trois Communes tirées 0, 50 et 200 fois sortent dans 52 %, 32 % et 16 % des cas.
- **Combinaison des poids** : les règles se multiplient (usure × fraîcheur × liste de souhaits × tendance). Le plancher ne porte que sur l'usure : une carte usée et déjà possédée pèse 0,25 × 1/3 ≈ 0,08, jamais 0. Hors de Ton écoute du booster d'écoute (usure et fraîcheur), seule l'usure s'applique tant que les réserves ne sont pas branchées.
- **Fraîcheur** : carte déjà possédée → poids ÷3 dans Ton écoute (branché pour le booster d'écoute). Ton écoute sans carte de la rareté tirée : repli sur tout le périmètre, la rareté n'est jamais réduite.
- **Liste de souhaits** : dans Écoute ami, carte recherchée par un ami → poids ×3.
- **Tendance du groupe** : carte écoutée par plusieurs amis → poids ×2.
- **Sans ami** : les 18 % passent à Affinité ; l'app propose d'ajouter des amis.
- **Nouveau joueur** : Ton écoute = genres choisis à l'inscription, ou historique importé.
- **Mention « Vue chez [ami] »** sur les cartes de la réserve Écoute ami.

## 4. Boosters et doublons

### 4.1 Boosters horaires et garanties de rareté

À chaque créneau de recharge (24 h au niveau 1, section 6.6), le joueur choisit **un** booster horaire parmi deux. Ils remplacent l'ancien booster unique de 6 cartes.

| Booster horaire | Cartes | Périmètre (section 3) | Disponible |
| --- | --- | --- | --- |
| « Mon catalogue » | 5 au niveau 1, 7 au niveau 25 (section 6.6) | Cartes que le joueur a écoutées | Dès 5 cartes écoutées (`boosters.mon_catalogue.cartes_min`) ; en dessous, grisé avec « N / 5 cartes écoutées » |
| « Catalogue commun » | 8 au niveau 1, 10 au niveau 25 (section 6.6) | Tout le catalogue | Toujours (sauf catalogue vide) |

- **Un seul par créneau de recharge** : une fois l'un ouvert, l'autre n'est plus proposé jusqu'au créneau suivant (créneaux alignés sur minuit, heure de Paris, fuseau réglable dans `config/reglages.json` ; voir « Recharge et réserve » plus bas). La règle est tenue par la base, pas seulement par l'écran : les deux boosters horaires portent la même clé de créneau (`quotidien:<jour>`, voir « Clé en base »), unique par joueur. Deux ouvertures simultanées (deux onglets, un par booster) n'en enregistrent qu'une. Un ancien booster unique ouvert le jour du déploiement compte comme le choix de ce jour.
- **Ce qui ne change pas** : XP du booster horaire (une fois par jour, section 6.1), Vinyles (doublons et bonus, section 4.3, mêmes chances pour les deux), compteur de tirages, premier tirage, pitié.
- **Booster offert par l'administrateur** : depuis « Offrir un booster à tous » (section « Joueurs » de l'onglet Administrateur), l'administrateur offre d'un clic (après confirmation) un booster horaire de plus à chaque joueur inscrit à ce moment ; un joueur inscrit plus tard n'en reçoit pas. Le joueur l'ouvre quand il veut, après son booster horaire, en choisissant lui aussi « Mon catalogue » (même minimum de cartes écoutées) ou « Catalogue commun ». Il ne consomme pas le booster horaire et ne change pas son compte à rebours ; il ne se perd pas au changement de jour ; il s'ouvre une seule fois (clé `offert:<id>`, unique par joueur en base). Il ne donne pas l'XP du booster horaire (les cartes donnent la leur) ; Vinyles, compteur de tirages, premier tirage et pitié s'appliquent normalement. Plusieurs dons s'additionnent. L'administrateur peut aussi offrir un booster à un seul joueur, depuis la section « Joueurs » de l'onglet Administrateur (choix du joueur, puis « Offrir un booster ») : même booster, mêmes règles. L'écran garde l'historique des dons (date, joueurs servis, boosters déjà ouverts). Seul l'administrateur peut offrir : l'app le vérifie, la base aussi (table `administrateur`).
- **Booster de démo** du visiteur : 6 cartes avec les garanties ci-dessous (`boosters.demo`), cartes fictives, inchangé.

| Emplacement | « Mon catalogue » | « Catalogue commun » | Booster d'écoute |
| --- | --- | --- | --- |
| Taux standard | Toutes sauf les 2 dernières (cartes 1–3 au niveau 1) | Toutes sauf les 2 dernières (cartes 1–6 au niveau 1) | Toutes sauf la dernière (carte 1 au niveau 1) |
| Peu commune ou mieux : PC 78 %, R 16 %, É 5 %, L 1 % | Avant-dernière | Avant-dernière | Dernière |
| Rare ou mieux : R 80 %, É 17 %, L 3 % | Dernière | Dernière | — |

- **Composition** : un booster de N cartes (statistique du joueur `cartes_par_booster`, section 6.6) a N − (nombre de garanties) cartes au taux standard, puis ses garanties de rareté (`boosters.<type>.garanties`), dans l'ordre, en dernier. Une carte gagnée avec le niveau est donc une carte de plus au taux standard ; les garanties ne changent pas. La pitié s'applique à chaque carte comme avant, et le nombre de taps (section 4.5) est tiré pour chaque carte tirée. Le booster de démo garde un nombre fixe (`boosters.demo.cartes`, 6).
- **Niveau pris en compte** : celui du joueur au moment de l'ouverture, relu en base (un booster offert suit aussi le niveau du joueur). Un booster déjà ouvert garde ses cartes.
- **Recharge et réserve des boosters horaires** (statistiques `recharge.boosters_du_jour` et `reserve.boosters_du_jour`, communes aux deux boosters) : la journée du fuseau du jeu est découpée en créneaux de `recharge` heures (un diviseur de 24, alignés sur minuit ; 24 h à tous les niveaux aujourd'hui). Un booster horaire par créneau, au choix entre les deux. Le joueur peut ouvrir l'un des `reserve` derniers créneaux qu'il n'a pas encore ouverts, le plus ancien d'abord : avec une réserve de 2 (niveau 10), un jour sans ouvrir n'est pas perdu. Le titre de la section affiche le nombre à ouvrir, « Boosters (2) » ; le compte à rebours mène au début du créneau suivant. L'XP du booster horaire reste donnée une fois par jour.
- **Clé en base** : « quotidien:<jour> » pour le créneau de minuit (la clé d'avant, inchangée), « quotidien:<jour>T<heure> » pour les suivants. Aucun changement de schéma.
- **Au déploiement** : un joueur de niveau 10 ou plus voit aussitôt 2 boosters à ouvrir s'il n'a pas ouvert celui d'hier (rattrapage ponctuel, accepté).

| Probabilité au niveau 1 (simulation de 100 000 boosters, sans pitié) | « Mon catalogue » | « Catalogue commun » | Booster d'écoute |
| --- | --- | --- | --- |
| Au moins 1 Épique ou mieux | ~34 % | ~41 % | ~9,8 % |
| Au moins 1 Légendaire | ~5,4 % (1 tous les 18 jours) | ~6,9 % (1 tous les 14 jours) | ~1,5 % |
| Par carte : C / PC / R / É / L | 37 / 31 / 25 / 6,5 / 1,1 % | 46 / 28 / 19 / 5,3 / 0,9 % | 31 / 51,5 / 12,5 / 4,3 / 0,8 % |

« Mon catalogue » donne moins de cartes mais des cartes que le joueur connaît (leur pré-maîtrise s'applique à l'obtention, section 2.3) ; le catalogue commun en donne plus et fait découvrir l'écoute des autres.

- **Filet de sécurité** : après 25 boosters horaires sans légendaire, le suivant en contient une (pas encore codé).
- **Pitié** (effet léger) : chaque booster d'affilée sans carte Épique ou mieux ajoute 0,5 point aux chances d'Épique et de Légendaire au booster suivant, plafonné à +2 points (`tirage.pitie`). Dès qu'il obtient une Épique ou mieux, le joueur revient aux taux normaux. Le compteur porte sur tous les boosters du joueur et se recalcule à partir des boosters enregistrés.
  - Le bonus est pris aux raretés inférieures à Épique et réparti entre Épique et Légendaire, chaque groupe au prorata de ses taux. Exemple avec +1,5 point sur une carte standard : Commune 62 → 61,0, Peu commune 25 → 24,6, Rare 9 → 8,9, Épique 3,5 → 4,8, Légendaire 0,5 → 0,7.
  - La pitié ne crée aucune nouvelle garantie : un emplacement ne reçoit jamais une rareté qu'il n'avait pas (l'avant-dernière carte reste Peu commune ou mieux, la dernière Rare ou mieux). Elle vise Épique et non Rare, car la dernière carte garantit déjà une Rare chaque jour : une pitié sur Rare n'aurait aucun effet sur les boosters horaires.
  - Effet mesuré sur 100 000 boosters : au moins une Épique ou mieux de 33,6 % à 36,1 % (« Mon catalogue ») et de 41,0 % à 43,6 % (« Catalogue commun ») ; par carte, chaque rareté bouge de moins d'un point.
- **Booster d'écoute** (`musytaste/booster_ecoute.py`) : 1 par tranche de 120 min d'écoute valide cumulée au niveau 1 (statistique `recharge.ecoute` : 100 min au niveau 15, 90 au niveau 35). Il s'ajoute aux boosters horaires : il ne compte pas dans le choix entre « Mon catalogue » et « Catalogue commun », ni dans leur créneau. Débloqué au niveau 2, comme les boosters horaires (`booster_ecoute`, section 6.3) ; avant, les minutes ne comptent pas.
  - **Écoutes qui comptent** : seulement les écoutes valides (section 8 : 30 s ou plus), au plus 3 écoutes d'un même morceau sur l'heure glissante qui précède (les écoutes déjà dans l'historique comptent dans les 3), et seulement si leur source compte (`anti_triche.confiance.<c>.compte_pour_booster_ecoute` : non pour l'export RGPD). Une écoute importée deux fois ne compte qu'une fois : seules les écoutes nouvelles dans l'historique sont comptées.
  - **Durée d'une écoute** : la durée écoutée de la source. Spotify ne la donne pas : elle est estimée (au plus l'écart avec l'écoute précédente, au plus la longueur du morceau, section 7.2). Limites : une pause en plein morceau compte jusqu'à la longueur du morceau ; l'écoute la plus ancienne de chaque import n'est pas comptée ; au-delà des 50 dernières écoutes entre deux visites, les minutes sont perdues (pas d'import planifié).
  - **Tranches et report** : les minutes s'additionnent ; chaque tranche complète donne un booster, le reste est reporté sur la suivante (150 min au niveau 1 : 1 booster et 30 min acquises). La tranche garde le début de sa première écoute et la fin de celle qui l'a complétée : c'est la réserve Ton écoute du booster (section 3).
  - **Plafond par jour** (statistique `boosters_par_jour.ecoute` : 3 au niveau 1, 4 au niveau 15, 5 au niveau 35, par jour de jeu de la fin de la tranche) et **réserve** (statistique `reserve.ecoute` : 2 boosters gagnés et pas ouverts au niveau 1, 3 au niveau 20, 4 au niveau 40) : quand l'un est atteint, les minutes remplissent la jauge jusqu'à une tranche complète (« 120 / 120 min »), puis sont perdues. Le booster est donné à la première écoute comptée après la fin du blocage (minuit, ou un booster ouvert). Il faut ouvrir l'app pour les réclamer.
  - **Calcul** : côté logique, à l'import, dans la même opération que l'enregistrement des écoutes (fonction SQL `enregistrer_ecoutes_et_boosters`, colonnes `joueurs.ecoute_*`, table `boosters_ecoute`). Deux imports au même moment ne comptent pas deux fois les mêmes minutes : le second refait son calcul.
  - **Contenu** : 2 cartes au niveau 1 (statistique `cartes_par_booster.ecoute`, 3 au niveau 25), dont la dernière Peu commune ou mieux (tableau ci-dessus). Comme les boosters horaires : pitié, compteur de tirages, premier tirage, cartes qui résistent, XP carte par carte, Vinyles (doublons et bonus, section 4.3). Ouvert dans l'ordre où ils ont été gagnés, clé `ecoute:<numéro>` (unique par joueur en base). XP du booster : 20, pour les 3 premiers gagnés le même jour (section 6.1).
  - **À l'écran** : la section « Boosters » a deux onglets, « Horaires » (les deux boosters horaires et les boosters offerts, inchangés) et « Écoute », chacun avec son nombre de boosters à ouvrir dans son titre (« Écoute (2) »). L'onglet ouvert d'abord est celui qui a un booster à ouvrir (« Horaires » si les deux en ont), puis le dernier choisi pendant la visite. Onglet « Écoute » : boosters prêts et réserve (« 2 / 2 »), le paquet à déchirer (même animation que les autres), puis une jauge vers le prochain (« 85 / 120 min »), avec « Réserve pleine » ou « Plafond du jour atteint » quand les minutes ne comptent plus.
  - **Outil d'aperçu** « 🛠️ Simuler des minutes d'écoute » (onglet Administrateur, `MODE_APERCU`) : des écoutes fictives valides, à la suite, finissant maintenant, pour le nombre de minutes choisi (120 par défaut).
  - **Au déploiement** : les écoutes déjà importées ne comptent pas ; chaque joueur part de 0 min.

### 4.2 Doublons

Un doublon tiré dans un booster donne :
1. des Vinyles selon la rareté (C 5, PC 15, R 50, É 200, L 800) ;
2. +10 % du seuil de maîtrise suivant, hors plafond quotidien d'écoute ;
3. la copie, gardée en stock pour les échanges.

- **Doublon** : carte déjà possédée au moment où elle est ajoutée. Une carte sortie deux fois dans le même booster rapporte donc ses Vinyles une fois.
- **Stock** : 5 copies max par carte ; au-delà, seuls les Vinyles sont donnés.
- **Carte reçue par échange** : ni Vinyles ni bonus de maîtrise.
- **Économie** : suivre Vinyles gagnés et dépensés ; relever les coûts de fabrication si besoin.
- Codé : Vinyles et copies en stock. Pas encore codé : le bonus de maîtrise (+10 % du seuil suivant).

### 4.3 Bonus de Vinyles

En plus de ses cartes, un booster contient une petite récompense directe en Vinyles. Elle ne remplace aucune carte et ne change pas le tirage des cartes (`vinyles.bonus_booster`).

**Un booster rapporte toujours des Vinyles** : quand le tirage ne donne pas de bonus, le booster reçoit le minimum, 1 Vinyle (`vinyles.bonus_booster.<type>.minimum`, au moins 1, réglable par l'administrateur). Un booster sans doublon (toutes ses cartes sont nouvelles) n'affiche donc jamais « 0 ».

| Booster | Probabilité | Montants (poids) | Sinon (minimum) | Moyenne par booster |
| --- | --- | --- | --- | --- |
| Horaire (« Mon catalogue » ou « Catalogue commun ») | 50 % | 10 (70 %), 25 (25 %), 100 (5 %) | 1 | ~9,6 |
| Écoute | 25 % | 5 (80 %), 15 (18 %), 50 (2 %) | 1 | ~2,7 |

- **Une seule fois** : les Vinyles sont calculés et enregistrés dans la même opération que l'ajout des cartes. Un booster relancé ou ouvert deux fois au même moment ne rapporte rien de plus.
- **Un seul booster à la fois** : tant qu'une ouverture est en cours pour un joueur, toute autre ouverture (quel que soit le booster) est refusée.
- **À l'écran** : une carte de plus, face cachée comme les autres et retournée de la même façon, montre les Vinyles gagnés et leur origine (doublon de telle carte, bonus). Le montant affiché est celui du journal des Vinyles. Le solde du bandeau est à jour dès l'ouverture. Une carte entrée dans la collection avec ce booster porte la gommette « New » : une carte homonyme d'une carte déjà possédée (le même titre en single et sur l'album, un album éponyme) n'est donc pas prise pour un doublon.

**Équilibrage mesuré** (simulation de `tests/test_vinyles.py`, catalogue de 3 000 cartes, moyenne de 30 parties ; le niveau de chaque jour vient de la simulation de progression, et les cartes par booster suivent les statistiques du joueur, section 6.6) :

| Profil | Vinyles/jour au jour 7 | Jour 30 | Jour 90 | 1re semaine | 5e semaine |
| --- | --- | --- | --- | --- | --- |
| Régulier (1 horaire + 4 h d'écoute, 2 boosters d'écoute) | ~24 | ~70 | ~157 | ~123 | ~443 |
| Gros auditeur (1 horaire + 6 h d'écoute, 3 à 4 boosters d'écoute) | ~24 | ~61 | ~265 | ~145 | ~467 |

| Jours pour réunir le coût d'une carte | Commune (40) | Peu commune (100) | Rare (400) | Épique (1 600) | Légendaire (6 400) |
| --- | --- | --- | --- | --- | --- |
| Régulier | 3 | 7 | 15 | 39 | 83 |
| Gros auditeur | 3 | 6 | 14 | 34 | 70 |
| Régulier, catalogue de 800 cartes | 3 | 4 | 10 | 22 | 49 |

Avec le booster d'écoute à 120 min (au lieu de 60), le joueur régulier tire 2 boosters d'écoute par jour au lieu de 4 : ~157 Vinyles par jour au jour 90 au lieu de ~270.

Les gains montent avec le temps, car un doublon demande une carte déjà possédée. Points à surveiller (section 11) : le gros auditeur gagne environ 1,4 fois plus que le joueur régulier ; un joueur régulier a environ 20 000 Vinyles de côté au jour 150 ; avec un petit catalogue, tout va presque deux fois plus vite.

### 4.4 Emballage et stickers

Chaque booster horaire a son emballage : couleur, logo et titre propres (« Mon catalogue » : dégradé rose-orangé, 🎧 ; « Catalogue commun » : dégradé violet-bleu, 🌍). Des stickers y sont collés, à l'effigie d'artistes, d'albums ou de morceaux **pris dans le périmètre du booster**.

| Booster | Stickers (`boosters.<type>.stickers`) | Choisis parmi | Pondérés par |
| --- | --- | --- | --- |
| « Mon catalogue » | 3 | Les cartes écoutées par le joueur | Son nombre d'écoutes (les plus écoutées reviennent plus souvent) |
| « Catalogue commun » | 4 | Tout le catalogue | 1 + compteur de tirages (les cartes « tendance ») |
| Démo | 4 | Le jeu fictif de démo | — |

- **Ils ne révèlent pas le tirage** : choisis avec leur propre hasard, sans lien avec celui des cartes. Graine fixe par joueur, jour et booster : les mêmes toute la journée, d'autres le lendemain.
- **Aucune fuite de nom** : une carte que le joueur a écoutée sans la posséder (dont les cartes « à obtenir ») donne un sticker masqué : « ??? », fond rayé, type et rareté visibles, comme dans la collection. Seules les cartes du joueur et celles qu'il n'a jamais écoutées (l'écoute des autres, sur le catalogue commun) montrent leur nom. Aucun identifiant de carte n'est envoyé au navigateur.
- **Dessin** : généré par l'app, jamais d'image prise sur le web ni de pochette. Une forme par type (rond pour un artiste, carré pour un album, étiquette pour un morceau), l'icône du type, le nom (coupé s'il est long), l'anneau à la couleur de la rareté, un liseré blanc d'autocollant et une légère inclinaison (12° au plus).
- **Moins de cartes que de stickers** : moins de stickers, voire aucun.
- **Sur téléphone** : les deux paquets côte à côte, chacun avec son nombre de cartes en dessous. Toucher un paquet le choisit et l'affiche en grand, prêt à être déchiré (même animation qu'avant) ; « ← Changer de booster » revient au choix tant qu'il n'est pas ouvert. Une fois ouvert, le paquet grisé rappelle « Booster horaire : … » et le compte à rebours jusqu'au suivant.

### 4.5 Cartes qui résistent

À l'ouverture d'un booster, une carte face cachée peut **résister** : selon sa rareté, il faut parfois la toucher plusieurs fois avant qu'elle se retourne. Seul le suspense change : les cartes tirées, leur rareté, l'XP et les Vinyles sont les mêmes.

- **Table** (`ouverture.taps_pour_retourner`) : une ligne par rareté, une colonne par tap. La case « tap n » donne la chance que la carte se retourne à ce tap si elle a résisté avant. Toutes les raretés ont le même nombre de colonnes et **la dernière vaut 100 %** : la carte finit toujours par se retourner. Des 0 % en tête imposent un minimum de taps.

| Rareté | Tap 1 | Tap 2 | Tap 3 | Tap 4 | Taps : minimum / moyenne / maximum |
| --- | --- | --- | --- | --- | --- |
| Commune | 90 % | 100 % | 100 % | 100 % | 1 / 1,1 / 2 |
| Peu commune | 70 % | 100 % | 100 % | 100 % | 1 / 1,3 / 2 |
| Rare | 40 % | 70 % | 100 % | 100 % | 1 / 1,8 / 3 |
| Épique | 0 % | 50 % | 80 % | 100 % | 2 / 2,6 / 4 |
| Légendaire | 0 % | 0 % | 50 % | 100 % | 3 / 3,5 / 4 |

Une Commune résiste une fois sur dix : une carte qui résiste n'est donc pas forcément une bonne carte. Une Épique ou une Légendaire résiste toujours. Simulation de 100 000 cartes par rareté (`tests/test_resistance.py`) : la répartition suit la table à moins d'un point près.

- **Tirage** : le nombre de taps de chaque carte est tiré à l'ouverture, côté logique (`musytaste/resistance.py`), après tous les autres tirages, et enregistré avec le booster (colonne `boosters.taps`, dans la même opération que les cartes, l'XP et les Vinyles). Recharger la page ou changer d'appareil ne le change pas, et rouvrir le même booster ne le relance pas. Un booster ouvert avant cette règle n'a pas de taps enregistrés : 1 tap par carte.
- **À l'écran** : chaque tap qui ne retourne pas la carte la secoue (de plus en plus fort), ajoute une fissure sur son dos et, à partir du 2e tap raté, la fait luire, de plus en plus fort (la lueur pulse dès le 3e). La lueur est **la même pour toutes les raretés** (blanc doré) : elle ne trahit pas la rareté. Le tap qui retourne la carte garde le comportement habituel (retournement, « +N XP », Vinyles) ; une carte qui a résisté jette en plus un bref éclat de la couleur de sa rareté. Sans animations (réglage d'accessibilité du téléphone) : pas de secousse, fissures et lueur seulement.
- **Avance rapide** (« Tout révéler ») : ignore les taps et retourne toutes les cartes restantes d'un coup, comme avant. La base ne vérifie jamais les taps : ce n'est qu'un effet d'ouverture.
- **Taps déjà faits** : gardés par le navigateur tant que le booster est affiché (un réaffichage de la page ne les remet pas à zéro), pas en base : un rechargement ne réaffiche pas le booster, ses cartes non retournées donnent leur XP au chargement suivant (section 6.1).
- **Carte des Vinyles** : sans rareté, elle se retourne toujours en 1 tap.
- **Booster de démo** : même mécanique, sans rien en base.
- **Réglage en direct** : l'écran « Réglages du jeu », section « Ouverture des boosters », montre la table en tableau (raretés en lignes, taps en colonnes), avec « ＋ Tap » et « − Dernier tap » (1 à 8 colonnes) et, sous le tableau, le nombre de taps minimum, moyen et maximum de chaque rareté. Il refuse d'enregistrer une table où une chance sort de 0 à 100 %, où la dernière colonne d'une rareté ne vaut pas 100 %, où il manque une rareté ou dont les lignes n'ont pas la même longueur.

## 5. Communauté et échanges

| Règle | Détail | Raison |
| --- | --- | --- |
| Qui | Amis mutuels, amis depuis 48 h ou plus | Freine les faux comptes |
| Quelles cartes | Copies en stock seulement, jamais le dernier exemplaire | On ne perd jamais une carte ni sa maîtrise |
| Format | 1 contre 1, même rareté | Empêche de transférer de la valeur vers un compte principal |
| Fréquence | 3 échanges par jour au niveau 1, 4 au niveau 20, 5 au niveau 40 (statistique `echanges_par_jour`, section 6.6) | Un échange reste un événement |
| Légendaires | 1 échange par semaine | Protège leur valeur |
| Carte reçue neuve | Arrive en Vierge (ou plus haut avec sa pré-maîtrise, plafonnée à Or) | Cohérence avec la maîtrise |
| Carte reçue déjà possédée | Part en stock, sans Vinyles ni bonus | Anti-boucle |
| XP | +30 XP chacun, sur les 3 premiers échanges du jour | Récompense le geste social |
| Liste de souhaits | 10 cartes recherchées au niveau 1, jusqu'à 25 au niveau 40 (statistique `liste_souhaits_max`, section 6.6), visibles par les amis | Poids ×3 du tirage, notifications |
| Niveau 25 | Échanges plusieurs contre plusieurs, rareté ±1 compensée en Vinyles | Profondeur pour les vétérans |

Saisons de 10 semaines : classement entre amis (cartes nouvelles, maîtrise gagnée, échanges), sans remise à zéro de la collection.

## 6. Progression

### 6.1 Sources d'XP

| Action | XP | Dans le prototype |
| --- | --- | --- |
| Ouvrir le booster horaire (l'un des deux) | 50 | Branché : une fois par jour de jeu (le booster supplémentaire de l'aperçu n'en donne pas) |
| Ouvrir un booster d'écoute (les 3 premiers gagnés le même jour) | 20 | Branché : à l'ouverture, une fois par booster (clé `booster_ecoute:<numéro>`) |
| Nouvelle carte : C / PC / R / É / L | 5 / 10 / 25 / 60 / 150 | Branché : une fois par carte |
| Palier de maîtrise : Bronze / Argent / Or / Platine / Holo | 10 / 20 / 50 / 100 / 250 | Branché : une fois par palier et par carte ; une carte qui saute un palier (pré-maîtrise appliquée à l'obtention) rapporte aussi le palier sauté |
| Mission quotidienne (3 par jour) | 40 | En attente des missions |
| Échange (3 premiers du jour) | 30 | En attente des échanges |
| Set complété | 100 à 1 000 selon la taille | En attente des sets |
| Série de jours consécutifs | +10 % par jour, plafonné à +50 % | Reporté : reste à préciser sur quelle XP le bonus s'applique (section 11) |
| Fermer la fenêtre « Comment lire une carte » (parcours d'arrivée) | 10 (`progression.xp.tutoriel`) | Branché : une seule fois par joueur (clé `tutoriel:carte_expliquee`) ; fait passer au niveau qui débloque les boosters horaires |

Joueur régulier : ~380 XP par jour. Joueur léger : ~180 XP par jour.

- **Pas de double gain** : chaque gain a une clé unique par joueur (booster horaire, carte, palier de carte). Un gain déjà enregistré n'est jamais redonné, même si le calcul est relancé.
- **Rattrapage** : les joueurs qui avaient des cartes avant l'arrivée de l'XP reçoivent, à leur visite suivante, l'XP de leurs cartes et des paliers déjà atteints. Leurs cartes sont gardées. Les boosters ouverts avant ne sont pas comptés.
- **Moment du gain** : la maîtrise n'est pas stockée (section 2.3). L'XP des paliers est donc vérifiée à la connexion, après chaque import d'écoutes et après chaque booster. L'XP gagnée grâce aux écoutes importées depuis la dernière visite est résumée dans le récapitulatif d'absence (section 2.3).
- **XP du booster horaire** : créditée à l'ouverture.
- **XP des cartes d'un booster** (nouvelle carte et paliers atteints à l'obtention, pré-maîtrise comprise) : calculée à l'ouverture et mise de côté dans la même opération (table `xp_reservee`), puis créditée carte par carte quand le joueur la retourne. « Tout révéler » crédite tout d'un coup. L'interface n'envoie que les positions retournées : les montants sont toujours relus en base. Une carte présente deux fois dans le booster ne rapporte qu'à sa première position.
- **Rien ne se perd** : l'XP encore de côté (cartes pas retournées, page fermée) est créditée automatiquement au chargement suivant, quand le booster affiché est remplacé, ou à l'ouverture du booster suivant. Chaque montant n'est crédité qu'une fois (clé unique, section ci-dessus).
- **Journal** : chaque gain est enregistré en base (joueur, source, clé, montant, date) dans `gains_xp`. L'XP totale est gardée sur le joueur pour être lue d'un coup, et elle est toujours égale à la somme de son journal : seule la fonction SQL `gagner_xp` modifie les deux, dans une même transaction. Le joueur ne voit pas ce journal : l'administrateur le consulte, joueur par joueur, dans la section « Journal d'XP » de l'onglet Administrateur (choix du joueur, puis date, montant et source de chaque gain, du plus récent au plus ancien).

### 6.2 Courbe de niveaux

XP totale pour atteindre le niveau N = 6 × (N − 1)^2,6, arrondie à l'entier le plus proche (`progression.coefficient`, `progression.exposant`).

| Niveau | XP cumulée | XP vers le niveau suivant | Joueur régulier | Joueur léger |
| --- | --- | --- | --- | --- |
| 1 | 0 | 6 | Jour 1 | Jour 1 |
| 5 | 221 | 173 | Jour 1 | Jour 2 |
| 10 | 1 816 | 573 | Jour 5 | Jour 10 |
| 25 | 23 265 | 2 605 | ~2 mois | ~4 mois |
| 50 | 148 820 | — (niveau maximum) | ~13 mois | ~2 ans et plus |

- **Valeurs corrigées** (2026-12-09) : la version précédente du tableau donnait 572, 23 263, 2 610 et 148 860, qui ne correspondaient pas exactement à la formule. La formule fait foi.
- **Niveau maximum** (50, `progression.niveau_max`) : l'XP continue de s'accumuler, la barre reste pleine et le bandeau affiche « MAX ».
- **Simulation** (`tests/test_progression.py`) : tirages réels dans un catalogue fictif de 3 000 cartes. Chaque profil écoute un nombre fixe de minutes par jour (`minutes_ecoute_par_jour`) ; ses boosters d'écoute en découlent (une tranche de `recharge.ecoute` minutes par booster, au plus `boosters_par_jour.ecoute`). Les sources pas encore codées (missions, échanges) sont modélisées avec leurs montants ; les sets et la série de jours ne le sont pas. Hypothèses dans `progression.simulation`. Les statistiques du joueur (section 6.6) suivent son niveau : cartes par booster, boosters d'écoute pour un même temps d'écoute, échanges par jour une fois débloqués.

| Profil | XP par jour (moyenne) | Niveau 5 | Niveau 10 | Niveau 25 | Niveau 50 |
| --- | --- | --- | --- | --- | --- |
| Régulier : booster horaire, 4 h d'écoute (2 boosters d'écoute), 2 missions, 2 échanges | ~340 | Jour 1 | Jour 5 | Jour 58 (~2 mois) | Jour 436 (~14 mois) |
| Gros auditeur : 6 h d'écoute (3 boosters d'écoute au niveau 1, 4 au niveau 35), toutes les missions et tous les échanges | ~475 | Jour 1 | Jour 4 | Jour 44 | Jour 312 (~10 mois) |
| Léger : booster horaire, 2 h d'écoute (1 booster d'écoute), 1 mission | ~170 | Jour 1 | Jour 7 | Jour 93 (~3 mois) | Jour 883 (~2,4 ans) |

Avec le booster d'écoute à 120 min (au lieu de 60), le joueur régulier gagne 2 boosters d'écoute par jour au lieu de 4 : il atteint le niveau 50 au jour 436 au lieu de 372, toujours dans la cible du tableau ci-dessus (13 mois environ).

Le gros auditeur n'atteint le niveau 50 qu'environ 1,4 fois plus vite que le joueur régulier : seuls 3 boosters d'écoute par jour rapportent de l'XP (`progression.xp.booster_ecoute_max_par_jour`), et son avance vient surtout des missions et des échanges, pas du temps d'écoute.

### 6.4 Pseudo et affichage du niveau

- **Pseudo** : choisi par le joueur, unique sans tenir compte des majuscules, de 3 à 20 caractères : lettres (accents compris), chiffres et `_ - .` (`joueurs.pseudo`). Les espaces au début et à la fin sont retirés.
- **Pseudo par défaut** : un joueur sans pseudo (nouveau, ou inscrit avant les pseudos) reçoit son nom sur la plateforme d'écoute liée (Spotify pour l'instant), sans les caractères refusés (une espace devient « _ ») et rendu unique par un numéro (« Camille2 »). Sans nom utilisable : « Joueur » (`joueurs.pseudo.par_defaut`). Rien à saisir avant de jouer ; modifiable ensuite dans l'écran Compte (bouton « Modifier son pseudo », à droite du champ).
- **Bandeau** : en haut de tous les écrans, au-dessus de la navigation, sur deux lignes.
  - Ligne 1 : à gauche, pseudo et « Niv. N » ; à droite, le nombre de Vinyles et le nombre de cartes différentes, avec leurs icônes. Toujours sur une seule ligne, même sur téléphone (nombres abrégés : « 12,3 k »).
  - Ligne 2 : barre vers le niveau suivant (XP du niveau / XP requise, « MAX » au niveau maximum). Le curseur est une note de musique posée sur une onde.
  - À chaque gain d'XP, quelle qu'en soit la source, « +N XP » apparaît au-dessus de la note et la barre avance. Pendant un gain et quelques secondes après, l'onde serpente et vibre et la note la suit ; ensuite l'onde s'aplatit et s'arrête. Rien ne bouge si le téléphone demande de réduire les animations.
  - Montée de niveau : la barre se remplit, repart de zéro et le niveau change.
- **Navigation** : onglets Collection (le booster est en haut de cet écran), Amis et Administrateur. L'écran Compte (profil, statistiques, plateforme d'écoute, options) n'a pas d'onglet : on l'ouvre en touchant son pseudo dans le bandeau. Un visiteur sans compte n'a ni bandeau ni navigation (section 6.5).
  - **Amis** : visible au niveau de la clé `amis` (section 6.3), une fois le parcours d'arrivée terminé. Pour l'instant, il annonce seulement ce qui viendra (section 5).
  - **Administrateur** : visible seulement de l'administrateur (secret `ADMIN_JOUEUR_ID`), et, dans un aperçu sans administrateur désigné (app de test, poste local), de qui voit les outils de test. Il montre l'état de la base de données (Supabase) et les outils de test de l'aperçu, puis trois sections réservées à l'administrateur : « Joueurs » (liste des joueurs, booster offert à un joueur et suppression d'un joueur, « Offrir un booster à tous », « Journal d'XP », « Inviter un joueur »), « Catalogue » (interrupteur « Création de cartes », « Journal des cartes créées », « Toutes les cartes (administrateur) ») et « Réglages du jeu » (un onglet par section de réglages, puis Enregistrer et l'historique). Forcer l'écran sans y avoir accès ramène à la collection. Hors de cet onglet, une base en erreur affiche un bandeau rouge à tous les joueurs, qui renvoie vers l'onglet Administrateur seulement pour qui y a accès.
- **Écran Compte**, de haut en bas :
  - **Profil**, centré : l'icône du joueur (un casque audio dessiné par l'app, en attendant les avatars) dans un grand cercle. Son contour est la barre d'XP du niveau en cours : il part de midi et se remplit dans le sens des aiguilles d'une montre, proportionnellement à l'XP du niveau (25 % = un quart de tour), avec le même calcul que le bandeau (`progression.angle_xp`). En bas à droite, un petit cercle qui chevauche le bord affiche le niveau. Au niveau maximum, le contour est complet et irisé (couleurs du palier Holo) et le badge est doré. Dessous : le pseudo, puis l'XP du niveau (« 340 / 500 XP vers le niveau 13 », ou « Niveau maximum »). Le contour se remplit à l'arrivée sur l'écran (pas aux clics suivants), sauf si le téléphone demande de réduire les animations.
  - **Statistiques** (repliable, ouverte) : onglet « Collection » et onglet « Niveau ». Niveau : les statistiques du joueur à son niveau (section 6.6). Collection : cartes possédées (et part du catalogue public), cartes écoutées (au moins une écoute valide, possédées ou non : le périmètre du booster « Mon catalogue », et la part déjà possédée), cartes créées par le joueur (possédées ou non), cartes en double (et total des copies en stock) ; tableau des cartes possédées / catalogue public par rareté et par type, avec la complétion sur chaque total ; cartes possédées par palier de maîtrise (Vierge à Holo). Le catalogue public est celui du booster « Catalogue commun » (tout le catalogue tirable) ; une complétion sans carte à compléter s'affiche « — ». Couleurs de rareté et de palier : celles de la collection (`musytaste/statistiques.py`).
  - **Plateforme** (repliable, fermée, ouverte quand il faut reconnecter Spotify, après une erreur ou au retour de Spotify) : la plateforme d'écoute liée (Spotify pour l'instant ; les suivantes de la section 7.2 auront chacune leur bloc), le compte relié, « Reconnectez Spotify… » quand c'est nécessaire, l'historique d'écoute (écoutes valides enregistrées) et « Se déconnecter ».
  - **Options** (repliable, fermée, ouverte pendant une suppression et juste après un changement de pseudo) : « Modifier son pseudo », l'identifiant joueur et la zone danger de suppression du compte (section 7.3).
- **Paliers de la section 6.3** : seul le déblocage des boosters horaires est appliqué (section 6.5) ; les autres pas encore. Le niveau du joueur se lit avec `progression.etat_niveau(xp).niveau`.

### 6.3 Paliers

Table unique dans `progression.deblocages` de `config/reglages.json` (clé de fonctionnalité → niveau requis), modifiable dans « Réglages du jeu » (onglet Administrateur, section « Déblocages par niveau », niveaux entre 1 et le niveau maximum). La colonne « Clés » doit dire la même chose que ce fichier : un test le vérifie (`tests/test_deblocages.py`).

| Niveau | Débloque | Clés | Pourquoi à ce moment |
| --- | --- | --- | --- |
| 1 | Collection, maîtrise, ajout d'amis | `collection`, `maitrise`, `amis` | Cœur du jeu et invitation dès la première session |
| 2 | Boosters horaires (au choix), booster d'écoute | `booster_quotidien`, `booster_ecoute` | Atteint dès la première minute grâce à l'XP du parcours d'arrivée (section 6.5) : le joueur découvre une carte avant d'en tirer |
| 3 | Sets découverte, liste de souhaits | `sets_decouverte`, `liste_souhaits` | Assez de cartes pour savoir ce qui manque |
| 5 | Échanges entre amis | `echanges` | Premiers doublons en stock vers le 2e jour |
| 6 | 1 mission d'écoute par jour | `mission_1_par_jour` | Missions utiles avec une petite collection |
| 8 | 3 missions par jour, dont une mission sociale | `missions_3_par_jour`, `mission_sociale` | Ancre l'habitude, y compris sociale |
| 10 | Fabrication de communes et peu communes | `fabrication_commune`, `fabrication_peu_commune` | Débouché pour les Vinyles |
| 12 | Sets personnels | `sets_personnels` | La collection devient « la mienne » |
| 15 | Choisir le thème d'un emplacement du booster horaire | `theme_emplacement_quotidien` | Relance vers 3 semaines de jeu |
| 18 | Fabrication de rares | `fabrication_rare` | Nouveau débouché pour les Vinyles |
| 20 | Vitrine, classements de saison entre amis | `vitrine`, `classements_saison` | Des cartes Or ou Platine à montrer |
| 25 | Échanges plusieurs contre plusieurs, rareté ±1 | `echanges_multiples` | Profondeur pour les joueurs installés |
| 30 | Sets saisonniers, missions hebdomadaires | `sets_saisonniers`, `missions_hebdomadaires` | Contenu renouvelé |
| 35 | Fabrication d'épiques | `fabrication_epique` | Objectif de long terme |
| 40 | Réserve « Moments historiques » renforcée | `reserve_moments_historiques` | Récompense les vétérans |
| 50 | Prestige : finition Holo prisme et titre | `prestige_holo_prisme` | Récompense ultime, sans avantage de jeu |

- **Point d'entrée unique** : toute condition de niveau passe par `musytaste/deblocages.py` : `est_debloque(fonction, niveau, reglages)` (une clé inconnue lève une erreur, jamais `False` en silence), `exiger` (lève `NiveauInsuffisant`), `etat_deblocages` (débloqué et à venir, avec le niveau requis) et `nouveaux_deblocages` (ce qu'un passage du niveau N au niveau M débloque).
- **Vérifié dans la logique de jeu**, pas seulement masqué dans l'interface : ouvrir un booster horaire sous le niveau requis est refusé. Un booster offert par l'administrateur et le booster de test de l'aperçu s'ouvrent à tout niveau.
- **Niveau et parcours d'arrivée** : le parcours (section 6.5) peut seulement masquer en plus, pendant la découverte de l'interface, ce que le niveau débloque ; il ne débloque jamais ce que le niveau refuse. « À obtenir » et « Ma collection » suivent le parcours (la collection est au niveau 1).
- Les fonctionnalités pas encore codées ont déjà leur clé et leur niveau.
- **Statistiques du joueur** (section 6.6) : elles ne verrouillent jamais rien. Une statistique liée à une fonctionnalité encore verrouillée (échanges, liste de souhaits, boosters) s'affiche « 🔒 Niveau N » dans l'onglet « Niveau » ; seule cette table dit ce qui est accessible.
- **Annonce : fenêtre « Gain de niveau »** (`musytaste/montee_niveau.py`, affichée par `app.py`). De haut en bas : le passage en grand (« Niv. 5 → 6 ») ; les fonctionnalités débloquées par ce passage, s'il y en a (intitulés de `noms` dans `config/reglages_admin.json`, les mêmes que dans « Réglages du jeu », y compris pour les fonctionnalités pas encore codées) ; une section « Statistiques » avec seulement les statistiques qui changent (section 6.6), regroupées par thème comme dans l'onglet « Niveau », le nom puis l'ancienne et la nouvelle valeur (« Réserve des boosters horaires 1 → 2 ») ; une statistique dont la fonctionnalité se débloque à ce niveau s'affiche « 🔒 → valeur ». Rien n'est dit des statistiques qui ne changent pas ; la section est absente si aucune ne change. Puis « Prochaine amélioration au niveau M » et un bouton « Fermer ». Sur téléphone, la liste défile et le bouton reste visible. Au retour d'un joueur, le récapitulatif d'absence (section 2.3) passe d'abord : la fenêtre « Gain de niveau » s'ouvre quand il est fermé, jamais en même temps.
  - **Plusieurs niveaux d'un coup** (5 → 7) : une seule fenêtre « Niv. 5 → 7 », valeurs de départ et d'arrivée cumulées.
  - **Pendant un booster** : la fenêtre ne coupe pas le retournement des cartes. Elle attend que toutes les cartes du booster affiché soient retournées (carte des Vinyles comprise) et s'ouvre juste après la dernière ; même règle pour l'avance rapide. Un booster abandonné (page rechargée, app fermée) n'est plus affiché : la fenêtre s'ouvre au chargement suivant.
  - **Une seule fois** : le dernier niveau annoncé est gardé en base (`joueurs.niveau_annonce`) et noté quand le joueur ferme la fenêtre (bouton, croix ou toucher à côté). Fermée, elle ne revient pas après un rechargement ; jamais fermée (app quittée), elle revient à la visite suivante. Un joueur inscrit avant la fenêtre n'a pas d'annonce rétroactive ; un niveau qui baisse (outil d'aperçu) n'annonce rien.

### 6.5 Parcours d'arrivée

L'interface se dévoile étape par étape. L'étape atteinte est gardée en base (`joueurs.etape_parcours`) et ne recule jamais ; la machine à états est dans `musytaste/parcours.py` (fonction pure, testée) et l'app ne fait que lire « ce qui est visible ».

| Étape | Ce qui la fait atteindre | Ce qui est visible |
| --- | --- | --- |
| 0. Visiteur | Pas encore de compte | Booster de démo (à l'infini, mêmes animations, cartes fictives, rien n'est écrit en base : ni XP, ni Vinyles, ni compteur de tirages), « Relier mon compte Spotify » |
| 1. Compte validé | Première connexion Spotify d'un compte invité | Écran Compte (message de bienvenue), bandeau, onglet Collection avec « À obtenir » seule, ouverte |
| 2. Carte expliquée | Fenêtre « Comment lire une carte » fermée | + Aides ; + Boosters (choix entre les deux boosters horaires) dès le niveau du booster horaire (`progression.deblocages.booster_quotidien`, 2), atteint grâce à l'XP de tutoriel ; à toutes les étapes, sous ce niveau, la section est masquée |
| 3. Terminé | Premier booster horaire ouvert (l'un ou l'autre) | + Ma collection (cartes possédées, filtres, « À découvrir ») : interface complète |

- **Pas de demande de compte** (phase de test, public restreint) : l'app ne collecte aucune demande ni aucune adresse e-mail. Spotify, en mode développement, n'accepte que les comptes ajoutés un par un par l'administrateur dans son tableau de bord (User Management, section 7.1) : c'est le seul filtre d'accès. La section « Réglages du jeu » de l'onglet Administrateur le rappelle (« Inviter un joueur »).
- **Création du compte** : la première connexion Spotify d'un compte invité crée le joueur ; ensuite, la connexion le retrouve toujours (un compte Spotify = un joueur, même en s'y reprenant plusieurs fois). Rien ne dépend de l'appareil : autre téléphone, autre navigateur, cookies effacés ou app redémarrée, le visiteur touche « Relier mon compte Spotify » et arrive au même compte. Un compte que Spotify refuse (pas invité) ne crée rien : le message le dit et le bouton devient « Relier un autre compte Spotify » (Spotify laisse alors choisir le compte). Connexion annulée ou expirée : le message invite à recommencer, le bouton reste là.
- **Ancienne version** : la demande de compte (adresse e-mail, validation par l'administrateur) était retrouvée par un cookie de l'appareil ; un visiteur validé qui revenait sur un autre appareil tournait en boucle. Elle a été retirée, avec sa table (migration `20261218090000_sans_demandes_compte.sql`).
- **Étape 1 sans écoutes** : si « À obtenir » est vide, elle montre des cartes d'exemple masquées (fictives) pour que l'étape reste faisable.
- **Étape 2** : toucher une carte de « À obtenir » l'affiche en grand, masquée, et ouvre une fenêtre avec une carte fictive complète dont chaque élément est numéroté et expliqué : nom, type, rareté (contour, couleur et icône), album et artiste liés, couleur du nom (palier de maîtrise), jauge en pourcentage. La fermer (bouton ou croix) donne l'XP de tutoriel avec le « +N XP » du bandeau, une seule fois, et un message annonce les boosters horaires débloqués : chaque jour, « Mon catalogue » ou « Catalogue commun ». Un joueur qui n'a pas encore 5 cartes écoutées voit « Mon catalogue » grisé avec son explication et peut ouvrir le catalogue commun.
- **Réglages** : `progression.deblocages.booster_quotidien` (table des déblocages, section 6.3), `progression.xp.tutoriel` et le bloc `parcours` (jeu de démo, cartes d'exemple, carte annotée), modifiables dans l'écran de l'administrateur. Règle de cohérence : l'XP de tutoriel suffit pour atteindre le niveau du booster.
- **Joueurs existants** : la migration les place à l'étape finale. Un joueur qui a passé la fenêtre explicative sans recevoir l'XP de tutoriel la reçoit à sa visite suivante (une seule fois), pour atteindre le niveau du booster horaire.
- **Outils de l'aperçu** : créer un joueur fictif au début du parcours, placer le joueur à une étape, ou réinitialiser son parcours (l'XP de tutoriel déjà reçue n'est pas redonnée).

### 6.6 Statistiques du joueur

Chaque joueur a des statistiques qui s'améliorent avec son niveau et pilotent les mécaniques du jeu. Elles sont dans la table `progression.statistiques` de `config/reglages.json`, modifiable dans « Réglages du jeu » (onglet Administrateur, section « Statistiques du joueur »).

- **Format : des paliers.** Chaque statistique est une table « niveau → valeur » ; la valeur tient jusqu'au palier suivant (comme la table des déblocages, section 6.3). Le palier 1 est obligatoire. Une statistique peut être déclinée par type de booster : sa clé est alors pointée (`cartes_par_booster.catalogue_commun`).
- **Lecture unique** : `stat_joueur(cle, niveau, reglages)` (`musytaste/stats_joueur.py`) est le seul moyen de lire une statistique. Une clé inconnue lève une erreur, jamais une valeur par défaut en silence.
- **Verrouillage** : une statistique ne vaut jamais 0 pour dire « pas encore débloqué ». Seule la table des déblocages (section 6.3, `est_debloque`) verrouille une fonctionnalité ; la logique de jeu vérifie le niveau, puis lit la statistique.
- **Validation** (`musytaste/coherence.py`, avant tout enregistrement par l'administrateur) : palier 1 présent ; niveaux entiers entre 1 et le niveau maximum ; valeurs entières d'au moins 1 (une probabilité : entre 0 et 100 %) ; une valeur ne baisse jamais d'un palier au suivant, sauf un temps de recharge, qui ne remonte jamais (une recharge plus courte est une amélioration) ; un booster a toujours au moins autant de cartes que de garanties de rareté ; la recharge des boosters horaires divise 24 h. Bornes de l'écran : 12 cartes au plus par booster.
- **Joueurs existants** : leurs statistiques découlent de leur niveau actuel ; aucune donnée de jeu n'est migrée.

| Clé | Statistique | Paliers (niveau : valeur) | Niveau 1 / 10 / 25 / 50 | En jeu |
| --- | --- | --- | --- | --- |
| `cartes_par_booster.mon_catalogue` | Cartes par booster « Mon catalogue » | 1 : 5 · 10 : 6 · 25 : 7 | 5 / 6 / 7 / 7 | Oui |
| `cartes_par_booster.catalogue_commun` | Cartes par booster « Catalogue commun » | 1 : 8 · 10 : 9 · 25 : 10 | 8 / 9 / 10 / 10 | Oui |
| `recharge.boosters_du_jour` | Heures entre deux boosters horaires (diviseur de 24) | 1 : 24 | 24 / 24 / 24 / 24 | Oui |
| `reserve.boosters_du_jour` | Boosters horaires gardés au maximum | 1 : 1 · 10 : 2 · 30 : 3 | 1 / 2 / 2 / 3 | Oui |
| `cartes_par_booster.ecoute` | Cartes par booster d'écoute | 1 : 2 · 25 : 3 | 2 / 2 / 3 / 3 | Oui |
| `recharge.ecoute` | Minutes d'écoute valide par booster d'écoute | 1 : 120 · 15 : 100 · 35 : 90 | 120 / 120 / 100 / 90 | Oui |
| `reserve.ecoute` | Boosters d'écoute gagnés et pas ouverts gardés au maximum | 1 : 2 · 20 : 3 · 40 : 4 | 2 / 2 / 3 / 4 | Oui |
| `boosters_par_jour.ecoute` | Boosters d'écoute gagnés par jour au maximum | 1 : 3 · 15 : 4 · 35 : 5 | 3 / 3 / 4 / 5 | Oui |
| `cartes_creees_par_jour` | Cartes créées par jour au maximum à partir des écoutes (section 2.6) | 1 : 50 · 10 : 75 · 25 : 100 · 40 : 150 | 50 / 75 / 100 / 150 | Oui |
| `chance_obtenir_creation_pct` | Chance (%) d'obtenir une carte à sa création (section 2.6) | 1 : 5 · 10 : 10 · 25 : 15 · 40 : 20 | 5 / 10 / 15 / 20 | Oui |
| `echanges_par_jour` | Échanges par jour (débloqués au niveau 5) | 1 : 3 · 20 : 4 · 40 : 5 | 3 / 3 / 4 / 5 | Échanges pas encore codés |
| `liste_souhaits_max` | Cartes dans la liste de souhaits (débloquée au niveau 3) | 1 : 10 · 10 : 15 · 25 : 20 · 40 : 25 | 10 / 15 / 20 / 25 | Liste pas encore codée |

Un test vérifie que ce tableau dit la même chose que `config/reglages.json` (`tests/test_stats_joueur.py`).

- **Onglet « Niveau »** (écran Compte, section « Statistiques ») : en tête « Niveau N · prochaine amélioration au niveau M » ; puis les statistiques par thème (Boosters horaires, Booster d'écoute, Social, Création de cartes ; « bientôt » sur un thème pas encore en jeu, aujourd'hui Social), une ligne chacune, la valeur à droite et, dessous, la prochaine amélioration (« → 10 au niveau 25 ») ou « maximum atteint ». Une statistique d'une fonctionnalité verrouillée affiche « 🔒 Niveau 5 » et sa valeur à ce niveau. Une colonne, lisible sur téléphone. Libellés, unités et thèmes : bloc `statistiques` de `config/reglages_admin.json`.
- **Montée de niveau** : la fenêtre « Gain de niveau » (section 6.3) liste les statistiques qui changent, avec leur ancienne et leur nouvelle valeur.
- **Progression sans emballement** (simulation de `tests/test_progression.py`, voir section 8) : cartes tirées par jour (booster horaire « Catalogue commun » et boosters d'écoute) selon le niveau.

| Niveau | 1 | 10 | 25 | 50 | Rapport 50 / 1 |
| --- | --- | --- | --- | --- | --- |
| Régulier (4 h d'écoute) | 12 | 13 | 16 | 16 | ×1,33 |
| Gros auditeur (6 h d'écoute) | 14 | 15 | 19 | 22 | ×1,57 |
| Léger (2 h d'écoute) | 10 | 11 | 13 | 13 | ×1,3 |

## 7. Données d'écoute

### 7.1 Contraintes Spotify

- La politique développeur classe les fonctionnalités de jeu et de quiz parmi les usages interdits : https://developer.spotify.com/policy/ et https://developer.spotify.com/policy/complying/
- Des réponses du forum officiel indiquent que récompenser l'écoute enfreint les règles (texte exact à vérifier).
- Mode développement limité à 5 utilisateurs autorisés (février 2026).
- Accès élargi réservé aux services établis depuis mai 2025 ; seuil d'environ 250 000 utilisateurs actifs par mois rapporté par des développeurs, non confirmé officiellement.

### 7.2 Sources

| Source | Ce qu'elle donne | Plateformes | Temps réel | Confiance |
| --- | --- | --- | --- | --- |
| A. Lecture système Android | Titre, artiste, album, état, position, volume | Android, tous lecteurs | Oui | Haute |
| B. Last.fm | Historique horodaté, « en écoute » | Android et iOS | Quasi | Moyenne |
| C. API officielle Spotify | Historique récent, lecteur en cours, volume | Toutes | Oui | Haute |
| D. Export de données Spotify (RGPD) | Historique complet avec durées | Toutes | Non | Historique |
| E. Autres services | Écoutes récentes | Selon le service | Variable | Variable |

| Situation | Sources |
| --- | --- |
| Android | A en principal, B en secours |
| iOS + Spotify | B |
| Inscription | D en option : booster de bienvenue |
| Prototype à 5 personnes | C |

- Format commun : morceau, artiste, album, début, durée écoutée, source, confiance.
- **API Spotify et durée écoutée** : l'historique récent (`/me/player/recently-played`, 50 écoutes au plus) ne donne pas la durée écoutée, seulement l'heure (`played_at`) et la longueur du morceau. La durée est estimée : au plus l'écart avec l'écoute précédente, au plus la longueur du morceau. Hypothèse à confirmer sur un vrai compte : `played_at` marque la fin de l'écoute. L'écoute la plus ancienne de la liste a une durée inconnue et n'est pas retenue. Remplacement fiable plus tard : `progress_ms` du morceau en cours (interrogation régulière) ou la source A sur Android. Cette durée estimée sert aussi au booster d'écoute (section 4.1), avec ses limites : une pause en plein morceau compte jusqu'à la longueur du morceau, et les écoutes au-delà des 50 dernières entre deux visites sont perdues.
- **Accès Spotify et import automatique** : le joueur relie son compte une seule fois. La connexion se fait dans le même onglet (pas de nouvel onglet) et le ramène sur l'écran qu'il avait quitté. L'app garde en base le jeton de renouvellement, chiffré (clé dans les secrets de l'app, jamais dans la base) ; il n'est jamais envoyé au navigateur, affiché ni écrit dans un message. Le jeton d'accès (valable 1 h) reste en mémoire du serveur et l'app le renouvelle elle-même. Spotify limite le jeton de renouvellement à 180 jours après l'accord du joueur, et peut le remplacer à chaque renouvellement (le nouveau est alors gardé). Erreurs : accès refusé par Spotify (`invalid_grant` : accès retiré par le joueur, jeton expiré) → jeton effacé, « Plateforme » demande de relier le compte ; Spotify indisponible, limite de requêtes ou quota dépassé (429) → jeton gardé, message dans « Plateforme », nouvel essai après l'intervalle ; aucune autre page n'est gênée. Un renouvellement fait au même moment par un autre onglet ne délie pas le joueur.
- **Délier le compte Spotify** : impossible pour le joueur pour l'instant (pas de bouton). Il peut suspendre l'import (section 2.6), retirer l'accès chez Spotify (Compte › Gérer les applications) ou supprimer son compte (section 7.3).
- **Import planifié (sans visite)** : proposé, pas encore en place. Une tâche programmée (GitHub Actions, toutes les heures) importerait pour chaque joueur relié, avec les mêmes règles (suspension du joueur, intervalle minimum, suspension de la création de cartes), pour ne pas perdre d'écoutes au-delà des 50 dernières.
- **Écoutes simulées** : données inventées au format commun (source `simulation`), visibles seulement dans l'aperçu (`MODE_APERCU`), et seulement pour l'administrateur s'il est désigné (`ADMIN_JOUEUR_ID`).
- Une écoute vue par deux sources compte une fois ; des sources contradictoires signalent l'écoute.
- Exclu : demander les identifiants Spotify, utiliser l'API interne ou extraire le lecteur web, multiplier les identifiants d'app.
- RGPD : consentement explicite, politique de confidentialité (à écrire, section 11), suppression du compte avec ses données (section 7.3).
- Adresse e-mail : l'app n'en collecte aucune (pas de demande de compte, section 6.5). L'administrateur invite les joueurs directement chez Spotify.

### 7.3 Suppression du compte

- **Où** : en bas de l'écran Compte, dans la section repliable « Options », une zone « danger » (bordure rouge) avec « Supprimer mon compte… ». Une confirmation explique ce qui est supprimé, ce qui reste anonymisé et que l'action est définitive ; le joueur tape son pseudo (majuscules ignorées ; « SUPPRIMER » s'il n'a pas de pseudo) puis « Supprimer définitivement ». Ensuite : déconnexion, écran du visiteur et message de confirmation. Il peut aussi retirer l'accès de Musytaste chez Spotify (Compte › Gérer les applications).
- **Par l'administrateur** : même règle et même confirmation (pseudo du joueur), depuis la section « Joueurs » de l'onglet Administrateur. Le joueur supprimé est déconnecté de ses autres onglets au plus tard une minute après.
- **Administrateur** : son propre compte ne peut pas être supprimé tant qu'il est désigné (secret `ADMIN_JOUEUR_ID` et table `administrateur`), ni depuis l'écran Compte ni depuis la section « Joueurs ».
- **Supprimé complètement** : compte, nom Spotify et pseudo (qui redevient libre), date de dernière connexion, choix de l'import automatique, collection et copies en stock, maîtrise et pré-maîtrise (son historique d'écoute), XP et journal d'XP, XP mise de côté, Vinyles et leur journal, boosters ouverts et offerts, étape du parcours d'arrivée, accès Spotify gardé (jeton), sessions de connexion et cookie.
- **Anonymisé** (affiché « joueur supprimé ») : « créé par » des cartes gardées, « premier tirage » de toutes les cartes (la date reste), auteur des réglages modifiés dans l'historique de l'écran « Réglages du jeu ». Les compteurs de tirages ne changent pas.
- **Cartes qu'il a créées** : retirées du catalogue seulement si plus personne n'en a besoin. Une carte est gardée si un autre joueur la possède ou a des points de maîtrise ou de pré-maîtrise dessus (une écoute en donne au morceau, à son album et à ses artistes), ou si une carte gardée y est liée. Ordre : morceaux, puis albums (gardés si un morceau gardé y appartient), puis artistes (gardés s'ils sont crédités sur un album ou un morceau gardé). Un élément retiré qui revient dans une écoute est recréé, avec une nouvelle rareté.
- **Sûreté** : tout se fait en une seule transaction (tout ou rien). La base vérifie elle-même que la demande vient du joueur (sa session) ou de l'administrateur ; l'app n'a pas le droit de supprimer un joueur autrement. Une ouverture de booster en cours fait attendre la suppression, qui voit donc les cartes tirées au même moment et les garde ; un booster tiré juste après avec une carte retirée est refusé, et le joueur le rouvre.
- **Rappel Spotify** : en mode développement, le compte reste dans la liste des utilisateurs autorisés du tableau de bord Spotify. L'onglet Administrateur le rappelle (« 1 compte supprimé le JJ/MM ») jusqu'au bouton « C'est fait ». Rien n'est gardé sur le joueur supprimé : la personne à retirer est celle de la liste Spotify qui n'apparaît plus dans le tableau « Joueurs ».
- **Après** : le même compte Spotify peut créer un nouveau compte tout de suite, qui repart de zéro (aucune empreinte gardée, section 8).

## 8. Garde-fous

| Règle | Contre quoi |
| --- | --- |
| Écoute valide après 30 s ou plus | Passer les morceaux en boucle rapide |
| Un même morceau compte au plus 3 fois par heure (codé pour le booster d'écoute) | Un morceau en boucle |
| Plafond de maîtrise par carte et par jour | Atteindre Holo en une nuit |
| Validation côté serveur | Une app modifiée |
| Volume à 0 % exclu quand la source le donne | Lecture en sourdine (signal partiel) |
| Boosters à réclamer, réserve limitée (2 au niveau 1, statistique du joueur, section 6.6) ; réserve pleine : la jauge s'arrête à une tranche, puis les minutes sont perdues | Musique qui tourne sans ouvrir l'app |
| Boosters d'écoute plafonnés par jour (3 au niveau 1, statistique du joueur) | Écoute en continu jour et nuit |
| Cartes créées par jour plafonnées (50 au niveau 1, statistique du joueur, section 2.6) | Un compte qui remplit le catalogue d'écoutes fabriquées |
| Alertes sur anomalies, récompenses réduites sans bannissement | Fermes de comptes |

| Confiance | Sources | Minutes comptées pour le booster d'écoute | Maîtrise max par carte et par jour |
| --- | --- | --- | --- |
| Haute | A, C | Oui | 20 pts |
| Moyenne | B, E | Oui | 12 pts |
| Historique | D | Non | Pré-maîtrise seulement, plafonnée à Or |

- Pas de rendement décroissant : le temps d'écoute par booster, le nombre de boosters d'écoute par jour et leurs cartes sont des statistiques du joueur, qui évoluent avec son niveau (section 6.6). Le plafond par jour borne ce que rapporte une écoute en continu.
- L'XP vient surtout des missions, sets, échanges et de la découverte. L'écoute ne rapporte de l'XP qu'à travers les paliers de maîtrise (écoutes valides seulement) et les boosters d'écoute, dont 3 par jour au plus rapportent de l'XP.
- XP calculée seulement côté serveur, chaque gain enregistré une seule fois (clé unique) avec sa source, pour l'audit (section 6.1).
- Vinyles : calculés côté serveur dans la même transaction que l'ouverture du booster, chaque mouvement enregistré une seule fois (clé unique) ; un seul booster ouvert à la fois par joueur ; solde jamais négatif (contrainte en base). Section 4.3.
- Limite connue : la limite de 3 écoutes par heure n'est codée que pour le booster d'écoute ; tant qu'elle et le plafond de maîtrise par carte et par jour ne le sont pas pour la maîtrise, l'XP des paliers n'est pas protégée contre un morceau en boucle.
- Missions orientées variété plutôt que quantité.
- **Statistiques du joueur** (section 6.6) : leur progression est bornée. Le nombre de cartes par jour d'un profil au niveau maximum ne dépasse pas 1,6 fois celui du niveau 1 (`progression.simulation.cartes_par_jour_rapport_max`, vérifié par la simulation de `tests/test_progression.py`) ; aujourd'hui ×1,33 pour un joueur régulier et ×1,57 pour un gros auditeur (relevé de 1,5 à 1,6 avec le booster d'écoute : plus de boosters d'écoute par jour avec le niveau). Elles se lisent côté serveur, au niveau relu en base à chaque action.
- Un identifiant de source d'écoute = un seul compte joueur ; délier bloque une nouvelle liaison 30 jours. Pour l'instant, le joueur ne peut pas délier son compte Spotify (section 7.2). Exception : la suppression du compte (section 7.3) ne garde aucune trace de l'identifiant, et un nouveau compte peut être créé tout de suite.

## 9. Spécificités de développement

Chaîne : instruction (téléphone ou tablette) → Claude sur le PC distant modifie le dossier → branche GitHub + demande de fusion → contrôles automatiques et aperçu web → vérification sur téléphone → fusion, ou correction demandée.

- **Prototype en Python + Streamlit** (écoutes simulées), **app Android ensuite** (projet séparé qui réutilise la logique de jeu).
- **Dépôt GitHub public** : jamais de secret, de vraie donnée d'écoute ni d'image prise sur le web dans le dépôt.
- **Aperçu** : Streamlit Community Cloud, une app principale sur `main` (adresse fixe, utilisée aussi comme adresse de retour Spotify) et une app de test sur la branche `preview`.
- **Logique de jeu en Python pur** dans `musytaste/`, séparée de l'interface Streamlit (`app.py`).
- **Stockage** : le disque de Streamlit Community Cloud est effacé au redémarrage ; les joueurs, leur collection, leur historique d'écoute et le catalogue sont dans une base Supabase (`supabase/schema.sql`).
- **Outils de test dans l'aperçu uniquement**, dans l'onglet Administrateur : avancer le temps, simuler une écoute, profils types, faux amis, forcer un tirage, fixer le niveau, journal du tirage.
- **Tous les chiffres dans `config/reglages.json`**, jamais dans le code. Le fichier donne les valeurs par défaut ; l'administrateur (un seul joueur, désigné par le secret `ADMIN_JOUEUR_ID` et la table `administrateur`) peut les modifier en direct depuis la section « Réglages du jeu » de l'onglet Administrateur, sans redéployer. Les valeurs modifiées sont gardées dans Supabase avec leur historique et vérifiées avant enregistrement (types, bornes, règles de cohérence de `musytaste/coherence.py`). Le nombre de cartes d'un booster est une statistique du joueur (section 6.6) ; ses garanties de rareté sont réglables. Tests et simulations utilisent `reglages.json` seul.
- **Contrôles automatiques** : simulation de 100 000 boosters, simulation de progression, scénarios de triche, cohérence des réglages.

Ordre de développement :
1. Réglages, catalogue dynamique construit à partir des écoutes (simulées dans l'aperçu), booster horaire, collection. *(fait)*
2. Outils de test. *(partiel : écoutes simulées, booster supplémentaire, ajouter de l'XP, fixer le niveau, étape du parcours d'arrivée)*
3. Maîtrise, doublons, Vinyles, XP et niveaux. *(partiel : maîtrise par l'écoute, pré-maîtrise, XP, niveaux, pseudo, Vinyles des doublons et bonus de booster faits ; bonus de maîtrise des doublons et fabrication à faire)*
4. Tirage par réserves, faux amis, échanges, liste de souhaits.
5. Sets, missions, paliers.
6. Connexion Spotify en mode développement. *(partiel : liaison PKCE dans le même onglet, accès gardé chiffré et renouvelé sans action du joueur, import automatique à chaque ouverture, suspension par le joueur ; import planifié sans visite à faire)*
7. App Android avec lecture du morceau en cours.
8. Last.fm et import de l'export Spotify.

## 10. Métriques

| Domaine | Métrique | Signal d'alerte |
| --- | --- | --- |
| Rétention | Actifs à J1, J7, J30 | J7 sous 20 % |
| Rétention | Rétention J30 selon le nombre d'amis | Pas d'écart avec ou sans amis |
| Habitude | Part des actifs qui ouvrent un booster horaire (et part de chacun des deux) | En baisse sur 2 semaines |
| Écoute | Boosters d'écoute réclamés / disponibles | Sous 50 % |
| Écoute | Minutes d'écoute vs groupe témoin | Pas de hausse |
| Découverte | Cartes Découverte et Écoute ami écoutées sous 48 h | — |
| Progression | Niveau où les joueurs décrochent | Pic avant un palier |
| Collection | Taux de doublons par booster | Au-dessus de 40 % |
| Communauté | Joueurs avec ≥ 1 et ≥ 3 amis ; échanges par semaine | — |
| Communauté | Part des échanges issus de la réserve Écoute ami | Faible |
| Économie | Vinyles gagnés et dépensés | Accumulation sans dépense |
| Triche | Comptes signalés ; échanges entre comptes récents | Hausse soudaine |

## 11. Questions ouvertes

- [ ] Conditions de l'API Last.fm pour un usage commercial.
- [ ] Règles du Play Store sur la permission d'accès aux notifications.
- [ ] Tester l'export de données Spotify (format, délai).
- [ ] Sources du catalogue : Spotify, MusicBrainz, Wikidata.
- [ ] Règle de rareté définitive des cartes créées (aujourd'hui toutes Communes).
- [ ] Sens exact de `played_at` dans l'API Spotify (début ou fin d'écoute).
- [ ] Source pour « qui a joué où ».
- [ ] Visuels générés avant tout test extérieur à l'équipe.
- [ ] Vérification juridique de l'usage des noms d'artistes.
- [ ] Publier ou non les taux de tirage dans l'app.
- [x] Base de données pour la progression des joueurs (le stockage Streamlit est temporaire) → Supabase.
- [ ] Définition d'une session d'écoute, pour le bonus « album écouté en entier » (section 2.3).
- [ ] Vinyles, gros auditeur : il gagne environ 1,4 fois plus qu'un joueur régulier avec le booster d'écoute à 120 min (section 4.3). À surveiller quand les statistiques du booster d'écoute évolueront.
- [ ] Vinyles, épargne : un joueur régulier a environ 20 000 Vinyles quand la fabrication d'épiques se débloque (niveau 35), de quoi en fabriquer une dizaine d'un coup. Plafond de solde, déblocage plus tôt, ou coûts plus élevés ?
- [ ] Fabrication des légendaires : aucun palier ne la débloque (section 6.3).
- [ ] Vinyles et statistiques du joueur : les cartes et les boosters d'écoute en plus avec le niveau augmentent les Vinyles gagnés (~157 par jour au jour 90 pour un joueur régulier, section 4.3). À surveiller avec la fabrication (coûts, déblocages).
- [ ] Vinyles et petit catalogue : avec 800 cartes, les gains sont presque doublés. À revoir quand les réserves de tirage (poids 1/3 d'une carte possédée) seront branchées.
- [ ] Booster horaire, noms internes : le nom affiché est « booster horaire », mais les noms internes gardent l'ancien nom « quotidien » / « du jour » : clés de `config/reglages.json` (`progression.deblocages.booster_quotidien`, `progression.xp.booster_quotidien`, `progression.statistiques.recharge.boosters_du_jour`, `progression.statistiques.reserve.boosters_du_jour`, `progression.deblocages.theme_emplacement_quotidien`), fonctions Python (`ouvrir_booster_quotidien`, `prochain_booster_quotidien`, `booster_quotidien_disponible`, `boosters_du_jour_a_ouvrir`, `choix_du_jour`, `stickers_du_jour`, `gain_booster_quotidien`, `TYPES_QUOTIDIENS`, `ANCIEN_QUOTIDIEN`, `coherence.BOOSTERS_DU_JOUR`…) et valeurs en base (type de booster `quotidien`, clés `quotidien:<jour>`, source d'XP `booster_quotidien` et clés `booster_quotidien:<date>`). À renommer plus tard, ensemble : les chemins des réglages modifiés par l'administrateur (`reglages_modifies`, `historique_reglages`) demandent une migration ; les clés d'XP et de boosters en base sont à garder (les renommer pourrait redonner une XP déjà reçue).
- [ ] Booster horaire : le nom laisse attendre un booster par heure, alors que la recharge vaut 24 h à tous les niveaux (`recharge.boosters_du_jour`). Revoir le nom ou les valeurs.
- [ ] Boosters horaires : faut-il rééquilibrer « Mon catalogue » (5 cartes connues) et « Catalogue commun » (8 cartes) si l'un est presque toujours choisi ? (suivre la part de chacun, section 10)
- [ ] Politique de confidentialité : à écrire (données gardées, suppression du compte, accès Spotify), section 7.2.
- [ ] Suppression du compte et règle des 30 jours : garder ou non une empreinte non réversible (avec clé secrète) de l'identifiant Spotify pendant 30 jours pour bloquer une réinscription immédiate (section 8).
- [ ] Série de jours consécutifs : le bonus de +10 % par jour s'applique-t-il à toute l'XP du jour ou au booster horaire seulement ? Qu'est-ce qui compte comme jour joué (section 6.1) ?
