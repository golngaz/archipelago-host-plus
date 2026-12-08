"""
Persistance de Host+ : tout est rangé dans <dossier utilisateur Archipelago>/HostPlus/.

- seeds/<seed>.json  : réglages du quota, temps de jeu cumulé, journal des /hint console
- hints_archive.json : archive de TOUS les hints vus (sessions Host+ et anciens logs du Host)
- sessions.json      : métadonnées des sessions Host+ (seed, fichier hébergé...)
- logs/              : copies des logs Server_*.txt (Archipelago supprime ses logs après 7 jours)

Aucun fichier d'Archipelago n'est modifié : on ne fait que lire logs/ et écrire dans HostPlus/.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import shutil
import threading
import time
import typing

import Utils

_lock = threading.RLock()

LOG_LINE = re.compile(r"^\ufeff?\[(?P<logger>[^\]]+?) at (?P<time>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+\]: (?P<msg>.*)$")
HINT_RE = re.compile(r"\[Hint\]: (?P<recv>.+?)'s (?P<item>.+) is at (?P<loc>.+) in (?P<find>.+?)'s World"
                     r"(?: at (?P<ent>.+?))?\. \((?P<status>[^()]*)\)\s*$")
JOIN_RE = re.compile(r"Notice \(all\): (?P<name>.+?) \(Team #\d+\) (?P<verb>playing|tracking|viewing|hinting) "
                     r"(?P<game>.+) has joined\.")
SERVER_LOG_RE = re.compile(r"^Server_(\d{4})_(\d\d)_(\d\d)_(\d\d)_(\d\d)_(\d\d)\.txt$")
ECHO_PREFIX = "[Host+] > "


def base_dir(*parts: str) -> str:
    path = Utils.user_path("HostPlus", *parts)
    return path


def ensure_dirs() -> None:
    for sub in ("", "seeds", "logs"):
        os.makedirs(base_dir(sub) if sub else base_dir(), exist_ok=True)


def _read_json(path: str, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception:
        # fichier corrompu : on le garde de côté plutôt que de l'écraser
        try:
            shutil.copyfile(path, path + f".corrupt_{int(time.time())}")
        except Exception:
            pass
        return default


def _write_json(path: str, data) -> None:
    with _lock:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)


def now_str() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def safe_name(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", text) or "unknown"


# ---------------------------------------------------------------- seed data (quota)

DEFAULT_QUOTA = {
    "enabled": True,
    "hints_per_hour": 1.0,
    "min_players": 2,
    "bonus": 0,
}


class SeedData:
    """Données propres à une seed : réglages du quota, temps de jeu, journal des /hint console."""

    def __init__(self, seed_name: str):
        self.seed_name = seed_name
        self.path = base_dir("seeds", safe_name(seed_name) + ".json")
        data = _read_json(self.path, {})
        self.quota: dict = {**DEFAULT_QUOTA, **data.get("quota", {})}
        self.playtime: float = float(data.get("playtime_seconds", 0.0))
        self.journal: list[dict] = list(data.get("journal", []))
        self.admin_keys: set[str] = set(data.get("admin_keys", []))
        dl = data.get("deathlink", {})
        self.deathlink_enabled: bool = bool(dl.get("enabled", True))
        self.deathlink_players: dict[str, dict] = dl.get("players", {})
        self.dirty = False

    # quota maths -------------------------------------------------------------
    @property
    def used(self) -> int:
        return len(self.journal)

    @property
    def earned(self) -> int:
        rate = max(0.0, float(self.quota.get("hints_per_hour", 1.0)))
        return int(self.playtime / 3600.0 * rate + 1e-9) + int(self.quota.get("bonus", 0))

    @property
    def available(self) -> int:
        return self.earned - self.used

    def seconds_to_next(self) -> typing.Optional[float]:
        rate = float(self.quota.get("hints_per_hour", 1.0))
        if rate <= 0:
            return None
        # temps de jeu nécessaire pour que "earned" augmente encore de 1
        # (ou, si on est en négatif, jusqu'à ce qu'un hint redevienne disponible)
        target_earned = max(self.earned, self.used) + 1 - int(self.quota.get("bonus", 0))
        target = target_earned * 3600.0 / rate
        return max(0.0, target - self.playtime)

    # deathlink --------------------------------------------------------------
    def deathlink_player(self, name: str) -> dict:
        """Réglage et compteurs DeathLink d'un joueur (créés à la volée)."""
        d = self.deathlink_players.setdefault(name, {})
        d.setdefault("every", 1)        # transmettre 1 mort sur N
        d.setdefault("enabled", True)   # False : ses morts ne sont jamais transmises
        d.setdefault("pending", 0)      # morts accumulées depuis la dernière transmission
        d.setdefault("total", 0)
        d.setdefault("sent", 0)
        d.setdefault("last", "")
        d.setdefault("last_cause", "")
        return d

    def save(self) -> None:
        _write_json(self.path, {
            "seed_name": self.seed_name,
            "quota": self.quota,
            "playtime_seconds": round(self.playtime, 1),
            "journal": self.journal,
            "admin_keys": sorted(self.admin_keys),
            "deathlink": {"enabled": self.deathlink_enabled, "players": self.deathlink_players},
            "updated": now_str(),
        })
        self.dirty = False


# ---------------------------------------------------------------- hint archive

def hint_key(receiver: str, item: str, finder: str, location: str) -> str:
    return f"{receiver}|{item}|{finder}|{location}"


class HintArchive:
    """Archive persistante de tous les hints, toutes sessions confondues."""

    def __init__(self):
        self.path = base_dir("hints_archive.json")
        data = _read_json(self.path, {})
        self.entries: dict[str, dict] = data.get("entries", {})
        self.excluded: set[str] = set(data.get("excluded", []))
        self.parsed_logs: dict[str, int] = data.get("parsed_logs", {})
        self.dirty = False
        self.version = 0  # incrémenté à chaque modification (pour rafraîchir l'UI)

    def exclude(self, key: str) -> None:
        with _lock:
            self.excluded.add(key)
            if key in self.entries:
                del self.entries[key]
            self._touch()

    def _touch(self):
        self.dirty = True
        self.version += 1

    def upsert(self, *, receiver: str, item: str, finder: str, location: str, entrance: str = "",
               status: str = "", found: bool = False, source: str = "", seed: str = "", session: str = "",
               when: str = "", item_flags: int = -1, receiver_game: str = "", finder_game: str = "") -> bool:
        key = hint_key(receiver, item, finder, location)
        if key in self.excluded:
            return False
        with _lock:
            e = self.entries.get(key)
            changed = False
            if e is None:
                e = self.entries[key] = {
                    "receiver": receiver, "item": item, "finder": finder, "location": location,
                    "entrance": entrance, "status": status, "found": bool(found), "source": source or "log",
                    "seed": seed, "first_seen": when or now_str(), "last_seen": when or now_str(),
                    "sessions": [session] if session else [], "item_flags": item_flags,
                    "receiver_game": receiver_game, "finder_game": finder_game,
                }
                changed = True
            else:
                # les sources "fortes" (console/joueur) priment sur les sources déduites
                rank = {"log": 0, "sauvegarde": 1, "joueur": 2, "console": 3}
                if source and rank.get(source, 0) > rank.get(e.get("source", "log"), 0):
                    e["source"] = source
                    changed = True
                if found and not e.get("found"):
                    e["found"] = True
                    changed = True
                if status and status != e.get("status"):
                    # ne pas revenir de "found" vers autre chose
                    if e.get("status") != "found":
                        e["status"] = status
                        changed = True
                if entrance and not e.get("entrance"):
                    e["entrance"] = entrance
                    changed = True
                if seed and not e.get("seed"):
                    e["seed"] = seed
                    changed = True
                if receiver_game and not e.get("receiver_game"):
                    e["receiver_game"] = receiver_game
                    changed = True
                if finder_game and not e.get("finder_game"):
                    e["finder_game"] = finder_game
                    changed = True
                if item_flags >= 0 and e.get("item_flags", -1) < 0:
                    e["item_flags"] = item_flags
                    changed = True
                if session and session not in e.setdefault("sessions", []):
                    e["sessions"].append(session)
                    changed = True
                if when and when > e.get("last_seen", ""):
                    e["last_seen"] = when
                    changed = True
                if when and when < e.get("first_seen", when):
                    e["first_seen"] = when
                    changed = True
            if changed:
                self._touch()
            return changed

    def save(self) -> None:
        with _lock:  # sérialisation sous verrou (l'analyse des logs tourne dans un thread)
            text = json.dumps({"entries": self.entries, "excluded": sorted(self.excluded),
                               "parsed_logs": self.parsed_logs, "updated": now_str()}, ensure_ascii=False, indent=1)
            self.dirty = False
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(tmp, self.path)


# ---------------------------------------------------------------- sessions

class SessionIndex:
    def __init__(self):
        self.path = base_dir("sessions.json")
        self.sessions: dict[str, dict] = _read_json(self.path, {})

    def register(self, log_name: str, **info) -> None:
        with _lock:
            self.sessions.setdefault(log_name, {}).update(info)
            _write_json(self.path, self.sessions)


def server_log_dirs() -> list[str]:
    return [Utils.user_path("logs"), base_dir("logs")]


def archive_logs(skip: typing.Optional[str] = None) -> None:
    """Copie les logs Server_*.txt dans HostPlus/logs pour qu'ils survivent au nettoyage (7 jours) d'Archipelago."""
    src_dir = Utils.user_path("logs")
    dst_dir = base_dir("logs")
    os.makedirs(dst_dir, exist_ok=True)
    try:
        entries = list(os.scandir(src_dir))
    except FileNotFoundError:
        return
    for entry in entries:
        if not SERVER_LOG_RE.match(entry.name):
            continue
        dst = os.path.join(dst_dir, entry.name)
        try:
            if entry.name == skip:
                continue
            if not os.path.exists(dst) or os.path.getsize(dst) < entry.stat().st_size:
                shutil.copy2(entry.path, dst)
        except OSError:
            pass


def list_server_logs() -> dict[str, str]:
    """nom -> chemin, en préférant la version la plus grosse (live ou archivée)."""
    found: dict[str, str] = {}
    for d in server_log_dirs():
        try:
            for entry in os.scandir(d):
                if SERVER_LOG_RE.match(entry.name):
                    prev = found.get(entry.name)
                    if prev is None or os.path.getsize(prev) < entry.stat().st_size:
                        found[entry.name] = entry.path
        except FileNotFoundError:
            pass
    return found


def log_start_time(name: str) -> str:
    m = SERVER_LOG_RE.match(name)
    if not m:
        return ""
    y, mo, d, h, mi, s = m.groups()
    return f"{y}-{mo}-{d} {h}:{mi}:{s}"


def read_log_lines(path: str) -> list[str]:
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


def summarize_log(path: str) -> dict:
    """Résumé rapide d'une session à partir de son log."""
    lines = read_log_lines(path)
    first = last = ""
    players: dict[str, str] = {}
    hints = sent = 0
    host_line = ""
    for raw in lines:
        m = LOG_LINE.match(raw)
        if not m:
            continue
        t = m.group("time")
        first = first or t
        last = t
        msg = m.group("msg")
        if "[Hint]: " in msg:
            hints += 1
        elif msg.startswith("(Team #") and " sent " in msg:
            sent += 1
        elif msg.startswith("Hosting game at"):
            host_line = msg
        else:
            j = JOIN_RE.search(msg)
            if j and j.group("verb") == "playing":
                players[j.group("name")] = j.group("game")
    return {"start": first, "end": last, "players": players, "hints": hints, "sent": sent,
            "host": host_line, "lines": len(lines)}


def parse_hints_from_log(path: str, known_players: typing.Iterable[str] = ()) -> list[dict]:
    """Extrait les hints d'un log serveur, avec la source quand on peut la déduire :
    - précédés d'un écho Host+ "/hint" -> console ; "/admin-hint" -> admin (exclu)
    - précédés d'un message joueur "!hint" -> joueur
    """
    lines = read_log_lines(path)
    names = set(known_players)
    for raw in lines:
        j = JOIN_RE.search(raw)
        if j:
            names.add(j.group("name"))
    results = []
    context_source = "log"
    for raw in lines:
        m = LOG_LINE.match(raw)
        if not m:
            continue
        msg = m.group("msg")
        if ECHO_PREFIX in msg:
            cmd = msg.split(ECHO_PREFIX, 1)[1].strip().lower()
            if cmd.startswith(("/admin-hint", "/admin_hint")):
                context_source = "admin"
            elif cmd.startswith("/hint"):
                context_source = "console"
            else:
                context_source = "log"
            continue
        if msg.startswith("Notice (all): ") and ": !hint" in msg:
            context_source = "joueur"
            continue
        if "[Hint]: " not in msg:
            if not msg.startswith("Notice (Player"):
                context_source = "log"
            continue
        parsed = parse_hint_text(msg, names)
        if parsed:
            parsed["when"] = m.group("time")
            parsed["source"] = context_source
            results.append(parsed)
    return results


def parse_hint_text(msg: str, names: typing.Iterable[str] = ()) -> typing.Optional[dict]:
    idx = msg.find("[Hint]: ")
    if idx < 0:
        return None
    body = msg[idx:]
    m = HINT_RE.search(body)
    if not m:
        return None
    d = m.groupdict()
    # désambiguïsation avec les noms connus (noms contenant "'s")
    names = sorted(set(names), key=len, reverse=True)
    rest = body[len("[Hint]: "):]
    for n in names:
        if rest.startswith(n + "'s "):
            if n != d["recv"]:
                m2 = re.match(re.escape(n) + r"'s (?P<item>.+) is at (?P<loc>.+) in (?P<find>.+?)'s World"
                              r"(?: at (?P<ent>.+?))?\. \((?P<status>[^()]*)\)\s*$", rest)
                if m2:
                    d = {**m2.groupdict(), "recv": n}
            break
    status = (d.get("status") or "").strip()
    return {"receiver": d["recv"], "item": d["item"], "finder": d["find"], "location": d["loc"],
            "entrance": d.get("ent") or "", "status": status, "found": status == "found"}
