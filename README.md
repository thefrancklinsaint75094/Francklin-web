# Bot Telegram de dispatch

Bot Telegram qui remplace les groupes WhatsApp entre franchisés et livreurs : il reçoit les commandes
(texte, vocal ou capture d'écran), les propose aux livreurs les plus proches, attribue chaque course à un
seul livreur et tient le compte de ce que chacun a encaissé. Il ne touche jamais à l'argent.

Rôles : **dispatch** (toi), **franchisés** (qui ont aussi tous les pouvoirs d'admin), **livreurs** et
**ravitailleurs**. Tout se passe dans Telegram.

---

## 1. Ce qu'il te faut

| Service | Pourquoi | Coût |
|---|---|---|
| Un compte Telegram | pour créer le bot et être le dispatch | gratuit |
| [Supabase](https://supabase.com) | la base de données | gratuit (plan Free) |
| [Railway](https://railway.app) | héberger le bot 24h/24 | ~5 $/mois |
| [Anthropic](https://console.anthropic.com) *(optionnel)* | lire les commandes écrites librement (mode `ia`) | quelques centimes par nuit |
| [OpenAI](https://platform.openai.com) *(optionnel)* | transcrire les vocaux | quelques centimes par nuit |

---

## 2. Créer le bot Telegram (@BotFather)

1. Dans Telegram, ouvre **@BotFather** et envoie `/newbot`.
2. Choisis un nom (« Dispatch IDF ») puis un identifiant qui finit par `bot` (`dispatch_idf_bot`).
3. BotFather te donne un **token** du type `7412345678:AAH…` → c'est `TELEGRAM_BOT_TOKEN`.

## 3. Récupérer ton identifiant Telegram (@userinfobot)

Ouvre **@userinfobot**, envoie `/start` : il te répond ton `Id` (un nombre, ex. `123456789`)
→ c'est `DISPATCH_TELEGRAM_ID`. C'est ce compte-là qui sera le dispatch.

## 4. Préparer Supabase

1. Crée un projet Supabase.
2. **SQL Editor** → *New query* → colle tout le contenu de [`sql/schema.sql`](sql/schema.sql) → **Run**.
   À faire **une seule fois**.
3. **Project Settings → API** :
   - *Project URL* → `SUPABASE_URL`
   - clé **`service_role`** (secrète, pas la clé `anon`) → `SUPABASE_SERVICE_KEY`

Le schéma active la sécurité RLS sans aucune règle : seule la clé `service_role` (celle du bot) peut lire
et écrire. Ne mets jamais cette clé dans une page web ou une appli.

## 5. Lancer en local (pour essayer)

```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # puis remplis les valeurs
python -m bot.main
```

Le bot tourne en *polling* : pas de domaine, pas de port à ouvrir. Arrête-le (Ctrl+C) avant de le déployer :
**deux instances avec le même token se font la guerre** (erreurs `Conflict 409`, messages en double).

## 6. Déployer sur Railway

1. Pousse ce dépôt sur GitHub.
2. Railway → **New Project → Deploy from GitHub repo** → choisis le dépôt.
3. Onglet **Variables** : ajoute toutes les variables de [`.env.example`](.env.example)
   (au minimum les 4 obligatoires, plus `ANTHROPIC_API_KEY` en mode `ia`).
4. Onglet **Settings → Deploy** : **Replicas = 1**. C'est indispensable (voir plus haut).
5. Aucun domaine ni port à configurer : c'est un simple *worker*. `railway.toml` donne déjà la commande
   de démarrage (`python -m bot.main`) et le redémarrage automatique.

Les logs (onglet **Deployments → View logs**) affichent chaque événement horodaté.
Au démarrage, le dispatch reçoit « 🟢 Bot démarré ».

### Variables d'environnement

| Variable | Obligatoire | Défaut | Rôle |
|---|---|---|---|
| `TELEGRAM_BOT_TOKEN` | oui | | token @BotFather |
| `SUPABASE_URL` | oui | | URL du projet |
| `SUPABASE_SERVICE_KEY` | oui | | clé `service_role` |
| `EXTRACTION_MODE` | non | `ia` si une clé Anthropic est fournie, sinon `regles` | `regles` : lecture par règles fixes, sans IA (vocaux et captures refusés) ; `ia` : lecture par Anthropic |
| `ANTHROPIC_API_KEY` | si `EXTRACTION_MODE=ia` | | lecture des commandes par l'IA |
| `DISPATCH_TELEGRAM_ID` | oui | | ton identifiant numérique |
| `OPENAI_API_KEY` | non | | vocaux, en mode `ia` seulement ; sans elle, ils sont refusés poliment |
| `DEPARTEMENTS_AUTORISES` | non | `75,77,78,91,92,93,94,95` | zone acceptée |
| `BROADCAST_WAVE_SIZE` | non | `3` | livreurs sollicités par vague |
| `BROADCAST_WAVE_SECONDS` | non | `120` | délai avant d'élargir |
| `POSITION_STALE_MINUTES` | non | `30` | position trop vieille → hors service |
| `SOON_FREE_RADIUS_METERS` | non | `400` | rayon « bientôt libre » automatique |
| `MAX_COURSES_PER_LIVREUR` | non | `0` | courses en même temps par livreur (`0` : sans limite, il les enchaîne) |
| `PORT` | pour l'appli | | port du serveur web (mini-application) ; Railway : `8080`, avec un domaine public |
| `WEBAPP_URL` | non | `https://<RAILWAY_PUBLIC_DOMAIN>` | adresse publique de l'appli (bouton « Dispatch ») |
| `TOMTOM_API_KEY` | non | | heure d'arrivée en temps réel, trafic compris (developer.tomtom.com) ; vide : désactivé |
| `IDFM_API_KEY` | non | | transports d'Île-de-France (PRIM, prim.iledefrance-mobilites.fr) : arrivée et itinéraire des livreurs en 🚶 transports ; vide : désactivé |
| `IDFM_URL` | non | calculateur PRIM | à changer seulement si IDFM change l'adresse de son API |
| `TRAFFIC_REFRESH_MINUTES` | non | `3` | fréquence du calcul avec le trafic |
| `QUIET_NOTIFICATIONS` | non | `1` | `0` : tous les avis en messages, pour tout le monde (sans tenir compte du réglage de chacun) |
| `NOTIFY_FRANCHISES` | non | `1` | `0` : les franchisés ne reçoivent plus la copie des avis du dispatch |
| `DRAFT_EXPIRY_MINUTES` | non | `15` | durée de vie d'une fiche non confirmée |
| `MAX_DISTANCE_KM` | non | `25` | au-delà, un livreur ne reçoit jamais la course |
| `STUCK_COURSE_MINUTES` | non | `75` | course en cours trop longtemps → alerte |
| `PRICE_MAX` | non | `2000` | au-delà, « ⚠️ Prix élevé, vérifie » |
| `DATA_RETENTION_DAYS` | non | `90` | effacement des digicodes et messages |
| `NIGHT_START_HOUR` / `NIGHT_END_HOUR` | non | `18` / `6` | découpage des nuits (voir DECISIONS.md) |
| `ANTHROPIC_MODEL` | non | `claude-haiku-4-5-20251001` | modèle d'extraction |
| `BAN_URL` | non | API Adresse | à changer seulement si l'API Adresse déménage |
| `GOOGLE_SHEETS_WEBHOOK_URL` | non | | adresse du script Google Sheets (voir plus haut) |
| `GOOGLE_SHEETS_SECRET` | non | | secret partagé avec ce script |
| `BOXES` | non | `Box 1,Box 2,Box 3` | box proposés au ravitailleur (noms du tableau Rechargement) |
| `ARRIVAL_NOTIFY_METERS` | non | `500` | alerte « le livreur arrive » sous cette distance (0 = désactivé) |
| `ARRIVAL_NOTIFY_MINUTES` | non | `5` | … ou sous ce nombre de minutes estimées (0 = désactivé) |
| `ARRIVAL_ONSITE_METERS` | non | `80` | alerte « le livreur est sur place » sous cette distance (0 = désactivé) |
| `STOCK_DECLARATION` | non | `1` | stock déclaré au début / à la fin du service, pas de course avant (0 = désactivé) |
| `LIVREUR_NAMES` | non | `Livreur A,Livreur B,Livreur C,Livreur D,Livreur R,Livreur X` | noms des livreurs dans les feuilles (`-` : « Livreur 1 », « Livreur 2 »…) |
| `RAVITAILLEUR_NAMES` | non | `Ravitailleur 1,Ravitailleur 2` | idem pour les ravitailleurs |
| `STOCK_ALERTS` | non | `1` | alertes de stock du livreur (lu dans SOLDES du tableau Rechargement) ; `0` pour couper |

---

### Lire les commandes avec ou sans IA

- **`EXTRACTION_MODE=regles`** : le bot découpe le message aux virgules, retours à la ligne, « / », « ; »
  et reconnaît l'adresse (mot de voie ou code postal), le prix (nombre suivi de €, ou nombre seul à la fin),
  le digicode ou l'étage, l'heure (« vers 23h ») ; le reste devient les produits. Rien n'est inventé :
  s'il manque une information, il le dit. Les vocaux et les captures d'écran sont refusés poliment.
- **`EXTRACTION_MODE=ia`** : lecture par Anthropic, qui comprend les messages les plus désordonnés,
  les vocaux (avec `OPENAI_API_KEY`) et les captures d'écran.

Dans les deux cas, le franchisé voit une fiche et la confirme avant que la course parte.

### Modèle de commande et catalogue des produits

Les franchisés peuvent écrire leurs commandes selon ce modèle, lu sans IA dans les deux modes :

```
12 rue de Rivoli 75004 Paris
2 vodka 60
1 coca 10

Digicode 45A32, 3e étage
```

1re ligne l'adresse ; une ligne par produit : **quantité, produit, prix total de la ligne** (toujours un
multiple de 10 €) ; une ligne vide,
puis le commentaire (vu par le livreur seulement). Le bot fait le total. `/modele` le rappelle.

Le dispatch gère le catalogue avec `/produits` (bouton ➕ pour ajouter, ✏️ pour modifier le nom ou les
surnoms — renvoyer « Nom : surnom, surnom » pour tout remplacer, ou « + surnom » pour en ajouter —, 🗑 pour
supprimer) ou
`/ajouter`, un produit par ligne, avec après « : » les autres façons de l'écrire :

```
Vodka Absolut : absolut, abso
Coca-Cola : coca
```

Le bot reconnaît le produit malgré les majuscules, accents, pluriels, contenances (« 70cl ») et petites
fautes, et affiche le nom du catalogue sur la fiche. Les franchisés voient la liste avec `/produits`.

**Sécurité : jamais de produit hors catalogue.** Un produit que le catalogue ne reconnaît pas (pas dedans, ou
plusieurs produits possibles) **bloque** : la fiche affiche « ⛔ Produit pas reconnu : corrige ta commande » et
n'a pas de ✅ (ni « ✅ Envoyer » dans l'appli) ; il faut ✏️ Corriger. Une faute de frappe proche d'un seul
produit reste acceptée, avec le nom exact du catalogue affiché. Même règle pour les modifications (livreur,
franchisé, dispatch : « produit pas reconnu, choisis-le dans la liste ») et pour `/ventes`. Dernier filet : une
course qui contiendrait quand même un produit non reconnu (ancienne course) n'est jamais écrite dans le tableau ;
le dispatch est prévenu et `/synchro` la signale au lieu de l'écrire. Catalogue vide : aucun contrôle.

**Prix de 10 en 10 €** : une commande dont le total, ou le prix d'une ligne, n'est pas un multiple de 10 €
est refusée avec un message qui dit quoi corriger ; le franchisé la renvoie avec le bon prix.

Base créée avant l'ajout du catalogue : exécuter une fois `sql/migrations/002_products.sql`.

### Le franchisé choisit son livreur

Quand le franchisé confirme sa course, elle n'est pas diffusée : sa fiche affiche les livreurs **en service**,
🟢 libres d'abord (du plus proche au plus loin, avec la distance), puis 🛵 ceux déjà en livraison, et
**📣 Au plus proche** (la diffusion habituelle). Il appuie sur un livreur : celui-ci reçoit tout de suite la
fiche complète (adresse, digicode, boutons). Si ce livreur est **déjà en livraison**, il la reçoit quand même
(« elle passe après ta livraison en cours »), le franchisé est prévenu, et dès qu'il valide sa course en cours
le bot lui renvoie la suivante, « à faire maintenant » (l'alerte « course bloquée » attend ce moment).
Sans choix au bout de `PICK_TIMEOUT_MINUTES` (5 par défaut), la course part au plus proche et le franchisé
est prévenu ; personne en service : diffusion directe (elle attend un livreur, comme avant).
`FRANCHISE_PICKS_LIVREUR=0` revient à la diffusion automatique. Après un redémarrage du bot, une course
encore en attente de choix part en diffusion normale.

### Alerte « le livreur arrive »

Grâce à la position en direct du livreur, le franchisé de la course et le dispatch reçoivent **une fois par
course** : « 📍 Livreur 1 arrive — course #142 : à ~300 m (≈ 2 min) », dès que le livreur est à moins de
`ARRIVAL_NOTIFY_METERS` (500 m) de l'adresse **ou** à moins de `ARRIVAL_NOTIFY_MINUTES` (5 min). Le temps est
estimé avec la vitesse réelle du livreur entre ses deux dernières positions (sinon 15 km/h). Il faut que le
livreur partage sa position **en direct**.

Puis, à moins de `ARRIVAL_ONSITE_METERS` (80 m, la précision du GPS en ville) de l'adresse, une seconde alerte,
elle aussi une fois par course : « 🏁 Livreur 1 est sur place — course #142 ». Un livreur dont la première
position est déjà à l'adresse ne reçoit que celle-ci.

### Rechargement en texte (`/ravi`)

Même chose que `/recharge`, mais en un seul message, comme `/ventes` (ravitailleurs et admins) :

```
/ravi 1
Livreur A
Box 1
12 DIV
6 US
-2 MSX
cash 300
```

`/ravi 1` ou `/ravi 2` : le ravitailleur (Ravitailleur 1 / 2, écrit en colonne T du tableau) ; un ravitailleur
peut écrire `/ravi` seul. **Saisi en retard** : `/ravi jeudi`, `/ravi 1 jeudi` ou `/ravi hier` (comme `/ventes
jeudi`) → écrit dans l'onglet de cette nuit-là du tableau Rechargement ; la nuit est gardée en base (`/synchro`,
bilan de la nuit). Puis, par livreur : son nom, le box (gardé pour les livreurs suivants), une ligne
par produit (quantité puis produit = chargé ; avec « - » devant = repris), et « cash 300 » pour le cash
récupéré. Aperçu, puis **✅ Enregistrer** : mêmes effets qu'un `/recharge` (livreur et dispatch prévenus,
tableau Rechargement rempli, stock et caisse à jour). **Oubli** du ravitailleur (admin), du livreur (produits
écrits avant tout nom) ou du box : rien n'est annulé, le bot demande « pour quel livreur ? » / « quel box ? »
avec un bouton par choix, puis montre l'aperçu (le box choisi vaut aussi pour les livreurs suivants sans box).
Les vraies erreurs (livreur, box ou produit inconnu) sont listées ligne par ligne et rien n'est enregistré.

Base créée avant cette version : exécuter une fois `sql/migrations/011_restock_text.sql`.

### Transfert entre livreurs (`/swipe`)

Les produits d'un livreur passent à un autre, sans passer par un box (ravitailleurs et admins) :

```
/swipe
Livreur A > Livreur B
3 DIV
2 MSX
```

Première ligne : celui qui donne `>` celui qui reçoit (aussi `→`, `->` ou « vers »). Puis une ligne par
produit, ou **« tout »** : tout le stock du livreur d'après le tableau, et/ou **`cash 350`** : du cash remis
à l'autre livreur (seul, c'est un swipe de cash). Plusieurs transferts : un bloc après
l'autre. L'aperçu prévient si le livreur n'a pas assez de stock d'après le tableau ; **✅ Enregistrer** :
les deux livreurs et le dispatch sont prévenus, et le transfert part en **une ligne** dans le tableau
Rechargement.

Dans le tableau (saisie à la main possible, même résultat) : colonne A le livreur qui **donne**, Box
**« Swipe »** (4e choix du menu, PARAMETRES F7), les quantités **en positif**, et en colonne T (Ravitailleur)
le livreur qui **reçoit** : le menu de T propose les ravitailleurs puis les livreurs (PARAMETRES M,
`Lst_RaviLivreurs`). SOLDES ① et ② retirent au livreur de gauche et ajoutent à celui de droite ; les box ne
bougent pas (ORGA ③ ne compte que les vrais box). La case T passe en orange si elle est vide, n'est pas un
livreur ou répète celui de gauche. Le **cash** d'une ligne Swipe (colonne C) passe de la même façon : SOLDES ④
le compte comme remis par le livreur de gauche et **à récupérer** chez celui de droite (le script fait le même
calcul pour `/caisse`), et le total récupéré par le ravitailleur ne bouge pas. `/close` compte les swipes à
part des rechargements.

Base créée avant cette version : exécuter une fois `sql/migrations/012_swipe.sql`.

### Récap de ventes (`/ventes`)

Pour les admins : envoyer un récap de ventes qui remplit directement la feuille Dispatch, un bloc par livreur.

```
/ventes
Livreur A
2 US 60
CB 1 DIV 30

Livreur B
12 rue de la Paix Paris : 3 MSX 90
8 av. Foch Créteil 94000
CB 1 US 50
charge = 20 essence
paye = 100
```

Chaque ligne : quantité, produit (nom du catalogue ou alias), prix total de la ligne (de 10 en 10 €).
**Plusieurs produits sur une ligne** : `2 US 60 + 1 DIV 40` (un prix chacun), ou `2 US + 1 DIV 100` /
`2 US 1 DIV 100` (un prix pour tout : comme pour les courses, il va sur le premier produit, les suivants sont
« compris » à 0 €, le total reste juste). **Parenthèses** acceptées : `1 US (60€)`, `2 US + 1 DIV (100€)`,
`27 rue X (1 US 60)`.
**Espèces par défaut** ; sinon « CB » ou « virement » (aussi : vir, carte) n'importe où avant le prix.
**0 € = produit offert** (`1 US 0`) : il sort du stock du livreur sans rien rapporter. CB est
écrit « Virement » dans la feuille, qui ne connaît que Espèces et Virement. `/ventes` seul donne l'exemple et attend le
récap. Le bot montre l'aperçu (par livreur, totaux espèces / virement) ; **✅ Ajouter au tableau** écrit une
ligne au statut OK par vente dans l'onglet de la nuit. **Adresse facultative** devant la vente, suivie de
« : » (`12 rue de la Paix : 2 US 60`), **ou juste devant sans « : »** (`27 rue Marchand Orly 94360 1 US 60€` : la
vente commence au nombre suivi d'un produit du catalogue et d'un prix), **ou seule sur la ligne au-dessus** de la vente
(le prénom du client peut la précéder : `Karim : 27 rue Marchand Orly 94360 1 US 60€`, gardé entre parenthèses
à la fin de l'adresse), reconnue à son code postal
ou à un mot de voie (rue, avenue, bd, place, villa…) ; une adresse sur deux lignes est recollée. Elle va dans la
colonne Adresse ; sans adresse, « Récap ventes ». Une ligne « quantité produit prix » n'est jamais prise pour une
adresse (un produit inconnu reste bloqué), et une adresse sans vente en dessous est signalée.
« Livreur A : 2 US 60 » sur une seule ligne marche aussi.
**Charges et paye** dans le même récap : `charge = 20 essence`, `paye = 100` (seules sur leur ligne, ou au bout
d'une ligne de vente : `12 rue X : 2 US 100 charge = 20`) → dépense du livreur du bloc, écrite dans la zone
DÉPENSES LIVREURS de l'onglet (Charges / Paye, montant, motif), comme le bouton 🧾 Dépense. Elle compte dans
sa caisse et dans le débrief, même pour un livreur des feuilles sans compte dans le bot. Ces ventes comptent dans le
stock et la caisse du livreur comme des courses, et `/synchro` les renvoie. Une erreur (livreur ou produit
inconnu, prix hors pas de 10 €, ligne mal écrite) est expliquée ligne par ligne. **Les bonnes lignes ne sont
pas perdues** : deux messages. 1) « ✅ Prêt à ajouter » : les bonnes lignes, bouton ✅ Ajouter les lignes prêtes.
**➕ Charge / paye** sur l'aperçu (oubliée dans la liste) : choix du livreur s'il y en a plusieurs, puis
`charge 20 essence` ou `paye 100` (une par ligne) : ajoutée au même récap, nouvel aperçu, ✅ enregistre tout.
2) « ✏️ N erreurs à corriger » : chaque ligne fausse (avec son adresse ou les lignes de son livreur) et la raison en
clair juste en dessous, puis un bloc à copier (avec le nom du livreur). Renvoie seulement ces lignes corrigées (le nom du livreur peut être omis s'il
n'y en a qu'un) : elles rejoignent le même récap. Ou ✅ tout de suite pour les bonnes, puis renvoie les corrigées.
Dans l'appli, après ✅, les lignes à corriger reviennent seules dans le formulaire. Rien de bon dans le récap :
rien n'est ajouté, comme avant.

**Récap en retard** : `/ventes lundi` (ou `/vente lundi`, `/ventes dim`, `/ventes hier`), seul ou suivi du
récap, envoie les ventes dans l'onglet de ce jour-là au lieu de la nuit en cours : la dernière nuit de ce
jour, celle en cours comprise (le mercredi, « lundi » = la nuit du lundi au mardi qui vient de passer).
L'aperçu affiche l'onglet et la date de la nuit. La nuit choisie est gardée avec chaque vente : `/synchro`
la renvoie au même onglet.

Base créée avant cette version : exécuter une fois `sql/migrations/009_sales.sql`, puis
`sql/migrations/013_sales_night.sql`.

### Goûts des produits (`/gouts`)

Un produit peut avoir des goûts (variantes) au même coût, par exemple MSX en noisette, fraise, orange, banane.
Pour la compta, rien ne change : « 12 MSX banane » reste 12 MSX dans les feuilles (le catalogue reconnaît le
produit dans le texte), aucun produit à créer par goût. Le bot retient seulement **quels goûts chaque livreur
a encore** (oui / non, jamais de quantité) :

- `/gouts MSX noisette, fraise, orange, banane` (admins) : la liste des goûts ; `/gouts MSX -` l'efface ;
  `/gouts` seul : les goûts et ce qu'il reste chez chaque livreur (ravitailleurs aussi) ;
- `/ravi` : « 12 MSX banane fraise » ou « 12 MSX (5 banane, 7 fraise) » coche ces goûts chez le livreur (les
  nombres entre parenthèses sont acceptés mais pas comptés ; un goût inconnu est signalé et ignoré) ;
- le livreur coche / décoche avec `/gouts` (un bouton par goût) ; quand il n'a plus du tout de MSX, ses goûts
  de MSX sont décochés tout seuls ;
- une commande « 1 MSX banane » : la liste des livreurs proposée au franchisé affiche ✅banane / ❌banane, ceux
  qui en ont d'abord ; `/stock` → Livreurs montre les goûts sous chaque produit.

Base créée avant cette version : exécuter une fois `sql/migrations/016_variants.sql`.

### Prénoms des livreurs (`/prenom`)

Partout dans le bot (messages, boutons, journal), chaque livreur est écrit avec son prénom :
**Livreur A (Ketur)**. Par défaut, c'est le prénom donné à l'inscription ; `/prenom C Layla` le donne (ou
le corrige), y compris pour un livreur des feuilles sans compte bot, `/prenom C -` revient à celui de
l'inscription, `/prenom` seul affiche la liste. Les feuilles gardent « Livreur A » ; dans `/ventes`, `/ravi`
et `/swipe`, on peut écrire le prénom (« Ketur ») ou le nom tel que le bot l'affiche.

Base créée avant cette version : exécuter une fois `sql/migrations/014_prenoms.sql`.

### Où sont les livreurs (`/livreurs`)

Chaque livreur a une ligne avec l'état de sa position :

- **🟢 en service · 📍 il y a 2 min · en direct** : tout va bien ;
- **⚠️ position fixe** : il a envoyé une position qui ne se met pas à jour (le dispatch est prévenu tout de
  suite) — il doit partager sa position **en direct** ;
- **position perdue (dernière il y a 42 min)** / **sans position** (mis en service par un admin) ;
- en pause : **⏸ pause · /dispo il y a 5 min, position pas encore reçue** ou **⏸ pause · jamais de position**.

**Partage une fois pour toutes** : le message de bienvenue et `/dispo` expliquent au livreur comment partager
sa position en direct avec la durée **« Jusqu'à ce que je l'arrête »** (📎 → Position → Partager ma position en
direct). Il ne le fait qu'une fois ; ensuite un simple `/dispo` le met en service chaque jour. Un bot ne peut
pas lancer ce partage à sa place (règle de Telegram). S'il fait `/dispo` sans partager sa position, il reçoit
la marche à suivre 3 minutes plus tard et le dispatch est prévenu.

Boutons : **📍** à côté de chaque livreur → son point sur une carte Telegram (ouvrable dans Maps), avec
l'adresse la plus proche, l'âge de la position, en direct ou fixe, et l'heure de fin du partage choisie dans
Telegram ; **🗺 Tous les livreurs** → un point par livreur en service.

L'âge d'une position s'écrit en minutes, puis en heures, puis en jours (« il y a 12 h 28 », « il y a 1 j 14 h »),
dans le chat comme dans l'appli. **Position pas en temps réel** (plus vieille que `POSITION_STALE_MINUTES`, ou
jamais reçue) : 📍 (chat ou appli Dispatch) propose **📩 Demander à … d'activer sa position** ; le livreur reçoit
une notification qui sonne avec la marche à suivre (une seule par 2 min), et son appli « Mes courses » affiche
« 📍 Le dispatch te demande ta position » pendant une heure. L'appli garde « Voir la dernière position connue ».

Alertes au dispatch : un livreur en service qui n'envoie plus sa position depuis `POSITION_ALERT_MINUTES`
(10 min) → « ⚠️ Livreur A : plus de position depuis 12 min (dernière : près de …) », et le livreur reçoit un
rappel ; à `POSITION_STALE_MINUTES` (30 min) il sort du service → « ⏸ Livreur A retiré du service ».

Base créée avant cette version : exécuter une fois `sql/migrations/008_positions_live.sql`.

### Retirer quelqu'un : `/bannir` ou `/supprimer`

- **`/bannir`** (ancien nom `/exclure`, toujours accepté) : plus aucun accès, et la personne ne peut pas se
  réinscrire avec le même compte Telegram. Le compte est gardé : `/reactiver` le rend.
- **`/supprimer`** : définitif. Le compte est détaché de son Telegram : la personne peut se réinscrire de zéro
  avec `/start`, dans le rôle de son choix (utile quand quelqu'un s'est inscrit dans le mauvais rôle pour
  tester), et tu la valides comme un nouveau. Son nom de feuille est libéré ; récap, journal et feuilles gardent
  ses anciennes courses.

Dans les deux cas : plus de service, ses courses en cours sont rendues (livreur) ou annulées si elles attendent
encore (franchisé), son menu de commandes disparaît, le bot ne lui envoie plus rien et **efface chez lui tous
les messages qu'il lui a envoyés ces dernières 48 h** (fiches, adresses, digicodes). Limite fixée par
Telegram : un bot ne peut pas effacer plus ancien ; ce qui a plus de 48 h reste dans son historique, mais
les boutons ne répondent plus. Pense aussi à lui retirer le partage des feuilles Google s'il y avait accès.

Base créée avant cette version : exécuter une fois `sql/migrations/007_removed_users.sql`.

### Moyen de déplacement des livreurs

Trois modes : **🚶 Transport** (à pied, métro, bus : c'est pareil), **🛵 Deux-roues**, **🚗 Voiture**. Le livreur
le choisit au `/dispo` (boutons sous le message ; retenu jusqu'au prochain changement). À quoi il sert :

- **dispatch** : les livreurs sont classés par **temps de trajet estimé** selon leur mode, plus seulement par
  distance ; un livreur en transport ne reçoit pas de course à plus de `TRANSPORT_MAX_KM` (5 km) ;
- **alerte « le livreur arrive »** : sans vitesse mesurable, un livreur en transport est compté à pied ;
- **vérification** avec la position en direct pendant la course :
  - 🚇 **métro** : plus aucune position pendant au moins 2 min 30 (sous terre), puis réapparition à plus de
    800 m, près d'une autre station, à une vitesse de métro (12 à 45 km/h). Les stations de métro et de RER
    viennent des données ouvertes d'IDFM, téléchargées au démarrage (`STATIONS_URL`) ;
  - 🛵 **véhicule** : trois positions de suite à plus de 25 km/h, reçues sans interruption ;
  - 🚶 **à pied** : jamais plus de 8 km/h pendant toute la course (constaté à la livraison).

  Quand c'est contraire à ce que le livreur a déclaré, le dispatch reçoit par exemple : « 🚇 #142 — Livreur A
  semble avoir pris le métro (Bastille → Nation, 2 km en 7 min) · déclaré 🛵 deux-roues ».
- **`/livreurs`** montre le mode de chacun (❔ = pas encore choisi) ; **`/close`** l'affiche par livreur, avec la
  liste des déplacements détectés (⚠️ quand ça ne correspond pas à la déclaration).

Il faut que le livreur partage sa position **en direct**. Limites : un RER qui roule en surface peut passer
pour un véhicule ; un téléphone qui perd le réseau hors du métro peut ressembler à un trajet en métro (la
vérification des stations limite ce cas). Ce sont des indices (« semble »), pas des preuves.

Base créée avant cette version : exécuter une fois `sql/migrations/006_transport.sql`.

### Consulter le stock (`/stock`)

Pour les admins et les ravitailleurs. `/stock` affiche des boutons : **📦 Box 1 / Box 2 / Box 3**, **📦 Tous les
box** et **🚴 Livreurs** ; `/stock box 1` répond directement.

- **Box** : onglet ORGA du tableau Rechargement, section ④ (stock initial + mouvements du Compta − sorties vers
  les livreurs), moins les rechargements du bot pas encore écrits dans la feuille ;
- **Tous les box** : chaque box, plus les produits sous leur seuil (🟠 alerte, 🔴 rupture, section ⑤) ;
- **Livreurs** : stock de chaque livreur, calculé en direct (chargé net − ventes OK de la feuille Dispatch).

### Noms des livreurs = noms des feuilles

Le nom d'un livreur dans le bot est **exactement** son nom dans les feuilles Dispatch et Rechargement
(« Livreur A », « Livreur B »… liste `LIVREUR_NAMES`). À la validation d'une inscription, le livreur reçoit le
premier nom libre et l'admin reçoit des boutons pour en choisir un autre ; plus tard : `/livreurs` → **🏷 Nom**.
Un nom n'est porté que par un seul livreur (🔒 = déjà pris). Même principe pour les ravitailleurs
(`RAVITAILLEUR_NAMES`). Les tables de correspondance des onglets PARAMETRES ne servent plus pour eux.

### Alertes de stock du livreur

Le stock du livreur est calculé **en direct**, sans attendre les IMPORTRANGE entre les fichiers :

- le script Google (action `stock`) prend le **chargé net** de SOLDES (section ②, calculée dans le tableau
  Rechargement lui-même) et retire les **ventes au statut OK lues directement dans les 7 onglets de la feuille
  Dispatch** — saisies à la main comprises ;
- le bot y ajoute ses propres mouvements **pas encore écrits** dans les feuilles (livraison ou rechargement en
  cours d'envoi, ou dont l'envoi a échoué) ;
- à l'attribution, il retire aussi les **autres courses déjà attribuées** au livreur, pas encore livrées.

Alertes :

- **à l'attribution** : « ⚠️ Stock — course #142 : • Ce sont les 2 derniers US de Livreur 1 (Livreur A) », ou
  « n'a que 1 US pour 2 commandés », ou « n'a plus de US sur lui » ;
- **à la livraison** : « 📭 Livreur 1 (Livreur A) n'a plus de US sur lui (course #142 livrée) ». Le stock est lu
  avant d'envoyer la vente à la feuille, puis la quantité livrée est déduite.

Prévenus : le franchisé de la course, le livreur, les ravitailleurs et le dispatch. Sans réponse du script (ou
livreur absent de SOLDES), pas d'alerte : la course n'est jamais bloquée.

### Le dispatch, grand admin

Le dispatch a tous les droits des admins et passe aussi des commandes comme un franchisé : il envoie une
adresse et les produits dans sa conversation avec le bot (texte, vocal ou photo), confirme la fiche, choisit
le livreur, échange avec lui par 💬 et suit la course (`/mescourses`, `/modele`). Il reçoit aussi une copie de
chaque message 💬 échangé entre un franchisé et un livreur (« 💬 #12 — Livreur A (Ketur) → Franchisé 1 : … »).

### Pouvoirs des admins (dispatch et franchisés)

Le dispatch **et les franchisés** ont les pouvoirs d'admin (sauf ce qui est 🔒 réservé au dispatch, plus bas) :

- `/livreurs` : mettre un livreur **🟢 en service** ou **⏸ en pause**. Mis en service ainsi, il reçoit les courses
  même sans position partagée (« distance inconnue ») ;
- **👤 Attribuer** une course en attente à un livreur précis (dans `/encours`, ou sur le message de course du
  franchisé) : le livreur reçoit directement sa fiche ;
- sur son message de course, le franchisé a aussi **✏️ Modifier** et **📦 Livrée** ;
- toutes les commandes du dispatch : `/encours`, `/recap`, `/journal`, `/users`, `/recharge`, `/stock`,
  `/caisse`, `/depense`, `/synchro`, `/close`, `/reset`, `/bannir`, `/reactiver`, `/supprimer`, `/produits`.

### 📱 L'appli Dispatch (mini-application Telegram)

Pour le dispatch et les franchisés, le bouton **« Dispatch »** à gauche du champ de message (ou `/app`) ouvre une
vraie appli dans Telegram, avec **4 onglets toujours visibles en bas** (un seul geste pour passer de l'un à l'autre) :

- **🚚 Courses** (onglet d'ouverture, pastille rouge = courses à attribuer), en quatre segments :
  - **En direct** : les courses à attribuer ; **chaque livreur sur la route avec la seule adresse qu'il est en
    train de faire** (la plus ancienne qu'il a prise) et son **heure d'arrivée** — celle qu'il a écrite, sinon une
    estimation depuis sa position — puis « +2 à suivre » ; les livreurs libres ; toutes les livraisons en cours ;
  - **À attribuer / En cours / Livrées** : une course touchée → 👤 Attribuer, 📦 Livrée (espèces ou virement),
    🔄 changer de livreur, 🕐 heure, 📍 adresse (vérifiée avant), 🔁 rediffuser, ✏️ produits, 🗑 annuler.
  - **Livreur conseillé** : chaque course à attribuer porte un bouton **⚡ Attribuer à …** (le premier du choix du
    franchisé : libre, le plus près en temps de trajet, avec les goûts demandés) — un seul toucher. **👤 Attribuer**
    classe tous les livreurs (⭐ conseillé en tête) : ceux qui ont **tout en stock** d'abord (d'après le tableau),
    puis stock inconnu, puis ceux à qui il manque un produit (« ❌ manque X (0/1) »), avec libre / occupé, minutes
    et km ; les autres (en pause…) en dessous.
  - **Alertes** : une course à attribuer qui attend depuis 10 min ou plus, ou un livreur en retard sur son heure
    d'arrivée, passe en **rouge** avec le compteur de minutes ; une nouvelle course à attribuer clignote et le
    téléphone vibre.
  - **🔎 Recherche** en haut : client, rue, numéro de course, livreur, franchisé (plusieurs mots possibles) — dans
    toutes les courses de la nuit.
  - Mise à jour **toute seule toutes les 6 secondes** (pas pendant que tu tapes).
- **🛵 Livreurs** (pastille = livreurs en service) : service / pause d'un geste, position, adresse en cours. **Un
  livreur touché ouvre sa fiche**, tout au même endroit : statut et position, ses courses dans l'ordre (arrivée de
  celle en cours), **l'argent sur lui** (encaissé, charges, déjà remis) et **son stock** — lus pour lui seul dans le
  tableau — puis 🔄 Recharger, 💶 Récupérer le cash (montant déjà rempli), ↩️ Décharger, 🧾 Charge / paye,
  💬 Message, 📍 Position, ⏸ Pause / 🟢 Service, 🏁 Fin de service. Depuis Stock, un livreur avec un compte ouvre
  aussi sa fiche.
- **💶 Argent** : **Caisse** (cash de chaque livreur), **Ravitailleur** (dispatch) et **Bilan de la nuit** au même
  endroit.
- **📊 Compta** (dispatch) : la **semaine depuis le dernier reset**. En haut : chiffre d'affaires, bénéfice,
  trésorerie.
  - **💰 Chiffre d'affaires** : courses livrées + ventes des récaps, espèces / CB (barre partagée), une barre par
    nuit.
  - **🥧 Répartition** (camembert) : par produit, par livreur ou par franchisé ; une part touchée s'affiche au centre.
  - **📈 Bénéfice** = CA − coût des produits vendus (quantités × **prix d'achat unitaire** du tableau Compta, onglet
    STOCK, ligne 3 : action `compta_prices` du script) − charges et paye des livreurs − charges du ravitailleur. Un
    produit sans prix d'achat est signalé. **Trésorerie** = CA − charges − paye − invest (l'argent réellement gagné
    ou dépensé : l'invest est le stock acheté, compté dans le bénéfice seulement quand il est vendu).
  - **🧾 Dépenses et invest** (camembert) ; ce que le ravitailleur t'a remis à part (ce n'est pas une dépense).
  - **📍 Où est l'argent** : chez les livreurs, chez le ravitailleur (RAVI), virements reçus, remis au dispatch.
- **☰ Plus** : **📦 Stock** (box et livreurs), **🍾 Produits**, **🕘 Historique** (🔔 Activité : tous les avis ; ⚡
  Corriger une saisie, ci-dessous), **👥 Équipe**, **⚙️ Réglages et commandes**. Un sous-écran a un bouton « ‹ Plus »
  (et le bouton retour de Telegram).
- **➕** (rond, en bas à droite, sur tous les écrans) : les saisies de tous les jours à deux touches — 📦 Nouvelle
  commande, 🧮 Récap de ventes, 🧾 Charge / paye, 🔄 Recharger, 💶 Cash récupéré, ↔️ Transfert.
- **🧮 Récap de ventes** dans l'appli, deux modes : **📝 Formulaire** (le livreur d'un toucher, puis pour chaque
  vente le produit dans la liste, la quantité avec − / +, le prix en boutons 20 à 100 € ou « autre », espèces ou CB,
  l'adresse facultative ; charges et payes ; total en direct — zéro faute possible) ou **📋 Coller une liste** (même
  écriture que `/ventes`), **vérifiée pendant la frappe** : chaque ligne passe au ✅ ou au ❌ avec la raison en
  clair, et le total de ce qui est prêt s'affiche avant même d'envoyer (action `sales_check`, rien n'est enregistré).
- **⚡ Corriger une saisie** (Plus → Historique, dispatch) : tout ce qui a été saisi depuis le dernier reset, jour par jour — rechargements,
  reprises, cash récupéré et swipes, ventes de `/ventes`, dépenses des livreurs, argent du ravitailleur (filtres
  Tout / Recharg. / Ventes / Dépenses / Ravi). Une action touchée → **corriger** (livreur, box, produits et
  quantités, cash ; produit, quantité, prix, paiement, adresse ; montant, type, motif) ou **🗑 supprimer**. La base
  ET la ligne du tableau changent ensemble (action `edit_row` du script : la ligne est retrouvée par sa note
  « Bot R#… », « Bot #V… », « Bot D#… » dans les 7 onglets ; RAVI : effacée puis réécrite). Script pas à jour ou
  tableau injoignable : rien n'est changé. Les produits se choisissent dans la liste du catalogue : un produit
  inconnu ne peut pas entrer par ici. Les lignes tapées à la main dans les tableaux ne sont pas dans cet onglet
  (elles se corrigent dans le tableau). Chaque correction est gardée dans le journal (événements `action_edit`,
  `action_delete`, avec les anciennes valeurs).

**Tout se fait dans l'appli** (le chat reste disponible) :

- **➕ Commande** (En direct, Courses) : même écriture que dans le chat (adresse, une ligne par produit avec
  son prix, commentaire) → fiche à vérifier → ✅ Envoyer → choix du livreur (🟢 libres, 🛵 en livraison) ou au
  plus proche.
- **✏️ Produits** d'une course : lignes produit · quantité · prix (multiples de 10 €), total ; livreur et franchisé
  prévenus. **💬 Livreur** : message au livreur de la course.
- **📦 Stock** : 🔄 Recharger (ravitailleur, livreur, box, charger / reprendre, cash récupéré) et ↔️ Transfert
  entre livreurs (ou « tout son stock ») — récap, puis ✅ Enregistrer, comme `/ravi` et `/swipe`.
  Chaque livreur affiche **💶 l'argent qu'il a sur lui** (même calcul que l'écran Argent). **Toucher un livreur** :
  📦 Recharger, ↩️ Décharger des produits, 💶 Décharger de l'argent (montant déjà rempli) ; **toucher une box** :
  recharger un livreur depuis cette box ou décharger dans cette box — le formulaire s'ouvre déjà rempli.
- **💶 Caisse** : 💶 Cash récupéré, 🧾 Dépense (charges / avance sur paye).
- **🛵 Livreurs** (⋯) : carte (Google Maps), message, recharger, dépense, service / pause, 🏁 fin de service
  (le récap de sa nuit s'affiche dans l'appli).
- **📊 Bilan** : débrief de la journée et totaux (affichés dans l'appli), 🧮 récap de ventes, 🔁 synchro d'une nuit
  de la semaine, journal (fichier dans le chat), 🗄 remise à zéro (dispatch, avec la vérification avant).
- **👥 Équipe** (dispatch) : valider / refuser une inscription, nom ou nom de feuille, prénom (aussi pour les
  livreurs des feuilles sans compte), rôle, bannir, réactiver, supprimer ; message à chacun.

- **🍾 Produits** : le catalogue (dispatch et franchisés, comme `/produits`) — ➕ ajouter des produits (un par
  ligne, « Nom : surnoms »), et pour chaque produit : nom, surnoms (pour reconnaître les commandes), goûts,
  🗑 supprimer. Mêmes contrôles que dans le chat (nom déjà pris, surnom partagé par deux produits).

**Entre franchisés, tout est partagé** : chaque franchisé voit toutes les courses (adresse complète, livreur,
produits, prix), même celles qu'il n'a pas envoyées, et peut agir dessus (attribuer, changer de livreur, heure,
adresse, produits…) pour donner un coup de main. Ses propres commandes portent ⭐ ; « ⭐ Les miennes » les isole.

Les données se mettent à jour toutes les 10 secondes. Chaque appel est signé par Telegram (vérifié avec le token
du bot) et réservé aux admins actifs ; les actions passent par exactement le même code que les boutons du chat.
Serveur web dans le bot (aiohttp, `PORT`), domaine public Railway. Base : `sql/migrations/021_webapp.sql`.

**🚦 Trafic en temps réel (TomTom).** Avec `TOMTOM_API_KEY`, toutes les 3 minutes, la position en direct de chaque
livreur (partagée dans Telegram) part chez TomTom avec l'adresse de sa course en cours : temps de trajet avec les
bouchons du moment. L'écran « En direct » montre cette heure (« 🚦 trafic », avec l'heure annoncée par le livreur
à côté), l'appli du livreur aussi (« D'après le trafic : 14 min · 6 min de bouchons »), et si elle dépasse de
10 min ou plus l'heure annoncée, le dispatch et les franchisés reçoivent une alerte (une fois par course). Une
seule course par livreur, pas sur place, pas en transports en commun (TomTom ne les calcule pas : l'estimation
habituelle reste) — environ 20 calculs par heure et par livreur en course, dans le quota gratuit de TomTom.

**🚇 Transports d'Île-de-France (IDFM).** Avec `IDFM_API_KEY` (compte gratuit sur la plateforme PRIM d'Île-de-France
Mobilités), les livreurs en 🚶 transports ont aussi leur heure d'arrivée, d'après les horaires réels (marche,
attente, métro, RER, bus, tram), et leur appli leur montre le trajet étape par étape (« 🚇 Métro 9 → Mairie de
Montreuil : Oberkampf → Robespierre », « 🚶 5 min à pied »), avec un avertissement en cas de perturbation. Même
fréquence, même alerte de retard ; l'écran « En direct » l'affiche « 🚇 transports ».

**Moins de messages.** Chaque avis va dans 🔔 Activité. En message Telegram, par défaut (« l'essentiel »), seuls
les problèmes et ce qui attend une action : aucun livreur disponible, livreur qui annule, annulée sur place,
stock manquant, course trop longue, position perdue, modification en attente, inscription, erreur… Chacun peut
choisir « Tout » dans ⚙️ Réglages. Les messages de ses propres courses (franchisé) ne changent pas.

### 🔒 Réservé au dispatch

Les franchisés gardent leurs commandes, les livreurs (attribuer, changer de livreur, service / pause), `/encours`
(toutes les courses), le stock, l'argent et les bilans. Seul le dispatch peut :

- **valider ou refuser** une inscription, **bannir**, **réactiver**, **supprimer** quelqu'un, **changer son rôle**,
  son **nom** ou son **nom de feuille** et les **prénoms** (`/prenom`) : sur la fiche d'un livreur, un franchisé n'a
  que 🟢 service / ⏸ pause et 📍 position ;
- **`/synchro`** et **`/reset`** (remise à zéro de la semaine).

Un franchisé qui tape l'une de ces commandes reçoit « 🔒 Réservé au dispatch. » ; elles n'apparaissent pas dans son
`/menu`.

### /synchro d'une nuit passée

`/synchro` renvoie la nuit en cours ; `/synchro hier`, `/synchro lundi` ou `/synchro 14/10` renvoient une nuit
passée, et des boutons sous le résultat proposent les autres nuits. Seulement la semaine en cours (depuis le
dernier `/reset`, six jours au plus) : chaque nuit va dans l'onglet de son jour, une nuit plus ancienne écraserait
celle du même jour. Sans danger : la feuille ignore ce qu'elle a déjà.

### Colonnes de calcul protégées

Les colonnes de calcul masquées ont une protection « avertissement seulement » : Dispatch O:V et Rechargement U:X
des 7 onglets de jour, Compta RAVI!F et COMPTA!Y:BG. Une personne qui modifie reçoit un avertissement ; le script et
le bot écrivent normalement. Après avoir masqué de nouvelles colonnes de calcul : dans le script, fonction
**protegerCalculs**, ▶ Exécuter.

### La fiche course (franchisé et admins)

Une seule fiche par course, la même sur le message de course du franchisé et, pour les admins, depuis
`/encours` (un bouton par course : ⏳ en attente, 🚴 en cours). Elle montre l'adresse, le prix, les produits et
l'heure souhaitée, avec les boutons : **👤 Attribuer** (en attente) ou **📦 Livrée** (en cours) · **✏️ Modifier**
(produits et prix) · **📍 Adresse** · **🕐 Heure** · **🔄 Changer de livreur** (en cours) · **💬 Contacter**
(le franchisé de la course) · **🗑 Retirer** (ou 🗑 Annuler pour un admin sur la course d'un autre).

- **🔄 Changer de livreur** : la liste des livreurs sans celui qui a la course, plus 🔁 Remettre en diffusion.
  La course passe directement au nouveau livreur (fiche complète, il écrit son temps) ; l'ancien est libéré
  et prévenu ; le franchisé et le dispatch sont prévenus comme pour une prise.
- **🕐 Heure** : écrire l'heure souhaitée (« 23h30 », « vers minuit ») ou « - » pour l'enlever. Le livreur de
  la course est prévenu et sa fiche mise à jour ; les propositions encore ouvertes aussi.

### Le menu des admins par chapitres (/menu)

Le ☰ de Telegram des admins ne garde que l'essentiel : `/menu`, `/encours`, `/livreurs`, `/users` (+ `/recap`
pour le dispatch, `/mescourses` et `/modele` pour les franchisés). **`/menu`** ouvre six chapitres :
🚚 Courses · 🛵 Livreurs · 👥 Utilisateurs · 📦 Stock · 💶 Argent · 📊 Bilans. Chaque chapitre liste ses
commandes avec une phrase d'explication, et chaque bouton lance la commande comme si elle avait été tapée.
Les mêmes chapitres s'affichent sous `/aide`. Toutes les commandes marchent toujours en les tapant.

Base créée avant cette version : exécuter une fois `sql/migrations/004_duty_forced.sql`.

### La fiche utilisateur (/users)

`/users` garde la liste détaillée par rôle et ajoute **un bouton par personne**. Sa fiche montre nom, prénom
(livreurs), rôle, statut, nom donné à l'inscription, @pseudo, service et moyen de déplacement, et l'activité de
la nuit (courses livrées, total, en cours). Boutons : **✏️ Nom** (ou **🏷 Nom de feuille** pour livreurs et
ravitailleurs) · **🙂 Prénom** · **🔄 Rôle** · **🟢 En service / ⏸ Pause** · **📍 Position** · **⛔ Bannir /
✅ Réactiver** · **🗑 Supprimer** · **↩️ Liste**. Un admin ne modifie pas sa propre fiche. Changer de rôle : un
livreur quitte le service (ses courses repartent aux autres), la personne reçoit son nouveau menu.

### 📱 L'appli des livreurs « Mes courses »

Le bouton **« Mes courses »** à gauche du champ de message, le gros bouton **📱 Mes courses (l'appli)** en bas de
l'écran, ou `/app` ouvrent une appli faite pour être la plus simple possible : très gros boutons, phrases
courtes, une chose à la fois. Quatre onglets en bas : 🚴 Mes courses · 💶 Mon argent · 📦 Mon stock · ☰ Plus.

- **Commencer** : choisir 🚶 / 🛵 / 🚗, puis **▶️ JE COMMENCE**. Sans position, une carte orange explique en
  4 étapes comment la partager (la position en direct se partage toujours dans le chat).
- **Stock du début (et de fin)** : « Le tableau dit que tu as… C'est juste ? » **✅ OUI** / **✏️ NON** (compteurs
  − / +). Tant que ce n'est pas fait, pas de course (comme dans le chat).
- **🆕 Nouvelle course pour toi** : quartier, distance, produits, prix, **✋ JE LA PRENDS** → il **tape son temps
  précis** (en minutes) puis ✅ JE LA PRENDS : sans temps, pas de prise ; le franchisé le reçoit avec « course prise ».
- **🚴 Ta course maintenant**, en 4 étapes numérotées : 1. Où ? (adresse, digicode, heure voulue, **🗺 Y ALLER**
  Google Maps / Waze) · 2. Ton temps (**⏱ J'ÉCRIS MON TEMPS** : le franchisé est prévenu) · 3. À donner, à
  encaisser · 4. **✅ C'EST LIVRÉ** → son temps (tapé) s'il ne l'a pas donné → **« Tu es sûr d'avoir donné : … »** (les
  produits et le montant) : **✅ OUI, J'AI DONNÉ ÇA** à appuyer **3 fois** (1/3, 2/3, 3/3, bouton grisé un instant
  entre deux appuis) ou **✏️ NON, JE CORRIGE** (la modification part au franchisé) → **💵 EN ESPÈCES** /
  **💳 PAR CARTE / VIREMENT**. Et : les messages avec le
  franchisé + **💬 ÉCRIRE AU FRANCHISÉ** (phrases toutes prêtes), **✏️ Le client a pris autre chose**
  (compteurs, le franchisé valide), **❌ Je ne peux pas la faire**, **🏁 J'ai presque fini**.
- **📋 Ensuite** : ses autres courses, dans l'ordre (une seule adresse à la fois).
- **💶 Mon argent** : son compte du jour — 📅 reste d'avant (pas encore remis) + 💵 encaissé aujourd'hui − 🧾 charges
  (− cash remis aujourd'hui, + reçu d'un livreur) = **ce qui lui reste** ; ses courses de la nuit,
  **🧾 J'AI PAYÉ UNE DÉPENSE** (⛽ 🚕 🍔 🅿️ 🚇, pour le travail ou avance sur paye, montant).
- **📦 Mon stock** : ce qu'il a d'après le tableau, et **🍬 ses goûts** à cocher.
- **☰ Plus** : ⏸ pause, **🏁 J'AI FINI MA SOIRÉE** (le récap s'affiche, puis le stock de fin), moyen de
  déplacement, position, « Comment ça marche » en 6 étapes.

Chaque bouton passe par exactement le même code que dans le chat (`livreur.take_course`, `set_eta`,
`request_edit`, `lifecycle.deliver`, `relay.relay_text`, `declare.confirm`, `cash.save_expense`…). Le chat
reste utilisable.

### 📱 L'appli des ravitailleurs « Ravitaillement »

Le bouton **« Ravitaillement »** à gauche du champ de message (ou `/app`). Même esprit que l'appli des livreurs :
gros boutons, compteurs − / +, rien à taper sauf un montant. Quatre onglets : 🧭 Tournée · 📦 Box ·
💼 Argent · ☰ Plus.

- **🧭 Tournée** : les livreurs **à voir en premier** en haut (en service, avec la raison : « 💶 420 € à
  récupérer » à partir de 300 €, « 📦 presque à court » à 3 articles ou moins, « plus rien sur lui »), puis les
  autres en service, puis ceux qui ne le sont pas. Pour chacun : ce qu'il a sur lui, le cash à récupérer, sa
  position et **🗺 Y ALLER** (itinéraire Google Maps), et quatre boutons :
  **📦 CHARGER** (le box, puis + par produit — le stock du box est indiqué — et le cash récupéré au passage),
  **↩️ REPRENDRE** (ce qu'il a, vers quel box), **💶 CASH** (prérempli avec ce qu'il doit), **↔️ DONNER À…**
  (vers un autre livreur, produit par produit ou tout son stock).
- Chaque fois : **VOIR LE RÉCAP** puis **✅ ENREGISTRER** — exactement comme `/ravi` et `/swipe` (livreur et
  dispatch prévenus, tableau Rechargement rempli, colonne Ravitailleur = son nom).
- **📦 Box** : d'abord le **🛒 réassort** — les produits sous leur seuil (total box + livreurs, ORGA ⑤), une
  quantité à racheter proposée (de quoi revenir à deux fois le seuil, réglable avec − / +) et le **coût estimé**
  avec les prix d'achat du tableau Compta (onglet STOCK) — puis le stock de chaque box.
- **💼 Argent** : **son compte lu dans l'onglet RAVI du Compta** (ce qu'il doit avoir sur lui, départ, récupéré,
  donné par le dispatch, charges, invest, remis ; ⏳ = noté dans le bot, pas encore écrit dans RAVI), ses
  dernières opérations, puis le cash à récupérer chez chaque livreur. **☰ Plus** : goûts chez les livreurs, mode
  d'emploi.
- **🧾 NOTER UNE DÉPENSE / UNE REMISE** (💼 Argent) : 🧾 une charge, 📦 un achat de stock (invest) ou 💸 de l'argent
  remis au dispatch — le montant, le motif et **📸 la photo du ticket** (appareil photo, réduite avant l'envoi).
  Depuis 📦 Box, **🛒 J'AI FAIT CE RÉASSORT** remplit l'achat de stock (montant estimé, liste des produits). Le
  dispatch reçoit la photo dans Telegram avec **✅ Valider / ❌ Refuser** (aussi dans l'appli Dispatch : 💶 Argent →
  Ravitailleur, carte « ✅ À valider », 📸 Ticket ; pastille rouge sur l'onglet). **Rien n'est compté dans son
  solde ni écrit dans RAVI avant ✅** ; le ravitailleur voit « ⏳ En attente du dispatch », puis est prévenu de la
  décision. (Colonnes `status`, `photo_file_id`, `decided_by`, `decided_at` de `ravi_moves`, migration 023.)

### Le menu du livreur (gros boutons, rien à taper)

Dès sa validation, le livreur a un menu de gros boutons en bas de l'écran (clavier Telegram) :
🟢 Je commence · ⏸ Pause · ✅ Livrée · ✏️ Modif · 🚴 Ma course · 💶 Ma caisse · 🍬 Mes goûts · 🧾 Dépense.
Chaque bouton fait la même chose que la commande (`/dispo`, `/pause`…) ; « ✅ Livrée » demande ensuite le
paiement (💵 / 💳) de la course en cours. « 🟢 Je commence » envoie deux messages : la position à partager
(ou « tu es en service »), puis la question « Comment tu te déplaces ce soir ? » avec un bouton par ligne,
en toutes lettres (🚶 À pied ou en transports · 🛵 Deux-roues · 🚗 Voiture) ; le choix est confirmé en clair.

### Validation par le livreur : temps, récapitulatif ×3, paiement

**Son temps précis est obligatoire** (pas de tranches). **✅ JE LA PRENDS** → « dans combien de temps tu y es ?
Écris ton temps précis » → il écrit **47** ou **1h10** : la course est à lui à ce moment-là (entre deux livreurs,
le premier qui écrit son temps l'a ; la demande vaut 3 minutes). Sa fiche arrive en bas du chat, avec « ⏱ Tu y
seras dans 47 min (vers 21:05) », et le franchisé et le dispatch reçoivent ce temps avec « course prise ». Une
course attribuée par un admin ou un franchisé : la fiche demande « ⏱ Écris ton temps » ; tant qu'il ne l'a pas
écrit, ni 📦 Livré, ni « OK », ni « Modif » (« Écris d'abord ton temps »). En retard, il écrit le nouveau temps.

**Puis le récapitulatif, à confirmer 3 fois.** 📦 Livré, ✅ Livrée (menu) ou « OK » affichent « 🧐 vérifie
bien ! Tu es sûr d'avoir donné au client : … » avec les produits et le montant : **✅ OUI, J'AI DONNÉ ÇA** à
appuyer trois fois (1/3, 2/3, 3/3), ou **✏️ NON, je corrige** (l'éditeur ; sa modification part au
franchisé). Seulement ensuite, le choix du paiement valide la livraison (« OK CB » ne saute plus ces étapes).
Il doit valider sa course avant de passer à la suivante : le bouton « Livré » d'une course en attente répond
« valide d'abord ta course en cours ». Un « ok merci » ne valide rien : seul un « OK » net compte.

**Modif** (aussi « modifier », « modification ») : le client a pris autre chose. L'éditeur de la commande
s'ouvre (quantités, produits du catalogue, prix de 10 en 10 €) ; à « Valider », la modification part au
**franchisé**, qui a le dernier mot (✅ Valider / ❌ Refuser), puis le livreur choisit le paiement, ce qui
valide la livraison. La commande ne change qu'à la validation du franchisé, et une course livrée n'est écrite
dans le tableau Dispatch qu'une fois sa décision prise (`/synchro` l'attend aussi). Le bouton « ✏️ Modifier
la commande » suit la même règle. Les modifications faites par un admin s'appliquent directement.
Sans réponse, le franchisé est relancé à 10 min, 40 min et 1 h 10 (avec ✅ / ❌ dans le rappel) ; au dernier
rappel, le dispatch est prévenu que la course n'est pas encore dans le tableau.

Base créée avant cette version : exécuter une fois `sql/migrations/015_pending_edit.sql`.

### Modification de la commande par le livreur

Sur place, le client prend parfois plus, moins ou autre chose. Sur sa course, le livreur appuie sur
**✏️ Modifier la commande** et corrige tout avec des boutons, sans rien taper :

- **➖ / ➕** sur chaque produit : seule la quantité change, **le prix ne bouge pas tout seul** (pas de calcul
  automatique) ; à 0, le produit disparaît ;
- **➕ Ajouter un produit** : la liste du catalogue s'affiche, un appui ajoute le produit ;
- toucher un produit ouvre son **prix** : boutons −50, −20, −10, +10, +20, +50 € (ou taper le prix, au choix) ;
  les prix vont toujours de 10 en 10 € ;
- **✅ Valider** enregistre, **↩️ Annuler** ne change rien.

À la validation, la course prend les nouveaux produits et le nouveau total (« à encaisser »), le franchisé et
le dispatch sont prévenus (ancien → nouveau prix), et c'est cette version qui part dans Google Sheets à la
livraison. Possible tant que la course n'est pas livrée.

### Google Sheets (facultatif)

Chaque course livrée peut s'écrire automatiquement dans la feuille « Dispatch » (onglets Lundi à Dimanche),
via un petit script Google ([`integrations/google_sheets/Code.gs`](integrations/google_sheets/Code.gs)).
Tout se fait depuis un téléphone, dans Chrome :

1. Ouvre **script.google.com** → **Nouveau projet**. Remplace le contenu par `Code.gs`.
   Mets à la place de `SPREADSHEET_ID` l'identifiant de la feuille (la partie entre `/d/` et `/edit` de son
   lien) et à la place de `A_REMPLACER` ton secret.
2. **Déployer → Nouveau déploiement → Application Web** ; « Exécuter en tant que : moi » ;
   « Qui a accès : Tout le monde ». Autorise l'accès demandé par Google.
3. Dans Railway : `GOOGLE_SHEETS_WEBHOOK_URL` = l'adresse obtenue (finit par `/exec`),
   `GOOGLE_SHEETS_SECRET` = le même secret.
4. Dans l'onglet **PARAMETRES**, colonnes **Q** et **R** à partir de la ligne 4 : en Q le nom du bot
   (« Livreur 2 ») ou le vrai nom, en R le nom de la feuille (« Livreur A »).

La colonne Vendeur vaut toujours « TOTAL » (constante `VENDEUR` du script) : une ligne dont la seule case remplie
est Vendeur = « TOTAL » compte comme vide, et après chaque écriture les cases Vendeur vidées repassent à « TOTAL ».

Chaque course livrée va dans l'onglet de sa nuit (livrée à 2h dans la nuit de lundi à mardi → « Lundi »),
sur la première ligne vide entre 2 et 41 : Vendeur « TOTAL », Livreur, Statut « OK », Adresse, puis jusqu'à 3 produits
avec leur quantité et leur prix (au-delà, la suite va sur la ligne vide suivante). Paiement : « Espèces » ou
« Virement », choisi par le livreur à la livraison. Le digicode et le commentaire ne vont jamais dans la feuille.

Le numéro de course est gardé dans une note sur la cellule Vendeur : le script n'écrit jamais deux fois la même
course et ne touche pas aux lignes remplies à la main. `/synchro` (dispatch) renvoie les courses de la nuit,
sans risque de doublon. Si un onglet est plein, le dispatch le voit dans la réponse de `/synchro`.

Une écriture refusée (script injoignable, code secret différent, onglet plein…) est signalée au dispatch, puis
**renvoyée toute seule toutes les 10 minutes** jusqu'à ce que le tableau l'accepte (courses, rechargements et
dépenses) ; le dispatch reçoit « ✅ Rattrapé dans le tableau ». Seulement pendant 36 h et depuis le dernier
`/reset` : au-delà, `/synchro` de la nuit.

### Paiement à la livraison

Quand le livreur a confirmé ce qu'il a donné (voir ci-dessus), le bot demande **💵 Espèces** ou **💳 Virement**
(↩️ Retour pour revenir à la fiche). Un admin qui marque une course livrée choisit aussi le mode. Le mode est enregistré, affiché au
dispatch et dans le journal (colonne « paiement » du CSV), et écrit dans la colonne **Paiement** de la feuille.

### Caisse des livreurs (`/depense`, `/caisse`, `/macaisse`)

- **`/depense`** (livreur pour lui-même, admin pour un livreur) : **🧾 Charges** (essence, repas… à ses frais)
  ou **💸 Avance sur paye**, puis le montant (boutons ±5/±10/±50 € ou montant tapé, centimes acceptés), puis le
  motif (boutons ou texte, facultatif), puis ✅ Enregistrer. La dépense s'écrit dans la zone **DÉPENSES
  LIVREURS** (lignes 46 à 57) de l'onglet de la nuit ; le dispatch (ou le livreur, si c'est un admin qui saisit)
  est prévenu.
- **`/caisse`** (admins et ravitailleurs) : cash à récupérer chez chaque livreur = ventes OK en espèces −
  dépenses − cash déjà récupéré, calculé **en direct** par le script (comme SOLDES ④, sans attendre les
  IMPORTRANGE), plus les mouvements du bot pas encore écrits. **💶 Récupérer** ouvre `/recharge` en « cash
  seulement », prérempli avec le montant dû.
- **`/macaisse`** (livreur) : ce qu'il doit remettre, avec le détail.
- **Compte du jour** (partout : appli livreur, Caisse de l'appli Dispatch, `/caisse`, `/macaisse`, fin de service) :
  📅 **reste d'avant** (ce qu'il avait encore des jours d'avant, pas remis au ravitailleur) + 💵 **encaissé
  aujourd'hui** (espèces) − 🧾 **charges** du jour (− 🤝 cash remis aujourd'hui, + ↔️ reçu d'un livreur par
  transfert) = **ce qui lui reste**. « Aujourd'hui » = la nuit en cours (jusqu'à `NIGHT_END_HOUR`) ; les
  mouvements du jour viennent de la base du bot, le reste d'avant = total de la semaine − mouvements du jour.

### Soldes jour par jour dans les tableaux (barres intelligentes)

La barre de chaque onglet du jour (Rechargement ligne 21, Dispatch ligne 43 : choisir un livreur) montre l'état
**à la fin de cette nuit**, plus le cumul de la semaine : Lundi = fin de lundi, Mardi = lundi + mardi, …,
Dimanche = toute la semaine (= SOLDES). Stock produit par produit, et argent : avant + encaissé − charges −
remis = à récupérer. Tout est en formules : corriger lundi met à jour les jours suivants, mercredi ne change
jamais l'onglet Mardi.

- **Rechargement, onglet JOURS** : 7 blocs (lignes 3, 12, 21… : en-têtes, puis 6 livreurs). Stock = bloc de la
  veille + chargé net du jour (même règle que SOLDES ②, Swipe compris) − ventes OK du jour (IMPORT, colonne Jour).
  Argent : reste d'avant (= reste de la veille + cash « Stock antérieur » du jour), encaissé (espèces du jour),
  charges (dépenses du jour), remis (colonne C du jour, Swipe déduit chez celui qui reçoit), reste.
- **Dispatch, BASE O9:V16** : dépenses (charges + paye) par livreur et par jour, importées dans Rechargement
  (IMPORT K10).
- **Dispatch, IMPORT A10** : import de JOURS!A1:U63, lu par la barre des onglets du jour.
- SOLDES ne change pas (total de la semaine) : le bot continue de s'en servir.

### Argent du ravitailleur (espace 💼 Ravi de l'appli Dispatch, dispatch seulement)

Ce que chaque ravitailleur **doit avoir sur lui** = départ + 💶 cash récupéré auprès des livreurs + 💰 ce que tu lui
as donné − 🧾 charges − 📦 invest − 💸 ce qu'il t'a remis.

**Va-et-vient appli ↔ tableaux** : l'espace lit les tableaux (action `ravi_sheet` du script). Le cash récupéré vient
des 7 onglets de jour du Rechargement (colonne C, colonne T = ravitailleur ; sans le « Stock antérieur » ni les
swipes), les mouvements viennent de l'onglet RAVI du Compta (une ligne écrite à la main compte comme une ligne du
bot ; un motif « Report… » est le départ de la semaine). Ce qui est noté dans l'appli et pas encore écrit dans les
tableaux s'affiche avec ⏳ (compté une seule fois). Script pas à jour : calcul sur les seuls enregistrements du bot,
avec un avertissement. Côté tableaux : Rechargement SOLDES!G (« Cash remis au ravitailleur ») → Compta IMPORT!BW →
RAVI!C2 (« Total récupéré »).

- **➕ Mouvement** : je lui donne (dépôt), il m'a remis, charge, invest — montant et motif ; le ravitailleur est
  prévenu ; chaque mouvement est recopié dans l'onglet RAVI du Compta (action `ravi_move` du script ; tant que le
  script n'est pas à jour, ⏳ « pas encore dans RAVI », renvoyé toutes les 10 min). 🗑 annule un mouvement (sa ligne
  RAVI est effacée).
- **🧮 Compter sa caisse** : ce qu'il a vraiment → écart (manque / en trop) gardé avec la date ; le solde ne bouge
  pas, **⚖️ Caler le solde sur le compté** en fait le nouveau départ.
- **🏁 Solde de départ** : fixe le solde à partir de maintenant (reprise des comptes). Avec les tableaux, l'écart
  est écrit dans RAVI (Dépôt ou Perso « Ajustement : solde fixé à … »). Sans départ, le calcul part du dernier reset.
- **Reset de la semaine** : le solde de chacun devient le départ de la nouvelle semaine (le registre continue) et une
  ligne Dépôt « Report semaine passée » est écrite dans RAVI.
- ⚠️ Cash récupéré **sans ravitailleur** (rechargement saisi par le dispatch sans « /ravi 1 ») : listé à part.
- Le ravitailleur voit son solde et le détail dans son appli (onglet 💶), et peut noter une charge (le dispatch est
  prévenu).

### Notifications des livreurs, sonnerie et raccourci (appli « Courses »)

- **Carte « NOUVELLE COURSE »** : la 1re ligne (lisible sur l'écran verrouillé) donne le quartier et le prix ;
  boutons **✅ JE LA PRENDS** (puis il écrit son temps précis) et **📱 OUVRIR** (ouvre la course dans l'appli
  « Mes courses »).
- **Seuls les messages importants sonnent** chez les livreurs (nouvelle course, relance, course retirée / modifiée /
  annulée, heure ou adresse changée, message du franchisé ou du dispatch, mise en service par le dispatch, alertes) ;
  le reste arrive sans bruit (`messaging.send(..., ring=True)`). Leur sonnerie dédiée veut donc dire « course ».
- **Relance** : course pas prise au bout de `RELANCE_SECONDS` (45 s, 0 : jamais), 2e notification qui sonne chez
  les livreurs encore en service de la vague, effacée dès que la course part.
- **Appli ouverte** : une nouvelle course s'affiche en plein écran, sonne et vibre (30 s max) ; le son se débloque
  au premier appui (🟢 JE SUIS PRÊT, règle d'iPhone).
- **Guide** (`/installer`, bouton dans l'appli livreur, ou « Envoyer le guide à tous les livreurs » dans l'admin) :
  icône scooter (`bot/static/media/icone-courses.png`), sonnerie à enregistrer pour les notifications
  (`sonnerie-course.mp3`, 2,7 s), raccourci sur l'écran d'accueil (Raccourcis sur iPhone, bouton Telegram sur
  Android) et réglages iPhone (bannières persistantes, Concentration).
- **Lien direct** : `https://t.me/<bot>?startapp` ouvre l'appli du bot (BotFather → Bot Settings → Configure Mini
  App → adresse `…/go`), qui envoie chacun vers la sienne (dispatch, livreur, ravitailleur). `APP_LINK` le remplace.

### Dispatch selon le stock

Avec `STOCK_ALERTS=1`, une course part **d'abord aux livreurs qui ont tout en stock** (stock de la feuille +
mouvements en vol − leurs autres courses en cours), puis à ceux dont le stock est inconnu — la distance
départage. **Un livreur à qui il manque un produit d'après le tableau ne la reçoit pas et ne peut pas la
prendre** : « Je prends » répond ce qui lui manque, et le dispatch (et les franchisés) sont prévenus. Si le
rechargement n'était simplement pas encore saisi : saisis-le (`/ravi`) et il la reprend, ou **👤 Attribuer**
la lui donne quand même. Si **aucun** livreur n'a tout, la course attend et les ravitailleurs et le dispatch
reçoivent une alerte (une fois par course). Les produits absents des colonnes de la feuille sont ignorés. Le
stock des livreurs est relu au plus une fois par minute.

### Plusieurs courses à la suite

Un livreur qui a déjà une adresse continue de recevoir les propositions et prend lui-même les suivantes
(`MAX_COURSES_PER_LIVREUR`, sans limite par défaut). Les livreurs libres (ou « bientôt libres ») passent avant
ceux qui ont déjà une course ; le stock compte ses courses déjà prises.

### Tous les franchisés sont au courant

Chaque avis du dispatch part aussi à **tous les franchisés**, même pour une course qui n'est pas la leur :
course créée, prise, délai, arrivée, sur place, livrée, retirée, annulée, adresse ou heure changée, modification,
stock, rechargements, dépenses, ventes, fin de service… Celui qui a agi et le franchisé de la course (qui a déjà
son propre message) ne la reçoivent pas en double. Restent au dispatch seul : les copies des messages 💬 entre un
livreur et un franchisé, les alertes techniques et les inscriptions à valider. `NOTIFY_FRANCHISES=0` coupe.

### Fin de service d'un livreur (`/close Livreur A`)

`/close Livreur A` (admins ; le prénom marche aussi) ou, pour le livreur lui-même, le bouton
**🏁 Fin de service** (ou `/close`) : le livreur passe hors service, et le récap de sa nuit part à l'admin, au
livreur et au dispatch — chaque course livrée (heure, numéro, franchisé, quartier, produits, prix, paiement),
le total (💵 / 💳), une course encore en cours s'il y en a, ses dépenses, le **stock encore sur lui** et le
**cash à récupérer** (d'après les tableaux, comme `/stock` et `/caisse`).

### Stock déclaré par le livreur (début et fin de service)

À sa **première prise de service de la nuit** (🟢 Je commence, `/dispo` ou partage de position) et à sa **fin
de service** (🏁, `/close`, ou `/close Livreur A` par un admin), le bot demande au livreur ce qu'il a sur lui,
en lui montrant le stock du tableau : **✅ C'est exact**, ou il écrit son stock (`3 US, 2 DIV`, une ligne par
produit, `US 3`, ou « rien »), voit l'aperçu (avec les écarts) et **confirme**. Le dispatch reçoit la
déclaration et les écarts avec le tableau. Sans confirmation au bout de 10 min : une relance au livreur et le
dispatch est prévenu (une fois). Une pause puis une reprise la même nuit ne redemandent rien. « OK » / « Modif »
valident toujours la course pendant la question ; un texte sans chiffre (« ok merci ») n'est pas pris pour un
stock. Table `stock_declarations` (migration 019).

**Pas de course avant la confirmation** : tant que son stock de début de service n'est pas confirmé, le livreur
n'est ni dans la diffusion ni dans le choix du franchisé ; dès qu'il confirme, les courses en attente lui sont
proposées. (Un admin peut toujours lui attribuer une course à la main.) `STOCK_DECLARATION=0` désactive tout.

### Changer l'adresse d'une course

Le client s'est trompé d'adresse ? Bouton **📍 Adresse** sur le message de la course (franchisé) ou dans
`/encours` (dispatch) : écris la bonne adresse (2e ligne facultative : digicode, étage…), vérifie l'aperçu, ✅.
La course garde son numéro, son livreur et ses produits. Course prise : le livreur reçoit « ⚠️📍 Nouvelle adresse »
(message qui sonne) et sa fiche est mise à jour. Course en attente : les propositions déjà envoyées aux livreurs
affichent la nouvelle adresse. Franchisé et dispatch prévenus ; les alertes « il arrive / sur place » repartent
pour la nouvelle adresse.

### Délai annoncé par le livreur

Quand il prend une course, le livreur reçoit « ⏱ Course #12 — dans combien de temps tu y es ? » et **écrit son
temps précis** : `47`, `47 min`, `1h10`… Le franchisé reçoit « ⏱ Livreur A sera chez ton client dans 47 min
(vers 22h52) », le dispatch aussi, et la fiche de la course du franchisé affiche l'heure prévue. En retard ? Il
écrit le nouveau temps : « ⏱ Nouveau délai ». Le temps va à sa course qui n'a pas encore de délai, sinon à la
plus ancienne ; pendant une autre saisie (montant d'une dépense, prix d'une « Modif », stock), un nombre n'est
pas pris pour un délai. Colonnes `courses.eta_minutes` / `eta_at` (migration 020).

### Débrief de la journée (`/close`)

Pour les admins, en fin de nuit : un message « 🔒 Journée close » qui résume la nuit, sans rien changer —
courses livrées et total (💵 espèces / 💳 virement), annulations, courses encore ouvertes, chiffres par livreur
(avec ses dépenses) et par franchisé, dépenses et rechargements de la nuit, puis, si Google Sheets est relié,
le cash à récupérer (cumul de la semaine) et les produits sous le seuil. Lancé le matin, il porte sur la nuit
qui vient de finir. Le dispatch reçoit le débrief quand c'est un franchisé qui clôt la journée.

### Remise à zéro de la semaine (`/reset`)

(Ancien nom `/cloture`, qui marche toujours.)

Pour les admins, le lundi matin (rappel automatique au dispatch le lundi à 6h05). Le bot montre d'abord ce qui
va se passer : stock encore chez les livreurs (**reporté**), cash pas encore récupéré et reste chez le
ravitailleur (**remis à zéro** : récupère-les avant), courses encore ouvertes. Puis **✅ Reset de la semaine** :

1. copie des 3 fichiers dans Google Drive, dossier **Archives bot / Reset du …** (si la copie échoue, rien
   n'est effacé) ;
2. le stock actuel des box (ORGA ④) devient le **stock initial** (COMPTA, onglet STOCK, colonnes B à P) ;
3. remise à zéro : lignes de commande et dépenses des 7 onglets de la feuille Dispatch (Vendeur repasse à
   TOTAL), lignes des 7 onglets du tableau Rechargement, MOUVEMENTS et RAVI du COMPTA ;
4. le stock encore chez chaque livreur est reporté par une ligne « Report clôture », box **« Stock antérieur »**,
   dans l'onglet du jour du tableau Rechargement.

**Box « Stock antérieur »** (5ᵉ choix de la colonne Box du tableau Rechargement, après Box 1, Box 2, Box 3 et
Swipe) : ce que le livreur avait déjà sur lui avant la semaine. Les produits comptent dans son stock (SOLDES ②)
sans sortir d'aucun box (ORGA ③) ; un montant en colonne C est du cash encore sur lui, qui s'ajoute au cash à
récupérer (SOLDES ④ et `/caisse`) au lieu d'être compté comme récupéré.

Il faut `COMPTA_SPREADSHEET_ID` dans le script et l'accès à Google Drive : après avoir collé le script, choisis
la fonction **autoriser**, **▶ Exécuter**, accepte, puis **Déployer → Gérer les déploiements → ✏️ → Version :
Nouvelle version** (l'adresse `/exec` ne change pas).

Base créée avant ces fonctions : exécuter une fois `sql/migrations/005_payment_expenses.sql`.

### Rechargement des livreurs (ravitailleur)

Un **ravitailleur** s'inscrit comme les autres (`/start` → Ravitailleur) et le dispatch le valide. Avec
`/recharge` (aussi disponible pour le dispatch), tout se fait par boutons dans un seul message :

1. le **livreur** ;
2. **📦 Chargement**, **↩️ Reprise** ou **💶 Cash seulement** ;
3. le **box** (liste `BOXES`) ;
4. les **produits** du catalogue et leurs quantités (−1, +1, +5) ;
5. le **cash récupéré** (boutons ±10, ±50, ±100 €, ou montant tapé) ;
6. **✅ Valider**.

Le livreur reçoit le détail (« 📦 Chargement reçu : +12 DIV, +6 KT »), le dispatch est prévenu, et la ligne
part dans le tableau **Rechargement** (même script Google que la feuille Dispatch, voir `RECHARGE_SPREADSHEET_ID`
dans `Code.gs`) : onglet de la nuit, première ligne libre entre 3 et 20, livreur, box, cash, quantités
(+ chargé, − repris) dans la colonne du produit, heure et ravitailleur. Noms : table **PARAMETRES J/K** du
tableau Rechargement (nom du bot → nom de la feuille). `/synchro` renvoie aussi les rechargements de la nuit.

Base créée avant le rechargement : exécuter une fois `sql/migrations/003_restocks.sql`.

## 7. Premier démarrage

1. Toi (compte dispatch) : envoie `/start` au bot → « Dispatch actif ».
2. Chaque franchisé et chaque livreur envoie `/start`, choisit son rôle, donne son nom.
3. Tu reçois une carte « 🆕 Nouvelle inscription » avec ✅ / ❌. Valide.
   Les noms visibles par les autres sont automatiques : « Franchisé 1 », « Livreur 1 »…
   Le vrai nom n'est visible que par toi.

### Comment tester seul

Un compte Telegram = un seul rôle. Pour tout tester il te faut **au moins trois comptes** :
dispatch, un franchisé, un livreur (et idéalement un second livreur pour tester la course
« déjà prise »). Utilise un second téléphone, ou ajoute des comptes dans l'appli Telegram
(Paramètres → *Ajouter un compte*, jusqu'à 3 par appli) avec d'autres numéros.

Le livreur doit partager sa **position en direct** : 📎 → Position → *Partager ma position en direct*.

---

## 8. Tests automatiques

```bash
pip install -r requirements.txt
pytest                       # tests unitaires (aucun réseau, aucune base)
```

Sans base, les tests `test_lock.py` et `test_scenarios.py` sont ignorés. Ils ont besoin d'une vraie base.
**Ils vident toutes les tables** : utilise un projet dédié aux tests, jamais la production.

**Option A — un projet Supabase de test** (schéma appliqué) :

```bash
SUPABASE_URL_TEST=https://xxxx.supabase.co SUPABASE_SERVICE_KEY_TEST=… pytest
```

**Option B — PostgreSQL + PostgREST en local** (ce qu'utilise Supabase sous le capot) :

```bash
createdb dispatch_test && psql -d dispatch_test -f sql/schema.sql
cat > postgrest.conf <<'CONF'
db-uri = "postgres://postgres@localhost:5432/dispatch_test"
db-schemas = "public"
db-anon-role = "postgres"
server-port = 3055
CONF
postgrest postgrest.conf &          # binaire : github.com/PostgREST/postgrest/releases
POSTGREST_URL_TEST=http://localhost:3055 pytest
```

`test_scenarios.py` fait tourner **le vrai bot** (handlers, base, verrou) contre un faux Telegram :
inscription, commandes, vagues, prise simultanée, relais, annulations, récap, journal, CSV, exclusions,
mur de confidentialité. Anthropic, l'API Adresse et Whisper y sont simulés.

Ces tests ne remplacent pas un essai réel sur Telegram (voir la checklist ci-dessous).

## 9. Checklist d'essai sur Telegram

- [ ] **Étape 1** — un franchisé et un livreur s'inscrivent, le dispatch valide, chacun reçoit son message de bienvenue.
- [ ] **Étape 2** — les 4 exemples de commande produisent les bonnes fiches ; un vocal est transcrit ; une adresse hors zone (Lyon) est refusée.
- [ ] **Étape 3** — deux livreurs appuient en même temps sur « Je prends » : un seul obtient la course, l'autre voit « déjà prise ».
- [ ] **Étape 4** — aucun livreur en service → notification → un livreur fait `/dispo` et partage sa position → il reçoit la course.
- [ ] **Étape 5** — une nuit complète avec 2 franchisés et 2 livreurs, puis `/recap` et `/journal` (avec le CSV).

---

## 10. Structure

```
bot/
  main.py            point d'entrée, handlers, error_handler global
  config.py          variables d'environnement (validées au démarrage)
  db.py              toutes les requêtes Supabase (une fonction par requête)
  texts.py           tous les textes envoyés
  keyboards.py       boutons inline
  messaging.py       envois/éditions sûrs (bot bloqué, message trop ancien…)
  timeutil.py        heure de Paris, découpage des nuits
  jobs.py            tâches planifiées
  handlers/          onboarding, franchise, livreur, dispatch, relay, location, restock, stock_view, cash,
                     cloture, messages (aiguillage), common
  services/          extraction, geocoding, transcription, distance, broadcast, lifecycle, sheets, stock,
                     cash, restock, arrival, order_edit, names
sql/schema.sql       schéma à exécuter une fois
tests/               tests unitaires + verrou + scénarios de bout en bout
DECISIONS.md         choix faits là où la spécification ne tranchait pas
```
