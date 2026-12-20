# Décisions prises pendant la construction

Choix faits là où la spécification ne tranchait pas, ou écarts assumés. Chaque fois : l'option la plus
simple qui respecte le mur de confidentialité (§12).

## Structure et technique

1. **Projet à la racine du dépôt** plutôt que dans un sous-dossier `dispatch-bot/` : le dépôt était vide
   et Railway déploie la racine sans réglage supplémentaire.
2. **Modules ajoutés** à la structure du §3, pour éviter les dépendances circulaires et la duplication :
   `bot/timeutil.py` (heure de Paris, nuits), `bot/messaging.py` (envois/éditions sûrs),
   `bot/services/lifecycle.py` (attribution, livraison, remise en diffusion, annulation, partagés par
   livreur/franchisé/dispatch), `bot/handlers/common.py` (contrôles, callbacks),
   `bot/handlers/messages.py` (aiguillage des messages ordinaires par rôle).
3. **Client Supabase asynchrone** (`acreate_client`) pour ne jamais bloquer la boucle du bot,
   et **`concurrent_updates` activé** : un appel Anthropic lent (jusqu'à ~40 s avec la nouvelle tentative)
   ne fige pas les autres utilisateurs. La sécurité des accès concurrents repose sur des mises à jour
   conditionnelles en base (`… WHERE status = …`), pas sur l'ordre de traitement.
4. **Idempotence** : chaque bouton passe par une mise à jour conditionnelle (draft `awaiting → confirmed`,
   course `assigned → delivered`, etc.). Un second appui ne fait rien et reçoit un message
   (« Déjà confirmée (course #142) », « Déjà livrée. »…).
5. **RLS activé sans politique** sur toutes les tables (fin de `schema.sql`). Les noms de tables et de colonnes
   sont inchangés. La clé `service_role` du bot contourne RLS ; la clé publique `anon` ne voit rien.
6. **`ANTHROPIC_MODEL` et `BAN_URL`** sont surchargeables par variable d'environnement (défauts = la spec),
   pour pouvoir changer de modèle ou suivre un déménagement de l'API Adresse sans toucher au code.
7. `.python-version` fixe Python 3.11 pour le build (Nixpacks, puis Railpack depuis novembre 2026 : `railpack.json` donne aussi la commande de démarrage).

## Nuits, récap et journal

8. **Fenêtre d'une nuit = de 6h (NIGHT_END_HOUR) le jour D à 6h le lendemain**, heure de Paris.
   C'est la seule définition qui respecte à la fois « livrée à 18h20 après envoi à 17h50 → comptée » et
   « livrée à 6h05 → nuit suivante », sans laisser de course livrée en journée hors de toute nuit.
   `NIGHT_START_HOUR` n'intervient donc pas dans le calcul (il reste lu et documenté).
9. Le journal automatique de 6h couvre la nuit qui vient de se terminer ; le CSV est nommé avec la date du
   matin (`journal_2026-09-04.csv` pour la nuit du 3 au 4). Le CSV n'est joint que s'il y a des livraisons.
10. La ligne « En attente : · En cours : » du récap n'apparaît que pour la nuit en cours (elle n'a pas de sens
    pour une nuit passée).
11. Prix dans le CSV au format français (`60,00`), pour Excel.

## Inscription

12. La colonne `role` étant `NOT NULL`, **l'utilisateur est créé dès le choix du rôle** (`pending`,
    état `awaiting_name`). Le dispatch n'est prévenu qu'après réception du nom. L'état `awaiting_role` est
    inutile : le bouton porte le rôle.
13. Refus : l'utilisateur et ses événements sont supprimés (contrainte de clé étrangère), un événement
    `user_rejected` sans `user_id` garde la trace.
14. Réactivation : l'utilisateur reçoit « ✅ Ton accès est rétabli. » suivi de son message de bienvenue.
15. Le compte dispatch qui écrit avant d'avoir fait `/start` reçoit « Envoie /start pour activer le dispatch. »

## Commandes (franchisé)

16. **Drafts** : un draft est écrit avant tout appel réseau (texte brut, ou `[vocal]`/`[photo]` avec le
    `file_id` pour pouvoir réécouter). Il sert à la première commande valide du message ; les commandes
    suivantes du même message ont chacune leur draft (même `raw_message`). Message sans commande valide →
    `expired` ; panne technique → `error`.
17. « Commande i sur N » numérote parmi toutes les commandes détectées dans le message, même si certaines sont
    refusées (le franchisé reçoit l'explication pour celles-ci à leur place).
18. **Correction** : `created_at` du draft est remis à maintenant au clic sur « Corriger » et à la nouvelle
    fiche, pour que les 15 minutes repartent. Si le message de correction ne donne aucune fiche valide, l'état
    `correcting` est conservé : le message suivant retente. L'ancienne fiche devient « ✏️ Fiche corrigée
    ci-dessous. ». Ouvrir une seconde correction remet la première fiche en attente.
19. Code postal écrit par le franchisé mais sans résultat BAN : nouvelle recherche sans `postcode=`
    (code postal erroné plutôt qu'adresse inexistante).
20. Doublon : comparaison des libellés BAN normalisés, courses annulées exclues.
21. Captures d'écran (§7.3 bis) : l'emporte sur le texte générique du §14 qui refusait les photos. Les images
    envoyées « en fichier » sont aussi acceptées.
22. Le message de suivi côté franchisé porte une seconde ligne `📍 adresse — prix` pour distinguer ses
    différentes courses. C'est toujours un seul message par course, édité.

## Diffusion

23. La vague n'augmente que si la vague précédente a touché au moins un livreur. Sans livreur éligible, on
    réessaie toutes les 2 minutes sans changer de vague.
24. **Dès qu'un livreur devient éligible** (position reçue, `/dispo`, livraison, « bientôt libre »,
    annulation, course retirée), les courses en attente qui n'avaient trouvé personne dans leur vague courante
    sont rediffusées aussitôt.
25. L'état « aucun livreur » affiché au franchisé est gardé en mémoire : après un redémarrage, au pire, son
    message repasse à « envoyée aux livreurs ». Si aucun livreur n'est même en service, le texte est celui de
    la confirmation (« enregistrée — aucun livreur en service… »).
26. **Remise en diffusion** (annulation livreur, « Remettre en diffusion » du dispatch, exclusion) : les autres
    livreurs redeviennent sollicitables (leurs lignes `broadcasts` sont supprimées). Le livreur retiré reste
    exclu de cette course (sa ligne est gardée, en vague 0).
27. Le livreur qui a annulé : la notification au franchisé est une édition de son message de course (§17,
    « jamais un nouveau message par événement »). Le livreur retiré ou libéré, lui, reçoit un nouveau message
    (il est sur la route).
28. `/dispo` avec une position encore fraîche (partage en direct toujours actif) remet en service tout de
    suite. Toute nouvelle position (pas une mise à jour) met en service ; les mises à jour de position en direct
    ne changent jamais `on_duty`, pour qu'un `/pause` reste une pause.
29. Un livreur en pause peut prendre une course d'une proposition reçue avant sa pause (seule la règle
    « 1 + 1 » est vérifiée).
30. Distance au moment du « Livré » : calculée seulement si la position a moins de 10 minutes.

## Dispatch

31. Notification d'attribution au format du §9.4 (`🚴 #142 — Franchisé 3 → Livreur 4 — Paris 12e — 60 €`),
    plus riche que celui du §13.
32. `/encours` : un seul message, avec sous la liste une rangée de boutons par course (numérotée).
    Chaque action demande une confirmation dans un nouveau message.
33. Annulation forcée d'une course en cours → `cancelled_on_site` (comme le demande le §13) : le livreur est
    prévenu, son `cancel_count` n'est pas touché.
34. Exclusion d'un franchisé : ses courses en attente sont annulées sans message (il n'en reçoit plus aucun).
    Exclusion d'un livreur : ses courses sont rediffusées ; il ne reçoit que « Ton accès a été retiré. ».
    Ses commandes Telegram sont retirées du menu.
35. Alerte « course bloquée » : une seule fois par attribution (une course réattribuée peut alerter à nouveau).
36. Le message d'erreur générique n'est pas envoyé au dispatch lui-même (il reçoit déjà « ⚠️ Erreur technique »).
    Une indisponibilité de l'API Anthropic est aussi signalée au dispatch.

## Rétention

37. Les colonnes `raw_message` et `content` étant `NOT NULL`, elles sont remplacées par `[effacé]`.
    Les drafts de plus de 90 jours sont effacés de la même façon (texte brut et extraction).

## Tests

38. `test_lock.py` et `test_scenarios.py` tournent contre une base de test Supabase (`SUPABASE_URL_TEST`) ou
    un PostgREST local (`POSTGREST_URL_TEST`) — c'est la même API que Supabase, et c'est le vrai code de
    `db.py` qui est exercé. Les scénarios pilotent le vrai bot contre un faux serveur Telegram.
39. Les essais manuels sur Telegram demandés au §16 restent à faire : ils ne sont pas possibles depuis
    l'environnement de construction. La checklist est dans le README.
40. L'API Adresse n'était pas joignable depuis l'environnement de construction : le format de ses réponses est
    vérifié par des réponses simulées, pas en direct.

## Déploiement

41. `railway.toml` fixe la région Amsterdam (`ams`, l'identifiant actuel de Railway) et une seule réplique. Amsterdam est
    proche des serveurs Telegram et de la base Supabase créée à Paris (`eu-west-3`) ; la région par défaut
    d'un nouveau compte Railway est en Californie, ce qui ajoutait ~150 ms à chaque requête en base.

## Lecture des commandes sans IA

42. **Mode `regles`** (`EXTRACTION_MODE`), demandé par l'exploitant : la lecture des commandes se fait par
    règles fixes (`bot/services/rules_extraction.py`), sans appel à une IA. Même interface et même
    validation que l'extraction IA ; la fiche de confirmation reste le garde-fou. Le mode `ia` reste
    disponible en changeant une variable.
43. En mode `regles`, les vocaux et les captures d'écran sont refusés poliment : les lire demanderait de
    l'IA (Whisper, vision). Le message de bienvenue du franchisé conseille de séparer les informations par
    des virgules, avec le code postal et le signe € — c'est un conseil, pas une obligation.
44. Un nombre suivi d'un mot (« 50 mousseux ») est une quantité, jamais un prix : sans €, ni « prix », ni
    nombre seul en fin de message, le bot répond qu'il manque le prix plutôt que de deviner.
45. Correctif : le SDK `anthropic` 1.x n'accepte plus `temperature` en argument ; il passe désormais par
    `extra_body`. Les deux premières commandes réelles avaient échoué pour cette raison.

## Modèle de commande et catalogue

46. **Modèle** : quantité, produit, prix total par ligne ; ligne vide ; commentaire. L'adresse n'était pas
    placée dans la demande : elle est attendue sur les lignes avant les produits (en pratique la 1re).
    Le prix de la course est la somme des lignes ; une ligne sans prix rend le total manquant.
47. Le modèle est lu **sans IA dans les deux modes**. Un message qui n'y correspond pas (texte libre,
    commandes à puces) retombe sur la lecture habituelle.
48. Le commentaire devient le complément d'adresse : comme le digicode, seul le livreur qui a pris la
    course le voit.
49. **Catalogue** (table `products`) : reconnaissance par nom normalisé, autre écriture, nom contenu dans
    le texte, puis faute de frappe proche (similarité de lettres, sans IA). Un mot qui désigne plusieurs
    produits est gardé tel quel avec un avertissement ; un produit inconnu aussi. Catalogue vide : aucun
    avertissement.
50. Pas de prix dans le catalogue : le franchisé donne le prix total de chaque ligne.

## Google Sheets

51. Liaison par **Google Apps Script** attaché à la feuille plutôt que par un compte de service Google
    Cloud : moins d'étapes pour l'exploitant, aucune clé Google à stocker. Le script est protégé par un
    secret partagé et ne sait qu'ajouter des lignes.
52. Une ligne par course **livrée**, mêmes colonnes que le CSV du journal. Envoi en arrière-plan après
    « Livré » : Google lent ou en panne ne ralentit jamais le livreur. Un échec écrit un événement
    `sheet_error` ; `/synchro` renvoie la nuit, le script ignorant les courses déjà présentes.
53. La rétention de 90 jours (§15) ne s'applique pas à la feuille : les compléments (digicodes) y restent
    tant que l'exploitant ne les efface pas.
52. **Feuille existante de l'exploitant** (« Dispatch », un onglet par jour, 40 lignes de commande, 3 produits
    par ligne, totaux au statut « OK ») : le script écrit dans ces onglets plutôt que dans un onglet « Courses »
    à part. L'onglet est celui de la nuit (même découpage que le récap). Une course livrée a le statut « OK » ;
    le mode de paiement, inconnu du bot, reste vide.
53. Le script est un projet **autonome** (script.google.com) qui ouvre la feuille par son identifiant : sur
    téléphone, le lien de la feuille ouvre l'appli Sheets, qui n'a pas le menu Extensions.
54. Noms : les listes de la feuille (PNO, Livreur A…) ne correspondent pas aux noms du bot. Une table
    PARAMETRES!Q:R, modifiable dans l'appli Sheets, fait la correspondance (nom du bot ou vrai nom → nom de la
    feuille). Sans correspondance, le nom du bot est écrit et se corrige avec le menu déroulant.
55. Produits : le bot redécoupe le texte des produits (« 2 DIV (60 €) + 1 KT (5 €) ») et met le nom exact du
    catalogue. Sans prix par ligne (commande en texte libre), le total va sur le premier produit : le total de
    la feuille reste juste.
56. Anti-doublon par une note « Bot #142 » sur la cellule Vendeur, invisible dans le tableau : pas de colonne
    ajoutée à la feuille.
57. **Vendeur = « TOTAL »**, demandé par l'exploitant, sur toutes les lignes de commande des 7 onglets. Le menu
    Vendeur accepte TOTAL (liste PARAMETRES!M4:M8, sans toucher à la liste des vendeurs). Une ligne dont seule
    la case Vendeur est remplie par « TOTAL » compte comme libre ; le script remet « TOTAL » dans les cases
    Vendeur vidées. La correspondance des noms ne sert plus qu'aux livreurs.

## Modification de la commande par le livreur

58. Bouton **✏️ Modifier la commande** sur la fiche du livreur, tant que la course est en cours (`assigned`).
    Tout se fait par boutons dans le même message : quantités ➖/➕, sélecteur des produits du catalogue,
    prix de ligne par pas de ±10/20/50 €. Taper un prix reste possible pendant le réglage d'une ligne.
59. Le brouillon de modification est gardé dans l'état de conversation du livreur (`editing_order`,
    30 minutes), comme les autres états : il survit à un redémarrage. Un bouton d'un éditeur expiré remet la
    fiche. Les appuis d'un même livreur passent par son verrou : pas de modification perdue en tapant vite.
60. Changer la quantité garde le prix à l'unité. Un produit ajouté arrive sans prix et son réglage s'ouvre
    tout de suite ; « Valider » est refusé tant qu'une ligne n'a pas de prix.
61. Les produits sont réécrits au format du modèle (« 3 DIV (90 €) + 1 KT (5 €) ») et le prix de la course
    devient la somme des lignes : récap, journal et Google Sheets suivent sans autre changement.
62. Le franchisé reçoit un **nouveau message** (« modifiée par … sur place », avec l'ancien prix) en plus de
    l'édition de son message de course : un changement d'argent ne doit pas passer inaperçu (exception
    assumée au principe « un seul message par course »). Le dispatch est prévenu ; un événement
    `course_modified` garde l'avant et l'après.
63. Fiche du livreur : un produit par ligne quand la commande en a plusieurs, plus lisible sur place.
64. **Prix de 10 en 10 €** (règle de l'exploitant) dans l'éditeur du livreur : boutons ±10/20/50 €, prix tapé
    refusé s'il n'est pas un multiple de 10, prix recalculé après ➖/➕ arrondi à 10 € près, et « Valider »
    refusé si une ligne modifiée garde un prix hors pas. Une commande ouverte puis validée sans changement
    n'est pas contrôlée (rien n'est enregistré).
65. La règle des 10 € vaut aussi pour les **commandes des franchisés** : total et prix de ligne écrits
    (« 1 KT (5 €) ») doivent être des multiples de 10 €. Sinon, pas de fiche : un message explique quoi
    corriger, comme pour une information manquante (le franchisé renvoie la commande, ou la corrige avec
    ✏️ Corriger). L'exemple du modèle passe à « 1 coca 10 ».

## Rechargement des livreurs

66. **Nouveau rôle « ravitailleur »** (inscription et validation comme les autres ; nom visible « Ravitailleur 1 »).
    `/recharge` est ouvert au ravitailleur et au dispatch. Livreurs et franchisés n'y ont pas accès.
67. Un rechargement = un livreur, un type (chargement, reprise, cash seul), un box (sauf cash seul), des
    quantités positives et le cash récupéré. Table `restocks` (migration 003) ; la reprise est rendue
    négative seulement dans la feuille, comme le veut le tableau (+ chargé / − repris).
68. Tout par boutons dans un seul message, brouillon dans l'état de conversation `restocking` (30 min), verrou
    par utilisateur. Seul le montant du cash peut être tapé. Pas de règle des 10 € sur le cash : c'est de
    l'argent récupéré, pas un prix.
69. Le livreur reçoit un message à chaque rechargement (il doit savoir ce qu'on lui a compté) ; le dispatch est
    prévenu quand c'est un ravitailleur qui saisit.
70. **Un seul script Google** pour les deux tableaux : les lignes `type: recharge` vont dans le tableau
    Rechargement (`RECHARGE_SPREADSHEET_ID`). Même secret, même adresse. Colonne du produit trouvée par son nom
    en ligne 2 ; un produit absent des colonnes est une erreur (rien n'est écrit à moitié). Ligne libre = rien
    entre C et T (un livreur ou un box laissé seul ne bloque pas la ligne). Anti-doublon par la note
    « Bot R#7 » sur la cellule Livreur.
71. Même découpage des nuits que les courses : un rechargement à 2h dans la nuit de lundi à mardi va dans « Lundi ».

## Pleins pouvoirs des franchisés

72. **Franchisés = administrateurs**, à la demande de l'exploitant : mêmes commandes que le dispatch (`/encours`,
    `/livreurs`, `/recap`, `/journal`, `/users`, `/recharge`, `/synchro`, `/exclure`, `/reactiver`, catalogue)
    et validation des inscriptions. C'est un choix assumé qui lève le mur de confidentialité du §12 pour eux :
    un franchisé voit les vrais noms dans `/users`. Personne ne peut s'exclure soi-même, ni exclure le dispatch.
    Les notifications automatiques (nouvelle inscription, course prise, erreurs, journal de 6h) restent
    envoyées au seul dispatch ; `/journal` est envoyé à celui qui le demande.
73. **`/livreurs`** : un admin met un livreur en service (🟢) ou en pause (⏸). Mis en service ainsi
    (`duty_forced`, migration 004), le livreur reçoit les courses même sans position partagée — proposées
    « distance inconnue », après les livreurs dont on connaît la position — et le contrôle des positions ne le
    met pas hors service. Son propre `/pause`, ou une pause par un admin, lève ce mode.
74. **👤 Attribuer** (dans `/encours`, et sur le message de course du franchisé) : l'admin choisit le livreur
    d'une course en attente, sans passer par « Je prends » ni par les vagues. Même verrou en base que la prise
    (`take_course`) : si un livreur a pris la course entre-temps, rien ne se passe. La règle « une course à la
    fois » ne s'applique pas à une attribution par un admin.
75. Sur son message de course, le franchisé a aussi **✏️ Modifier** (même éditeur que le livreur, course en
    attente ou en cours) et **📦 Livrée** (avec confirmation, comme dans `/encours`). Une modification par un
    admin prévient le livreur (nouveau message + fiche mise à jour) et le dispatch.
76. Au démarrage, les menus de commandes Telegram de tous les utilisateurs actifs sont remis à jour.

## Alerte d'arrivée

77. **« Le livreur arrive »** : à chaque position reçue, pour chaque course en cours du livreur, alerte au
    franchisé (nouveau message, pour qu'il sonne) et au dispatch quand la distance à l'adresse passe sous
    `ARRIVAL_NOTIFY_METERS` (500 m) **ou** le temps estimé sous `ARRIVAL_NOTIFY_MINUTES` (5 min). Une seule fois
    par attribution (événement `arrival_notified`, avec la date d'attribution : une course réattribuée peut
    alerter à nouveau).
78. Temps estimé = distance à vol d'oiseau / vitesse. La vitesse est mesurée entre les deux dernières positions
    (échantillon de 5 s à 10 min, entre 1 et 20 m/s) ; sinon 15 km/h, moyenne d'un deux-roues en ville. C'est
    une estimation : pas d'appel à un service d'itinéraires (coût, dépendance), la marge de 500 m / 5 min suffit.
79. Une erreur dans l'alerte n'interrompt jamais l'enregistrement de la position ni le « bientôt libre ».

## Alertes de stock

80. **Source du stock : l'onglet SOLDES du tableau Rechargement** (« stock actuel chez le livreur »), et non un
    calcul du bot : l'exploitant saisit aussi des mouvements et des ventes à la main dans les feuilles, que le
    bot ne voit pas. Le script Google répond à `action: stock` (même adresse, même secret), avec la table de
    noms PARAMETRES J/K du tableau Rechargement.
81. À l'attribution (prise par un livreur ou attribution par un admin) : alerte si la course prend tout ce qui
    reste d'un produit (« les 2 derniers »), plus qu'il n'en reste, ou un produit absent.
82. À la livraison : le stock est lu **avant** l'envoi de la vente à la feuille Dispatch (même tâche, dans cet
    ordre), puis on retire les quantités livrées ; à 0 ou moins : « n'a plus de … sur lui ». Limite connue : une
    vente précédente pas encore remontée dans SOLDES (IMPORTRANGE entre les feuilles) peut retarder une alerte.
83. Prévenus : franchisé de la course, livreur, ravitailleurs actifs et dispatch — celui qui recharge doit
    savoir. Les lectures se font en tâche de fond : la prise et la livraison ne sont jamais ralenties ni
    bloquées, et sans stock lisible il n'y a simplement pas d'alerte (`STOCK_ALERTS=0` pour couper).
84. **Stock calculé en parallèle des feuilles** (demande de l'exploitant : pas de retard). SOLDES ① dépend
    d'un IMPORTRANGE (ventes de la feuille Dispatch importées dans Rechargement) qui peut prendre du temps. Le
    script calcule donc lui-même, à chaque demande : chargé net (SOLDES ②, formules locales au tableau
    Rechargement, immédiates) − ventes au statut OK lues directement dans les 7 onglets de Dispatch (colonnes
    Produit/Qté 1 à 3). Nom du livreur comparé avec les deux tables de noms (Dispatch Q/R et Rechargement J/K).
    Sans section ②, repli sur SOLDES ①.
85. Le bot ajoute les mouvements qu'il connaît mais que les feuilles n'ont pas encore (« en vol ») : une vente
    est comptée dès la livraison et jusqu'à ce que la feuille confirme l'avoir écrite ; idem pour un
    rechargement. Un mouvement jamais confirmé (feuille injoignable) est gardé 2 h, le temps d'un /synchro.
86. À l'attribution, le stock disponible retire les quantités des autres courses du livreur, attribuées mais pas
    encore livrées (cas « 1 + 1 » ou attribution par un admin) : « c'est le dernier US » tient compte de ce qu'il
    doit déjà livrer.

## Noms de feuille

87. **Le nom d'un livreur (ou ravitailleur) dans le bot est son nom dans les feuilles** (« Livreur A »…),
    choisi par un admin parmi `LIVREUR_NAMES` / `RAVITAILLEUR_NAMES` : à la validation (premier nom libre
    proposé d'office + boutons pour changer) et à tout moment depuis `/livreurs` → 🏷. Plus de table de
    correspondance à tenir côté feuilles, donc plus d'incohérence entre bot, Dispatch et Rechargement.
88. Unicité : un nom porté par un autre utilisateur non exclu est refusé (🔒). Un exclu libère son nom.
    Liste vide (`LIVREUR_NAMES=-`) : ancien comportement « Livreur 1 », « Livreur 2 »…
89. Les lignes déjà écrites dans les feuilles gardent l'ancien nom ; le livreur est prévenu de son nouveau nom.

## Consultation du stock

90. **`/stock`** (admins et ravitailleurs) : boutons par box, « Tous les box », « Livreurs » ; `/stock box 1`
    répond directement. Lecture par le script (actions `stock_box` et `stock_livreurs`, même adresse et secret).
91. Box : ORGA ④ tel que calculé par la feuille. Ses sorties vers les livreurs (③) sont des formules locales
    au tableau Rechargement, donc immédiates ; le stock initial et les mouvements viennent du Compta par
    IMPORTRANGE mais changent rarement. Le bot retire en plus les rechargements qu'il n'a pas encore écrits
    (un chargement ôte au box ce qu'il donne au livreur, une reprise le lui rend).
92. « Tous les box » ajoute les produits dont le total (box + livreurs) est sous le seuil d'ORGA ⑤.
93. Livreurs : même calcul direct que pour les alertes (chargé net − ventes OK lues dans Dispatch), plus les
    mouvements du bot pas encore écrits.

## Paiement à la livraison

94. Le mode de paiement (**Espèces** / **Virement**, les deux valeurs de la liste PAIEMENT de la feuille) est
    demandé au moment du « 📦 Livré », par un second écran sur le même message (↩️ Retour possible) : un appui de
    plus, mais la caisse en dépend. Même choix pour un admin qui marque la course livrée. Stocké dans
    `courses.payment` (migration 005) ; les courses livrées avant restent sans mode.

## Caisse

95. **Cash qu'un livreur doit avoir** = ventes OK en espèces − dépenses (charges et avances sur paye) − cash
    récupéré : la définition de SOLDES ④, reprise telle quelle. Le script la calcule en direct (action
    `cash_livreurs`) à partir des 7 onglets de chaque fichier, sans IMPORTRANGE ; le bot ajoute ses mouvements
    en vol (livraison en espèces +, dépense −, cash récupéré −) avec le même registre que le stock (clé
    `cash:<livreur>`).
96. `/depense` écrit dans la zone DÉPENSES LIVREURS existante de l'onglet de la nuit (lignes 46 à 57, Type =
    « Charges » ou « Paye » comme la liste TYPE DÉPENSE), note « Bot D#… » contre les doublons, `/synchro` la
    renvoie. Les montants ne sont pas limités aux multiples de 10 € (essence à 37,50 €).
97. **💶 Récupérer** dans `/caisse` ne crée rien directement : il ouvre le rechargement « cash seulement »
    prérempli, pour que le ravitailleur confirme le montant réellement remis.

## Dispatch selon le stock

98. Le stock **reclasse** les livreurs, il n'en **exclut** aucun : la feuille peut être en retard ou incomplète,
    et une course ne doit jamais rester sans livreur à cause d'elle. Ordre : a tout → stock inconnu → manque
    quelque chose ; la distance départage dans chaque groupe. Produits absents des colonnes de la feuille :
    ignorés (sinon « coca » ferait passer tout le monde en « manque »).
99. Alerte « aucun livreur n'a tout » : une fois par course (mémoire du processus), aux ravitailleurs et au
    dispatch — pas au franchisé, qui n'y peut rien. Lecture de la feuille gardée 60 s et oubliée dès qu'un
    mouvement du bot est confirmé écrit, pour ne pas compter deux fois.

## Clôture de la semaine

100. `/cloture` est manuelle (rappel le lundi à 6h05) : une remise à zéro automatique effacerait une semaine
     dont le cash n'a pas été récupéré. Vérification d'abord, confirmation ensuite ; double appui refusé
     10 min.
101. Ordre du script : tout lire, **archiver** (copie des 3 fichiers dans Drive), puis écrire. Si la copie
     échoue, rien n'est effacé. Le stock initial du COMPTA n'est écrit qu'en colonnes B à P (A = formules).
102. Stock chez les livreurs **reporté** (ligne « Report clôture » sans box : compté dans le chargé net du
     livreur, pas dans les sorties des box). Cash des livreurs et reste du ravitailleur **non reportés** :
     pas de ligne propre pour le faire sans fausser charges ou récupérations ; ils sont signalés avant de
     confirmer et restent dans l'archive.
103. Après la clôture, le bot oublie ses mouvements en vol : ils appartenaient à la semaine archivée.

## Débrief de la journée et nom du reset

104. `/cloture` renommée **`/reset`** à la demande de l'exploitant ; l'ancien nom reste accepté (sans être
     affiché) pour ne pas surprendre. Le nom de l'action du script (`cloture`) ne change pas : pas besoin de
     recoller le script.
105. **`/close`** = débrief seulement : il ne met personne en pause et ne touche ni à la base ni aux feuilles.
     Journée visée : la nuit en cours ; en journée (entre fin et début de nuit), la nuit qui vient de finir,
     sauf si des courses ont déjà été livrées depuis la fin de nuit (activité de jour). Le cash à récupérer
     affiché est celui de la feuille, donc le cumul de la semaine, et il est présenté comme tel.
106. **Prix libre à la modification** (demande de l'exploitant) : ➖ / ➕ ne changent plus que la quantité ; le
     prix de la ligne n'est jamais recalculé (remplace le « prix unitaire gardé » des n° 60 et 64). Le livreur
     ou l'admin met le prix qu'il veut en touchant le produit ; la règle des 10 € reste.

## Moyen de déplacement

107. Trois modes, décidés par l'exploitant : **transport** (à pied et transports en commun, c'est pareil),
     **deux-roues**, **voiture**. Déclaré au `/dispo` par boutons sous le message (pas de message de plus) et
     retenu d'un jour sur l'autre ; un livreur sans mode est traité comme un deux-roues (comportement d'avant).
108. Dispatch : tri par **temps de trajet estimé** (transport : le plus court entre marcher à 4,5 km/h et
     10 min d'accès + métro à 25 km/h ; deux-roues : 20 km/h ; voiture : 4 min de stationnement + 17 km/h),
     et rayon de `TRANSPORT_MAX_KM` (5 km) pour un livreur en transport. Le classement selon le stock (n° 98)
     garde cet ordre dans chaque groupe.
109. **Métro reconnu sans historique de positions** : la position précédente et son heure (déjà en base)
     suffisent. Trou de 2 min 30 à 30 min + saut ≥ 800 m à 12–45 km/h + deux stations **différentes** à
     moins de 400 m (métro et RER seulement, données IDFM téléchargées au démarrage). Sans liste de stations,
     trou + saut + vitesse seuls. Seulement pendant une course attribuée avant le trou, et seulement sur des
     mises à jour de la position en direct (pas un nouveau partage après une pause).
110. **Véhicule** : 3 positions de suite > 25 km/h espacées de moins de 90 s (un livreur en métro n'envoie rien
     sous terre ; un bus dépasse rarement 25 km/h de façon continue). Limite connue : RER en surface.
     **À pied** : ≥ 4 positions, jamais > 8 km/h, constaté à la livraison (statistiques en mémoire, perdues à un
     redémarrage : alors pas de conclusion).
111. Le dispatch n'est prévenu que d'une **contradiction** (métro alors que deux-roues/voiture déclaré,
     véhicule alors que transport déclaré), une fois par course et par mode. Les autres détections sont
     seulement enregistrées (`courses.detected_mode`, événement `transport_detected`) et montrées au `/close`.

## Retirer quelqu'un

112. **`/supprimer`** en plus de `/exclure` : exclure garde le compte (réactivable) ; supprimer le passe au
     statut `deleted`, efface son vrai nom et son @pseudo, et **détache son identifiant Telegram** (rendu
     négatif) : un `/start` du même compte crée une inscription neuve, dans le rôle choisi. La ligne reste en
     base pour l'historique (courses, récap, journal), sans jamais apparaître dans les listes.
113. Retirer l'accès (les deux cas) : le bot **efface les messages qu'il a envoyés** à la personne. Il note
     chaque message envoyé à un utilisateur (hors dispatch) dans `bot_messages`, gardés 48 h (limite de
     Telegram pour qu'un bot efface un message) ; l'effacement se fait par lots de 100. Ensuite
     `messaging.send` n'envoie plus rien à un compte exclu ou supprimé (sauf l'avis de retrait lui-même).
114. `/exclure` renommée **`/bannir`** à la demande de l'exploitant (l'ancien nom reste accepté). Un banni ne
     reçoit plus aucune réponse, même à `/start` : la conversation est morte pour lui. Telegram ne permet pas
     à un bot de se cacher d'un utilisateur précis ; un nouveau compte Telegram reste bloqué à la validation.

## Positions des livreurs pour le dispatch

115. La position garde **en direct / fixe** (`live`) et la **fin du partage** choisie dans Telegram
     (`live_until`, calculée au premier message : heure + `live_period` ; « sans fin » = vide). Une mise à jour
     en direct ne touche pas `live_until`. Une position fixe envoyée pour se mettre en service prévient le
     dispatch immédiatement (le livreur, lui, était déjà prévenu).
116. **📍** envoie un *venue* Telegram (point + titre + adresse) : ouvrable dans Maps d'un appui, sans lien
     externe. Adresse la plus proche par l'API Adresse (`/reverse/`, même adresse de base que la recherche) ;
     sans réponse, les coordonnées.
117. Silence de position : alerte au dispatch et rappel au livreur à `POSITION_ALERT_MINUTES` (10 min), une
     fois par position (mémoire du processus), avant la sortie de service à 30 min, elle aussi signalée
     maintenant au dispatch. Vérification toutes les 2 min au lieu de 5. Un livreur mis en service par un
     admin (sans position) n'est jamais concerné.
118. **Partage « jusqu'à ce que je l'arrête »** plutôt que 8 heures : Telegram n'autorise aucun bot à lancer le
     partage en direct (ni un bouton qui le ferait) ; le bouton « envoyer ma position » ne donne qu'une position
     fixe, à revalider sans cesse (refusé par l'exploitant). Le livreur partage donc une seule fois, sans fin ;
     `/dispo` le met ensuite en service directement. Marche à suivre dans la bienvenue et `/dispo`, relance
     3 min après un `/dispo` resté sans position (job par livreur, remplacé à chaque `/dispo`), dispatch prévenu.

## Récap de ventes

119. **`/ventes`** : un admin colle un récap (un bloc par livreur, une ligne « paiement quantité produit prix »).
     Tout ou rien : la moindre ligne incomprise bloque l'ajout et chaque problème est listé avec son numéro de
     ligne. Aperçu puis confirmation, parce que ça écrit de l'argent dans le tableau.
120. Une vente = une ligne OK dans l'onglet de la nuit (paiement par ligne, le mode peut varier), numéro
     « V<id> » en note contre les doublons, adresse « Récap ventes ». Enregistrées aussi en base (`sales`)
     pour `/synchro`. Livreur reconnu par son nom de feuille (`LIVREUR_NAMES`) ou son nom dans le bot
     (« A » suffit pour « Livreur A ») ; s'il a un compte, ses ventes comptent « en vol » (stock, espèces)
     jusqu'à confirmation de la feuille. Même règle des 10 € que les commandes.
121. `/ventes` : **espèces par défaut** (demande de l'exploitant) ; « CB » ou « virement » se précise sur la
     ligne, à n'importe quelle place avant le prix. CB est enregistré comme virement (paiement non liquide) :
     la liste PAIEMENT de la feuille n'a que Espèces et Virement, et la caisse ne compte que les espèces.
122. `/ventes` accepte **0 €** (produit offert, demande de l'exploitant) : la ligne part dans la feuille avec un
     prix 0 et sort du stock du livreur, sans rien ajouter à sa caisse. Les autres prix restent de 10 en 10 €.
     Migration 010 : `sales.price >= 0`.

## Rechargement en texte

123. **`/ravi N`** : le format de `/ventes` appliqué aux rechargements (demande de l'exploitant). « N » désigne le
     ravitailleur (`RAVITAILLEUR_NAMES` ou nom dans le bot) ; son nom va en colonne T même si c'est un admin qui
     saisit (`restocks.ravitailleur_name`), et la ligne lui est attribuée s'il a un compte. Un bloc avec des
     quantités positives et négatives donne deux rechargements (chargement, reprise) ; le cash va sur le premier.
     Livreur de la feuille sans compte bot accepté (`restocks.livreur_id` facultatif, `livreur_name`).
124. **`/swipe`** : transfert de produits d'un livreur à un autre (demande de l'exploitant, « swipe »). Un swipe
     = **une ligne** du tableau Rechargement, comme l'exploitant la saisirait à la main : colonne A celui qui
     donne, box « Swipe » (pas un vrai box : ORGA ③ filtre par nom de box), quantités positives, colonne T
     (Ravitailleur, dont le menu propose aussi les livreurs) celui qui reçoit. SOLDES ② :
     `SUMIFS(A=livreur, B<>"Swipe") − SUMIFS(A=livreur, B="Swipe") + SUMIFS(T=livreur, B="Swipe")` par onglet ;
     SOLDES ① = ② − vendu. Une première version écrivait deux lignes (−/+) : refusée par l'exploitant, aucun
     gain de temps à la main. En base : `restocks.kind = 'swipe'`, `to_livreur_id` / `to_livreur_name`
     (migration 012) ; le bot compte le transfert chez les deux livreurs tant que la feuille ne l'a pas.
     « tout » prend le stock du livreur lu dans le tableau au moment de l'aperçu ; un stock insuffisant est
     signalé dans l'aperçu sans bloquer (le tableau peut avoir du retard).
125. **`/ventes lundi`** (alias `/vente`) : pour un récap saisi après 6 h, le lendemain ou plus tard (demande de
     l'exploitant). Le jour désigne la dernière nuit de ce jour de la semaine, celle en cours comprise
     (« hier » et les abréviations « lun », « dim »… acceptés) ; jamais une nuit future. La nuit est gardée
     dans `sales.night` (migration 013), pas recalculée depuis `created_at` : `/synchro` (qui reprend les
     ventes saisies pendant la nuit en cours) les renvoie à l'onglet choisi, où la note « Bot #V… » évite
     les doublons. Après un `/reset`, un jour de la semaine passée tombe dans l'onglet vidé de la nouvelle
     semaine : le stock et la caisse du livreur restent justes (le report de clôture ne comptait pas ces
     ventes), seul le chiffre de la semaine se décale ; l'aperçu montre la date de la nuit.
126. **Cash dans un Swipe** (signalé par l'exploitant : 350 € swipés de A vers D « disparaissaient » ; la
     colonne C comptait comme cash récupéré par le ravitailleur chez A, sans rien ajouter chez D). SOLDES ④
     D = `SUMIF(A=livreur; C) − SUMIFS(C; T=livreur; B="Swipe")` par onglet : le livreur de la colonne T doit le
     cash à son tour. Le script (`cashLivreurs_`) fait le même calcul ; la somme des « récupérés » reste
     celle du ravitailleur (+350 chez A, −350 chez D), donc RAVI du Compta n'est pas faussé. `/swipe` accepte
     « cash 350 » (avec ou sans produits) ; le bot compte ce cash chez les deux livreurs en attendant la feuille.
127. **Prénoms entre parenthèses** (« Livreur A (Ketur) », demande de l'exploitant qui se perdait entre A, B, C…).
     Les noms des feuilles ne changent pas (toutes les formules en dépendent) ; le prénom est ajouté au moment
     de l'envoi (`messaging` : texte, boutons, titre des points sur la carte, journal), donc tous les messages,
     présents et futurs, le portent sans retoucher chaque texte. Pas dans les exemples `<code>` (on recopierait
     « Livreur A (Ketur) »), ni deux fois. Source : `users.real_name`, sauf prénom fixé par `/prenom` (table
     `prenoms`, migration 014) — seul moyen pour un livreur des feuilles sans compte. Gardé en mémoire
     (démarrage, toutes les 2 min, après `/prenom`). Les lectures de texte acceptent le prénom seul ou le nom
     affiché avec sa parenthèse.
128. **Le franchisé choisit son livreur** (demande de l'exploitant) : à la confirmation, la fiche propose les
     livreurs en service (libres triés par temps de trajet, puis ceux en livraison) et « Au plus proche ».
     Le choix passe par le même verrou que « Je prends » (`take_course`) puis `after_assignment` : le livreur
     reçoit la fiche complète même s'il a déjà une course. Une course reçue pendant une livraison lui est
     renvoyée quand il valide (ou qu'on annule) la course en cours, avec un nouveau `assigned_at` ; l'alerte
     « bloquée » ne regarde que la course la plus ancienne de chaque livreur. Garde-fous : sans choix en
     `PICK_TIMEOUT_MINUTES` la course part en diffusion (une commande oubliée serait pire qu'un mauvais
     livreur) ; l'attente est en mémoire (après un redémarrage, diffusion) ; `kick_pending` ne diffuse pas une
     course en attente de choix. Réglable : `FRANCHISE_PICKS_LIVREUR=0` revient à la diffusion seule.
129. **Pas de zéros affichés** (demande de l'exploitant : « Livreur A 0 MSX ça sert à rien », pareil pour les
     ventes). `/stock` ne cite plus les produits à 0 ni les livreurs sans rien ; « Sous le seuil » (`/stock`,
     `/close`) ne cite que les produits encore en stock — un produit jamais stocké (KT, 3F…) restait sinon en
     « rupture 0 » à chaque fois ; `/caisse`, `/macaisse`, `/close` et l'aperçu de `/ventes` taisent les montants
     à 0 € (virement, payes, rechargements…) et les livreurs sans mouvement. Les alertes d'événement (« n'a
     plus de DIV sur lui ») restent. Dans les feuilles, format qui masque 0 sur la valeur du stock (Compta) et
     la caisse des livreurs (SOLDES ④).
130. **« OK » / « Modif » et dernier mot au franchisé** (demande de l'exploitant). « OK » valide la course en
     cours (la plus ancienne du livreur) ; seuls « OK », « OK CB », « OK virement » comptent, pour qu'un « ok
     merci » ne livre rien. Une course suivante ne peut pas être validée avant (bouton « Livré » refusé). Une
     modification par le livreur n'est plus appliquée tout de suite : `courses.pending_edit` (migration 015),
     envoyée au franchisé avec ✅ / ❌ ; la livraison n'attend pas (le livreur enchaîne), mais l'écriture dans
     la feuille, le stock et la caisse en vol attendent la décision (sinon la feuille, qui refuse les doublons,
     garderait l'ancienne version). Les admins (dispatch, franchisés sur une autre course) modifient toujours
     directement.
131. **Rappel au franchisé** d'une « Modif » sans réponse (demande de l'exploitant) : 10 min, puis toutes les
     30 min, 3 fois au plus (job toutes les 2 min, rappels comptés par événement `edit_reminder` liés à la
     modification en cours : une nouvelle modification repart de zéro). Chaque rappel porte ✅ / ❌ ; au 3e, le
     dispatch est prévenu (la course manque au tableau tant que personne ne décide).
132. **Goûts (variantes) hors compta** (demande de l'exploitant : même coût, même revente, mais savoir quel goût
     il reste chez chaque livreur). Pas de produit par goût ni de quantité par goût (trop lourd et vite faux) :
     `products.variants` (liste éditable par `/gouts`) et `livreur_variants` (le livreur en a / n'en a plus,
     migration 016), clé = nom de feuille pour couvrir les livreurs sans compte. Les feuilles ne changent pas :
     le catalogue trouve déjà « MSX » dans « MSX banane ». Sources de vérité légères : /ravi coche, le livreur
     décoche, un produit épuisé décoche tout. Utilisé là où ça aide le choix : liste des livreurs du franchisé
     (✅/❌, tri), /stock, /gouts.
133. **Le dispatch commande aussi** (demande de l'exploitant, « grand admin, tous les droits ») : ses messages
     libres partent dans le circuit franchisé (`franchise.on_message`) au lieu du rappel des commandes ; les
     contrôles « franchisé » acceptent le dispatch (`common.can_order`, `require(role="franchise")`). La course a
     le dispatch pour franchisé ; pas d'avis « 🆕 » à lui-même. Il reçoit une copie de chaque message relayé
     franchisé ↔ livreur (pas des siens).
134. **✏️ Modifier un produit** (demande de l'exploitant : on pouvait supprimer, pas modifier). Une ligne à
     renvoyer, au même format que l'ajout : « Nom : surnoms » remplace tout (la ligne actuelle est donnée en
     `<code>` pour la copier), « + surnoms » ajoute. Un nom déjà pris est refusé ; un surnom partagé est
     signalé comme à l'ajout. Renommer met à jour les goûts cochés chez les livreurs ; le message rappelle que
     le nom doit rester celui des colonnes des feuilles.
135. **Livreurs : tout par boutons** (demande de l'exploitant : « pas tout le monde est à l'aise avec
     l'informatique »). Menu de gros boutons en bas de l'écran (ReplyKeyboard persistant, envoyé à la validation,
     à /start, /aide, /dispo, /pause), qui passe avant tout état en cours ; les messages parlent des boutons
     plutôt que des commandes. Transport : question séparée, un bouton par ligne en toutes lettres (les trois
     boutons côte à côte étaient coupés et sans explication), confirmation en clair.
136. **/encours plus complet, menus toujours à jour** (demande de l'exploitant : savoir combien de courses ont été
     livrées). « En ce moment » ajoute la nuit en cours, les livrées (nombre, montant, 💵/💳, par livreur) et les
     annulées. Le bouton « Menu » de Telegram n'était mis à jour qu'au /start : au démarrage du bot, la liste des
     commandes de chaque utilisateur actif est renvoyée (tâche de fond, sans retarder le démarrage).
137. **Fin de service d'un livreur** (demande de l'exploitant : « /close suivi du livreur »). Même commande que
     le débrief : `/close` seul = la journée, `/close <livreur>` = ce livreur (nom ou prénom, comme /ventes) ; un
     livreur qui fait /close (ou 🏁 dans son menu) termine son propre service. Il passe hors service (comme
     /pause) ; la nuit est celle du débrief (`closing_night`). Stock et cash viennent des mêmes lectures que
     /stock et /caisse (avec ce que le bot compte en attendant la feuille) ; feuille illisible : dit tel quel.
138. **Prise et livraison : de vrais messages** (demande de l'exploitant : « pas de notification quand le livreur
     prend la commande, ni quand elle est effectuée »). La fiche du franchisé était seulement modifiée — une
     modification ne sonne pas sur le téléphone. Le franchisé reçoit maintenant un nouveau message à la prise
     (« 🚴 Ta course #12 est prise par … — il est en route ») et à la livraison (« ✅ Ta course #12 est
     livrée … »). Les avis du dispatch sont réécrits en clair, avec l'adresse (« 🚴 Course #12 prise par … »,
     « ✅ Course #12 livrée par … »). Le dispatch qui commande lui-même ne reçoit pas deux fois la même chose.

139. **`/ventes` : adresse devant la vente** (demande de l'exploitant : « Adresse : quantité produit prix »).
     Ce qui précède le dernier « : » d'une ligne de vente est l'adresse, gardée avec la vente (colonne
     `sales.address`, migration 017) et écrite dans la colonne Adresse de la feuille Dispatch ; sans adresse,
     « Récap ventes » comme avant. Si ce qui précède « : » est un livreur (« Livreur A : 2 US 60 »), c'est le
     livreur, pas une adresse. La reconnaissance des produits n'est pas touchée.

140. **`/ventes` : charges et paye** (demande de l'exploitant : « charge = un prix … même principe pour paye »).
     Une ligne `charge = 20 [motif]` / `paye = 100` (aussi `charge 20`, `payé: 40`, ou au bout d'une ligne de
     vente avec « = ») devient une dépense du livreur du bloc : table `expenses`, zone DÉPENSES LIVREURS de
     l'onglet de la nuit choisie. Pour un livreur des feuilles sans compte, la dépense garde son nom
     (`expenses.livreur_id` devient facultatif, `livreur_name` et `night` ajoutés : migration 018). Au milieu
     d'une ligne, le « = » est obligatoire, pour ne pas lire « rue de la Charge 12 » comme une dépense.

141. **Double appui sur ✅ et écritures refusées par un tableau** (signalé par l'exploitant : un rechargement
     `/ravi` absent du tableau). Deux appuis rapprochés sur ✅ de `/ravi`, `/ventes` ou `/swipe`
     enregistraient deux fois la même chose : l'état de l'aperçu est maintenant pris sous un verrou par
     utilisateur (`common.claim_state`), le second appui reçoit « expiré ». Une écriture refusée par un
     tableau (ex. produit sans colonne dans le tableau Rechargement) n'apparaissait que dans les journaux :
     le job `sheet_errors` (chaque minute) la signale au dispatch, avec la raison et le rappel de /synchro.

142. **Box « Stock antérieur »** (demande de l'exploitant : une option à part pour le stock de la semaine d'avant,
     plutôt qu'une ligne de report posée sur un box). 5ᵉ valeur de `Lst_Box` (PARAMETRES F8 du tableau
     Rechargement). Produits : comptés chez le livreur (SOLDES ② prend toutes les lignes sauf Swipe), aucun box ne
     bouge (ORGA ③ ne compte que Box 1 à 3). Cash en colonne C : encore sur le livreur, donc retiré du « cash
     récupéré » (SOLDES ④ D35:D40 et `cashLivreurs_`). La clôture écrit ses lignes « Report clôture » avec ce box.

143. **Alerte « sur place »** (demande de l'exploitant : être averti quand le livreur est à l'adresse). En plus de
     « il arrive » (500 m ou 5 min), une alerte au franchisé et au dispatch quand le livreur est à moins de
     `ARRIVAL_ONSITE_METERS` (80 m par défaut : en dessous, le GPS en ville n'est plus fiable) de l'adresse, une
     fois par course (événement `onsite_notified`). Arrivé directement sur place, « il arrive » n'est plus envoyé.

144. **Stock déclaré par le livreur** (demande de l'exploitant : au début du service il écrit ce qu'il a et
     confirme ; à la fin, il confirme ce qu'il lui reste). Une déclaration par nuit et par moment (début, fin),
     table `stock_declarations` (migration 019) : stock du tableau au moment de la question (`expected`), stock
     confirmé (`items`). Le bouton « ✅ C'est exact » évite de tout retaper quand le tableau est juste. Pas de
     blocage des courses (un livreur en service doit pouvoir recevoir ses courses) : à la place, relance et
     dispatch prévenu au bout de 10 min. Les déclarations ne modifient pas les tableaux : elles servent à repérer
     les écarts.

145. **Pas de course avant le stock confirmé** (demande de l'exploitant, qui revient sur le « pas de blocage » de
     la 144). Un livreur dont la déclaration de début de service est demandée et pas confirmée cette nuit est
     retiré de la diffusion et du choix du franchisé (`declare.blocked_ids`) ; à la confirmation, `kick_pending`.
     Sans question posée (feuille illisible, livreur mis en service par un admin), personne n'est bloqué.
     L'attribution manuelle par un admin reste possible. `STOCK_DECLARATION=0` coupe la fonction.

146. **Délai annoncé par le livreur** (demande de l'exploitant : « renseigner le temps qu'il met… pour que les
     franchisés soient au courant », sans que ce soit lourd). Après la prise : un message avec 7 boutons (5 min à
     1 h), un appui → franchisé et dispatch prévenus avec l'heure prévue, fiche du franchisé mise à jour ; un
     autre appui = nouveau délai. Remis à zéro si la course est réattribuée. Migration 020.

147. **Délai écrit, pas de boutons** (l'exploitant : « je ne veux pas de fourchette… qu'il écrive le temps
     précis »). Les boutons 5 min à 1 h de la 146 sont remplacés par la saisie libre (`47`, `47 min`, `1h10`, de
     1 à 300 min), reconnue sans état de conversation : un livreur qui n'est dans aucune autre saisie et qui a une
     course en cours. Le premier temps va à la course sans délai, un nouveau temps corrige (« Nouveau délai »).

148. **Changer l'adresse d'une course** (l'exploitant : « contraignant de supprimer la commande pour en faire une
     autre »). Bouton 📍 Adresse (franchisé de la course, admins), course en attente ou prise : nouvelle adresse
     géocodée et contrôlée comme à la commande (zone), aperçu, ✅. Livreur prévenu par un vrai message + fiche
     éditée ; propositions ouvertes éditées (même bouton « Je prends ») ; événement `address_changed`. Les
     alertes d'arrivée retiennent l'adresse : une adresse changée les relance.

149. **Fiche utilisateur dans /users** (l'exploitant : « quand on clique sur utilisateur, on devrait pouvoir les
     modifier à notre guise »). La liste détaillée reste, chaque personne devient un bouton vers sa fiche
     (`handlers/user_card.py`) : nom, prénom, rôle, service, position, bannir / réactiver / supprimer (ces trois
     réutilisent les écrans de confirmation existants). Changer de rôle suit l'inscription : premier nom de
     feuille libre sinon « Rôle N », courses d'un livreur relâchées, commandes et menu renvoyés. Un admin ne
     modifie pas sa propre fiche (évite de se retirer ses droits).

150. **Menu admin par chapitres** (l'exploitant : « organisés par chapitre »). Le ☰ admin passait à 23
     entrées à plat ; il en garde 4 à 6, le reste est rangé dans `/menu` (`handlers/menu.py`) : 🚚 Courses,
     🛵 Livreurs, 👥 Utilisateurs, 📦 Stock, 💶 Argent, 📊 Bilans. Un bouton construit un message « /commande »
     et appelle le handler de la commande : aucun comportement en double à maintenir. Le menu du livreur et
     celui du ravitailleur ne changent pas.

151. **Fiche course unique** (inventaire, point 3). Le message de course du franchisé et la fiche ouverte depuis
     `/encours` utilisent le même clavier (`keyboards.course_card`) ; `/encours` n'a plus qu'un bouton par
     course. **🔄 Changer de livreur** sur une course prise : `lifecycle.reassign` change le livreur par une mise
     à jour conditionnelle (statut `assigned` ET ancien livreur), sans repasser par la diffusion, puis réutilise
     `after_assignment` (fiche, délai demandé, franchisé et dispatch prévenus) ; « Rediffuser » devient une option
     de cette liste. **🕐 Heure** souhaitée modifiable (`requested_time`, texte libre, « - » l'enlève), appliquée
     sans aperçu car sans risque. Pas de migration.

152. **Droits des franchisés** (inventaire, point 5 ; l'exploitant n'a pas tranché, les deux choix recommandés
     sont appliqués). `common.is_dispatch` : accès des personnes (valider, bannir, réactiver, supprimer, rôle, noms,
     prénoms), `/synchro` et `/reset` réservés au dispatch. Les franchisés gardent le reste, `/encours` complet
     compris (choix de l'exploitant). Boutons masqués pour eux (fiche, /users, /menu) et refus « 🔒 Réservé au
     dispatch » si la commande est tapée.

153. **/synchro d'une nuit passée** (point 4). Une nuit va dans l'onglet de son jour : seules les nuits de la
     semaine en cours sont acceptées (fin après le dernier événement `cloture`, six jours au plus), sinon elle
     écraserait la nuit du même jour.

154. **Colonnes de calcul protégées** (point 4). Protection Google Sheets « avertissement seulement » sur les colonnes
     masquées des onglets visibles (pas de blocage : le script tourne sous le compte du propriétaire et
     l'exploitant garde la main). Posées une fois par l'API ; `protegerCalculs` (script) les repose sans doublon.

155. **/ravi : oubli demandé, pas annulé** (l'exploitant : « au lieu d'annuler, ça doit juste me proposer pour
     quel livreur… pour quel box »). Produits avant tout nom de livreur → bloc sans livreur ; box absent → plus une
     erreur. `restock_text.missing` trouve la première chose à demander ; boutons `rvf:` (ravitailleur pour un
     admin, livreur, box), puis aperçu habituel. Le box choisi vaut pour les blocs suivants sans box, comme dans
     le texte.

156. **Stock manquant : pas de prise** (l'exploitant a choisi « bloquer, l'admin peut forcer »). Revient sur la
     tolérance de la décision « dispatch selon le stock » : un livreur à qui il manque un produit d'après le
     tableau ne reçoit plus la proposition et « Je prends » est refusé (dispatch prévenu, il peut 👤 Attribuer).
     Stock inconnu, feuille illisible ou alertes coupées : personne n'est bloqué.

157. **Courses à la suite, sans limite** (choix de l'exploitant). La règle « aucune course, ou une et bientôt
     libre » disparaît : `MAX_COURSES_PER_LIVREUR` (0 = sans limite). Les livreurs libres ou bientôt libres
     passent avant les occupés.

158. **Avis à tous les franchisés** (choix « tout sauf messages privés »). `notify_dispatch` copie aux franchisés
     actifs (`team`), sans l'auteur ni le franchisé de la course (`skip`) ; les actions du dispatch, qui ne lui
     envoyaient rien, partent maintenant aux franchisés (`dispatch=False`). Exclus : messages relayés, erreurs et
     alertes techniques, inscriptions, accès. Les boutons restent au dispatch.

159. **Appli Dispatch (mini-application Telegram)** (l'exploitant : « ça doit ressembler à une application, pas une
     messagerie… un menu déroulant sur la gauche… le livreur A a 4 adresses mais il n'est en cours que pour une »).
     Servie par le bot lui-même (aiohttp à côté du polling, `PORT`, domaine Railway) : pas de second service à
     déployer. Page unique sans framework (`bot/static/app.html`), API `bot/web.py` authentifiée par la signature
     `initData` de Telegram. Écran principal : une seule adresse par livreur (sa plus ancienne course, comme pour
     « OK »), heure écrite par le livreur sinon estimée (distance + moyen de déplacement). Les actions réutilisent
     `dispatch.apply_override`, `dispatch.assign_course`, `course_time.apply`, `address.lookup/apply`,
     `dispatch.set_duty` ; le reste ouvre la commande dans le chat. Admins et franchisés : même menu.

160. **Avis : l'essentiel en message, le reste dans le fil** (« trop d'informations envoyées »). Table `feed` ;
     `notify_dispatch(important=…)` ; `users.notify_level` (« essentiel » par défaut, « tout » au choix dans l'appli).
     « Bot démarré » et les avis de routine (créée, prise, délai, arrivée, livrée…) ne sonnent plus.

161. **Tout depuis l'appli** (l'exploitant : « fais en sorte qu'on puisse tout faire depuis l'appli »). Chaque
     fonction du chat est coupée en « préparer » / « enregistrer », appelées par le chat et par l'appli :
     `franchise.analyse` / `create_course` / `send_to_livreur`, `restock_text.prepare` / `commit`,
     `swipe.prepare` / `commit`, `sales.prepare` / `commit`, `cash.save_expense`, `dispatch.ban_user` /
     `unban_user` / `delete_user` / `set_sheet_name`, `onboarding.approve_user` / `reject_user`,
     `user_card.rename` / `set_prenom`, `cloture.precheck` / `run`. Les résultats en lecture (débrief, fin de
     service, synchro, récap) passent par la commande du chat dont la réponse est capturée et affichée dans
     l'appli. Le catalogue (`/produits`, goûts) n'est pas dans l'appli : il demande l'accord de l'exploitant.

162. **Appli des livreurs « Mes courses »** (l'exploitant : « le plus simpliste possible pour eux, mais exhaustif…
     limite leur parler comme des enfants »). Page séparée (`/livreur`, `bot/web_livreur.py`), même serveur et
     même signature Telegram. Choix : quatre onglets seulement, gros boutons en capitales, tutoiement et phrases
     courtes, étapes numérotées pour la course en cours, une seule adresse à la fois, compteurs − / + au lieu de
     taper (stock, modification), phrases toutes prêtes pour écrire au franchisé, prix de 10 en 10 €. Le
     partage de la position en direct reste dans le chat (une mini-appli ne peut pas le faire en continu) :
     l'appli explique comment, en 4 étapes. Découpages : `livreur.take_course`, `livreur.request_edit`,
     `set_eta(course_id=…)`, `declare.confirm` ; les réponses du chat (délai, message relayé, fin de service)
     sont capturées par `web.with_capture` et affichées dans l'appli.

163. **Appli des ravitailleurs « Ravitaillement »** (« fais la même chose pour les ravitailleurs »). Page `/ravi`,
     `bot/web_ravi.py`. Le formulaire (livreur, box, compteurs, cash) est réécrit en texte /ravi ou /swipe et
     passe par `restock_text.prepare/commit` et `swipe.prepare/commit` : une seule logique de lecture et
     d'enregistrement. Le stock du box est indiqué à côté de chaque produit mais ne limite pas le chargement
     (le tableau peut être en retard sur la réalité).

164. **Adresses partagées entre franchisés** (l'exploitant : « ils doivent accéder même aux adresses qu'eux n'ont
     pas envoyées… entre franchisés on s'entraide »). C'était déjà le cas dans l'appli Dispatch (toutes les
     courses, tous les détails, mêmes actions) ; ajout d'un repère ⭐ sur ses propres commandes et d'un filtre
     « Toutes / Les miennes » (par défaut : toutes) pour s'y retrouver.

165. **Catalogue dans l'appli** (accord explicite de l'exploitant : « ajoute aussi la gestion du catalogue dans
     l'appli », conformément à la règle du catalogue). Mêmes droits que `/produits` (dispatch et franchisés) et
     même code : `dispatch.add_catalog_products`, `edit_catalog_product`, `delete_catalog_product`,
     `variants.set_variants` (les goûts retirés disparaissent aussi chez les livreurs). Développé et testé
     uniquement sur la base de test locale, avec des produits fictifs ; le catalogue de production n'a été ni
     lu ni modifié.

166. **Trafic en temps réel avec TomTom, pas Waze** (l'exploitant : « relier Waze… avoir le temps réel »). Waze
     n'expose aucune donnée de trajet à une application tierce (kit réservé à des partenaires, applis natives) ;
     le bouton Waze reste pour la navigation. À la place : position en direct Telegram + TomTom Routing API
     (`traffic=true`, voiture ou deux-roues) toutes les `TRAFFIC_REFRESH_MINUTES`, seulement pour la course en
     cours de chaque livreur, position fraîche, pas sur place (150 m) — pour rester dans le quota gratuit.
     Résultat en mémoire (`services/traffic.py`) ; alerte de retard ≥ 10 min sur l'heure annoncée, une fois par
     course et par annonce. Sans clé, rien ne change.

167. **Transports d'Île-de-France avec IDFM (PRIM)** (l'exploitant : « une variante pour les transports en
     Île-de-France ? »). TomTom ne calcule pas les transports en commun : pour les livreurs en mode « transport »,
     calculateur d'itinéraires Navitia d'IDFM (`journeys`, `data_freshness=realtime`, clé dans l'en-tête `apikey`).
     Arrivée = `arrival_date_time` du trajet ; étapes simplifiées pour le livreur (ligne, direction, arrêts,
     marche, attente) ; nombre de perturbations signalé. Adresse de l'API réglable (`IDFM_URL`) au cas où PRIM la
     change. Sans clé, rien ne change.

168. **Caisse des livreurs au jour le jour** (l'exploitant : « je veux des comptes journaliers… une ligne avec
     l'argent de la veille si elle ne l'a pas donné au ravitailleur, l'argent encaissé aujourd'hui, les charges,
     et par soustraction ce qui lui reste »). Le total de la semaine (script `cash_livreurs`) reste la référence ;
     les mouvements de la nuit en cours sont relus dans la base (livraisons en espèces, ventes et dépenses de la
     nuit — `night` choisie ou, sinon, date de création —, cash remis, transferts) et « reste d'avant » = total −
     mouvements du jour. Pas de changement du script Google à redéployer. Une saisie faite à la main dans la
     feuille pour aujourd'hui compte dans « reste d'avant ».

169. **Adresses en cours : les produits, pas le franchisé** (l'exploitant : « le nom des franchisés… aucun
     intérêt ; je préfère voir quels produits sont en cours de vente »). Appli Dispatch (Sur la route, Toutes les
     livraisons en cours, cartes de courses) et `/encours` : le nom du franchisé est remplacé par les produits
     de la commande (🛍). Les franchisés gardent « ⭐ ta commande » / « ⭐ Les miennes » pour reconnaître les leurs.

170. **Barres des tableaux au jour le jour** (l'exploitant : « lundi reste fixe sur lundi, mardi prend en compte
     lundi et se fixe sur mardi… » ; choix : un bloc par onglet du jour, recalculé si on corrige un jour passé,
     stock et argent des livreurs, SOLDES gardé). Nouvel onglet JOURS (Rechargement) en cascade : chaque jour =
     la veille + les mouvements du jour ; les ventes sont filtrées par la colonne Jour d'IMPORT, les dépenses par
     jour viennent d'un petit tableau ajouté à Dispatch BASE (O9:V16) importé dans Rechargement. Les barres des
     onglets du jour des deux tableaux lisent leur bloc. Aucune formule existante hors des barres n'a changé ;
     contrôle : Dimanche de JOURS = SOLDES (stock ① et cash ④). Un stock négatif un jour donné signale une vente
     notée avant le rechargement correspondant (rechargement noté un jour plus tard).

171. **Espace « 💼 Ravi » : registre d'argent du ravitailleur** (l'exploitant : « un vrai espace de gestion de ce
     qu'il a récupéré, ce qu'il lui reste… souvent des problèmes »). Choix de l'exploitant : registre dans le bot
     (table `ravi_moves`) recopié dans COMPTA RAVI, contrôle de caisse, solde visible (lecture seule) par le
     ravitailleur, espace réservé au dispatch. Le cash récupéré vient des rechargements du bot (attribué au
     ravitailleur nommé dans /ravi, sinon à celui qui a saisi s'il est ravitailleur ; sinon « sans ravitailleur »).
     Le solde part du dernier « départ » (fixé, calé sur un contrôle, ou reporté au reset), ce qui garde le registre
     d'une semaine à l'autre alors que RAVI est vidé au reset. Bug corrigé au passage : le reste chez le ravitailleur
     calculé par le script retirait aussi les dépôts (qui s'ajoutent) ; le bot n'utilise plus ce chiffre.

172. **Report du reset toujours dans Lundi.** Un reset fait avant 6h le lundi (encore la nuit de dimanche) écrivait
     les lignes « Report clôture » dans l'onglet Dimanche ; les soldes jour par jour (JOURS, en cascade depuis
     lundi) ne voyaient ce stock qu'en fin de semaine, d'où des stocks négatifs du lundi au samedi. Le report va
     désormais toujours dans Lundi ; les lignes de la semaine en cours ont été déplacées de Dimanche à Lundi à la
     demande de l'exploitant.

173. **Notifications « pro » des livreurs sans passer par les stores** (l'exploitant : « des vraies notifications
     comme Uber Eats » ; la plupart des livreurs sont sur iPhone, pas d'App Store). Une appli web installable ne
     ferait pas mieux sur iPhone (ni sonnerie ni boutons) : on reste sur Telegram, qui permet une sonnerie
     personnalisée par conversation. Pour qu'elle veuille dire « course », les messages secondaires aux livreurs
     partent sans bruit. Carte de course lisible sur l'écran verrouillé, relance à 45 s, écran plein qui sonne
     quand l'appli est ouverte, raccourci sur l'écran d'accueil (icône scooter choisie par l'exploitant) via le lien
     direct de l'appli. Limite assumée : sur iPhone, c'est un bandeau (persistant), jamais un écran d'appel.

174. **Les écritures refusées par le tableau sont rattrapées toutes seules.** Le 17/10, pendant que le code secret
     du script ne correspondait plus, trois courses et un rechargement livrés le soir n'ont pas été écrits ; ils
     n'existaient que dans le bot jusqu'à une /synchro manuelle, oubliée. Désormais un job renvoie, une à une,
     toutes les 10 minutes, chaque écriture signalée par un `sheet_error` et pas encore rattrapée (événement
     `sheet_resent`), et le dispatch voit ce qui a été rattrapé. Limité à 36 h et à la semaine en cours : une
     erreur ancienne et oubliée ne doit pas ressurgir d'un coup dans un tableau déjà corrigé à la main.

175. **Le livreur donne son temps pour prendre une course, et confirme 3 fois ce qu'il a donné** (l'exploitant :
     les livreurs ne mettent pas leur temps, et se trompent de produit, une bouteille plus chère donnée à la
     place d'une autre ; « il faut vraiment les infantiliser », « qu'il appuie 3 fois sur valider »). Prendre une
     course = écrire son temps **précis** après « JE LA PRENDS » (l'exploitant refuse les tranches de temps : des
     boutons 10/15/20 min… ont été essayés puis retirés) ; la course est à lui quand il l'a écrit, donc entre deux
     livreurs le premier qui écrit son temps l'a. Une course attribuée par un admin ou un franchisé ne se valide
     pas sans temps. Avant le paiement, le récapitulatif
     « Tu es sûr d'avoir donné : … » demande trois « OUI » (bouton grisé un instant dans l'appli, pour qu'il lise),
     ou « NON, je corrige » qui ouvre la modification (le franchisé garde le dernier mot). « OK CB » ne saute plus
     ces étapes. Les admins qui marquent une course livrée ne sont pas concernés.

176. **Âge des positions en heures et jours ; demander au livreur d'activer sa position** (l'exploitant : « au
     lieu de 800 minutes », et « s'il n'a pas sa position en temps réel, lui envoyer un pop-up »). Un bot ne peut
     pas activer la position à la place du livreur (règle de Telegram) : il reçoit une notification qui sonne
     avec la marche à suivre, à la demande du dispatch (📍 sur un livreur sans position à jour), au plus une par
     2 minutes. Pas d'envoi automatique : c'est le dispatch qui décide (les alertes de position perdue existent
     déjà pour les livreurs en service).

177. **Un produit non reconnu bloque au lieu d'avertir** (l'exploitant : « même des produits qui n'existent pas
     sont rentrés dans le tableau dispatch ; je veux une sécurité »). Choix de l'exploitant : blocage jusqu'à
     correction, sans exception pour le dispatch ; les produits ambigus (plusieurs possibles) bloquent aussi ;
     une faute de frappe proche d'un seul produit reste acceptée (le nom exact s'affiche avant validation).
     Appliqué aux commandes (chat et appli), aux modifications (livreur, admin), à `/ventes` (déjà le cas) et
     en dernier filet avant le tableau (la course n'est pas écrite, le dispatch est prévenu). Le catalogue
     lui-même (noms, surnoms) n'est pas touché par cette évolution.

178. **Écran Stock : recharger / décharger d'un geste, et l'argent de chaque livreur** (l'exploitant). Toucher un
     livreur ou une box ouvre les actions (recharger, décharger des produits, décharger de l'argent) avec le
     formulaire de rechargement déjà rempli : même enregistrement que 🔄 Recharger (récap puis ✅). L'argent
     affiché est celui de l'écran Argent (tableau + mouvements du bot) ; s'il est illisible, le stock s'affiche
     quand même, sans montant.

179. **Argent du ravitailleur : les tableaux font foi, dans les deux sens** (l'exploitant : « ce que je note dans
     l'un est automatiquement pris en compte dans l'autre »). L'espace 💼 Ravi lit le cash récupéré dans le
     Rechargement et les mouvements dans l'onglet RAVI du Compta : une saisie à la main dans un tableau compte
     comme une saisie du bot. Ce que l'appli écrit (rechargements, mouvements) part dans les tableaux comme avant ;
     en attendant, ⏳ et compté une seule fois (repéré par la note « Bot R# » / « Bot V# »). Le Compta comptait le
     cash récupéré moins le report de début de semaine (SOLDES D) : il lit maintenant une colonne « Cash remis »
     (SOLDES G), le cash réellement remis, sans report ni swipe. Fixer le solde de départ écrit l'écart dans RAVI
     au lieu d'un départ caché dans le bot. Aucun produit n'est lu ni envoyé.

180. **/ventes : l'adresse seule sur la ligne au-dessus de la vente** (l'exploitant écrit naturellement l'adresse,
     puis la vente en dessous ; « 27 rue … 94360 » était lu comme 27 fois un produit inconnu à 94 360 €). Une ligne
     reconnue comme adresse (code postal à 5 chiffres ou mot de voie) va à la vente suivante ; deux lignes
     d'adresse se recollent. Garde-fous : une ligne « quantité produit prix » reste une vente (le produit inconnu
     bloque toujours, règle 177), sauf si son « prix » est un code postal ; une adresse sans vente en dessous est
     une erreur. Le catalogue n'est pas touché.

181. **Onglet ⚡ Actions : corriger ou supprimer ce qui a été saisi** (l'exploitant : « l'historique des actions et
     pouvoir modifier »). Choix de l'exploitant : rechargements (et swipes), ventes, dépenses, argent du ravi ;
     corriger ET supprimer ; depuis le dernier reset (ce qui est encore dans les tableaux). Réservé au dispatch.
     Le tableau d'abord : si sa ligne ne peut pas être corrigée (script pas à jour, injoignable), la base ne change
     pas, pour que les deux restent d'accord. Suppression réelle en base (rien d'autre n'y renvoie), anciennes
     valeurs gardées dans le journal. Produits choisis dans le catalogue, jamais tapés (règle 177). Le livreur
     n'est pas prévenu d'une correction (c'est le dispatch qui rectifie une erreur de saisie).

182. **/ventes : « adresse quantité produit prix » sur une ligne, sans « : »** (l'exploitant écrit
     « 27 rue … 94360 1 [produit] 60€ »). Le bot lisait 27 fois un « produit » dont le nom contenait l'adresse
     (le catalogue reconnaît un nom contenu dans le texte) : refus, ou pire 27 unités. La vente est maintenant
     cherchée au premier nombre suivi exactement d'un produit du catalogue et d'un prix ; ce qui précède est
     l'adresse. Jamais un nom de livreur ; un produit inconnu reste bloqué et est signalé seul.

183. **/ventes : le prénom du client devant l'adresse** (l'exploitant colle « Karim : 27 rue … 94360 1 [produit]
     60€ » et devait effacer le prénom et les deux-points à chaque fois). Le prénom passait pour l'adresse et le
     reste pour une vente illisible. Maintenant, si ce qui suit les deux-points contient une adresse (puis la vente,
     ou la vente sur la ligne d'en dessous), le prénom est gardé entre parenthèses à la fin de l'adresse
     (« 27 rue … 94360 (Karim) »). Mêmes garde-fous que la règle 182.

184. **/ventes : plusieurs produits et parenthèses sur une ligne** (l'exploitant écrit les produits et le prix sur
     la même ligne, parfois entre parenthèses). Choix de l'exploitant : les quatre écritures (plusieurs produits
     et un prix, prix entre parenthèses, vente entre parenthèses, un prix par produit) ; un prix pour tout va sur
     le premier produit, les suivants à 0 € « compris », comme pour les courses. Sans « + », la ligne n'est coupée
     en plusieurs produits que si chaque morceau est exactement un produit du catalogue ; un produit inconnu ou
     un prix hors pas de 10 € bloque toute la ligne.

185. **/ventes : une ligne fausse ne bloque plus tout le récap** (l'exploitant : « seulement celles qui sont
     concernées doivent être réécrites »). Les bonnes lignes sont dans l'aperçu ; les fausses (avec l'adresse
     écrite au-dessus, le cas échéant) sont listées et recopiées sous le nom de leur livreur. Renvoyées corrigées,
     elles rejoignent le récap qui attend (le livreur est sous-entendu s'il n'y en a qu'un) ; ✅ ajoute les
     bonnes tout de suite et le bot attend les corrigées. Rien n'est jamais ajouté sans ✅, et une ligne fausse
     n'est jamais ajoutée à moitié (une ligne à plusieurs produits reste entière).

186. **/ventes, lignes à corriger : présentation simplifiée** (l'exploitant : « un peu brouillon, je ne comprends
     pas trop »). Deux messages au lieu d'un : ce qui est prêt (avec ✅ « Ajouter les lignes prêtes »), puis les
     erreurs. Chaque erreur est sous sa ligne, en clair (« « KT » n'est pas dans le catalogue des produits », « le
     prix doit être rond ») au lieu de « ligne 5 : … » ; une adresse est montrée avec sa vente, un livreur inconnu
     avec ses lignes (une seule erreur, pas une par ligne). Le bloc à copier est un bloc Telegram (bouton Copier).

187. **/ventes : bouton ➕ Charge / paye sur l'aperçu** (l'exploitant oublie parfois de les mettre dans la liste).
     Troisième bouton entre ✅ et ❌ : le livreur (boutons, s'il y en a plusieurs dans le récap), puis le texte
     (« charge 20 essence », « paye 100 ») ; ajouté au même récap qui attend, comme une ligne corrigée. Le récap
     n'est enregistré qu'au ✅ ; les lignes encore à corriger le restent.

188. **Appli Dispatch : 4 onglets en bas au lieu du menu ☰** (l'exploitant : « la rendre le plus simple
     possible »). Courses (En direct + à attribuer / en cours / livrées), Livreurs, Argent (caisse, ravitailleur,
     bilan), Plus (stock, produits, historique = activité + corriger une saisie, équipe, réglages). Plus de menu à
     ouvrir : chaque écran courant est à un geste. Les anciens noms d'écran restent compris (« home », « cash »,
     « feed »… mènent au bon onglet).

189. **Appli Dispatch : bouton ➕ sur tous les écrans**. Les saisies courantes (commande, récap de ventes, charge /
     paye, rechargement, cash récupéré, transfert) étaient rangées dans des sous-menus différents ; elles sont
     maintenant à deux touches de n'importe quel écran. « Nouvelle commande » n'apparaît que pour qui peut commander.

190. **Appli Dispatch : une fiche livreur unique**. Avant, il fallait passer par Livreurs (position, service),
     Stock (ce qu'il a) et Caisse (son argent). La fiche réunit tout, avec les actions directes ; son stock et son
     argent sont lus pour lui seul (section `livreur` : une lecture de stock + la caisse), la fiche s'ouvre tout de
     suite et se complète quand le tableau répond (ou affiche un avertissement s'il ne répond pas).

191. **Appli Dispatch : récap de ventes guidé, et vérifié pendant la frappe**. Le formulaire fabrique exactement le
     texte de `/ventes` (même lecture, mêmes contrôles côté serveur) à partir de choix touchés : produits de la
     liste, prix en boutons. Le mode « coller » interroge le serveur 0,45 s après la dernière frappe
     (`sales_check`) et montre ✅ / ❌ par ligne, avec les mêmes raisons en clair que le chat. Un livreur par
     formulaire (pour plusieurs livreurs d'un coup : coller une liste).

192. **Appli Dispatch : l'écran En direct aide à décider**. Livreur conseillé sur chaque course à attribuer (calcul
     de `pick.options`, sans lire le tableau pour rester rapide à chaque rafraîchissement, 6 courses au plus) ;
     au moment d'attribuer, classement complet avec le stock du tableau (8 s au plus, sinon l'ordre des distances).
     Rouge : course à attribuer depuis 10 min et plus, livreur en retard sur son heure d'arrivée. Recherche dans
     toutes les courses de la nuit. Rafraîchissement toutes les 6 s au lieu de 10, suspendu pendant la frappe.

193. **Appli Dispatch : onglet 📊 Compta** (l'exploitant : CA, camembert, bénéfice, coût des investissements).
     Choix de l'exploitant : CA, bénéfice, dépenses et invest, où est l'argent ; la semaine depuis le reset ; les
     prix d'achat sont dans le tableau Compta (onglet STOCK, ligne 3) — lus par le script (`compta_prices`), jamais
     recopiés dans le catalogue. Deux résultats : le bénéfice (marge sur ce qui est vendu) et la trésorerie (invest
     compris), pour ne pas compter deux fois le stock acheté. Camemberts : 7 parts au plus + « Autres », palette
     validée (daltonisme, clair / sombre), légende avec chaque montant et pourcentage.

194. **Appli du ravitailleur : tournée, réassort, compte RAVI** (l'exploitant : « pousser les fonctions
     ravitailleur au max, bien avoir avec le tableau RAVI »). Tournée triée par urgence (cash ≥ 300 €, 3 articles
     ou moins, plus rien) avec l'itinéraire ; réassort d'après les seuils déjà dans le tableau Rechargement
     (ORGA ⑤), quantité proposée = de quoi revenir à deux fois le seuil, coût avec les prix d'achat du Compta (gardés
     10 min) ; son compte est celui de l'espace 💼 Ravi du dispatch (même lecture de RAVI), avec ⏳. Les lectures
     du tableau se font l'une après l'autre (verrou du script).

195. **Dépenses et remises du ravitailleur : avec photo, validées par le dispatch** (choix de l'exploitant). Le
     ravitailleur ne note plus rien directement dans son compte : charge, invest et « remis » sont des propositions
     (`status = 'proposed'`), hors de son solde et de RAVI jusqu'à ✅ du dispatch (chat ou appli) ; refusées, elles
     restent dans la base (`refused`) sans jamais compter. Photo du ticket gardée chez Telegram (`photo_file_id`),
     affichée dans l'appli à la demande. Les mouvements notés par le dispatch lui-même restent directs.

196. **Compta : les tableaux font foi, toutes les charges déduites** (l'exploitant : « sur mon tableau Compta il reste
     200 € de bénéfice car ça déduit aussi les charges que le ravitailleur a eues ; sur la mini-application on ne
     peut pas les voir »). Les charges et la paye des livreurs (lignes 46 à 57 des onglets du jour), les ventes et
     les lignes RAVI tapées à la main comptent : ce que le tableau a en plus du bot apparaît sur sa propre ligne
     (« tapé dans le tableau »). Une ligne RAVI sans nom de ravitailleur n'est plus ignorée : elle compte dans le
     Compta, et dans le compte du seul ravitailleur nommé cette semaine. Le bénéfice net est affiché ligne par
     ligne (CA − prix d'achat − charges − paye − charges du ravitailleur) ; l'invest n'est pas déduit, comme dans
     le tableau Compta. « Trésorerie » devient « Reste en caisse ».

197. **Appli Dispatch : habillage « Apple »** (l'exploitant : « elle est trop statique… ce qui rend une application
     facile, c'est le visuel ; les gens aiment Apple pour ce côté facile : les icônes, l'architecture, la
     typographie »). Seule l'apparence change, pas le fonctionnement : icônes au trait qui se remplissent dans la
     barre du bas (en verre dépoli), grand titre qui se replie au défilement, icônes carrées en couleur (Plus,
     ➕), contrôle segmenté dont la pastille glisse, pastilles d'état teintées, fenêtres du bas à ressort qu'on
     ferme en les tirant, écrans qui glissent et cartes qui arrivent l'une après l'autre, chiffres clés qui
     défilent, cartes fantômes pendant le chargement, message éphémère en haut. Couleurs système d'iOS, police
     SF (iPhone) ou Inter (Android). Rien ne bouge au rafraîchissement automatique (6 s), seulement quand on
     change d'écran ; « réduire les animations » du téléphone est respecté.

198. **/ventes : écrire comme on parle** (l'exploitant : « je passe mon temps à rectifier les adresses, mettre des
     espaces, revenir à la ligne, supprimer le "à" devant le prix pour que le tableau le comprenne ; c'est plus une
     perte de temps qu'autre chose »). Acceptés tels quels : « à / a / pour / : / = » devant le prix, « balles »,
     espaces oubliés (« 1US50€ », « 27rue », « 75016paris »), quantité en lettres ou absente (1), « x1 », la vente
     puis l'adresse sur la même ligne, le livreur en tête de ligne, plusieurs ventes sur une ligne (coupées après
     « € »), « /ventes jeudi Livreur X » sur une ligne, complément d'adresse sur sa ligne (bât, code, étage…).
     L'adresse arrive propre dans le tableau. Ces lectures de secours ne valent que si le produit est reconnu par
     le catalogue tel qu'il est (sa reconnaissance n'est pas modifiée) ; un produit inconnu reste signalé.

199. **/ravi jeudi** (l'exploitant : « rajoute la fonction pour /ravi jeudi, il y a ça pour /ventes et pas pour
     /ravi »). `/ravi jeudi`, `/ravi 1 jeudi`, `/ravi jeudi 1`, `/ravi hier` : le rechargement saisi en retard va
     dans l'onglet de cette nuit-là ; colonne `restocks.night` (migration 024, vide = la nuit de created_at), lue
     par le tableau, /synchro, le bilan de la nuit et la caisse du soir. Un nom de ravitailleur qui ressemble à un
     jour (« Sam ») reste un ravitailleur. L'exploitant a précisé ce qu'il voulait de plus, comme pour /ventes :
     écrire sans retoucher (tout sur une ligne « Livreur A box 1 12 DIV 5 MSX cash 300 », espaces oubliés
     « 12DIV / box1 / cash300 », « DIV 12 », « reprise 2 MSX », « 300€ cash », « récup 300 », plusieurs produits
     par ligne ; les goûts entre parenthèses ne sont jamais coupés ; lectures de secours retenues seulement si le
     produit est reconnu par le catalogue tel quel), le rechargement sur la ligne de la commande (« /ravi jeudi
     Livreur A box 1 2 US »), et le choix de la nuit dans l'appli (Recharger et Récap de ventes : les 7 dernières
     nuits ; une autre date est ignorée).

200. **Récap de ventes dans l'appli : une ligne refusée se répare d'un geste** (l'exploitant : « je passe plus de
     temps à corriger le format pour que la mini-appli le comprenne » ; il refuse que l'IA lise les récaps).
     Sous chaque ligne ❌ de « Coller une liste » : choisir le produit dans la liste (le mot inconnu est remplacé
     dans cette ligne seulement, rien n'est ajouté au catalogue), le prix juste en un bouton, le livreur en un
     bouton, ✏️ modifier la ligne seule, ou 🗑 la supprimer ; le reste du texte ne bouge pas et tout est revérifié.

201. **Récap de ventes : les coches ✅ et les prénoms avec deux « : »** (récap réel de l'exploitant, refusé en
     entier). Chaque ligne finissait par ✅ après le prix : émojis, coches et puces sont maintenant ignorés
     (ventes et /ravi). « Prénom : adresse : 1 produit a 60€ » → adresse « adresse (Prénom) ». Dans l'appli,
     « /ventes samedi » collé en tête du récap choisit la nuit.

202. **Applis Livreur et Ravitailleur : même habillage « Apple » que l'appli Dispatch** (l'exploitant : « fais
     pareil pour les applis livreur et ravitailleur »). Icônes au trait qui se remplissent dans une barre en
     verre, grand titre qui se replie, boutons pleins en dégradé qui s'enfoncent, cartes à halo coloré,
     couleurs système d'iOS, fenêtres du bas à ressort qu'on ferme en les tirant, onglets qui glissent et
     cartes en cascade, message éphémère en haut. Les gros boutons restent gros (livreurs guidés pas à pas),
     rien ne bouge au rafraîchissement automatique, l'écran de sonnerie d'une course n'est pas touché.

203. **Tableau Dispatch, récap du livreur (A43) : noms et quantités de la même liste** (l'exploitant : « le récap
     en A43 est à chaque fois erroné et différent de celui de Rechargement »). Les quantités venaient de JOURS
     (Rechargement, via IMPORT) dans l'ordre des produits du PARAMETRES du Rechargement, les noms de la colonne
     cachée S, qui lisait le PARAMETRES du Dispatch : deux listes dont l'ordre peut différer. Avec l'accord de
     l'exploitant, S2:S16 de chaque onglet du jour lit maintenant la ligne d'en-tête du jour dans IMPORT
     (Lundi ligne 12, puis +9 par jour), la même que les quantités. L'argent (V à Z) était déjà juste ; le
     récap des ventes (A42, colonne P) n'est pas touché. IMPORTRANGE garde quelques minutes de retard.
