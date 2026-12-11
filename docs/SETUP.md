# Configuration de l'environnement de travail

Liste de contrôle à suivre une fois. Cochez au fur et à mesure.
Choix retenus : dépôt GitHub **public**, prototype en **Python + Streamlit**, aperçu sur **Streamlit Community Cloud**.

## 1. PC distant
- [x] Git installé et compte GitHub connecté (`gh auth status`).
- [x] Claude Code (application de bureau) ouvert sur le dossier `Musytaste` : il lit `CLAUDE.md`.
- [x] Dépôt Git local initialisé, branche `main`.
- [x] Python installé (3.14).
- [ ] Créer l'environnement Python du projet et installer les dépendances (voir section 4).
- [ ] Créer `.streamlit/secrets.toml` à partir de `.streamlit/secrets.toml.example` (jamais poussé).
- [ ] Empêcher la mise en veille du PC pendant les sessions (Windows : Écran et veille → Jamais sur secteur, ou option « garder éveillé » de l'application Claude).
- [ ] Optionnel : activer le contrôle à distance (Remote Control) dans les réglages Code de l'application Claude.

## 2. Dépôt GitHub (public)
Dépôt : https://github.com/croseEffysense-ui/Musytaste
Tout ce qui est poussé est visible par tous : jamais de secret, de vraie donnée d'écoute, ni d'image protégée par le droit d'auteur.
- [ ] Relier le dossier au dépôt et pousser le premier commit.
- [ ] Protéger `main` (Settings → Branches → Add rule, ou Rulesets) : demande de fusion obligatoire, contrôles au vert obligatoires, pas de force push. Gratuit sur un dépôt public.
- [ ] Activer Settings → Code security → **Secret scanning** et **Push protection** : GitHub bloque un envoi qui contient une clé.
- [ ] Ajouter les membres de l'équipe comme collaborateurs (Settings → Collaborators).
- [ ] Installer l'application GitHub Mobile sur les téléphones pour relire et fusionner.

## 3. Aperçu sur Streamlit Community Cloud
- [ ] Se connecter sur https://share.streamlit.io avec le compte GitHub.
- [ ] Créer l'app **principale** : dépôt `Musytaste`, branche `main`, fichier `app.py`. Son adresse fixe sert aussi d'adresse de retour Spotify. Provisoirement, l'app suit `feature/demo-booster` tant que cette branche n'est pas fusionnée dans `main`.
- [ ] Créer une app **de test** reliée à une branche `preview` : on y fusionne une branche à vérifier avant `main`.
- [ ] Dans les réglages avancés de chaque app : choisir la version de Python la plus proche de celle du PC, et coller le contenu de `secrets.toml` dans **Secrets**.
- [ ] Ajouter `MODE_APERCU = true` dans les secrets de l'app de test uniquement (outils de test visibles). Si `ADMIN_JOUEUR_ID` est aussi renseigné (section 8), seul l'administrateur connecté voit les outils de test (booster supplémentaire, écoutes simulées, XP, Vinyles) ; sinon, tout visiteur de l'app les voit.
- [ ] Optionnel : limiter l'accès à l'app aux e-mails de l'équipe (réglages de partage de l'app), surtout si des images prises sur le web sont affichées.
- [ ] Vérifier que les deux liens s'ouvrent bien depuis un téléphone et une tablette.

Limites à connaître :
- Le stockage de fichiers de l'app est effacé à chaque redémarrage : la progression des joueurs vit dans Supabase (section 7). Sans Supabase configuré, l'app garde les données en mémoire et les perd au redémarrage.
- L'app se met en veille après une période sans visite ; la première ouverture prend alors quelques secondes.
- Streamlit sert au prototype. L'app Android (lecture du morceau en cours) sera un projet séparé qui réutilisera la logique de jeu.

## 4. Environnement Python et contrôles automatiques
- [ ] Créer l'environnement virtuel : `python -m venv .venv`, puis l'activer.
- [ ] Installer les dépendances : `pip install -r requirements.txt`.
- [ ] Lancer l'app en local : `streamlit run app.py`.
- [ ] Lancer les tests : `pytest`.
- [ ] Ajouter un contrôle GitHub Actions qui lance `pytest` (tests, simulations, cohérence de `config/reglages.json`) à chaque demande de fusion.

## 5. Spotify (prototype, 5 personnes maximum)
- [ ] Sur https://developer.spotify.com/dashboard (compte Premium) : Create app, cocher **Web API**.
- [ ] Redirect URIs : l'adresse de l'app Streamlit principale (`https://….streamlit.app`) et, pour le PC, `http://127.0.0.1:8501` (Spotify refuse le mot `localhost`).
- [ ] User Management : ajouter les testeurs (5 maximum, propriétaire compris). C'est la seule invitation : pas de demande de compte dans l'app. Le joueur invité touche ensuite « Relier mon compte Spotify », depuis n'importe quel appareil, et son compte est créé à sa première connexion.
- [ ] Copier le **Client ID** (pas besoin du Client Secret : connexion PKCE) dans `.streamlit/secrets.toml` et dans les secrets de l'app Streamlit :
  ```toml
  [spotify]
  client_id = "…"
  redirect_uri = "http://127.0.0.1:8501"   # sur Streamlit Cloud : l'adresse https de l'app
  ```
- [ ] Créer la **clé de chiffrement** de l'accès Spotify gardé en base (secret `SPOTIFY_CLE_CHIFFREMENT`). La générer sur son PC, dans le dossier du projet :
  ```powershell
  .venv\Scripts\python.exe -c "from musytaste.chiffrement import generer_cle; print(generer_cle())"
  ```
  Copier la valeur affichée, sans la montrer à personne ni la coller ailleurs, dans `.streamlit/secrets.toml` et dans les secrets de **chaque** app Streamlit, en haut, hors de toute section :
  ```toml
  SPOTIFY_CLE_CHIFFREMENT = "valeur générée"
  ```
  Sans elle, l'accès Spotify n'est pas gardé : l'import automatique ne marche pas et l'onglet Administrateur le signale. Ne pas la changer ensuite : les accès gardés avec l'ancienne clé deviennent illisibles et chaque joueur doit relier son compte une fois. Les accès gardés en clair avant cette clé sont réécrits chiffrés au premier import, sans action du joueur.
- [ ] Tester : « Relier mon compte Spotify » (le même bouton pour un nouveau joueur invité et pour un joueur existant). Spotify s'ouvre **dans le même onglet** ; après accord, on revient sur l'app, dans ce même onglet. Si le navigateur bloque, le lien « Ouvrir Spotify dans un nouvel onglet » reste en secours.
- En local, ouvrir l'app par `http://127.0.0.1:8501` (et non `localhost`), sinon l'adresse de retour ne correspond pas.

Fonctionnement :
- La connexion Spotify retrouve le compte joueur (un compte Spotify = un joueur), qui reste connecté 30 jours grâce à un cookie. Elle crée le compte à la première connexion d'un compte Spotify invité (User Management) ; Spotify refuse les autres (parcours d'arrivée, section 6.5 du document de conception).
- Le joueur relie Spotify **une seule fois**. L'accès (jeton de renouvellement) est gardé dans Supabase, chiffré ; l'app le renouvelle elle-même. Spotify le limite à 180 jours après l'accord du joueur : il faut alors relier le compte à nouveau (la section « Plateforme » le demande).
- Les écoutes sont importées automatiquement à l'ouverture de l'app, sur toutes les pages, après l'affichage, au plus toutes les `catalogue.import_intervalle_minutes` (réglage du jeu). Seules les 50 dernières écoutes sont visibles à chaque import.
- Le joueur peut suspendre l'import (interrupteur de la section « Plateforme ») : la liaison reste en place. Il ne peut pas délier son compte Spotify pour l'instant.
- Le délai de 30 jours après avoir délié un compte est codé mais pas branché (pas de bouton « délier »).

## 6. Données et droits
- [ ] Aucun export d'écoute réel dans le dépôt.
- [ ] Aucune image prise sur le web dans le dépôt : visuels générés par l'app (initiales, couleur du genre, motif).

## 7. Base de données Supabase
- [ ] Créer un compte sur https://supabase.com (connexion avec GitHub possible), puis **New project** : région Europe (Paris ou Francfort), mot de passe de base généré et rangé dans un gestionnaire de mots de passe.
- [ ] Créer les tables : **SQL Editor → New query**, coller tout le contenu de `supabase/schema.sql`, **Run**. Vérifier dans **Table Editor** : `joueurs`, `collection`, `boosters`, `sessions`, `artistes`, `albums`, `morceaux`, `album_artistes`, `morceau_artistes`, `ecoutes`, `jetons_spotify`, `gains_xp`, `mouvements_vinyles`, `administrateur`, `reglages_modifies`, `historique_reglages`.
- Base déjà créée avant le catalogue dynamique : appliquer une fois `supabase/migrations/20261208120000_catalogue_dynamique.sql` (⚠️ efface joueurs, collections et boosters). Les migrations ne sont jamais lancées automatiquement.
- Base déjà créée avant la maîtrise : appliquer une fois `supabase/migrations/20261208180000_historique_maitrise.sql` (n'efface rien ; ajoute l'historique d'écoute et l'accès Spotify gardé). À faire avant de déployer le code qui l'utilise.
- Base déjà créée avant le compteur de tirages : appliquer une fois `supabase/migrations/20261209100000_rarete_tirages.sql` (⚠️ efface les collections et les boosters de tous les joueurs ; garde joueurs, sessions, accès Spotify et historique d'écoute ; tire une nouvelle rareté pour chaque carte et ajoute le compteur de tirages). À faire avant de déployer le code qui l'utilise.
- Base déjà créée avant les niveaux : appliquer une fois `supabase/migrations/20261210090000_niveaux_joueurs.sql` (n'efface rien ; ajoute le pseudo et l'XP des joueurs et le journal `gains_xp`). À faire avant de déployer le code qui l'utilise.
- Base déjà créée avant les Vinyles : appliquer une fois `supabase/migrations/20261211090000_vinyles.sql` (n'efface rien ; ajoute le solde de Vinyles des joueurs, le journal `mouvements_vinyles`, la clé des boosters et la fonction `ouvrir_booster`). À faire avant de déployer le code qui l'utilise : sans elle, l'ouverture d'un booster échoue.
- Base déjà créée avant l'écran « Réglages du jeu » : appliquer une fois `supabase/migrations/20261212090000_reglages_admin.sql` (n'efface rien ; ajoute les tables `administrateur`, `reglages_modifies`, `historique_reglages` et la fonction `modifier_reglages`). Sans elle, le jeu garde simplement les valeurs de `config/reglages.json` et l'écran ne peut rien enregistrer. Puis désigner l'administrateur (section 8).
- Base déjà créée avant la remise en ordre de décembre 2026, en deux temps :
  1. **avant** de déployer le code : appliquer une fois `supabase/migrations/20261213090000_base_de_donnees.sql` (n'efface aucune donnée de jeu ; ouverture d'un booster en une seule transaction avec tirages, premier tirage et XP ; index des clés étrangères ; contrôle du format des identifiants de carte ; supprime l'ancienne fonction `ajouter_carte` à 3 paramètres et un index en double). Elle garde l'ancienne `ouvrir_booster` pour l'app encore en ligne ;
  2. **après** le déploiement : appliquer une fois `supabase/migrations/20261213100000_nettoyage_apres_deploiement.sql` (supprime l'ancienne `ouvrir_booster` à 8 paramètres).
- Base déjà créée avant le parcours d'arrivée : appliquer une fois `supabase/migrations/20261215090000_parcours_arrivee.sql` (n'efface rien ; ajoute l'étape du parcours des joueurs, en plaçant les joueurs existants à l'étape finale, la table `demandes_compte`, la fonction `traiter_demande_compte` et la source d'XP `tutoriel`). La table `demandes_compte` et la fonction qu'elle ajoute sont supprimées ensuite par `20261218090000_sans_demandes_compte.sql`.
- Base déjà créée avant les deux boosters du jour : appliquer une fois `supabase/migrations/20261216090000_boosters_catalogue.sql` (n'efface rien ; accepte les types de booster `mon_catalogue` et `catalogue_commun`). À faire avant de déployer le code qui l'utilise : sans elle, l'ouverture d'un booster du jour échoue.
- Base déjà créée avant les boosters offerts par l'administrateur : appliquer une fois `supabase/migrations/20261217090000_boosters_offerts.sql` (n'efface rien ; ajoute la table `boosters_offerts` et la fonction `offrir_booster_a_tous`). À faire avant de déployer le code qui l'utilise : sans elle, la section Boosters ne peut plus lire les boosters offerts.
- Plus de demandes de compte : **après** avoir déployé le code qui ne les utilise plus, appliquer une fois `supabase/migrations/20261218090000_sans_demandes_compte.sql` (supprime la table `demandes_compte`, avec les adresses e-mail qu'elle gardait, et la fonction `traiter_demande_compte` ; irréversible ; aucune autre table touchée). Facultative pour le fonctionnement : le code ne lit plus cette table.
- Base déjà créée avant les cartes qui résistent : appliquer une fois `supabase/migrations/20261219090000_cartes_resistantes.sql` (n'efface rien ; ajoute la colonne `boosters.taps`, vide pour les boosters déjà ouverts, soit 1 tap par carte, et remplace la fonction `ouvrir_booster` par une version qui reçoit `p_taps`, avec une valeur par défaut : l'app encore en ligne continue de marcher). À faire **avant** de déployer le code qui l'utilise : sans elle, l'ouverture d'un booster échoue. Pas de nettoyage à faire ensuite.
- Base déjà créée avant la suppression du compte : appliquer une fois `supabase/migrations/20261220090000_suppression_compte.sql` (n'efface rien ; ajoute la table `comptes_supprimes` (rappels sans identité), les fonctions `supprimer_compte`, `supprimer_joueur_par_admin`, `effacer_rappels_suppression` et leur cœur `supprimer_joueur_et_donnees`, un index sur `collection (carte_id)`, retire à l'app le droit de supprimer une ligne de `joueurs`, et remplace `ouvrir_booster` par une version de même signature qui attend une suppression en cours). Peut être appliquée avant ou après le déploiement : sans elle, seule la suppression de compte échoue, avec un message. Si `20261218090000_sans_demandes_compte.sql` n'a pas encore été appliquée, l'appliquer aussi : la table `demandes_compte` garde des adresses e-mail.
- Base déjà créée avant le booster offert à un seul joueur : appliquer une fois `supabase/migrations/20261221090000_booster_offert_a_un_joueur.sql` (n'efface rien ; ajoute la fonction `offrir_booster`, qui vérifie l'administrateur). Peut être appliquée avant ou après le déploiement : sans elle, seul le don à un joueur échoue, avec un message.
- Base déjà créée avant le suivi des joueurs : appliquer une fois `supabase/migrations/20261222090000_suivi_des_joueurs.sql` (n'efface rien ; ajoute la colonne `joueurs.derniere_connexion`, remplie pour les joueurs existants avec leur dernière session ouverte, et la fonction `liste_joueurs`). Sans elle, le tableau de la section « Joueurs » ne s'affiche pas (le reste du jeu marche).
- Base déjà créée avant l'import automatique et le journal des cartes créées : appliquer une fois `supabase/migrations/20261223090000_import_auto_admin.sql` (n'efface rien ; ajoute la colonne `joueurs.import_auto` (activée pour tous), les fonctions `journal_cartes_creees` et `totaux_creations` réservées à l'administrateur, et des index sur la date de création et le créateur des cartes). À faire **avant** (ou juste après) le déploiement : sans elle, l'import automatique et le journal affichent « indisponible ». Ajouter aussi le secret `SPOTIFY_CLE_CHIFFREMENT` (section 5).
- Vérifications en lecture seule (tailles, index, cohérence XP et Vinyles, droits) : `supabase/diagnostic.sql`. Le SQL Editor n'affiche que le résultat de la **dernière** requête : sélectionner une requête à la fois avant **Run**.
- [ ] Récupérer dans **Project Settings → API Keys** (ou **API**) :
  - la **Project URL** (`https://xxxx.supabase.co`) ;
  - la clé **secret** (`sb_secret_…`) ou, sur un ancien projet, la clé **service_role**.
- [ ] Les coller dans `.streamlit/secrets.toml` et dans les secrets de chaque app Streamlit :
  ```toml
  [supabase]
  url = "https://xxxx.supabase.co"
  cle_secrete = "sb_secret_…"
  ```
- [ ] Vérifier : dans l'onglet Administrateur, la section « Base de données » n'indique plus « non configurée » ; après connexion Spotify et ouverture du booster, une ligne apparaît dans `joueurs`, `boosters` et `collection`.

Sécurité :
- La clé secrète donne tous les droits sur la base : uniquement dans les secrets, jamais dans le code, une capture d'écran ou un message.
- Les tables ont la sécurité par ligne (RLS) activée sans règle : la clé publique (anon / publishable) ne peut rien lire. Ne pas ajouter de règle sans en parler.
- Le projet gratuit se met en pause après une semaine sans activité : le relancer d'un clic depuis le tableau de bord Supabase.

Cache de lecture : le catalogue et l'historique d'écoute lus dans Supabase sont gardés en mémoire par l'app pendant `DUREE_CACHE_S` secondes (`musytaste/depot.py`, 60 s). Ce que l'app écrit elle-même vide le cache tout de suite ; une modification faite à la main dans Supabase peut mettre jusqu'à 60 s à apparaître.

Points connus, à traiter plus tard (analyse de la base, décembre 2026) :
- **Faux « booster en cours » (P6).** Pour qu'un joueur n'ouvre qu'un booster à la fois, la fonction `ouvrir_booster` verrouille sa ligne de `joueurs` sans attendre. Les fonctions `gagner_xp` et `mouvementer_vinyles` modifient aussi cette ligne : si l'une d'elles tourne au même instant (par exemple la synchronisation d'XP dans un autre onglet), l'ouverture est refusée avec « Un booster est déjà en cours d'ouverture » alors qu'aucun booster n'est ouvert. C'est rare, rien n'est perdu et un nouvel essai suffit. À prévoir : un verrou dédié aux boosters (`pg_try_advisory_xact_lock`) au lieu du verrou de la ligne du joueur.
- **Droits par défaut (P4).** Supabase donne par défaut tous les droits sur les nouvelles tables aux rôles `anon` et `authenticated` ; seule la RLS sans règle les empêche de lire ou d'écrire (elle ne couvre pas `truncate`, que l'API n'expose pas). Les jetons de renouvellement Spotify (`jetons_spotify`) sont désormais chiffrés par l'app (clé `SPOTIFY_CLE_CHIFFREMENT` dans les secrets). À prévoir : retirer explicitement ces droits (`revoke all … from anon, authenticated` et `alter default privileges`). Contrôle : requête « droits réels » de `supabase/diagnostic.sql`.
- **Migrations (P5).** Une base neuve se crée avec `supabase/schema.sql` seul ; les migrations ne servent qu'à mettre à jour une base existante (la première suppose déjà les tables `joueurs`, `collection`, `boosters`, `sessions`). Elles sont lancées à la main : rien n'enregistre lesquelles ont été appliquées. Deux d'entre elles effacent des données si on les relance (`20261208120000_catalogue_dynamique.sql`, `20261209100000_rarete_tirages.sql`) : ne jamais les relancer. À prévoir : une table des migrations appliquées, avec un garde-fou contre une deuxième exécution, ou la CLI Supabase.

## 8. Administrateur des réglages du jeu
La section « Réglages du jeu » (onglet **Administrateur**) modifie en direct les chiffres de `config/reglages.json`, sans redéployer. Il est réservé à un seul joueur, désigné à deux endroits qui doivent correspondre :
- [ ] Se connecter à l'app avec son compte Spotify, ouvrir l'écran Compte (toucher son pseudo) et copier l'**Identifiant joueur** affiché sous le pseudo (identifiant de la table `joueurs`, pas un secret).
- [ ] Dans les secrets de l'app Streamlit (et `.streamlit/secrets.toml` en local), ajouter en haut, hors de toute section :
  ```toml
  ADMIN_JOUEUR_ID = "identifiant copié"
  ```
  L'onglet « Administrateur » (réglages, état de la base, outils de test, toutes les cartes) n'apparaît que pour ce joueur.
- [ ] Dans Supabase, **SQL Editor → New query** (après la migration `20261212090000_reglages_admin.sql`) :
  ```sql
  insert into administrateur (joueur_id) values ('identifiant copié')
  on conflict (seul) do update set joueur_id = excluded.joueur_id;
  ```
  La base refuse toute modification venant d'un autre joueur, même si le code se trompait.

Fonctionnement :
- `config/reglages.json` reste la référence par défaut. Les valeurs modifiées sont gardées dans `reglages_modifies` et appliquées par-dessus ; chaque modification (ancienne et nouvelle valeur, auteur, date) est ajoutée à `historique_reglages`.
- Une modification s'applique à tous les joueurs au clic suivant (au plus 30 s sur une autre instance). Si Supabase est injoignable, ou si une valeur gardée n'est plus cohérente avec `reglages.json` après un déploiement, l'app retombe sur `reglages.json` et le signale dans l'écran.
- Avant d'enregistrer : types, bornes et règles de cohérence (`musytaste/coherence.py`, les mêmes que les tests). Les simulations ne sont pas relancées.
- Libellés, aides, bornes et sections de l'écran : `config/reglages_admin.json`. Un paramètre ajouté à `reglages.json` apparaît tout seul (section « Autres » tant qu'il n'a pas de section).
- Les tests et simulations (`pytest`) lisent toujours `reglages.json` seul.

Outils de l'administrateur (onglet **Administrateur**, réservés à l'administrateur, vérifié aussi par la base) :
- **Création de cartes** : interrupteur « Créer des cartes à partir des écoutes » (réglage `catalogue.creation_cartes_active`, aussi dans la section « Catalogue et import »). Désactivé : aucune nouvelle carte n'entre dans le catalogue ; les écoutes des cartes existantes comptent toujours pour la maîtrise, celles de morceaux nouveaux sont ignorées. Chaque changement est dans l'historique des réglages (auteur et date) ; les joueurs voient une ligne discrète dans « Plateforme ».
- **Journal des cartes créées** : date, créateur, type, nom et rareté, la plus récente d'abord ; filtres par joueur, type, rareté et période ; pages de `administration.journal_cartes_par_page` cartes ; totaux par joueur ; export CSV (au plus `administration.journal_export_max` cartes). Migration `20261223090000_import_auto_admin.sql` nécessaire (section 7).
