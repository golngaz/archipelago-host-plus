"""
Pont entre Host+ et le MultiServer d'origine.

Principe anti-régression : on n'écrit PAS un nouveau serveur. On exécute MultiServer.main() tel quel,
avec les mêmes arguments que le Host (parse_args() lit host.yaml), et on se branche uniquement via :
  * une sous-classe de MultiServer.Context (comme le fait le WebHost d'Archipelago),
  * une sous-classe de MultiServer.ServerCommandProcessor (toutes les commandes d'origine restent dispo),
  * le remplacement de la coroutine console() (lecture de stdin) par une file alimentée par l'interface,
  * un handler de logging en plus (le fichier logs/Server_*.txt reste écrit par Archipelago).
Toutes les méthodes surchargées appellent l'implémentation d'origine avec *args/**kwargs.
"""
from __future__ import annotations

import asyncio
import collections
import datetime
import logging
import os
import sys
import threading
import time
import typing

import Utils
import MultiServer
from Utils import get_intended_text

from . import storage

logger = logging.getLogger("HostPlus")
output_logger = logging.getLogger("HostPlus.output")

DEFAULT_NON_GAME_TAGS = {"HintGame", "Tracker", "TextOnly"}


def non_game_tags() -> set:
    tags = getattr(MultiServer, "_non_game_messages", None)
    return set(tags.keys()) if isinstance(tags, dict) else set(DEFAULT_NON_GAME_TAGS)


class GuiLogHandler(logging.Handler):
    """Récupère tous les records pour l'interface (thread-safe via deque)."""

    def __init__(self, sink: collections.deque):
        super().__init__(logging.DEBUG)
        self.sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
            if record.exc_info and record.levelno >= logging.ERROR:
                import traceback
                msg += "\n" + "".join(traceback.format_exception(*record.exc_info)).rstrip()
            self.sink.append((record.created, record.name, record.levelno, msg))
        except Exception:
            pass


class HostController:
    """État partagé entre le serveur (asyncio) et l'interface (Kivy, même boucle)."""

    def __init__(self):
        storage.ensure_dirs()
        self.records: collections.deque = collections.deque(maxlen=20000)
        self.gui_handler = GuiLogHandler(self.records)
        self.ctx: typing.Optional["HostPlusContext"] = None
        self.seed: typing.Optional[storage.SeedData] = None
        self.archive = storage.HintArchive()
        self.sessions = storage.SessionIndex()
        self.log_file: str = ""
        self.multidata: str = ""
        self.server_task: typing.Optional[asyncio.Task] = None
        self.running = False
        self.stopped_reason = ""
        self.started_at: float = 0.0
        self.input_queue: asyncio.Queue | None = None
        self._capture: typing.Optional[list] = None
        self.console_keys: set[str] = set()       # clés des hints créés par /hint console
        self.loaded_keys: set[str] = set()        # hints déjà présents dans le .apsave au chargement
        self.hints_version = 0
        self.connected_players = 0
        self._recent_deaths: dict = {}
        self._install_logging()

    # ------------------------------------------------------------------ logging
    def _install_logging(self):
        root = logging.getLogger()
        root.addHandler(self.gui_handler)
        if root.level > logging.INFO or root.level == logging.NOTSET:
            root.setLevel(logging.INFO)
        original = Utils.init_logging
        controller = self

        if getattr(original, "_hostplus_wrapped", False):
            return

        def init_logging_wrapper(*args, **kwargs):
            original(*args, **kwargs)  # comportement d'origine (fichier logs/Server_*.txt)
            r = logging.getLogger()
            if controller.gui_handler not in r.handlers:
                r.addHandler(controller.gui_handler)
            for h in r.handlers:
                if isinstance(h, logging.FileHandler):
                    controller.log_file = getattr(h, "baseFilename", "") or controller.log_file

        init_logging_wrapper._hostplus_wrapped = True
        Utils.init_logging = init_logging_wrapper

    def output(self, text: str):
        """Sortie des commandes console : affichée dans l'interface, pas dans le fichier (comme le Host)."""
        output_logger.info(text, extra={"NoFile": True})

    # ------------------------------------------------------------------ server lifecycle
    def build_args(self, multidata: str, overrides: dict) -> "argparse.Namespace":
        """Mêmes arguments que le Host : MultiServer.parse_args() avec les valeurs de host.yaml."""
        saved_argv = sys.argv
        try:
            sys.argv = [saved_argv[0] if saved_argv else "MultiServer", multidata]
            args = MultiServer.parse_args()
        finally:
            sys.argv = saved_argv
        for key, value in overrides.items():
            if value is None or value == "":
                continue
            if hasattr(args, key):
                setattr(args, key, value)
        return args

    def start(self, multidata: str, overrides: dict) -> None:
        if self.running:
            return
        self.multidata = multidata
        args = self.build_args(multidata, overrides)
        # nouvelle run (ou relance) : on repart d'un état vide, rien ne doit déborder de la run précédente
        self.ctx = None
        self.seed = None
        self.log_file = ""
        self.stopped_reason = ""
        self.console_keys = set()
        self.loaded_keys = set()
        self._recent_deaths = {}
        self.connected_players = 0
        self.records.clear()
        self.hints_version += 1
        self.input_queue = asyncio.Queue()
        _install_context_factory()                     # main() instanciera HostPlusContext
        if not hasattr(MultiServer, "console"):
            logger.warning("Host+ : MultiServer.console introuvable (version d'Archipelago différente ?) — "
                           "les commandes tapées dans l'interface risquent de ne pas être lues.")
        MultiServer.console = self._console            # remplace la lecture de stdin
        _install_packet_filter()                       # filtre DeathLink (Bounce) par joueur
        self.running = True
        self.started_at = time.time()
        self.server_task = asyncio.create_task(self._run_main(args))

    async def _run_main(self, args):
        try:
            await MultiServer.main(args)
            self.stopped_reason = "Serveur arrêté."
        except asyncio.CancelledError:
            self.stopped_reason = "Serveur arrêté."
        except SystemExit:
            self.stopped_reason = "Serveur arrêté (aucun fichier)."
        except BaseException as e:  # noqa
            logger.exception(f"Le serveur s'est arrêté sur une erreur : {e}")
            self.stopped_reason = f"Erreur : {e}"
        finally:
            self.running = False
            self.flush(force=True)
            if self.ctx and self.ctx.saving:
                try:
                    self.ctx._save()
                except Exception as e:
                    logger.exception(e)
            self._end_session()

    async def _console(self, ctx):
        """Remplace MultiServer.console : mêmes appels à ctx.commandprocessor, mais depuis l'interface."""
        while not ctx.exit_event.is_set():
            try:
                text = await self.input_queue.get()
                if text is None:
                    continue
                ctx.commandprocessor(text)
            except asyncio.CancelledError:
                ctx.logger.info("ConsoleTask cancelled")
                return
            except Exception:
                logger.exception("Erreur lors de l'exécution de la commande")

    def send_command(self, text: str) -> None:
        text = text.strip()
        if not text:
            return
        logging.getLogger().info(storage.ECHO_PREFIX + text)  # écho (aussi dans le fichier de log)
        if self.running and self.input_queue is not None:
            self.input_queue.put_nowait(text)
        else:
            self.output("Le serveur n'est pas lancé.")

    def stop(self) -> None:
        if self.ctx and self.running:
            try:
                self.ctx.commandprocessor._cmd_exit()
            except Exception as e:
                logger.exception(e)

    # ------------------------------------------------------------------ hooks from context
    def on_context_created(self, ctx: "HostPlusContext"):
        self.ctx = ctx

    def on_loaded(self, ctx: "HostPlusContext"):
        """Appelé après ctx.load() + chargement du .apsave (seed connue)."""
        self.seed = storage.SeedData(ctx.seed_name or "unknown")
        self.loaded_keys = {self.key_for(t, h) for (t, h) in self.iter_hints()}
        log_name = os.path.basename(self.log_file) if self.log_file else ""
        if log_name:
            self.sessions.register(log_name, seed=ctx.seed_name, multidata=self.multidata,
                                   start=storage.now_str(), hostplus=True)
        self.sync_archive(initial=True)
        asyncio.create_task(self._ticker())

    def ensure_loaded(self):
        """Filet de sécurité si le crochet init_save n'a pas été appelé (future version d'AP)."""
        ctx = self.ctx
        if self.running and ctx and self.seed is None and getattr(ctx, "seed_name", "") and \
                getattr(ctx, "player_names", None):
            self.on_loaded(ctx)

    def _end_session(self):
        log_name = os.path.basename(self.log_file) if self.log_file else ""
        if log_name:
            self.sessions.register(log_name, end=storage.now_str())
        try:
            storage.archive_logs()
        except Exception:
            pass

    async def _ticker(self):
        last = time.monotonic()
        last_save = last
        while self.running and self.ctx and not self.ctx.exit_event.is_set():
            await asyncio.sleep(1.0)
            now = time.monotonic()
            dt = min(5.0, now - last)
            last = now
            self.connected_players = self.count_playing_slots()
            if self.seed and self.connected_players >= int(self.seed.quota.get("min_players", 2)):
                self.seed.playtime += dt
                self.seed.dirty = True
            self.sync_archive()
            if now - last_save > 30:
                last_save = now
                self.flush()

    def flush(self, force: bool = False):
        try:
            if self.seed and (self.seed.dirty or force):
                self.seed.save()
            if self.archive.dirty or force:
                self.archive.save()
        except Exception as e:
            logger.warning(f"Host+ : sauvegarde impossible ({e})")

    # ------------------------------------------------------------------ helpers on ctx
    def count_playing_slots(self) -> int:
        ctx = self.ctx
        if not ctx:
            return 0
        excluded = non_game_tags()
        slots = set()
        for team, slot_clients in ctx.clients.items():
            for slot, clients in slot_clients.items():
                for c in clients:
                    if getattr(c, "auth", True) and not (set(getattr(c, "tags", ())) & excluded):
                        slots.add((team, slot))
                        break
        return len(slots)

    def iter_hints(self):
        ctx = self.ctx
        if not ctx:
            return
        seen = set()
        for (team, _slot), hints in list(ctx.hints.items()):
            for h in list(hints):
                ident = (team, h.receiving_player, h.finding_player, h.location, h.item)
                if ident in seen:
                    continue
                seen.add(ident)
                yield team, h

    def names_for(self, team: int, h) -> tuple[str, str, str, str]:
        ctx = self.ctx
        recv = ctx.player_names.get((team, h.receiving_player), str(h.receiving_player))
        find = ctx.player_names.get((team, h.finding_player), str(h.finding_player))
        item = ctx.item_names[ctx.slot_info[h.receiving_player].game][h.item]
        loc = ctx.location_names[ctx.slot_info[h.finding_player].game][h.location]
        return recv, item, find, loc

    def key_for(self, team: int, h) -> str:
        return storage.hint_key(*self.names_for(team, h))

    def status_name(self, h) -> str:
        names = getattr(MultiServer, "status_names", {})
        s = names.get(h.status, "")
        return s.strip("()") if s else ("found" if h.found else "")

    def sync_archive(self, initial: bool = False):
        """Recopie les hints du serveur (ctx.hints, donc aussi ceux des joueurs et du .apsave) dans l'archive."""
        if not self.ctx:
            return
        seed_name = self.ctx.seed_name
        session = os.path.basename(self.log_file) if self.log_file else ""
        admin = self.seed.admin_keys if self.seed else set()
        for team, h in self.iter_hints():
            try:
                recv, item, find, loc = self.names_for(team, h)
            except Exception:
                continue
            key = storage.hint_key(recv, item, find, loc)
            if key in admin:
                continue
            if key in self.console_keys:
                source = "console"
            elif key in self.loaded_keys:
                source = "sauvegarde"
            else:
                source = "joueur"
            if self.archive.upsert(receiver=recv, item=item, finder=find, location=loc, entrance=h.entrance or "",
                                   status=self.status_name(h), found=bool(h.found), source=source, seed=seed_name,
                                   session=session, when=storage.now_str() if not initial else "",
                                   item_flags=int(h.item_flags),
                                   receiver_game=self.ctx.games.get(h.receiving_player, ""),
                                   finder_game=self.ctx.games.get(h.finding_player, "")):
                self.hints_version += 1

    def hint_belongs_to_current(self, e: dict) -> bool:
        """Le hint de l'archive appartient-il à la partie hébergée ?

        - hint avec seed connue : la seed doit être celle du serveur (strict) ;
        - hint sans seed (anciens logs du Host classique) : les noms des joueurs ne suffisent pas (on rejoue souvent
          avec les mêmes pseudos), donc on exige que les deux joueurs existent ET que l'item existe dans le jeu
          actuel du receveur et le lieu dans le jeu actuel du trouveur ; si le jeu est connu, il doit aussi correspondre.
        """
        ctx = self.ctx
        if not ctx:
            return True
        seed = e.get("seed") or ""
        if seed:
            return seed == ctx.seed_name
        try:
            recv = ctx.player_name_lookup.get(e["receiver"])
            find = ctx.player_name_lookup.get(e["finder"])
            if not recv or not find:
                return False
            recv_game, find_game = ctx.games[recv[1]], ctx.games[find[1]]
            if e.get("receiver_game") and e["receiver_game"] != recv_game:
                return False
            if e.get("finder_game") and e["finder_game"] != find_game:
                return False
            items = ctx.item_names_for_game(recv_game) or {}
            locs = ctx.location_names_for_game(find_game) or {}
            return e["item"] in items and e["location"] in locs
        except Exception:
            return False

    # ------------------------------------------------------------------ hint capture
    def snapshot_keys(self) -> set:
        return {(t, h.receiving_player, h.finding_player, h.location, h.item) for t, h in self.iter_hints()}

    def run_captured(self, func: typing.Callable[[], typing.Any]) -> tuple[typing.Any, list[str]]:
        before = self.snapshot_keys()
        result = func()
        new_keys = []
        for t, h in self.iter_hints():
            ident = (t, h.receiving_player, h.finding_player, h.location, h.item)
            if ident not in before:
                try:
                    new_keys.append(self.key_for(t, h))
                except Exception:
                    pass
        return result, new_keys

    # ------------------------------------------------------------------ deathlink
    def slot_has_deathlink(self, team: int, slot: int) -> bool:
        """DeathLink détecté : un client connecté sur ce slot porte le tag "DeathLink"."""
        ctx = self.ctx
        if not ctx:
            return False
        for c in ctx.clients.get(team, {}).get(slot, []):
            if "DeathLink" in getattr(c, "tags", ()):
                return True
        return False

    def on_deathlink(self, ctx, client, args: dict) -> bool:
        """Une mort arrive d'un client. Retourne True pour la relayer (comportement normal), False pour la bloquer."""
        name = ctx.player_names.get((client.team, client.slot), f"slot {client.slot}")
        data = args.get("data") if isinstance(args.get("data"), dict) else {}
        ident = (client.team, client.slot, data.get("time"))
        if data.get("time") is not None and ident in self._recent_deaths:
            return self._recent_deaths[ident]  # même mort envoyée par un 2e client du même slot : même décision, pas de double comptage
        cause = str(data.get("cause") or "").strip()
        root = logging.getLogger()
        if not self.seed:
            return True
        dl = self.seed.deathlink_player(name)
        dl["total"] += 1
        dl["last"] = storage.now_str()
        dl["last_cause"] = cause[:200]
        self.seed.dirty = True
        cause_txt = f" ({cause})" if cause else ""
        if not self.seed.deathlink_enabled:
            decision, why = False, "DeathLink coupé pour tout le monde"
        elif not dl.get("enabled", True):
            decision, why = False, "DeathLink désactivé pour ce joueur"
        else:
            every = max(1, int(dl.get("every", 1)))
            dl["pending"] = int(dl.get("pending", 0)) + 1
            if dl["pending"] >= every:
                dl["pending"] = 0
                decision, why = True, ""
            else:
                decision, why = False, f"{dl['pending']}/{every}"
        if decision:
            dl["sent"] += 1
            root.info(f"[DeathLink] {name} est mort{cause_txt} -> transmis à tout le monde")
        else:
            root.info(f"[DeathLink] {name} est mort{cause_txt} -> non transmis ({why})")
            try:
                ctx.notify_client(client, f"[Host+] Ta mort n'a pas déclenché le DeathLink ({why}).")
            except Exception:
                pass
        if data.get("time") is not None:
            self._recent_deaths[ident] = decision
            if len(self._recent_deaths) > 200:
                for k in list(self._recent_deaths)[:100]:
                    del self._recent_deaths[k]
        self.flush()
        return decision

    # ------------------------------------------------------------------ resolver for colorizer
    def item_flags(self, sender: str, location: str) -> int:
        ctx = self.ctx
        if not ctx:
            return -1
        try:
            team_slot = ctx.player_name_lookup.get(sender)
            if not team_slot:
                return -1
            slot = team_slot[1]
            game = ctx.slot_info[slot].game
            loc_id = ctx.location_names_for_game(game)[location]
            return int(ctx.locations[slot][loc_id][2])
        except Exception:
            return -1

    def player_names(self):
        if not self.ctx:
            return ()
        return list(self.ctx.player_names.values())


controller: typing.Optional[HostController] = None


def _install_packet_filter():
    """Enveloppe MultiServer.process_client_cmd (appelée par nom à chaque paquet reçu) pour filtrer les DeathLink.
    Tous les autres paquets, et les DeathLink autorisés, passent tels quels à la fonction d'origine."""
    original = getattr(MultiServer, "_hostplus_original_process_client_cmd", None) or MultiServer.process_client_cmd
    MultiServer._hostplus_original_process_client_cmd = original

    async def process_client_cmd(ctx, client, args, *rest, **kwargs):
        try:
            if isinstance(args, dict) and args.get("cmd") == "Bounce" and getattr(client, "auth", False):
                tags = args.get("tags")
                if isinstance(tags, (list, set, tuple)) and "DeathLink" in tags:
                    if not get_controller().on_deathlink(ctx, client, args):
                        return
        except Exception:
            logger.exception("Host+ : erreur dans le filtre DeathLink (paquet relayé normalement)")
        return await original(ctx, client, args, *rest, **kwargs)

    MultiServer.process_client_cmd = process_client_cmd


def _install_context_factory():
    """Fait instancier HostPlusContext par MultiServer.main() sans modifier MultiServer.

    Le nom global `Context` est remplacé le temps d'UN appel, puis aussitôt restauré : le code d'origine
    (ex. `super(Context, self).__init__()`) voit donc toujours la vraie classe."""
    original = getattr(MultiServer, "_hostplus_original_context", None) or MultiServer.Context
    MultiServer._hostplus_original_context = original

    def factory(*args, **kwargs):
        MultiServer.Context = original
        return HostPlusContext(*args, **kwargs)

    MultiServer.Context = factory


def get_controller() -> HostController:
    global controller
    if controller is None:
        controller = HostController()
    return controller


def _fmt_minutes(seconds: float) -> str:
    seconds = int(seconds)
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h{m:02d}"
    if m:
        return f"{m} min {s:02d}s"
    return f"{s}s"


class HostPlusCommandProcessor(MultiServer.ServerCommandProcessor):
    """Toutes les commandes du Host d'origine + quota sur /hint et /hint_location + /admin-hint."""

    def output(self, text: str):
        super().output(text)  # comportement d'origine (print + réponse aux admins distants)
        get_controller().output(text)

    def __call__(self, raw: str):
        if raw:
            stripped = raw.lstrip()
            low = stripped.lower()
            for alias, real in (("/admin-hint-location", "/admin_hint_location"),
                                ("/admin-hint_location", "/admin_hint_location"),
                                ("/admin-hint", "/admin_hint"),
                                ("/hint-location", "/hint_location")):
                if low.startswith(alias) and (len(low) == len(alias) or low[len(alias)] == " "):
                    raw = real + stripped[len(alias):]
                    break
        return super().__call__(raw)

    # -- quota ---------------------------------------------------------------
    def _quota_block(self) -> bool:
        c = get_controller()
        seed = c.seed
        if not seed or not seed.quota.get("enabled", True):
            return False
        if seed.available >= 1:
            return False
        nxt = seed.seconds_to_next()
        min_players = int(seed.quota.get("min_players", 2))
        if nxt is None:
            self.output("Hint verrouillé : le quota est à 0 hint/heure. Utilise /admin-hint pour forcer.")
        else:
            self.output(f"Hint verrouillé : prochain hint dans {_fmt_minutes(nxt)} de jeu "
                        f"(le temps ne compte que quand au moins {min_players} joueurs jouent ; "
                        f"actuellement {c.connected_players}). /admin-hint pour forcer sans décompter.")
        return True

    def _run_counted(self, label: str, func):
        c = get_controller()
        if self._quota_block():
            return False
        result, new_keys = c.run_captured(func)
        if new_keys:
            c.console_keys.update(new_keys)
            if c.seed:
                c.seed.journal.append({"time": storage.now_str(), "command": label, "hints": new_keys})
                c.seed.dirty = True
                c.flush()
                self.output(f"Hint décompté du quota : il reste {c.seed.available} hint(s) disponible(s).")
            c.sync_archive()
        return result

    def _run_admin(self, func):
        c = get_controller()
        result, new_keys = c.run_captured(func)
        if new_keys:
            for key in new_keys:
                c.archive.exclude(key)
                if c.seed:
                    c.seed.admin_keys.add(key)
            if c.seed:
                c.seed.dirty = True
            c.flush()
            self.output("Admin-hint : non décompté et non ajouté à l'historique.")
        return result

    def _cmd_hint(self, player_name: str, *item_name: str) -> bool:
        """Send out a hint for a player's item to their team (soumis au quota Host+)"""
        return self._run_counted(f"/hint {player_name} {' '.join(item_name)}",
                                 lambda: super(HostPlusCommandProcessor, self)._cmd_hint(player_name, *item_name))

    def _cmd_hint_location(self, player_name: str, *location_name: str) -> bool:
        """Send out a hint for a player's location to their team (soumis au quota Host+)"""
        return self._run_counted(
            f"/hint_location {player_name} {' '.join(location_name)}",
            lambda: super(HostPlusCommandProcessor, self)._cmd_hint_location(player_name, *location_name))

    def _cmd_admin_hint(self, player_name: str, *item_name: str) -> bool:
        """[Host+] /admin-hint : comme /hint, sans quota, non historisé"""
        return self._run_admin(
            lambda: MultiServer.ServerCommandProcessor._cmd_hint(self, player_name, *item_name))

    def _cmd_admin_hint_location(self, player_name: str, *location_name: str) -> bool:
        """[Host+] /admin-hint-location : comme /hint_location, sans quota, non historisé"""
        return self._run_admin(
            lambda: MultiServer.ServerCommandProcessor._cmd_hint_location(self, player_name, *location_name))

    def _cmd_deathlink(self, player_name: str = "", setting: str = "") -> bool:
        """[Host+] DeathLink : /deathlink (état) | /deathlink <joueur> <N|on|off|reset> | /deathlink global <on|off>"""
        c = get_controller()
        s = c.seed
        ctx = self.ctx
        if not s:
            self.output("DeathLink : seed non chargée.")
            return False
        if not player_name:
            self.output(f"DeathLink global : {'ACTIF' if s.deathlink_enabled else 'COUPÉ'}")
            for (team, slot), name in sorted(ctx.player_names.items()):
                d = s.deathlink_player(name)
                det = "détecté" if c.slot_has_deathlink(team, slot) else "non détecté"
                regle = "désactivé" if not d["enabled"] else ("chaque mort" if int(d["every"]) <= 1
                                                              else f"1 mort sur {d['every']}")
                self.output(f"  {name} : {regle} — compteur {d['pending']}/{max(1, int(d['every']))} — "
                            f"{d['total']} morts, {d['sent']} transmises — {det}")
            return True
        value = setting.strip().lower()
        if player_name.lower() == "global":
            if value in ("on", "off"):
                s.deathlink_enabled = value == "on"
                s.dirty = True
                c.flush()
                self.output(f"DeathLink global : {'ACTIF' if s.deathlink_enabled else 'COUPÉ'}")
                return True
            self.output("Usage : /deathlink global on|off")
            return False
        name, usable, response = get_intended_text(player_name, ctx.player_names.values())
        if not usable:
            self.output(response)
            return False
        d = s.deathlink_player(name)
        if value == "on":
            d["enabled"] = True
        elif value == "off":
            d["enabled"] = False
        elif value == "reset":
            d["pending"] = 0
        elif value.isdigit() and int(value) >= 1:
            d["every"] = int(value)
            d["enabled"] = True
            d["pending"] = min(int(d.get("pending", 0)), int(value) - 1)
        else:
            self.output("Usage : /deathlink <joueur> <N|on|off|reset>  (N = transmettre 1 mort sur N)")
            return False
        s.dirty = True
        c.flush()
        regle = "désactivé" if not d["enabled"] else ("chaque mort" if int(d["every"]) <= 1
                                                      else f"1 mort sur {d['every']}")
        self.output(f"DeathLink de {name} : {regle} (compteur {d['pending']}/{max(1, int(d['every']))})")
        return True

    def _cmd_quota(self) -> bool:
        """[Host+] Affiche l'état du quota de hints console"""
        c = get_controller()
        s = c.seed
        if not s:
            self.output("Quota indisponible (seed non chargée).")
            return False
        nxt = s.seconds_to_next()
        self.output(f"Quota : {s.available} disponible(s) — gagnés {s.earned}, utilisés {s.used} — "
                    f"temps de jeu compté {_fmt_minutes(s.playtime)} — "
                    f"{s.quota.get('hints_per_hour')} hint/h, min {s.quota.get('min_players')} joueurs"
                    + (f" — prochain dans {_fmt_minutes(nxt)}" if nxt is not None and s.available < 1 else "")
                    + ("" if s.quota.get("enabled", True) else " — QUOTA DÉSACTIVÉ"))
        return True


class HostPlusContext(MultiServer.Context):
    """Context d'origine + quelques crochets (même technique que WebHostContext)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.commandprocessor = HostPlusCommandProcessor(self)
        get_controller().on_context_created(self)

    def init_save(self, *args, **kwargs):
        result = super().init_save(*args, **kwargs)
        try:
            get_controller().on_loaded(self)
        except Exception:
            logger.exception("Host+ : initialisation après chargement impossible")
        return result
