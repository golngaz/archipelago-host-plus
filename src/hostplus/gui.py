"""
Interface graphique de Host+ (Kivy, dans la même boucle asyncio que le serveur).
kvui doit être importé AVANT ce module (cf. app.py).
"""
from __future__ import annotations

import datetime
import logging
import os
import re
import threading
import time
import typing

from kivy.app import App
from kivy.clock import Clock
from kivy.core.clipboard import Clipboard
from kivy.core.window import Window
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, ListProperty, NumericProperty, ObjectProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.modalview import ModalView
from kivy.uix.recycleview import RecycleView
from kivy.uix.recycleview.views import RecycleDataViewBehavior
from kivy.uix.screenmanager import NoTransition, Screen, ScreenManager
from kivy.uix.textinput import TextInput
from kivy.uix.togglebutton import ToggleButton
from kivy.resources import resource_find

# DejaVuSans (fourni avec Archipelago, data/fonts) contient les symboles ● ○ ★ → ✔ ; repli sur Roboto sinon.
def _detect_font() -> str:
    try:
        from kivy.core.text import LabelBase
        LabelBase.get_system_fonts_dir()  # enregistre data/fonts dans les chemins de ressources
    except Exception:
        pass
    return "DejaVuSans" if resource_find("DejaVuSans.ttf") else "Roboto"


FONT = _detect_font()

import Utils

from . import HOSTPLUS_VERSION, storage
from .autocomplete import CommandCompleter
from .colorize import CATEGORIES, Colorizer, esc
from .server_bridge import HostController, HostPlusCommandProcessor, _fmt_minutes

KV = r"""
#:set BG (0.075, 0.082, 0.098, 1)
#:set PANEL (0.105, 0.115, 0.135, 1)
#:set PANEL2 (0.13, 0.142, 0.165, 1)
#:set ACCENT (0.45, 0.62, 0.95, 1)
#:set TEXT (0.88, 0.9, 0.93, 1)
#:set DIM (0.55, 0.58, 0.63, 1)

<HPLabel@Label>:
    color: TEXT
    markup: True
    font_name: app.font_name if app else "Roboto"
    font_size: "13sp"

<HPButton>:
    background_normal: ""
    background_down: ""
    background_disabled_normal: ""
    background_disabled_down: ""
    disabled_color: (0.4, 0.42, 0.46, 1)
    background_color: (0.20, 0.25, 0.36, 1) if self.state == "normal" else ACCENT
    color: TEXT
    font_name: app.font_name if app else "Roboto"
    font_size: "13sp"
    size_hint_x: None
    width: max(dp(80), self.texture_size[0] + dp(24))
    markup: True

<HPToggle>:
    background_normal: ""
    background_down: ""
    background_disabled_normal: ""
    background_disabled_down: ""
    disabled_color: (0.32, 0.34, 0.38, 1)
    background_color: (0.12, 0.13, 0.15, 1) if self.disabled else ((0.17, 0.19, 0.23, 1) if self.state == "normal" else (0.28, 0.36, 0.55, 1))
    color: TEXT if self.state == "down" else DIM
    font_name: app.font_name if app else "Roboto"
    font_size: "12sp"
    size_hint_x: None
    width: self.texture_size[0] + dp(18)
    markup: True

<HPInput>:
    background_normal: ""
    background_active: ""
    background_color: PANEL2
    foreground_color: TEXT
    cursor_color: ACCENT
    hint_text_color: DIM
    font_name: app.font_name if app else "Roboto"
    font_size: "14sp"
    multiline: False
    write_tab: False
    padding: dp(8), (self.height - self.line_height) / 2

<Panel@BoxLayout>:
    canvas.before:
        Color:
            rgba: PANEL
        Rectangle:
            pos: self.pos
            size: self.size

<LogRow>:
    markup: True
    font_name: app.font_name if app else "Roboto"
    font_size: "13sp"
    color: TEXT
    size_hint_y: None
    text_size: self.width - dp(12), None
    height: max(dp(20), self.texture_size[1] + dp(2))
    halign: "left"
    valign: "middle"
    padding: dp(6), 0
    canvas.before:
        Color:
            rgba: (0.2, 0.3, 0.5, 0.45) if self.selected else ((0.09, 0.098, 0.115, 1) if self.striped else BG)
        Rectangle:
            pos: self.pos
            size: self.size

<LogView>:
    viewclass: "LogRow"
    bar_width: dp(10)
    scroll_type: ["bars", "content"]
    effect_cls: "ScrollEffect"
    RecycleBoxLayout:
        default_size: None, dp(20)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: "vertical"

<TableRow>:
    size_hint_y: None
    height: self.row_height
    canvas.before:
        Color:
            rgba: (0.2, 0.3, 0.5, 0.45) if self.selected else ((0.11, 0.12, 0.14, 1) if self.striped else (0.09, 0.098, 0.115, 1))
        Rectangle:
            pos: self.pos
            size: self.size

<TableView>:
    viewclass: "TableRow"
    bar_width: dp(10)
    scroll_type: ["bars", "content"]
    effect_cls: "ScrollEffect"
    RecycleBoxLayout:
        default_size: None, dp(28)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: "vertical"

<SuggestionView>:
    viewclass: "SuggestionRow"
    bar_width: dp(6)
    scroll_type: ["bars", "content"]
    effect_cls: "ScrollEffect"
    RecycleBoxLayout:
        default_size: None, dp(24)
        default_size_hint: 1, None
        size_hint_y: None
        height: self.minimum_height
        orientation: "vertical"

<SuggestionRow>:
    markup: True
    font_name: app.font_name if app else "Roboto"
    font_size: "13sp"
    color: TEXT
    size_hint_y: None
    height: dp(24)
    text_size: self.width - dp(12), None
    halign: "left"
    valign: "middle"
    shorten: True
    canvas.before:
        Color:
            rgba: (0.25, 0.35, 0.6, 1) if self.highlighted else (0.14, 0.155, 0.185, 1)
        Rectangle:
            pos: self.pos
            size: self.size
"""


# ======================================================================== widgets

class HPButton(Button):
    pass


class HPToggle(ToggleButton):
    pass


class HPInput(TextInput):
    pass


def hp_label(text="", fill=False, **kw) -> Label:
    lab = Label(text=text, markup=True, font_name=FONT, font_size=kw.pop("font_size", "13sp"),
                color=kw.pop("color", (0.88, 0.9, 0.93, 1)), **kw)
    if fill:  # le texte suit la taille du widget (alignement gauche/droite effectif, retour à la ligne)
        lab.bind(size=lambda l, sz: setattr(l, "text_size", sz))
    return lab


class LogRow(RecycleDataViewBehavior, Label):
    index = None
    selected = BooleanProperty(False)
    striped = BooleanProperty(False)
    plain = StringProperty("")

    def refresh_view_attrs(self, rv, index, data):
        self.index = index
        self.selected = getattr(rv, "selected_index", -1) == index
        return super().refresh_view_attrs(rv, index, data)

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos) and touch.button == "left":
            rv = self.parent.parent if self.parent else None
            if rv is not None:
                rv.selected_index = self.index
                rv.refresh_from_data()
            Clipboard.copy(self.plain or re.sub(r"\[/?[^\]]*\]", "", self.text))
            app = App.get_running_app()
            if app:
                app.toast("Ligne copiée dans le presse-papiers")
            return True
        return super().on_touch_down(touch)


class LogView(RecycleView):
    selected_index = NumericProperty(-1)
    auto_scroll = BooleanProperty(True)

    def set_rows(self, rows: list[dict]):
        at_bottom = self.scroll_y <= 0.02 or not self.data
        self.data = rows
        if self.auto_scroll and at_bottom:
            Clock.schedule_once(lambda dt: setattr(self, "scroll_y", 0), 0)


class TableRow(RecycleDataViewBehavior, BoxLayout):
    index = None
    selected = BooleanProperty(False)
    striped = BooleanProperty(False)
    cells = ListProperty([])
    widths = ListProperty([])
    row_height = NumericProperty(dp(28))
    select_cb = ObjectProperty(None, allownone=True)
    payload = ObjectProperty(None, allownone=True)

    def __init__(self, **kw):
        super().__init__(**kw)
        self.orientation = "horizontal"
        self.padding = (dp(4), 0)
        self.spacing = dp(6)
        self._labels: list[Label] = []

    def refresh_view_attrs(self, rv, index, data):
        self.index = index
        self.selected = getattr(rv, "selected_index", -1) == index
        r = super().refresh_view_attrs(rv, index, data)
        self._rebuild()
        return r

    def _rebuild(self):
        cells, widths = self.cells, self.widths or [1] * len(self.cells)
        while len(self._labels) < len(cells):
            lab = Label(markup=True, font_name=FONT, font_size="13sp", halign="left", valign="middle",
                        shorten=True, shorten_from="right", color=(0.88, 0.9, 0.93, 1))
            lab.bind(size=lambda l, s: setattr(l, "text_size", (s[0], s[1])))
            self._labels.append(lab)
            self.add_widget(lab)
        while len(self._labels) > len(cells):
            self.remove_widget(self._labels.pop())
        for lab, text, w in zip(self._labels, cells, widths):
            lab.text = text
            lab.size_hint_x = w

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos) and touch.button == "left":
            rv = self.parent.parent if self.parent else None
            if rv is not None:
                rv.selected_index = self.index
                rv.refresh_from_data()
            if self.select_cb:
                self.select_cb(self.payload, touch.is_double_tap)
            return True
        return super().on_touch_down(touch)


class TableView(RecycleView):
    selected_index = NumericProperty(-1)


class SuggestionRow(RecycleDataViewBehavior, Label):
    highlighted = BooleanProperty(False)
    index = None

    def refresh_view_attrs(self, rv, index, data):
        self.index = index
        return super().refresh_view_attrs(rv, index, data)

    def on_touch_down(self, touch):
        if self.collide_point(*touch.pos):
            app = App.get_running_app()
            app.accept_suggestion(self.index)
            return True
        return super().on_touch_down(touch)


class SuggestionView(RecycleView):
    pass


class Table(BoxLayout):
    """En-tête cliquable (tri) + RecycleView."""

    def __init__(self, columns: list[tuple[str, float]], on_select=None, **kw):
        super().__init__(orientation="vertical", **kw)
        self.columns = columns
        self.select_handler = on_select
        self.sort_col: typing.Optional[int] = None
        self.sort_rev = False
        self.rows: list[dict] = []  # {"cells": [...], "sort": [...], "payload": x}
        header = BoxLayout(size_hint_y=None, height=dp(30), padding=(dp(4), 0), spacing=dp(6))
        self.header_buttons = []
        for i, (title, w) in enumerate(columns):
            b = Button(text=f"[b]{title}[/b]", markup=True, size_hint_x=w, background_normal="",
                       background_color=(0.16, 0.18, 0.22, 1), color=(0.75, 0.8, 0.9, 1), font_name=FONT,
                       font_size="13sp", halign="left", valign="middle")
            b.bind(size=lambda btn, s: setattr(btn, "text_size", s))
            b.bind(on_release=lambda btn, i=i: self.sort_by(i))
            header.add_widget(b)
            self.header_buttons.append(b)
        self.add_widget(header)
        self.view = TableView()
        self.add_widget(self.view)

    def sort_by(self, i):
        if self.sort_col == i:
            self.sort_rev = not self.sort_rev
        else:
            self.sort_col, self.sort_rev = i, False
        for j, b in enumerate(self.header_buttons):
            arrow = (" ▼" if self.sort_rev else " ▲") if j == i else ""
            b.text = f"[b]{self.columns[j][0]}{arrow}[/b]"
        self.refresh()

    def set_rows(self, rows: list[dict]):
        self.rows = rows
        self.refresh()

    def refresh(self):
        rows = self.rows
        if self.sort_col is not None:
            def key(r):
                v = r["sort"][self.sort_col]
                return (0, v, ()) if isinstance(v, (int, float)) else (1, 0, natural_key(v))
            rows = sorted(rows, key=key, reverse=self.sort_rev)
        widths = [w for _, w in self.columns]
        self.view.data = [{"cells": r["cells"], "widths": widths, "striped": i % 2 == 1,
                           "payload": r.get("payload"), "select_cb": self.select_handler} for i, r in enumerate(rows)]


# ======================================================================== helpers

def natural_key(text) -> tuple:
    """Tri « naturel » : Alpha Cache 2 avant Alpha Cache 10."""
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in re.split(r"(\d+)", str(text).lower()) if p)


def fmt_ago(dt: typing.Optional[datetime.datetime]) -> str:
    if not dt:
        return "—"
    delta = datetime.datetime.now(datetime.timezone.utc) - dt
    s = int(delta.total_seconds())
    if s < 60:
        return f"il y a {s}s"
    if s < 3600:
        return f"il y a {s // 60} min"
    if s < 86400:
        return f"il y a {s // 3600}h{(s % 3600) // 60:02d}"
    return f"il y a {s // 86400} j"


def popup(title: str, content, size=(0.85, 0.85)) -> ModalView:
    mv = ModalView(size_hint=size, background_color=(0, 0, 0, 0.6), auto_dismiss=True)
    root = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(8))
    with root.canvas.before:
        from kivy.graphics import Color, Rectangle
        Color(0.105, 0.115, 0.135, 1)
        rect = Rectangle(pos=root.pos, size=root.size)
    root.bind(pos=lambda w, p: setattr(rect, "pos", p), size=lambda w, s: setattr(rect, "size", s))
    bar = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(8))
    bar.add_widget(hp_label(f"[b]{esc(title)}[/b]", font_size="16sp", halign="left", valign="middle",
                            fill=True, shorten=True))
    close = HPButton(text="Fermer")
    close.bind(on_release=lambda *a: mv.dismiss())
    bar.add_widget(close)
    root.add_widget(bar)
    root.add_widget(content)
    mv.add_widget(root)
    return mv


# ======================================================================== app

LOG_FILTERS = [
    ("Items", {"item", "cheat"}, True),
    ("Hints", {"hint"}, True),
    ("Joueurs", {"join", "part", "goal", "release"}, True),
    ("Chat", {"chat", "server"}, True),
    ("Commandes", {"command", "output"}, True),
    ("Infos", {"notice", "system", "other"}, True),
    ("DeathLink", {"deathlink"}, True),
    ("Alertes", {"warning", "error"}, True),
    ("Réseau", {"network"}, False),
]


class HostPlusApp(App):
    title = f"Archipelago Host+ {HOSTPLUS_VERSION}"
    font_name = StringProperty(FONT)

    def __init__(self, controller: HostController, initial_file: typing.Optional[str] = None, **kw):
        super().__init__(**kw)
        self.c = controller
        self.initial_file = initial_file
        self.colorizer = Colorizer(self._kv_colors(), resolver=controller)
        self.log_entries: list[dict] = []      # {"t","cat","markup","plain"}
        self.log_dirty = True
        self.suggestions = []
        self.sugg_index = 0
        self.history: list[str] = []
        self.history_pos = -1
        self.completer = CommandCompleter(HostPlusCommandProcessor, lambda: self.c.ctx,
                                          {"admin-hint": "admin_hint",
                                           "admin-hint-location": "admin_hint_location"})
        self._hints_seen_version = (-1, -1)
        self.session_rows_cache: list = []
        self.selected_file = initial_file or ""
        self._toast_ev = None
        self._log_full_rebuild = True
        self._log_trimmed = False
        self._log_rendered_upto = 0
        self.catalogs: dict[str, dict] = {}

    @staticmethod
    def _kv_colors() -> dict:
        try:
            import kvui
            tc = kvui.KivyJSONtoTextParser.TextColors()
            return {name: getattr(tc, name) for name in ("red", "green", "yellow", "blue", "magenta", "cyan",
                                                          "slateblue", "plum", "salmon", "white", "orange")}
        except Exception:
            return {}

    # ------------------------------------------------------------------ build
    def build(self):
        Builder.load_string(KV)
        Window.clearcolor = (0.075, 0.082, 0.098, 1)
        try:
            self.icon = Utils.local_path("data", "icon.png")
        except Exception:
            pass
        root = BoxLayout(orientation="vertical")

        # --- barre du haut
        top = BoxLayout(size_hint_y=None, height=dp(42), padding=(dp(10), dp(4)), spacing=dp(10))
        with top.canvas.before:
            from kivy.graphics import Color, Rectangle
            Color(0.105, 0.115, 0.135, 1)
            self._top_rect = Rectangle()
        top.bind(pos=lambda w, p: setattr(self._top_rect, "pos", p),
                 size=lambda w, s: setattr(self._top_rect, "size", s))
        self.status_label = hp_label("", font_size="14sp", halign="left", valign="middle", size_hint_x=0.42,
                                     shorten=True, shorten_from="right")
        self.status_label.bind(size=lambda l, s: setattr(l, "text_size", s))
        self.quota_label = hp_label("", font_size="13sp", halign="right", valign="middle", size_hint_x=0.58)
        self.quota_label.bind(size=lambda l, s: setattr(l, "text_size", s))
        top.add_widget(self.status_label)
        top.add_widget(self.quota_label)
        b = HPButton(text="Quota…")
        b.bind(on_release=lambda *a: self.open_quota_settings())
        top.add_widget(b)
        self.stop_button = HPButton(text="Arrêter")
        self.stop_button.bind(on_release=lambda *a: self.confirm_stop())
        top.add_widget(self.stop_button)
        root.add_widget(top)

        # --- onglets
        tabs = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(2), padding=(dp(6), 0))
        self.screens = ScreenManager(transition=NoTransition())
        self.tab_buttons = {}
        for name, label, builder in (("launch", "Lancer", self.build_launch),
                                     ("console", "Console", self.build_console),
                                     ("hints", "Hints", self.build_hints),
                                     ("players", "Joueurs", self.build_players),
                                     ("items", "Items", lambda: self.build_catalog("items")),
                                     ("locations", "Locations", lambda: self.build_catalog("locations")),
                                     ("deathlink", "DeathLink", self.build_deathlink),
                                     ("sessions", "Sessions", self.build_sessions)):
            scr = Screen(name=name)
            scr.add_widget(builder())
            self.screens.add_widget(scr)
            t = HPToggle(text=label, group="tabs", allow_no_selection=False, font_size="14sp", width=dp(110))
            t.bind(on_release=lambda btn, n=name: self.switch(n))
            tabs.add_widget(t)
            self.tab_buttons[name] = t
        tabs.add_widget(BoxLayout())
        root.add_widget(tabs)
        root.add_widget(self.screens)

        # --- suggestions + saisie
        self.sugg_view = SuggestionView(size_hint_y=None, height=0)
        root.add_widget(self.sugg_view)
        self.help_label = hp_label("", font_size="12sp", color=(0.6, 0.65, 0.72, 1), size_hint_y=None,
                                   height=dp(18), halign="left", valign="middle", padding=(dp(10), 0))
        self.help_label.bind(size=lambda l, s: setattr(l, "text_size", s))
        root.add_widget(self.help_label)
        bottom = BoxLayout(size_hint_y=None, height=dp(40), padding=(dp(6), dp(4)), spacing=dp(6))
        cmd_btn = HPButton(text="Commande :")
        cmd_btn.bind(on_release=lambda *a: self.c.send_command("/help"))
        bottom.add_widget(cmd_btn)
        self.cmd_input = HPInput(hint_text="/help, /hint <joueur> <item>, /admin-hint …, ou un message à tous")
        self.cmd_input.bind(on_text_validate=self.on_command, text=self.on_command_text)
        self.cmd_input.text_validate_unfocus = False
        self.cmd_input.keyboard_on_key_down = self._wrap_keys(self.cmd_input.keyboard_on_key_down)
        bottom.add_widget(self.cmd_input)
        root.add_widget(bottom)

        self.toast_label = hp_label("", font_size="12sp", size_hint_y=None, height=0, color=(0.6, 0.9, 0.6, 1))
        root.add_widget(self.toast_label)

        Clock.schedule_interval(self.update, 0.25)
        Clock.schedule_interval(self.update_slow, 1.0)
        Clock.schedule_once(lambda dt: self.after_build(), 0)
        return root

    def after_build(self):
        self.refresh_files()
        self.start_background_scan()
        if self.initial_file:
            self.start_server(self.initial_file)
        else:
            self.switch("launch")

    OFFLINE_TABS = ("launch", "sessions")

    def update_tab_states(self):
        """Seuls Lancer et Sessions sont utilisables tant qu'aucune run n'est lancée."""
        running = bool(self.c.running and self.c.ctx)
        for n, t in self.tab_buttons.items():
            t.disabled = (n not in self.OFFLINE_TABS) and not running
        if not running and self.screens.current not in self.OFFLINE_TABS:
            self.switch("launch")

    def switch(self, name: str):
        if name not in self.OFFLINE_TABS and not (self.c.running and self.c.ctx):
            name = "launch"
        self.screens.current = name
        for n, t in self.tab_buttons.items():
            t.state = "down" if n == name else "normal"
        if name == "hints":
            self.refresh_hints(force=True)
        elif name == "players":
            self.refresh_players()
        elif name == "deathlink":
            self.refresh_deathlink()
        elif name in self.catalogs:
            self.refresh_catalog(name, force=True)
        elif name == "sessions":
            if not self.session_rows_cache:
                self.start_background_scan()
            else:
                self._render_sessions()

    def toast(self, text: str, seconds: float = 2.5):
        self.toast_label.text = esc(text)
        self.toast_label.height = dp(18)
        if self._toast_ev:
            self._toast_ev.cancel()
        self._toast_ev = Clock.schedule_once(lambda dt: (setattr(self.toast_label, "text", ""),
                                                         setattr(self.toast_label, "height", 0)), seconds)

    # ------------------------------------------------------------------ onglet Lancer
    def build_launch(self):
        box = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(8))
        box.add_widget(hp_label("[b]Choisis le multiworld à héberger[/b] (dossier output)", font_size="16sp",
                                size_hint_y=None, height=dp(28), halign="left", fill=True))
        self.files_table = Table([("Fichier", 0.42), ("Date", 0.2), ("Taille", 0.1), ("Sauvegarde", 0.28)],
                                 on_select=self.on_file_selected)
        box.add_widget(self.files_table)
        form = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        self.port_input = HPInput(hint_text="port (host.yaml)", size_hint_x=0.18, input_filter="int")
        self.password_input = HPInput(hint_text="mot de passe joueurs (host.yaml)", size_hint_x=0.3)
        self.server_password_input = HPInput(hint_text="mot de passe admin (host.yaml)", size_hint_x=0.3)
        form.add_widget(self.port_input)
        form.add_widget(self.password_input)
        form.add_widget(self.server_password_input)
        box.add_widget(form)
        actions = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(8))
        self.selected_label = hp_label("Aucun fichier sélectionné", halign="left", valign="middle")
        self.selected_label.bind(size=lambda l, s: setattr(l, "text_size", s))
        actions.add_widget(self.selected_label)
        for text, cb in (("Rafraîchir", lambda *a: self.refresh_files()),
                         ("Parcourir…", lambda *a: self.browse_file()),
                         ("[b]Héberger[/b]", lambda *a: self.start_server(self.selected_file))):
            btn = HPButton(text=text)
            btn.bind(on_release=cb)
            actions.add_widget(btn)
        box.add_widget(actions)
        box.add_widget(hp_label("Les autres options (release, collect, coût des hints…) viennent de host.yaml, "
                                "exactement comme le Host classique. Laisser un champ vide = valeur de host.yaml.",
                                font_size="12sp", color=(0.6, 0.65, 0.72, 1), size_hint_y=None, height=dp(20),
                                halign="left", fill=True))
        return box

    def refresh_files(self):
        folder = Utils.user_path("output")
        rows = []
        try:
            entries = [e for e in os.scandir(folder) if e.is_file() and e.name.lower().endswith((".zip",
                                                                                                ".archipelago"))]
        except FileNotFoundError:
            entries = []
        entries.sort(key=lambda e: e.stat().st_mtime, reverse=True)
        for e in entries:
            st = e.stat()
            base = os.path.splitext(e.path)[0]
            save = base + ".apsave"
            save_txt = "—"
            if os.path.exists(save):
                save_txt = "[color=7CDB8A]reprise[/color] (" + datetime.datetime.fromtimestamp(
                    os.path.getmtime(save)).strftime("%d/%m %H:%M") + ")"
            rows.append({"cells": [esc(e.name), datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
                                   f"{st.st_size // 1024} Ko", save_txt],
                         "sort": [e.name, st.st_mtime, st.st_size, save_txt], "payload": e.path})
        self.files_table.set_rows(rows)

    def on_file_selected(self, path, double):
        self.selected_file = path
        self.selected_label.text = f"Sélection : [b]{esc(os.path.basename(path))}[/b]"
        if double:
            self.start_server(path)

    def browse_file(self):
        try:
            path = Utils.open_filename("Select multiworld data", (("Multiworld data", (".archipelago", ".zip")),))
        except Exception as e:
            self.toast(f"Sélecteur indisponible : {e}")
            return
        if path:
            self.on_file_selected(path, False)

    def start_server(self, path: str):
        if self.c.running:
            self.toast("Le serveur tourne déjà.")
            return
        if not path or not os.path.exists(path):
            self.toast("Choisis d'abord un fichier .zip / .archipelago")
            return
        overrides = {}
        if self.port_input.text.strip():
            overrides["port"] = int(self.port_input.text.strip())
        if self.password_input.text.strip():
            overrides["password"] = self.password_input.text.strip()
        if self.server_password_input.text.strip():
            overrides["server_password"] = self.server_password_input.text.strip()
        self.reset_views()
        try:
            self.c.start(path, overrides)
        except Exception as e:
            logging.exception(e)
            self.toast(f"Impossible de lancer : {e}")
            return
        self._pending_console = True
        self.cmd_input.focus = True

    def reset_views(self):
        """Vide la console et les vues avant de (re)lancer : seule la run choisie sera rechargée."""
        self.log_entries.clear()
        self.log_view.data = []
        self.log_view.selected_index = -1
        self._log_full_rebuild = True
        self._log_rendered_upto = 0
        self.log_dirty = True
        self.hint_search.text = ""
        self.hint_player_filter = ""
        self.hint_player_btn.text = "Joueur : tous"
        self._hints_seen_version = (-1, -1)
        self.hints_table.set_rows([])
        self.players_table.set_rows([])
        self.dl_table.set_rows([])
        for cat in self.catalogs.values():
            cat["player"] = None
            cat["search"].text = ""
            cat["table"].set_rows([])
            cat["built_for"] = None
        self.session_rows_cache = []

    # ------------------------------------------------------------------ onglet Console
    def build_console(self):
        box = BoxLayout(orientation="vertical", spacing=dp(4), padding=(dp(4), dp(4)))
        bar = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(4))
        self.filter_toggles = {}
        for label, cats, default in LOG_FILTERS:
            t = HPToggle(text=label, state="down" if default else "normal")
            t.bind(state=lambda *a: self.mark_log_dirty())
            bar.add_widget(t)
            self.filter_toggles[label] = (t, cats)
        self.log_search = HPInput(hint_text="Rechercher dans les logs…", font_size="13sp")
        self.log_search.bind(text=lambda *a: self.mark_log_dirty())
        bar.add_widget(self.log_search)
        self.autoscroll_toggle = HPToggle(text="Défilement auto", state="down")
        self.autoscroll_toggle.bind(state=lambda t, s: setattr(self.log_view, "auto_scroll", s == "down"))
        bar.add_widget(self.autoscroll_toggle)
        box.add_widget(bar)
        self.log_view = LogView()
        box.add_widget(self.log_view)
        return box

    def mark_log_dirty(self):
        """Filtres/recherche modifiés : reconstruction complète."""
        self.log_dirty = True
        self._log_full_rebuild = True

    def ingest_records(self):
        n = 0
        dim = self.colorizer.colors["dim"]
        while self.c.records and n < 2000:
            created, name, levelno, msg = self.c.records.popleft()
            n += 1
            t = time.strftime("%H:%M:%S", time.localtime(created))
            if name.startswith("HostPlus.output"):
                parts = msg.split("\n")
            elif "\n" in msg:
                parts = [msg]  # message multi-lignes (traceback...) : replié sur une ligne
            else:
                parts = [msg]
            for line in parts:
                lines = line.split("\n")
                first = lines[0]
                cat, markup = self.colorizer.classify(name, levelno, first)
                if len(lines) > 1:
                    last = next((l for l in reversed(lines) if l.strip()), "")
                    markup += f"  [color={dim}]» {esc(last.strip()[:160])} — {len(lines)} lignes, clic = copier[/color]"
                self.log_entries.append({
                    "cat": cat,
                    "markup": f"[color={dim}]{t}[/color]  {self.colorizer.badge(cat)} {markup}",
                    "plain": f"[{t}] {line}",
                })
        if n:
            if len(self.log_entries) > 15000:
                del self.log_entries[:len(self.log_entries) - 12000]
                self._log_trimmed = True
            self.log_dirty = True
    
    def render_log(self):
        if not self.log_dirty:
            return
        self.log_dirty = False
        allowed = set()
        for t, cats in self.filter_toggles.values():
            if t.state == "down":
                allowed |= cats
        q = self.log_search.text.strip().lower()
        full = getattr(self, "_log_full_rebuild", True) or self._log_trimmed
        start = 0 if full else self._log_rendered_upto
        rows = [] if full else None
        new_rows = []
        count = 0 if full else len(self.log_view.data)
        for e in self.log_entries[start:]:
            if e["cat"] not in allowed:
                continue
            if q and q not in e["plain"].lower():
                continue
            new_rows.append({"text": e["markup"], "plain": e["plain"], "striped": (count + len(new_rows)) % 2 == 1})
        self._log_rendered_upto = len(self.log_entries)
        self._log_full_rebuild = False
        self._log_trimmed = False
        if full:
            self.log_view.set_rows(new_rows)
        elif new_rows:
            at_bottom = self.log_view.scroll_y <= 0.02
            self.log_view.data.extend(new_rows)
            if self.log_view.auto_scroll and at_bottom:
                Clock.schedule_once(lambda dt: setattr(self.log_view, "scroll_y", 0), 0)

    # ------------------------------------------------------------------ saisie / autocomplétion
    def _wrap_keys(self, original):
        def handler(window, keycode, text, modifiers):
            key = keycode[1]
            if self.suggestions:
                if key == "down":
                    self.sugg_index = (self.sugg_index + 1) % len(self.suggestions)
                    self.render_suggestions()
                    return True
                if key == "up":
                    self.sugg_index = (self.sugg_index - 1) % len(self.suggestions)
                    self.render_suggestions()
                    return True
                if key == "tab":
                    self.accept_suggestion(self.sugg_index)
                    return True
                if key == "escape":
                    self.clear_suggestions()
                    return True
            else:
                if key == "up" and self.history:
                    self.history_pos = min(self.history_pos + 1, len(self.history) - 1)
                    self._set_input(self.history[self.history_pos], suggest=False)
                    return True
                if key == "down" and self.history:
                    self.history_pos -= 1
                    if self.history_pos < 0:
                        self.history_pos = -1
                        self._set_input("", suggest=False)
                    else:
                        self._set_input(self.history[self.history_pos], suggest=False)
                    return True
                if key == "tab":
                    self.on_command_text(self.cmd_input, self.cmd_input.text)
                    if self.suggestions:
                        self.accept_suggestion(0)
                    return True
            return original(window, keycode, text, modifiers)
        return handler

    def _set_input(self, text: str, suggest: bool = True):
        self._suppress = not suggest
        self.cmd_input.text = text
        self.cmd_input.cursor = (len(text), 0)
        self._suppress = False
        if not suggest:
            self.clear_suggestions()

    def on_command_text(self, instance, value):
        if getattr(self, "_suppress", False):
            return
        if not value.startswith("/"):
            self.clear_suggestions()
            self.help_label.text = ""
            return
        try:
            self.suggestions = self.completer.suggest(value)
        except Exception as e:
            logging.getLogger("HostPlus").debug(f"autocomplete: {e}")
            self.suggestions = []
        cmd = value[1:].split(" ", 1)[0]
        self.help_label.text = esc(self.completer.help_for(cmd)) if " " in value else \
            "[color=8A8F98]Tab / ↑↓ pour choisir une suggestion, Échap pour fermer[/color]"
        # ne pas proposer exactement ce qui est déjà tapé
        if len(self.suggestions) == 1 and self.suggestions[0].replacement.strip() == value.strip():
            self.suggestions = []
        self.sugg_index = 0
        self.render_suggestions()

    def render_suggestions(self):
        typed = self.cmd_input.text
        rows = []
        for i, s in enumerate(self.suggestions):
            rows.append({"text": esc(s.display), "highlighted": i == self.sugg_index})
        self.sugg_view.data = rows
        self.sugg_view.height = min(len(rows), 8) * dp(24)
        if rows:
            # garder l'élément surligné visible
            if len(rows) > 8:
                frac = 1 - (self.sugg_index / max(1, len(rows) - 1))
                self.sugg_view.scroll_y = frac

    def clear_suggestions(self):
        self.suggestions = []
        self.sugg_view.data = []
        self.sugg_view.height = 0

    def accept_suggestion(self, index: int):
        if 0 <= index < len(self.suggestions):
            self._set_input(self.suggestions[index].replacement, suggest=True)
            Clock.schedule_once(lambda dt: setattr(self.cmd_input, "focus", True), 0)

    def on_command(self, instance):
        text = instance.text.strip()
        self._set_input("", suggest=False)
        if not text:
            return
        if not self.history or self.history[0] != text:
            self.history.insert(0, text)
            del self.history[100:]
        self.history_pos = -1
        self.c.send_command(text)
        if self.screens.current not in ("console", "hints"):
            self.switch("console")

    # ------------------------------------------------------------------ onglet Hints
    def build_hints(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        self.quota_card = hp_label("", font_size="14sp", size_hint_y=None, height=dp(44), halign="left",
                                   valign="middle")
        self.quota_card.bind(size=lambda l, s: setattr(l, "text_size", s))
        box.add_widget(self.quota_card)
        bar = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(4))
        self.hint_search = HPInput(hint_text="Filtrer (joueur, item, lieu…)", font_size="13sp", size_hint_x=0.3)
        self.hint_search.bind(text=lambda *a: self.refresh_hints(force=True))
        bar.add_widget(self.hint_search)
        self.hint_player_btn = HPButton(text="Joueur : tous")
        self.hint_player_filter = ""
        self.hint_player_btn.bind(on_release=lambda *a: self.cycle_hint_player())
        bar.add_widget(self.hint_player_btn)
        self.hint_toggles = {}
        for key, label, default in (("notfound", "Non trouvés", False),
                                    ("console", "console", True), ("joueur", "joueurs", True),
                                    ("sauvegarde", "sauvegarde", True), ("log", "anciens logs", True)):
            t = HPToggle(text=label, state="down" if default else "normal")
            t.bind(state=lambda *a: self.refresh_hints(force=True))
            bar.add_widget(t)
            self.hint_toggles[key] = t
        bar.add_widget(BoxLayout())
        self.hint_count_label = hp_label("", font_size="12sp", size_hint_x=None, width=dp(130))
        bar.add_widget(self.hint_count_label)
        box.add_widget(bar)
        self.hints_table = Table([("Pour", 0.11), ("Objet", 0.19), ("Chez", 0.11), ("Emplacement", 0.25),
                                  ("Entrée", 0.1), ("Statut", 0.08), ("Source", 0.07), ("Vu le", 0.09)],
                                 on_select=self.on_hint_selected)
        box.add_widget(self.hints_table)
        return box

    def cycle_hint_player(self):
        names = sorted({e["receiver"] for e in self.c.archive.entries.values()} |
                       {e["finder"] for e in self.c.archive.entries.values()}, key=str.lower)
        opts = [""] + names
        try:
            i = opts.index(self.hint_player_filter)
        except ValueError:
            i = 0
        self.hint_player_filter = opts[(i + 1) % len(opts)]
        self.hint_player_btn.text = f"Joueur : {esc(self.hint_player_filter) or 'tous'}"
        self.refresh_hints(force=True)

    def on_hint_selected(self, entry, double):
        if not entry:
            return
        text = f"{entry['receiver']}'s {entry['item']} is at {entry['location']} in {entry['finder']}'s World"
        Clipboard.copy(text)
        self.toast("Hint copié dans le presse-papiers")

    def refresh_hints(self, force: bool = False):
        ver = (self.c.archive.version, self.c.hints_version)
        if not force and ver == self._hints_seen_version:
            return
        self._hints_seen_version = ver
        col = self.colorizer
        q = self.hint_search.text.strip().lower()
        only_notfound = self.hint_toggles["notfound"].state == "down"
        if self.c.ctx is None:
            self.hints_table.set_rows([])
            self.hint_count_label.text = ""
            return
        sources = {k for k in ("console", "joueur", "sauvegarde", "log") if self.hint_toggles[k].state == "down"}
        rows = []
        status_col = {"found": "58C473", "priority": "AF99EF", "avoid": "FA8072", "no priority": "6D8BE8"}
        src_col = {"console": "FF7700", "joueur": "FAFAD2", "sauvegarde": "6495ED", "log": "8A8F98"}
        for e in list(self.c.archive.entries.values()):
            if e.get("source", "log") not in sources:
                continue
            if only_notfound and e.get("found"):
                continue
            if not self.c.hint_belongs_to_current(e):   # uniquement la run hébergée
                continue
            if self.hint_player_filter and self.hint_player_filter not in (e["receiver"], e["finder"]):
                continue
            if q and q not in " ".join((e["receiver"], e["item"], e["finder"], e["location"], e.get("entrance", ""),
                                        e.get("status", ""))).lower():
                continue
            status = e.get("status") or ("found" if e.get("found") else "")
            found_mark = "[color=58C473]✔[/color] " if e.get("found") else ""
            seen = e.get("first_seen", "")
            rows.append({
                "cells": [col.player(e["receiver"]), col.item(e["item"], e.get("item_flags", -1)),
                          col.player(e["finder"]), col.loc(e["location"]),
                          f"[color=6495ED]{esc(e.get('entrance', ''))}[/color]",
                          found_mark + f"[color={status_col.get(status, '8A8F98')}]{esc(status)}[/color]",
                          f"[color={src_col.get(e.get('source'), '8A8F98')}]{esc(e.get('source', ''))}[/color]",
                          f"[color=8A8F98]{esc(seen[5:16])}[/color]"],
                "sort": [e["receiver"], e["item"], e["finder"], e["location"], e.get("entrance", ""),
                         status, e.get("source", ""), seen],
                "payload": e,
            })
        if self.hints_table.sort_col is None:
            rows.sort(key=lambda r: r["sort"][7], reverse=True)
        self.hints_table.set_rows(rows)
        self.hint_count_label.text = f"{len(rows)} hint(s)"

    # ------------------------------------------------------------------ quota
    def quota_text(self, short: bool = False) -> str:
        s = self.c.seed
        if not s:
            return "[color=8A8F98]Quota de hints : en attente du chargement de la seed[/color]"
        q = s.quota
        if not q.get("enabled", True):
            return "[color=8A8F98]Quota de hints désactivé[/color]"
        avail = s.available
        col = "58C473" if avail > 0 else "FA8072"
        nxt = s.seconds_to_next()
        mp = int(q.get("min_players", 2))
        counting = self.c.connected_players >= mp
        clock = "[color=58C473]● compte[/color]" if counting else "[color=8A8F98]○ en pause[/color]"
        parts = [f"Hints dispo : [b][color={col}]{avail}[/color][/b]"]
        if not short:
            parts.append(f"utilisés {s.used} / gagnés {s.earned}")
        parts.append(f"jeu {_fmt_minutes(s.playtime)} {clock} ({self.c.connected_players}/{mp} joueurs)")
        if nxt is not None and (avail < 1 or not short):
            parts.append(f"prochain dans {_fmt_minutes(nxt)}")
        return "  ·  ".join(parts)

    def open_quota_settings(self):
        s = self.c.seed
        if not s:
            self.toast("Lance d'abord le serveur : le quota est enregistré par seed.")
            return
        box = BoxLayout(orientation="vertical", spacing=dp(8))
        fields = {}
        for key, label, filt in (("hints_per_hour", "Hints débloqués par heure de jeu", "float"),
                                 ("min_players", "Joueurs connectés minimum pour faire avancer le temps", "int"),
                                 ("bonus", "Hints bonus (offerts d'office, peut être négatif)", None)):
            row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
            row.add_widget(hp_label(label, halign="left", valign="middle", fill=True))
            inp = HPInput(text=str(s.quota.get(key)), size_hint_x=None, width=dp(120), input_filter=filt)
            row.add_widget(inp)
            fields[key] = inp
            box.add_widget(row)
        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        enabled = HPToggle(text="Quota activé", state="down" if s.quota.get("enabled", True) else "normal")
        row.add_widget(enabled)
        row.add_widget(BoxLayout())
        box.add_widget(row)
        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        row.add_widget(hp_label("Temps de jeu compté (minutes)", halign="left", valign="middle",
                                fill=True))
        play = HPInput(text=str(int(s.playtime // 60)), size_hint_x=None, width=dp(120), input_filter="int")
        row.add_widget(play)
        box.add_widget(row)
        box.add_widget(hp_label(
            "Le temps n'avance que lorsque au moins N joueurs sont connectés avec un vrai client de jeu "
            "(les trackers et text clients ne comptent pas). /hint et /hint_location consomment 1 hint "
            "uniquement s'ils révèlent un nouveau hint. /admin-hint ne consomme rien et n'est pas historisé.",
            font_size="12sp", color=(0.6, 0.65, 0.72, 1), halign="left", valign="top", fill=True))
        box.add_widget(BoxLayout())
        row = BoxLayout(size_hint_y=None, height=dp(38))
        row.add_widget(BoxLayout())
        save = HPButton(text="[b]Enregistrer[/b]")
        row.add_widget(save)
        box.add_widget(row)
        mv = popup(f"Quota de hints — seed {s.seed_name}", box, size=(0.6, 0.6))

        def do_save(*a):
            try:
                s.quota["hints_per_hour"] = float(fields["hints_per_hour"].text or 0)
                s.quota["min_players"] = max(0, int(fields["min_players"].text or 0))
                s.quota["bonus"] = int(fields["bonus"].text or 0)
                s.quota["enabled"] = enabled.state == "down"
                minutes = max(0, int(play.text or 0))
                if minutes != int(s.playtime // 60):
                    s.playtime = minutes * 60.0
                s.save()
                self.toast("Quota enregistré")
                mv.dismiss()
            except ValueError as e:
                self.toast(f"Valeur invalide : {e}")
        save.bind(on_release=do_save)
        mv.open()

    # ------------------------------------------------------------------ onglet Joueurs
    def build_players(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        self.players_summary = hp_label("", font_size="14sp", size_hint_y=None, height=dp(30), halign="left",
                                        valign="middle")
        self.players_summary.bind(size=lambda l, s: setattr(l, "text_size", s))
        box.add_widget(self.players_summary)
        self.players_table = Table([("#", 0.04), ("Joueur", 0.13), ("Jeu", 0.17), ("Connexion", 0.13),
                                    ("Statut", 0.09), ("Checks", 0.2), ("Items reçus", 0.08), ("Hints", 0.06),
                                    ("Dernier check", 0.1)], on_select=self.on_player_selected)
        box.add_widget(self.players_table)
        box.add_widget(hp_label("Clique sur un joueur pour voir la liste de ses items reçus.", font_size="12sp",
                                color=(0.6, 0.65, 0.72, 1), size_hint_y=None, height=dp(18)))
        return box

    def refresh_players(self):
        ctx = self.c.ctx
        if not ctx or not ctx.player_names:
            self.players_summary.text = "[color=8A8F98]Serveur non lancé[/color]"
            self.players_table.set_rows([])
            return
        try:
            from NetUtils import ClientStatus, SlotType
        except Exception:
            ClientStatus = SlotType = None
        excluded = set()
        try:
            from .server_bridge import non_game_tags
            excluded = non_game_tags()
        except Exception:
            pass
        hint_counts: dict = {}
        for team, h in self.c.iter_hints():
            hint_counts[(team, h.receiving_player)] = hint_counts.get((team, h.receiving_player), 0) + 1
        rows = []
        total_checks = total_locs = 0
        for (team, slot), name in sorted(ctx.player_names.items()):
            info = ctx.slot_info.get(slot)
            if info is not None and SlotType is not None and info.type != SlotType.player:
                continue
            game = ctx.games.get(slot, "?")
            clients = ctx.clients.get(team, {}).get(slot, [])
            playing = [c for c in clients if not (set(c.tags) & excluded)]
            others = [c for c in clients if set(c.tags) & excluded]
            if playing:
                conn = "[color=58C473]● en jeu[/color]"
            elif others:
                conn = "[color=E6C35C]◐ tracker[/color]"
            else:
                conn = "[color=8A8F98]○ hors ligne[/color]"
            if others and playing:
                conn += f" [color=8A8F98]+{len(others)}[/color]"
            state = ctx.client_game_state.get((team, slot), 0)
            if ClientStatus is not None and state == ClientStatus.CLIENT_GOAL:
                st = "[color=FFD54A][b]★ GOAL[/b][/color]"
            elif ClientStatus is not None:
                st = {ClientStatus.CLIENT_UNKNOWN: "—", ClientStatus.CLIENT_CONNECTED: "connecté",
                      ClientStatus.CLIENT_READY: "prêt", ClientStatus.CLIENT_PLAYING: "en jeu"}.get(state, str(state))
            else:
                st = str(state)
            checked = len(ctx.location_checks.get((team, slot), ()))
            total = len(ctx.locations[slot]) if slot in ctx.locations else 0
            total_checks += checked
            total_locs += total
            pct = (checked / total * 100) if total else 0
            bar_len = 14
            filled = int(round(pct / 100 * bar_len))
            bar = f"[color=58C473]{'█' * filled}[/color][color=3A3F48]{'█' * (bar_len - filled)}[/color]"
            received = len(ctx.received_items.get((team, slot, True), []))
            last = ctx.client_activity_timers.get((team, slot))
            rows.append({
                "cells": [str(slot), self.colorizer.player(ctx.get_aliased_name(team, slot)),
                          f"[color=6495ED]{esc(game)}[/color]", conn, st,
                          f"{bar} {checked}/{total} ({pct:.0f}%)", str(received),
                          str(hint_counts.get((team, slot), 0)), fmt_ago(last)],
                "sort": [slot, name.lower(), game, len(playing) * 2 + len(others), state, pct, received,
                         hint_counts.get((team, slot), 0), last.timestamp() if last else 0],
                "payload": (team, slot),
            })
        self.players_table.set_rows(rows)
        pct = total_checks / total_locs * 100 if total_locs else 0
        self.players_summary.text = (f"[b]{len(rows)}[/b] joueurs · [b]{self.c.connected_players}[/b] en jeu · "
                                     f"progression globale [b]{total_checks}/{total_locs}[/b] ({pct:.1f}%)")

    def on_player_selected(self, payload, double):
        ctx = self.c.ctx
        if not ctx or not payload:
            return
        team, slot = payload
        name = ctx.player_names[team, slot]
        items = ctx.received_items.get((team, slot, True), [])
        lv = LogView()
        rows = []
        game = ctx.games.get(slot)
        for i, it in enumerate(reversed(items)):
            item_name = ctx.item_names[game][it.item]
            sender = ctx.player_names.get((team, it.player), str(it.player))
            sender_game = ctx.games.get(it.player)
            loc = ctx.location_names[sender_game][it.location] if it.location >= 0 and sender_game else "—"
            rows.append({"text": f"[color=8A8F98]{len(items) - i:>4}[/color]  {self.colorizer.item(item_name, it.flags)}"
                                 f"  [color=8A8F98]de[/color] {self.colorizer.player(sender)} "
                                 f"[color=8A8F98]({esc(loc)})[/color]",
                         "plain": f"{item_name} de {sender} ({loc})", "striped": i % 2 == 1})
        lv.auto_scroll = False
        lv.data = rows
        checked = len(ctx.location_checks.get((team, slot), ()))
        total = len(ctx.locations[slot]) if slot in ctx.locations else 0
        popup(f"{name} — {game} — {len(items)} items reçus — {checked}/{total} checks", lv).open()

    # ------------------------------------------------------------------ onglets Items / Locations
    def build_catalog(self, kind: str):
        """Liste de tous les items (ou lieux) du jeu d'un joueur, avec recherche."""
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        players_bar = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(4))
        players_bar.add_widget(hp_label("Joueur :", size_hint_x=None, width=dp(70)))
        players_box = BoxLayout(spacing=dp(4))
        players_bar.add_widget(players_box)
        box.add_widget(players_bar)
        bar = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(4))
        label = "items" if kind == "items" else "lieux"
        search = HPInput(hint_text=f"Rechercher parmi les {label}… (plusieurs mots possibles)", font_size="13sp")
        search.bind(text=lambda *a: self.refresh_catalog(kind, force=True))
        bar.add_widget(search)
        toggles = {}
        if kind == "items":
            opts = (("received", "Reçus seulement", False), ("groups", "Groupes d'items", False))
        else:
            opts = (("inseed", "Dans la seed seulement", True), ("unchecked", "Non faits seulement", False))
        for key, text, default in opts:
            t = HPToggle(text=text, state="down" if default else "normal")
            t.bind(state=lambda *a: self.refresh_catalog(kind, force=True))
            bar.add_widget(t)
            toggles[key] = t
        count = hp_label("", font_size="12sp", size_hint_x=None, width=dp(150))
        bar.add_widget(count)
        box.add_widget(bar)
        if kind == "items":
            cols = [("Item", 0.4), ("ID", 0.12), ("Reçu", 0.1), ("Hint", 0.38)]
        else:
            cols = [("Lieu", 0.42), ("ID", 0.12), ("État", 0.14), ("Hint", 0.32)]
        table = Table(cols, on_select=lambda payload, double, k=kind: self.on_catalog_selected(k, payload, double))
        box.add_widget(table)
        cmd = "/hint" if kind == "items" else "/hint_location"
        box.add_widget(hp_label(f"Double-clic : prépare « {cmd} <joueur> <nom> » dans la ligne de commande.",
                                font_size="12sp", color=(0.6, 0.65, 0.72, 1), size_hint_y=None, height=dp(18)))
        self.catalogs[kind] = {"players_box": players_box, "player_buttons": {}, "player": None, "search": search,
                               "toggles": toggles, "count": count, "table": table, "built_for": None,
                               "last_refresh": 0.0}
        return box

    def _catalog_players(self, cat: dict, kind: str):
        """(Re)crée les boutons joueurs quand la liste des joueurs change."""
        ctx = self.c.ctx
        names = []
        try:
            from NetUtils import SlotType
        except Exception:
            SlotType = None
        for (team, slot), name in sorted(ctx.player_names.items()):
            info = ctx.slot_info.get(slot)
            if info is not None and SlotType is not None and info.type != SlotType.player:
                continue
            names.append(name)
        key = (ctx.seed_name, tuple(names))
        if cat["built_for"] == key:
            return
        cat["built_for"] = key
        box = cat["players_box"]
        box.clear_widgets()
        cat["player_buttons"] = {}
        for name in names:
            team, slot = ctx.player_name_lookup[name]
            b = HPToggle(text=f"{esc(name)} [color=8A8F98]({esc(ctx.games.get(slot, '?'))})[/color]",
                         group=f"catalog_{kind}", allow_no_selection=False)
            b.bind(on_release=lambda btn, n=name: self._select_catalog_player(kind, n))
            box.add_widget(b)
            cat["player_buttons"][name] = b
        box.add_widget(BoxLayout())
        if cat["player"] not in cat["player_buttons"]:
            cat["player"] = names[0] if names else None
        if cat["player"]:
            cat["player_buttons"][cat["player"]].state = "down"

    def _select_catalog_player(self, kind: str, name: str):
        cat = self.catalogs[kind]
        cat["player"] = name
        for n, b in cat["player_buttons"].items():
            b.state = "down" if n == name else "normal"
        self.refresh_catalog(kind, force=True)

    def refresh_catalog(self, kind: str, force: bool = False):
        cat = self.catalogs.get(kind)
        ctx = self.c.ctx
        if not cat or not ctx or not ctx.player_names:
            return
        now = time.monotonic()
        if not force and now - cat["last_refresh"] < 2.0:
            return
        cat["last_refresh"] = now
        self._catalog_players(cat, kind)
        name = cat["player"]
        if not name or name not in ctx.player_name_lookup:
            cat["table"].set_rows([])
            return
        team, slot = ctx.player_name_lookup[name]
        game = ctx.games.get(slot, "")
        words = [w for w in cat["search"].text.lower().split() if w]
        col = self.colorizer
        rows = []
        status_col = {"found": "58C473", "priority": "AF99EF", "avoid": "FA8072", "no priority": "6D8BE8"}
        if kind == "items":
            names = dict(ctx.item_names_for_game(game) or {})
            if cat["toggles"]["groups"].state == "down":
                for g in (ctx.item_name_groups.get(game) or {}):
                    names.setdefault(g, None)
            received: dict[int, int] = {}
            for it in ctx.received_items.get((team, slot, True), []):
                received[it.item] = received.get(it.item, 0) + 1
            hinted: dict[int, list] = {}
            for t, h in self.c.iter_hints():
                if t == team and h.receiving_player == slot:
                    hinted.setdefault(h.item, []).append(h)
            only_received = cat["toggles"]["received"].state == "down"
            for item_name, item_id in names.items():
                low = item_name.lower()
                if words and not all(w in low for w in words):
                    continue
                n = received.get(item_id, 0) if item_id is not None else 0
                if only_received and not n:
                    continue
                hints_txt = ""
                for h in hinted.get(item_id, [])[:2]:
                    finder = ctx.player_names.get((team, h.finding_player), "?")
                    loc = ctx.location_names[ctx.games.get(h.finding_player, "")][h.location]
                    st = self.c.status_name(h)
                    hints_txt += (f"[color={status_col.get(st, '8A8F98')}]●[/color] {col.loc(loc)} "
                                  f"[color=8A8F98]chez[/color] {col.player(finder)}  ")
                if item_id is None:
                    label = f"[color=AF99EF]{esc(item_name)}[/color] [color=8A8F98](groupe)[/color]"
                else:
                    label = col.item(item_name)
                rows.append({"cells": [label, f"[color=8A8F98]{item_id if item_id is not None else ''}[/color]",
                                       f"[color=58C473]×{n}[/color]" if n else "[color=3A3F48]—[/color]",
                                       hints_txt],
                             "sort": [low, item_id or 0, n, hints_txt], "payload": (name, item_name)})
        else:
            names = ctx.location_names_for_game(game) or {}
            in_seed = set(iter(ctx.locations[slot])) if slot in ctx.locations else set()
            checked = ctx.location_checks.get((team, slot), set())
            hinted: dict[int, list] = {}
            for t, h in self.c.iter_hints():
                if t == team and h.finding_player == slot:
                    hinted.setdefault(h.location, []).append(h)
            only_seed = cat["toggles"]["inseed"].state == "down"
            only_unchecked = cat["toggles"]["unchecked"].state == "down"
            for loc_name, loc_id in names.items():
                low = loc_name.lower()
                if words and not all(w in low for w in words):
                    continue
                present = loc_id in in_seed
                done = loc_id in checked
                if only_seed and not present:
                    continue
                if only_unchecked and (done or not present):
                    continue
                if not present:
                    state = "[color=3A3F48]hors seed[/color]"
                elif done:
                    state = "[color=58C473]✔ fait[/color]"
                else:
                    state = "[color=E6C35C]à faire[/color]"
                hints_txt = ""
                for h in hinted.get(loc_id, [])[:1]:
                    recv = ctx.player_names.get((team, h.receiving_player), "?")
                    item = ctx.item_names[ctx.games.get(h.receiving_player, "")][h.item]
                    hints_txt = f"{col.item(item, h.item_flags)} [color=8A8F98]pour[/color] {col.player(recv)}"
                rows.append({"cells": [col.loc(loc_name) if present else f"[color=8A8F98]{esc(loc_name)}[/color]",
                                       f"[color=8A8F98]{loc_id}[/color]", state, hints_txt],
                             "sort": [low, loc_id, (0 if not present else 2 if done else 1), hints_txt],
                             "payload": (name, loc_name)})
        if cat["table"].sort_col is None:
            rows.sort(key=lambda r: natural_key(r["sort"][0]))
        cat["table"].set_rows(rows)
        cat["count"].text = f"{len(rows)} / {len(names)}"

    def on_catalog_selected(self, kind: str, payload, double):
        if not payload or not double:
            return
        player, name = payload
        cmd = "/hint" if kind == "items" else "/hint_location"
        q = f'"{player}"' if " " in player else player
        self._set_input(f"{cmd} {q} {name}", suggest=False)
        Clock.schedule_once(lambda dt: setattr(self.cmd_input, "focus", True), 0)
        self.toast("Commande préparée : vérifie puis Entrée (le quota s'applique à /hint)")

    # ------------------------------------------------------------------ onglet DeathLink
    def build_deathlink(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        bar = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(8))
        self.dl_global_toggle = HPToggle(text="DeathLink actif pour tous", state="down", font_size="13sp")
        self.dl_global_toggle.bind(on_release=lambda t: self.c.send_command(
            f"/deathlink global {'on' if t.state == 'down' else 'off'}"))
        bar.add_widget(self.dl_global_toggle)
        self.dl_summary = hp_label("", halign="left", valign="middle", fill=True)
        bar.add_widget(self.dl_summary)
        box.add_widget(bar)
        self.dl_table = Table([("Joueur", 0.13), ("Jeu", 0.16), ("DeathLink", 0.11), ("Réglage", 0.14),
                               ("Prochaine", 0.11), ("Morts", 0.07), ("Transmises", 0.08), ("Dernière mort", 0.2)],
                              on_select=self.on_deathlink_selected)
        box.add_widget(self.dl_table)
        box.add_widget(hp_label(
            "Clique sur un joueur pour régler son DeathLink (1 mort sur N, activé/désactivé, remise à zéro). "
            "Raccourci console : /deathlink <joueur> <N|on|off|reset>, /deathlink global on|off. "
            "Une mort non transmise est signalée au joueur et notée dans la console.",
            font_size="12sp", color=(0.6, 0.65, 0.72, 1), size_hint_y=None, height=dp(34), halign="left",
            valign="middle", fill=True))
        return box

    def _dl_rule(self, d: dict) -> str:
        if not d.get("enabled", True):
            return "[color=8A8F98]désactivé[/color]"
        every = max(1, int(d.get("every", 1)))
        return "chaque mort" if every == 1 else f"[b]1 mort sur {every}[/b]"

    def refresh_deathlink(self):
        ctx, seed = self.c.ctx, self.c.seed
        if not ctx or not seed:
            self.dl_summary.text = "[color=8A8F98]Serveur non lancé[/color]"
            self.dl_table.set_rows([])
            return
        self.dl_global_toggle.state = "down" if seed.deathlink_enabled else "normal"
        rows = []
        active = 0
        try:
            from NetUtils import SlotType
        except Exception:
            SlotType = None
        for (team, slot), name in sorted(ctx.player_names.items()):
            info = ctx.slot_info.get(slot)
            if info is not None and SlotType is not None and info.type != SlotType.player:
                continue
            d = seed.deathlink_player(name)
            detected = self.c.slot_has_deathlink(team, slot)
            online = bool(ctx.clients.get(team, {}).get(slot))
            if detected:
                active += 1
                det = "[color=58C473]● activé[/color]"
            elif online:
                det = "[color=8A8F98]○ non activé[/color]"
            else:
                det = "[color=8A8F98]— hors ligne[/color]"
            every = max(1, int(d.get("every", 1)))
            if not seed.deathlink_enabled or not d.get("enabled", True):
                nxt = "[color=8A8F98]jamais[/color]"
            else:
                left = every - int(d.get("pending", 0))
                nxt = "[color=FA8072][b]à la prochaine[/b][/color]" if left <= 1 else f"dans {left} morts"
            last = d.get("last", "")
            cause = d.get("last_cause", "")
            rows.append({
                "cells": [self.colorizer.player(name), f"[color=6495ED]{esc(ctx.games.get(slot, '?'))}[/color]",
                          det, self._dl_rule(d), nxt, str(d.get("total", 0)), str(d.get("sent", 0)),
                          f"[color=8A8F98]{esc(last[5:16])} {esc(cause[:60])}[/color]"],
                "sort": [name.lower(), ctx.games.get(slot, ""), int(detected), every if d.get("enabled", True) else 999,
                         every - int(d.get("pending", 0)), d.get("total", 0), d.get("sent", 0), last],
                "payload": name,
            })
        self.dl_table.set_rows(rows)
        state = "[color=58C473]actif[/color]" if seed.deathlink_enabled else "[color=FA8072][b]COUPÉ[/b][/color]"
        self.dl_summary.text = f"DeathLink {state} · [b]{active}[/b] joueur(s) connecté(s) avec le DeathLink activé"

    def on_deathlink_selected(self, name, double):
        seed = self.c.seed
        if not seed or not name:
            return
        d = seed.deathlink_player(name)
        box = BoxLayout(orientation="vertical", spacing=dp(8))
        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        row.add_widget(hp_label("Transmettre 1 mort sur N (1 = chaque mort)", halign="left", valign="middle",
                                fill=True))
        every_in = HPInput(text=str(max(1, int(d.get("every", 1)))), size_hint_x=None, width=dp(90),
                           input_filter="int")
        row.add_widget(every_in)
        box.add_widget(row)
        row = BoxLayout(size_hint_y=None, height=dp(36), spacing=dp(8))
        enabled = HPToggle(text="Ses morts déclenchent le DeathLink",
                           state="down" if d.get("enabled", True) else "normal")
        row.add_widget(enabled)
        row.add_widget(BoxLayout())
        box.add_widget(row)
        box.add_widget(hp_label(
            f"Compteur actuel : {d.get('pending', 0)} mort(s) en attente · {d.get('total', 0)} morts au total · "
            f"{d.get('sent', 0)} transmises", font_size="12sp", color=(0.6, 0.65, 0.72, 1), size_hint_y=None,
            height=dp(24), halign="left", valign="middle", fill=True))
        box.add_widget(BoxLayout())
        row = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(8))
        reset = HPButton(text="Remettre le compteur à 0")
        row.add_widget(reset)
        row.add_widget(BoxLayout())
        save = HPButton(text="[b]Enregistrer[/b]")
        row.add_widget(save)
        box.add_widget(row)
        mv = popup(f"DeathLink — {name}", box, size=(0.55, 0.45))

        def do_reset(*a):
            self.c.send_command(f'/deathlink "{name}" reset')
            mv.dismiss()

        def do_save(*a):
            try:
                n = max(1, int(every_in.text or 1))
            except ValueError:
                n = 1
            self.c.send_command(f'/deathlink "{name}" {n}')
            if enabled.state != "down":
                self.c.send_command(f'/deathlink "{name}" off')
            mv.dismiss()
            Clock.schedule_once(lambda dt: self.refresh_deathlink(), 0.3)
        reset.bind(on_release=do_reset)
        save.bind(on_release=do_save)
        mv.open()

    # ------------------------------------------------------------------ onglet Sessions
    def build_sessions(self):
        box = BoxLayout(orientation="vertical", spacing=dp(6), padding=dp(6))
        bar = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(8))
        self.sessions_summary = hp_label("", halign="left", valign="middle")
        self.sessions_summary.bind(size=lambda l, s: setattr(l, "text_size", s))
        bar.add_widget(self.sessions_summary)
        self.sessions_current_toggle = HPToggle(text="Cette run seulement", state="down")
        self.sessions_current_toggle.bind(state=lambda *a: self._render_sessions())
        bar.add_widget(self.sessions_current_toggle)
        b = HPButton(text="Rescanner les logs")
        b.bind(on_release=lambda *a: self.start_background_scan())
        bar.add_widget(b)
        box.add_widget(bar)
        self.sessions_table = Table([("Début", 0.14), ("Fin", 0.09), ("Seed", 0.15), ("Joueurs", 0.32),
                                     ("Items", 0.06), ("Hints", 0.06), ("Host+", 0.05), ("Log", 0.13)],
                                    on_select=self.on_session_selected)
        box.add_widget(self.sessions_table)
        box.add_widget(hp_label("Double-clic sur une session pour rouvrir son log (coloré, avec recherche).",
                                font_size="12sp", color=(0.6, 0.65, 0.72, 1), size_hint_y=None, height=dp(18)))
        return box

    def start_background_scan(self):
        if getattr(self, "_scanning", False):
            return
        self._scanning = True
        if hasattr(self, "sessions_summary"):
            self.sessions_summary.text = "[color=8A8F98]Analyse des logs en cours…[/color]"
        current_log = os.path.basename(self.c.log_file) if self.c.log_file else None
        threading.Thread(target=self._scan_worker, args=(current_log,), daemon=True, name="HostPlusScan").start()

    def _scan_worker(self, current_log):
        rows = []
        try:
            storage.archive_logs()
            logs = storage.list_server_logs()
            archive = self.c.archive
            meta = self.c.sessions.sessions
            for name, path in sorted(logs.items(), reverse=True):
                summary = storage.summarize_log(path)
                info = meta.get(name, {})
                size = os.path.getsize(path)
                # hints de l'archive : on (re)parse chaque log dont la taille a changé
                if name != current_log and archive.parsed_logs.get(name) != size:
                    for h in storage.parse_hints_from_log(path, summary["players"].keys()):
                        if h["source"] == "admin":
                            continue
                        archive.upsert(receiver=h["receiver"], item=h["item"], finder=h["finder"],
                                       location=h["location"], entrance=h["entrance"], status=h["status"],
                                       found=h["found"], source=h["source"], seed=info.get("seed", ""),
                                       session=name, when=h["when"])
                    archive.parsed_logs[name] = size
                rows.append((name, path, summary, info))
            archive.save()
        except Exception:
            logging.getLogger("HostPlus").exception("Analyse des logs impossible")
        Clock.schedule_once(lambda dt: self._scan_done(rows), 0)

    def _scan_done(self, rows):
        self._scanning = False
        self.session_rows_cache = rows
        self._render_sessions()
        self.refresh_hints(force=True)

    def _render_sessions(self):
        rows = self.session_rows_cache
        only_current = self.sessions_current_toggle.state == "down" and self.c.ctx is not None
        current_seed = self.c.ctx.seed_name if self.c.ctx else ""
        if only_current:
            rows = [r for r in rows if r[3].get("seed") == current_seed]
        table_rows = []
        for name, path, s, info in rows:
            players = ", ".join(f"{p}" for p in s["players"]) or "—"
            start = s["start"] or storage.log_start_time(name)
            end = s["end"][11:16] if s["end"] else ""
            table_rows.append({
                "cells": [esc(start[:16]), esc(end), esc(info.get("seed", "") or "?"),
                          f"[color=FAFAD2]{esc(players)}[/color]", str(s["sent"]), str(s["hints"]),
                          "[color=58C473]oui[/color]" if info.get("hostplus") else "",
                          f"[color=8A8F98]{esc(name[7:-4])}[/color]"],
                "sort": [start, s["end"], info.get("seed", ""), players, s["sent"], s["hints"],
                         1 if info.get("hostplus") else 0, name],
                "payload": (name, path),
            })
        self.sessions_table.set_rows(table_rows)
        self.sessions_summary.text = (f"[b]{len(rows)}[/b] session(s)"
                                      + (" de cette run" if only_current else " (toutes les runs)"))

    def on_session_selected(self, payload, double):
        if not payload or not double:
            return
        name, path = payload
        self.open_log_viewer(name, path)

    def open_log_viewer(self, name: str, path: str):
        lines = storage.read_log_lines(path)
        col = Colorizer(self.colorizer.colors, resolver=self._static_resolver(lines))
        dim = col.colors["dim"]
        entries = []
        for raw in lines:
            m = storage.LOG_LINE.match(raw)
            if m:
                lg, t, msg = m.group("logger"), m.group("time"), m.group("msg")
                level = 40 if "Traceback" in msg or msg.startswith("Uncaught exception") else 20
                cat, markup = col.classify(lg, level, msg)
                entries.append((cat, f"[color={dim}]{t[11:]}[/color]  {col.badge(cat)} {markup}", raw))
            elif entries:
                # ligne de continuation (traceback...) : rattachée à l'entrée précédente, repliée
                cat, mk, prev = entries[-1]
                n = prev.count("\n") + 2
                base = mk.split("  [color=8A8F98]»", 1)[0]
                tail = raw.strip()[:160] if raw.strip() else ""
                if tail:
                    base = base + f"  [color=8A8F98]» {esc(tail)} — {n} lignes, clic = copier[/color]"
                elif "»" in mk:
                    base = mk
                entries[-1] = ("error" if cat in ("other", "error") else cat, base, prev + "\n" + raw)
        box = BoxLayout(orientation="vertical", spacing=dp(4))
        bar = BoxLayout(size_hint_y=None, height=dp(30), spacing=dp(4))
        toggles = {}
        lv = LogView()
        lv.auto_scroll = False
        search = HPInput(hint_text="Rechercher…", font_size="13sp")

        def render(*a):
            allowed = set()
            for t, cats in toggles.values():
                if t.state == "down":
                    allowed |= cats
            q = search.text.strip().lower()
            rows = [{"text": mk, "plain": raw, "striped": False} for cat, mk, raw in entries
                    if cat in allowed and (not q or q in raw.lower())]
            for i, r in enumerate(rows):
                r["striped"] = i % 2 == 1
            lv.data = rows

        for label, cats, default in LOG_FILTERS:
            t = HPToggle(text=label, state="down" if default else "normal")
            t.bind(state=render)
            bar.add_widget(t)
            toggles[label] = (t, cats)
        search.bind(text=render)
        bar.add_widget(search)
        box.add_widget(bar)
        box.add_widget(lv)
        render()
        popup(f"Log {name}", box, size=(0.95, 0.92)).open()

    @staticmethod
    def _static_resolver(lines):
        names = set()
        for raw in lines:
            j = storage.JOIN_RE.search(raw)
            if j:
                names.add(j.group("name"))

        class R:
            def item_flags(self, sender, location):
                return -1

            def player_names(self):
                return names
        return R()

    # ------------------------------------------------------------------ boucle UI
    def update(self, dt):
        self.ingest_records()
        if self.screens.current == "console":
            self.render_log()
        if self.screens.current == "hints":
            self.refresh_hints()

    def update_slow(self, dt):
        c = self.c
        c.ensure_loaded()
        ctx = c.ctx
        if c.running and ctx:
            port = getattr(ctx, "port", "?")
            self.status_label.text = (f"[color=58C473]●[/color] [b]En ligne[/b]  ·  port {port}  ·  seed "
                                      f"[color=AF99EF]{esc(ctx.seed_name or '…')}[/color]")
            self.title = f"Archipelago Host+ {HOSTPLUS_VERSION} | {os.path.basename(c.multidata)} | port {port}"
            self.stop_button.disabled = False
        elif c.stopped_reason:
            self.status_label.text = f"[color=FA8072]○[/color] [b]{esc(c.stopped_reason)}[/b]"
            self.stop_button.disabled = True
        else:
            self.status_label.text = "[color=8A8F98]○ Serveur non lancé[/color]"
            self.stop_button.disabled = True
        self.update_tab_states()
        if getattr(self, "_pending_console", False) and c.running and ctx:
            self._pending_console = False
            self.switch("console")
            self.start_background_scan()
        self.quota_label.text = self.quota_text(short=True)
        if hasattr(self, "quota_card"):
            self.quota_card.text = self.quota_text(short=False)
        if self.screens.current == "players":
            self.refresh_players()
        elif self.screens.current == "deathlink":
            self.refresh_deathlink()
        elif self.screens.current in self.catalogs:
            self.refresh_catalog(self.screens.current)

    def confirm_stop(self):
        box = BoxLayout(orientation="vertical", spacing=dp(10))
        box.add_widget(hp_label("Arrêter le serveur ? (équivaut à /exit — la partie est sauvegardée)",
                                halign="center"))
        row = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(10))
        row.add_widget(BoxLayout())
        yes = HPButton(text="[b]Arrêter[/b]")
        row.add_widget(yes)
        row.add_widget(BoxLayout())
        box.add_widget(row)
        mv = popup("Confirmation", box, size=(0.45, 0.3))
        yes.bind(on_release=lambda *a: (self.c.send_command("/exit"), mv.dismiss()))
        mv.open()

    def on_stop(self):
        self.c.stop()
        self.c.flush(force=True)
