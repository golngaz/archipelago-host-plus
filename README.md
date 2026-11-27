# Archipelago Host+ (module pour Archipelago 0.6.8)

Un seul fichier à installer : **`hostplus.apworld`**.
Il ajoute un bouton **Host+** dans le Launcher. Host+ fait la même chose que **Host** (héberger un multiworld
choisi dans `output/`), mais avec une interface graphique.

## Installation (après ta run en cours)

1. Double-clique sur `hostplus.apworld`. Archipelago l'ouvre avec « Install APWorld » et le copie dans
   `custom_worlds/`, comme n'importe quel apworld.
2. Relance le Launcher. Le bouton **Host+** apparaît (catégorie Misc).
3. Pour désinstaller, supprime `custom_worlds/hostplus.apworld`.

Aucun fichier d'Archipelago n'est modifié.

## Ce que fait Host+

| Onglet | Contenu |
|---|---|
| **Lancer** | La liste des `.zip` / `.archipelago` du dossier `output` (date, et si un `.apsave` existe = reprise). Tu peux aussi parcourir un autre fichier. Tu peux changer le port et les mots de passe ; le reste vient de `host.yaml`, comme avec Host. Double-clic = héberger. |
| **Console** | Les logs en couleur, avec un badge par type (ITEM, HINT, JOIN, PART, CHAT, CMD…). Items colorés selon leur classe (progression / utile / piège / normal), joueurs, lieux, statut des hints. Filtres par type, recherche, défilement auto. Un clic sur une ligne la copie. Les tracebacks sont repliés sur une ligne. |
| **Hints** | Tableau triable de **tous les hints de toutes les sessions** : sessions Host+, `.apsave`, et les anciens logs du Host classique. Filtres : texte, joueur, non trouvés, seed actuelle, source (console / joueurs / sauvegarde / anciens logs). L'état du quota est affiché en haut. |
| **Joueurs** | Connexion (en jeu / tracker / hors ligne), statut (★ GOAL), barre de progression des checks, items reçus, hints, dernier check. Un clic sur un joueur ouvre la liste de ses items reçus. |
| **Sessions** | Toutes les sessions trouvées dans les logs `Server_*.txt` : début, fin, seed, joueurs, nombre d'items et de hints. Double-clic pour rouvrir le log en couleur, avec filtres et recherche. |

### Quota de hints

- `/hint` et `/hint_location` consomment **1 hint du quota**, seulement s'ils révèlent un **nouveau** hint.
  Si le hint est déjà connu, introuvable, ou si le nom est faux, rien n'est consommé.
- Par défaut tu gagnes **1 hint par heure de jeu**. Le temps n'avance que si **au moins 2 joueurs** sont
  connectés avec un vrai client de jeu (les trackers et text clients ne comptent pas).
  Le temps est cumulé et sauvegardé **par seed**, donc il survit aux redémarrages.
- Sans hint disponible, la commande est refusée et Host+ indique dans combien de temps de jeu le prochain se débloque.
- **`/admin-hint <joueur> <item>`** et **`/admin-hint-location`** : comme `/hint`, sans quota, et **non ajoutés
  à l'historique** (exclus de l'archive des hints).
- `/quota` affiche l'état du quota. Le bouton **Quota…** permet de régler : hints par heure, joueurs minimum,
  hints bonus, activer/désactiver, et corriger le temps de jeu compté (pratique pour une seed déjà commencée).

### Autocomplétion

Tape `/` : les commandes sont proposées. Ensuite, selon le paramètre : les **slots**, puis les **items** ou
**lieux du jeu de ce slot** (groupes compris), ou les options de `/option`.
Navigation : ↑/↓ pour choisir, **Tab** pour valider, Échap pour fermer. Sans suggestion ouverte, ↑/↓ parcourt l'historique.
La ligne d'aide affiche la signature et la description de la commande.
Les suggestions sont déduites des signatures des commandes du serveur : une nouvelle commande d'Archipelago
est donc prise en charge sans modifier Host+.

## Pourquoi il n'y a pas de régression

Host+ **ne réimplémente pas le serveur**. Il lance `MultiServer.main()` tel quel, avec les mêmes arguments que
Host (`MultiServer.parse_args()` lit `host.yaml`). Il se branche uniquement aux points d'extension :

- une **sous-classe** de `MultiServer.Context`, la même technique que le WebHost officiel ;
- une **sous-classe** de `ServerCommandProcessor` : toutes les commandes d'origine restent (`/save`, `/send`,
  `/release`, `/collect`, `/option`, `/alias`, `/countdown`, `/exit`, admin à distance…) ;
- la lecture de stdin est remplacée par la zone de saisie : on appelle le même `ctx.commandprocessor` ;
- un handler de logging en plus. Le fichier `logs/Server_*.txt` et le `.apsave` restent écrits par Archipelago.

Toutes les surcharges appellent l'implémentation d'origine. Seule différence visible dans les logs : chaque
commande tapée est notée `[Host+] > /commande`. Ça sert à attribuer les hints (console / admin) quand on relit les logs.

## Données de Host+

Elles sont toutes dans `C:\ProgramData\Archipelago\HostPlus\` (créé au premier lancement) :

- `seeds/<seed>.json` : réglages du quota, temps de jeu compté, journal des `/hint` ;
- `hints_archive.json` : l'archive de tous les hints ;
- `sessions.json` : seed et fichier de chaque session Host+ ;
- `logs/` : copies des `Server_*.txt`, car Archipelago supprime ses logs au bout de 7 jours.

## Limites connues

- Les sessions lancées avec l'ancien Host n'indiquent pas la seed dans leur log : elle apparaît « ? ».
  Le filtre « Seed actuelle » se rabat alors sur les noms des joueurs.
- Dans les anciens logs, la classe des items (progression / utile…) n'est pas connue : ils sont affichés en cyan.
  En direct, la couleur est exacte.
- Host+ et Host utilisent le même port (host.yaml) : ne lance pas les deux en même temps.

## Fichiers

- `hostplus.apworld` : le module à installer ;
- `src/hostplus/` : le code source (`server_bridge.py` = branchement au serveur, `gui.py` = interface,
  `storage.py` = persistance et lecture des logs, `colorize.py`, `autocomplete.py`) ;
- `build_apworld.py` : reconstruit l'apworld depuis `src/` ;
- `captures/` : captures d'écran du test.
