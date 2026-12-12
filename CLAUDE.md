# Musytaste – consignes pour Claude

Jeu de cartes à collectionner qui accompagne l'écoute de musique. Langue du projet : français.
Prototype en **Python + Streamlit**, publié sur Streamlit Community Cloud depuis un dépôt GitHub **public**.

## Références
- Règles du jeu : `docs/game-design.md` (fait foi). Version partagée avec l'équipe : https://claude.ai/artifact/MkpnzpvbDcp6fqh7QkJxTH
- Chiffres d'équilibrage : `config/reglages.json` (valeurs par défaut), éventuellement surchargés en direct par l'administrateur depuis l'écran « Réglages du jeu » (valeurs gardées dans Supabase, voir `docs/SETUP.md`, section 8).
- Configuration de l'environnement : `docs/SETUP.md`.

## Organisation du code
- `app.py` : point d'entrée Streamlit, uniquement de l'interface.
- `musytaste/` : logique de jeu en Python pur (tirage, maîtrise, XP, échanges, anti-triche), sans dépendance à Streamlit, pour être réutilisée plus tard par l'app Android ou un serveur.
- `tests/` : tests `pytest`, dont les simulations (100 000 boosters, progression, triche, cohérence des réglages).
- `ecran_admin.py` : section « Réglages du jeu » de l'onglet Administrateur, réservée à l'administrateur (secret `ADMIN_JOUEUR_ID`).
- Outils de test (avancer le temps, simuler une écoute, forcer un tirage, fixer le niveau), dans l'onglet Administrateur, affichés seulement si le secret `MODE_APERCU` vaut `true`, et réservés à l'administrateur (`ADMIN_JOUEUR_ID`) s'il est désigné.

## Règles de travail
1. Ne jamais travailler sur `main` : créer une branche `feature/<sujet>` ou `fix/<sujet>`, puis ouvrir une demande de fusion.
2. Tout chiffre d'équilibrage se lit dans `config/reglages.json`. Aucun nombre de règle de jeu écrit en dur dans le code. Dans l'app, les réglages viennent de `musytaste.reglages.effectifs` (fichier + valeurs de l'administrateur) ; les tests utilisent `charger()` (fichier seul). Une règle de cohérence entre réglages va dans `musytaste/coherence.py` (utilisée par les tests et par l'écran d'administration) ; un nouveau paramètre reçoit son libellé et ses bornes dans `config/reglages_admin.json`.
3. Toute condition de niveau (interface comme logique de jeu) passe par `musytaste/deblocages.py` (`est_debloque(fonction, niveau, reglages)`, `exiger` pour refuser une action), jamais par une comparaison de niveau écrite à la main. Les niveaux sont dans la table `progression.deblocages` de `config/reglages.json`, qui doit dire la même chose que la section 6.3 de `docs/game-design.md` (test de cohérence). Une nouvelle fonctionnalité y reçoit sa clé et, dans `config/reglages_admin.json`, son libellé (`noms`). Le parcours d'arrivée peut seulement masquer en plus ce que le niveau débloque, jamais débloquer.
4. Chaque règle de jeu ajoutée ou modifiée a un test. `pytest` doit passer avant de pousser.
5. Quand une règle change, mettre à jour `docs/game-design.md` dans la même demande de fusion.
6. Pousser le travail sur GitHub à la fin de chaque tâche.
7. Décrire chaque demande de fusion avec `.github/pull_request_template.md`, en indiquant quoi vérifier sur l'app Streamlit depuis un téléphone.
8. Mettre à jour `requirements.txt` quand une dépendance est ajoutée.

## Interdits (le dépôt est public)
- Ne jamais lire, afficher ni committer `.env`, `.streamlit/secrets.toml`, des clés ou des jetons. Les secrets vivent dans `secrets.toml` (local) et dans les secrets de l'app Streamlit.
- Ne jamais committer de vraies données d'écoute (exports Spotify, historiques Last.fm). Les profils de test sont fictifs.
- Ne jamais committer d'images prises sur le web : les visuels des cartes sont générés par l'app.
- Ne jamais utiliser l'API interne de Spotify, extraire le lecteur web, ni demander les identifiants Spotify d'un utilisateur.

## Priorités actuelles
Version Streamlit, dans l'ordre de la section 9 de `docs/game-design.md`.
- Fait : étape 1 (catalogue dynamique, booster horaire, collection, Supabase, connexion Spotify avec import à chaque visite).
- Fait : écran « Réglages du jeu » (modification en direct des réglages par l'administrateur, avec historique).
- Fait : deux boosters horaires au choix, « Mon catalogue » (cartes écoutées) et « Catalogue commun », avec stickers sur l'emballage (sections 3, 4.1 et 4.4 de `docs/game-design.md`).
- Fait : parcours d'arrivée (booster de démo, compte créé à la première connexion Spotify d'un joueur invité chez Spotify, sans demande de compte ; interface dévoilée étape par étape ; section 6.5 de `docs/game-design.md`).
- Fait : design des cartes (palier lu dans la couleur du nom, jauge avec les points ou un pourcentage, album et morceau phares des artistes ; section 2.3 de `docs/game-design.md`).
- Fait : déblocages par niveau (`musytaste/deblocages.py`, table `progression.deblocages`, section 6.3 de `docs/game-design.md`).
- Fait : cartes qui résistent (nombre de taps par rareté tiré à l'ouverture, `musytaste/resistance.py`, table `ouverture.taps_pour_retourner`, section 4.5 de `docs/game-design.md`).
- Fait : suppression du compte (zone « danger » de l'écran Compte, section « Joueurs » de l'onglet Administrateur, `musytaste/suppression.py`, fonctions SQL `supprimer_compte` et `supprimer_joueur_par_admin` ; section 7.3 de `docs/game-design.md`) et booster offert à un seul joueur depuis la même section (fonction SQL `offrir_booster`, section 4.1) ; tableau des joueurs avec cartes créées, boosters ouverts et dernière connexion (fonction SQL `liste_joueurs`).
- Fait : page Compte (profil avec contour d'XP et badge du niveau, sections « Statistiques », « Plateforme » et « Options » ; `musytaste/statistiques.py`, section 6.4 de `docs/game-design.md`).
- Fait : filtres de « Ma collection » en boutons-icônes (Type, Rareté, Palier ; `composant_filtres.py`, `collection.filtrer` étendu au palier), pastille et gommette du type, gommette « ×N », défilement des textes trop longs (section 2.3 de `docs/game-design.md`).
- Fait : connexion Spotify et import automatiques (accès gardé chiffré, `musytaste/chiffrement.py`, `musytaste/import_auto.py`, secret `SPOTIFY_CLE_CHIFFREMENT` ; import à chaque ouverture, suspendu au choix du joueur ; section 7.2 de `docs/game-design.md`), interrupteur de la création de cartes et journal des cartes créées dans l'onglet Administrateur (`ecran_creations.py`, `musytaste/journal.py`, section 2.6). L'import planifié sans visite attend l'accord de l'équipe.
- Fait : fenêtre « Gain de niveau » (passage de niveau, fonctionnalités débloquées, statistiques qui changent ; attend la fin d'un booster ; une seule fois grâce à `joueurs.niveau_annonce` ; `musytaste/montee_niveau.py`, section 6.3 de `docs/game-design.md`). Le booster du jour s'appelle désormais « booster horaire » dans tous les textes ; les noms internes (clés de réglages, fonctions, valeurs en base) gardent « quotidien » / « du jour » pour l'instant (section 11 de `docs/game-design.md`).
- Fait : récapitulatif d'absence (fenêtre « Pendant votre absence » au retour : cartes créées, cartes qui ont progressé, XP, boosters prêts ; `musytaste/recapitulatif.py`, colonnes `joueurs.recap_*` et fonctions SQL `prendre_recapitulatif` / `clore_recapitulatif` / `avancer_recapitulatif`, outil d'aperçu « Simuler une absence » ; section 2.3 de `docs/game-design.md`).
- Fait : booster d'écoute (un booster par tranche d'écoute valide, 120 min au niveau 1, calculé à l'import dans la même opération que l'enregistrement des écoutes ; onglets « Horaires » / « Écoute » de la section Boosters ; `musytaste/booster_ecoute.py`, fonction SQL `enregistrer_ecoutes_et_boosters`, table `boosters_ecoute` ; outil d'aperçu « Simuler des minutes d'écoute » ; sections 3, 4.1 et 8 de `docs/game-design.md`).
- En cours : statistiques du joueur (`musytaste/stats_joueur.py`, `stat_joueur(cle, niveau, reglages)`, table `progression.statistiques`, onglet « Niveau » de l'écran Compte ; section 6.6 de `docs/game-design.md`). Fait : cartes par booster, garanties, échanges et liste de souhaits (lecture seule). Fait aussi : recharge et réserve des boosters horaires (créneaux alignés sur minuit). Fait aussi : plafond de cartes créées par jour (tout ou rien par écoute) et chance d'obtenir une carte à sa création. Toute statistique se lit par `stat_joueur`, jamais directement dans les réglages.
- En cours : étape 3, maîtrise liée à l'écoute, pré-maîtrise, XP, niveaux, pseudo et Vinyles (doublons, bonus de booster) faits ; restent le bonus de maîtrise des doublons et la fabrication.
- Ensuite : étape 2 (outils de test manquants : avancer le temps, forcer un tirage), puis remise en ordre du dépôt (fusion dans `main`, contrôles automatiques).
