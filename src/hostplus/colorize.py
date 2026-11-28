"""
Classification et coloration (markup Kivy) des lignes de log du serveur.

Les formats reconnus sont ceux produits par MultiServer.py. Une ligne inconnue n'est jamais
perdue : elle est simplement affichée sans coloration particulière (catégorie "autre").
"""
from __future__ import annotations

import re
import typing

from .storage import ECHO_PREFIX, HINT_RE

DEFAULT_COLORS = {
    "red": "EE0000", "green": "00FF7F", "yellow": "FAFAD2", "blue": "6495ED", "magenta": "EE00EE",
    "cyan": "00EEEE", "slateblue": "6D8BE8", "plum": "AF99EF", "salmon": "FA8072", "white": "FFFFFF",
    "orange": "FF7700",
}
EXTRA = {"dim": "8A8F98", "gold": "FFD54A", "join": "7CDB8A", "part": "D98C8C", "chat": "E8E8E8",
         "warn": "FFB347", "found": "58C473", "badge_bg": "2A2E35"}

CATEGORIES = {
    # clé: (libellé du badge, couleur du badge)
    "item": ("ITEM", "cyan"),
    "hint": ("HINT", "gold"),
    "join": ("JOIN", "join"),
    "part": ("PART", "part"),
    "chat": ("CHAT", "chat"),
    "server": ("SERV", "orange"),
    "goal": ("GOAL", "gold"),
    "release": ("REL", "magenta"),
    "cheat": ("CHEAT", "salmon"),
    "deathlink": ("DEATH", "red"),
    "command": ("CMD", "orange"),
    "output": ("OUT", "white"),
    "notice": ("INFO", "blue"),
    "network": ("NET", "dim"),
    "system": ("SYS", "blue"),
    "warning": ("WARN", "warn"),
    "error": ("ERR", "red"),
    "other": ("LOG", "dim"),
}

SENT_RE = re.compile(r"^\(Team #(?P<team>\d+)\) (?P<sender>.+?) sent (?P<item>.+) to (?P<recv>.+?) \((?P<loc>.+)\)$")
NOTICE_RE = re.compile(r"^Notice \((?P<target>[^)]*)\): (?P<text>.*)$", re.S)
JOINED_RE = re.compile(r"^(?P<name>.+?) \(Team #\d+\) (?P<verb>playing|tracking|viewing|hinting) (?P<game>.+) "
                       r"has joined\. (?P<rest>.*)$")
LEFT_RE = re.compile(r"^(?P<name>.+?) \(Team #\d+\) has (?P<what>left|stopped \w+) the game\. ?(?P<rest>.*)$")
GOAL_RE = re.compile(r"^(?P<name>.+?) \(Team #\d+\) has completed their goal\.$")
RELEASE_RE = re.compile(r"^(?P<name>.+?) \(Team #\d+\) has (?P<what>released all remaining items from their world|"
                        r"collected their items from other worlds)\.$")
CHEAT_RE = re.compile(r'^Cheat console: sending "(?P<item>.+)" to (?P<recv>.+)$')
TAGS_RE = re.compile(r"^(?P<name>.+?) \(Team #\d+\) has changed tags from (?P<a>\[.*?\]) to (?P<b>\[.*?\])\.$")

DEATH_RE = re.compile(r"^\[DeathLink\] (?P<name>.+?) est mort(?: (?P<cause>\(.*\)))? -> (?P<result>.+)$")

STATUS_COLORS = {"found": "found", "priority": "plum", "avoid": "salmon", "no priority": "slateblue",
                 "unspecified": "dim"}


def esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("[", "&bl;").replace("]", "&br;")


class Resolver(typing.Protocol):
    def item_flags(self, sender: str, location: str) -> int: ...
    def player_names(self) -> typing.Iterable[str]: ...


class NullResolver:
    def item_flags(self, sender: str, location: str) -> int:
        return -1

    def player_names(self):
        return ()


class Colorizer:
    def __init__(self, colors: typing.Optional[dict] = None, resolver: typing.Optional[Resolver] = None):
        self.colors = {**DEFAULT_COLORS, **EXTRA, **(colors or {})}
        self.resolver: Resolver = resolver or NullResolver()

    # helpers ------------------------------------------------------------------
    def c(self, text: str, color: str, bold: bool = False) -> str:
        code = self.colors.get(color, color)
        s = f"[color={code}]{esc(text)}[/color]"
        return f"[b]{s}[/b]" if bold else s

    def player(self, name: str) -> str:
        return self.c(name, "yellow", bold=True)

    def item(self, name: str, flags: int = -1) -> str:
        if flags is None or flags < 0:
            return self.c(name, "cyan")
        if flags & 0b100:
            return self.c(name, "salmon")
        if flags & 0b001:
            return self.c(name, "plum", bold=True)
        if flags & 0b010:
            return self.c(name, "slateblue")
        return self.c(name, "cyan")

    def loc(self, name: str) -> str:
        return self.c(name, "green")

    def badge(self, category: str) -> str:
        label, color = CATEGORIES.get(category, CATEGORIES["other"])
        code = self.colors.get(color, color)
        return f"[b][color={code}]{label:<5}[/color][/b]"

    # main ---------------------------------------------------------------------
    def classify(self, logger_name: str, levelno: int, msg: str) -> tuple[str, str]:
        """Retourne (catégorie, markup du message)."""
        if msg.startswith(ECHO_PREFIX):
            return "command", self.c("❯ " + msg[len(ECHO_PREFIX):], "orange", bold=True)
        if msg.startswith("[DeathLink] "):
            m = DEATH_RE.match(msg)
            if m:
                sent = m.group("result").startswith("transmis")
                res = self.c("☠ transmis à tout le monde", "red", True) if sent else \
                    self.c("non transmis " + m.group("result")[len("non transmis "):], "dim")
                cause = f" [color={self.colors['dim']}]{esc(m.group('cause'))}[/color]" if m.group("cause") else ""
                return "deathlink", f"{self.player(m.group('name'))} est mort{cause} → {res}"
            return "deathlink", self.c(msg, "red")
        if logger_name.startswith("HostPlus.output"):
            return "output", self.c(msg, "white")
        if levelno >= 40:
            return "error", self.c(msg, "red", bold=True)
        if logger_name.startswith("websockets"):
            return "network", self.c(msg, "dim")
        m = SENT_RE.match(msg)
        if m:
            sender, recv = m.group("sender"), m.group("recv")
            flags = self.resolver.item_flags(sender, m.group("loc"))
            if sender == recv:
                text = f"{self.player(sender)} a trouvé son {self.item(m.group('item'), flags)} " \
                       f"[color={self.colors['dim']}]({self.loc(m.group('loc'))})[/color]"
            else:
                text = f"{self.player(sender)} → {self.item(m.group('item'), flags)} → {self.player(recv)} " \
                       f"[color={self.colors['dim']}]({self.loc(m.group('loc'))})[/color]"
            return "item", text
        n = NOTICE_RE.match(msg)
        if n:
            return self._notice(n.group("target"), n.group("text"))
        if levelno >= 30:
            return "warning", self.c(msg, "warn")
        if msg.startswith(("Hosting game at", "Archipelago (", "Loaded save file", "Loading embedded data package",
                           "No save data found")):
            return "system", self.c(msg, "blue")
        return "other", esc(msg)

    def _notice(self, target: str, text: str) -> tuple[str, str]:
        dim = self.colors["dim"]
        if target.startswith("Player "):
            who = target[7:].rsplit(" in team ", 1)[0]
            prefix = f"[color={dim}]→ {esc(who)} :[/color] "
        else:
            prefix = ""
        if "[Hint]: " in text:
            return "hint", prefix + self.hint_markup(text)
        m = JOINED_RE.match(text)
        if m:
            verb = {"playing": "joue à", "tracking": "suit (tracker)", "viewing": "regarde",
                    "hinting": "hint"}.get(m.group("verb"), m.group("verb"))
            return "join", f"{self.c('●', 'join')} {self.player(m.group('name'))} a rejoint — {verb} " \
                           f"{self.c(m.group('game'), 'blue')} [color={dim}]{esc(m.group('rest'))}[/color]"
        m = LEFT_RE.match(text)
        if m:
            what = "est parti" if m.group("what") == "left" else "a arrêté (" + m.group("what")[8:] + ")"
            return "part", f"{self.c('○', 'part')} {self.player(m.group('name'))} {self.c(what, 'part')} " \
                           f"[color={dim}]{esc(m.group('rest'))}[/color]"
        m = GOAL_RE.match(text)
        if m:
            return "goal", f"{self.c('★', 'gold', True)} {self.player(m.group('name'))} " \
                           f"{self.c('a terminé son objectif !', 'gold', True)}"
        m = RELEASE_RE.match(text)
        if m:
            what = "a release tous ses items restants" if m.group("what").startswith("released") \
                else "a collect ses items"
            return "release", f"{self.player(m.group('name'))} {self.c(what, 'magenta')}"
        m = CHEAT_RE.match(text)
        if m:
            return "cheat", f"{self.c('Console', 'salmon', True)} envoie {self.item(m.group('item'))} " \
                            f"à {self.player(m.group('recv'))}"
        m = TAGS_RE.match(text)
        if m:
            return "notice", f"{self.player(m.group('name'))} [color={dim}]tags {esc(m.group('a'))} → " \
                             f"{esc(m.group('b'))}[/color]"
        if text.startswith("[Server]: "):
            return "server", f"{self.c('[Serveur]', 'orange', True)} {self.c(text[10:], 'chat')}"
        # chat d'un joueur : "nom: message"
        for name in sorted(self.resolver.player_names(), key=len, reverse=True):
            if text.startswith(name + ": "):
                body = text[len(name) + 2:]
                color = "orange" if body.startswith("!") else "chat"
                return "chat", prefix + f"{self.player(name)}: {self.c(body, color)}"
        if target == "all" and ": " in text and not text.startswith("Now that"):
            name, body = text.split(": ", 1)
            if len(name) <= 16 and " " not in name.strip():
                color = "orange" if body.startswith("!") else "chat"
                return "chat", f"{self.player(name)}: {self.c(body, color)}"
        return "notice", prefix + self.c(text, "blue")

    def hint_markup(self, text: str) -> str:
        body = text[text.find("[Hint]: "):]
        m = HINT_RE.search(body)
        if not m:
            return self.c(text, "gold")
        d = m.groupdict()
        flags = self.resolver.item_flags(d["find"], d["loc"])
        status = (d.get("status") or "").strip()
        st_color = STATUS_COLORS.get(status, "dim")
        s = f"{self.c('Hint', 'gold', True)} {self.player(d['recv'])} : {self.item(d['item'], flags)} " \
            f"est à {self.loc(d['loc'])} chez {self.player(d['find'])}"
        if d.get("ent"):
            s += f" ({self.c(d['ent'], 'blue')})"
        s += f" {self.c('[' + status + ']', st_color, bold=status == 'found')}"
        return s
