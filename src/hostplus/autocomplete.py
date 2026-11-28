"""
Autocomplétion des commandes console, déduite des signatures des commandes de MultiServer
(donc robuste aux mises à jour : une nouvelle commande avec un paramètre `player_name` ou `*item_name`
est automatiquement prise en charge).
"""
from __future__ import annotations

import inspect
import shlex
import typing

MAX_SUGGESTIONS = 40


class Suggestion(typing.NamedTuple):
    display: str       # texte affiché
    replacement: str   # texte complet de la ligne après acceptation


def _param_kind(name: str) -> str:
    n = name.lower()
    if n == "player_name_then_alias_name":
        return "player_raw"
    if "location" in n:
        return "location"
    if "item" in n:
        return "item"
    if "player" in n or n == "slot":
        return "player"
    if n == "option_name":
        return "option"
    if n == "tag":
        return "tag"
    return "free"


def _quote(name: str) -> str:
    return f'"{name}"' if (" " in name or '"' in name) else name


def _match(candidates: typing.Iterable[str], typed: str) -> list[tuple[int, str]]:
    typed_l = typed.lower()
    out = []
    for c in candidates:
        cl = c.lower()
        if not typed_l:
            out.append((2, c))
            continue
        if cl.startswith(typed_l):
            out.append((0, c))
        elif typed_l in cl:
            out.append((1, c))
        else:
            # tous les mots tapés présents
            words = typed_l.split()
            if len(words) > 1 and all(w in cl for w in words):
                out.append((1, c))
    out.sort(key=lambda x: (x[0], len(x[1]), x[1].lower()))
    return out


class CommandCompleter:
    def __init__(self, processor_cls, ctx_getter: typing.Callable[[], typing.Any], extra_aliases: dict = None):
        self.processor_cls = processor_cls
        self.ctx_getter = ctx_getter
        self.aliases = extra_aliases or {}

    def commands(self) -> dict[str, typing.Callable]:
        cmds = dict(getattr(self.processor_cls, "commands", {}))
        for alias, real in self.aliases.items():
            if real in cmds:
                cmds[alias] = cmds.pop(real)
        return cmds

    def _players(self) -> list[str]:
        ctx = self.ctx_getter()
        if not ctx:
            return []
        return sorted(set(ctx.player_names.values()), key=str.lower)

    def _game_of(self, player: str) -> typing.Optional[str]:
        ctx = self.ctx_getter()
        if not ctx:
            return None
        try:
            from Utils import get_intended_text
            name, usable, _ = get_intended_text(player, ctx.player_names.values())
            if not usable:
                return None
            team, slot = ctx.player_name_lookup[name]
            return ctx.games[slot]
        except Exception:
            return None

    def _items(self, game: str) -> list[str]:
        ctx = self.ctx_getter()
        try:
            return sorted(ctx.all_item_and_group_names.get(game, ()))
        except Exception:
            return []

    def _locations(self, game: str) -> list[str]:
        ctx = self.ctx_getter()
        try:
            return sorted(ctx.all_location_and_group_names.get(game, ()))
        except Exception:
            return []

    def _options(self) -> list[str]:
        ctx = self.ctx_getter()
        try:
            return list(ctx.simple_options.keys())
        except Exception:
            return []

    def help_for(self, cmd: str) -> str:
        method = self.commands().get(cmd.lower())
        if not method:
            return ""
        params = []
        for name, p in inspect.signature(method).parameters.items():
            if name == "self":
                continue
            if p.kind == p.VAR_POSITIONAL:
                params.append(f"<{name}...>")
            elif p.default is not inspect.Parameter.empty:
                params.append(f"[{name}]")
            else:
                params.append(f"<{name}>")
        doc = (inspect.getdoc(method) or "").split("\n")[0]
        return f"/{cmd} {' '.join(params)}  — {doc}"

    def suggest(self, line: str) -> list[Suggestion]:
        if not line.startswith("/"):
            return []
        cmds = self.commands()
        if " " not in line:
            typed = line[1:]
            out = []
            for _, name in _match(cmds.keys(), typed):
                out.append(Suggestion(f"/{name}", f"/{name} "))
            return out[:MAX_SUGGESTIONS]

        cmd, rest = line[1:].split(" ", 1)
        method = cmds.get(cmd.lower())
        if not method:
            return []
        params = [(n, p) for n, p in inspect.signature(method).parameters.items() if n != "self"]
        if not params:
            return []
        prefix_cmd = f"/{cmd} "

        # mark_raw : tout le reste est un seul argument
        if getattr(method, "raw_text", False):
            kind = _param_kind(params[0][0])
            if kind in ("player", "player_raw"):
                typed = rest if kind == "player" else rest.split(" ", 1)[0]
                if kind == "player_raw" and " " in rest:
                    return []
                return [Suggestion(p, prefix_cmd + p + (" " if kind == "player_raw" else ""))
                        for _, p in _match(self._players(), typed)][:MAX_SUGGESTIONS]
            return []

        # découpe "shell" des arguments déjà complets
        try:
            lexer = shlex.shlex(rest, posix=True)
            lexer.whitespace_split = True
            tokens = list(lexer)
            complete_tokens = tokens if rest.endswith(" ") else tokens[:-1]
            current = "" if rest.endswith(" ") else (tokens[-1] if tokens else "")
        except ValueError:  # guillemet ouvert
            quote_pos = rest.rfind('"')
            before = rest[:quote_pos]
            try:
                complete_tokens = shlex.split(before)
            except ValueError:
                return []
            current = rest[quote_pos + 1:]

        # quel paramètre est en cours ?
        idx = len(complete_tokens)
        context_player = None
        for i, (pname, p) in enumerate(params):
            if p.kind == p.VAR_POSITIONAL:
                if i <= idx:
                    # tout le reste de la ligne correspond à ce paramètre
                    var_tokens = complete_tokens[i:] + ([current] if current else [])
                    typed = " ".join(var_tokens)
                    fixed = complete_tokens[:i]
                    context_player = self._find_player_arg(params, fixed)
                    return self._complete_value(_param_kind(pname), typed, prefix_cmd, fixed, context_player,
                                                tail=True)
                break
            if i == idx:
                fixed = complete_tokens[:i]
                context_player = self._find_player_arg(params, fixed)
                return self._complete_value(_param_kind(pname), current, prefix_cmd, fixed, context_player)
        return []

    def _find_player_arg(self, params, fixed_tokens) -> typing.Optional[str]:
        for (pname, p), tok in zip(params, fixed_tokens):
            if _param_kind(pname) == "player":
                return tok
        return None

    def _complete_value(self, kind: str, typed: str, prefix_cmd: str, fixed: list[str],
                        player: typing.Optional[str], tail: bool = False) -> list[Suggestion]:
        base = prefix_cmd + "".join(_quote(t) + " " for t in fixed)
        if kind == "player":
            cands = self._players()
        elif kind in ("item", "location"):
            game = self._game_of(player) if player else None
            if not game:
                return []
            cands = self._items(game) if kind == "item" else self._locations(game)
        elif kind == "option":
            cands = self._options()
        else:
            return []
        out = []
        for _, c in _match(cands, typed):
            text = c if tail else _quote(c)
            out.append(Suggestion(c, base + text + ("" if tail else " ")))
            if len(out) >= MAX_SUGGESTIONS:
                break
        return out
