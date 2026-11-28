"""
Archipelago Host+ — interface graphique pour héberger un multiworld.

Ce paquet est un "apworld outil" : il ne définit aucun jeu, il ajoute seulement un
composant "Host+" au Launcher d'Archipelago. Il ne modifie aucun fichier d'Archipelago :
au lancement il importe le module MultiServer d'origine et l'exécute tel quel (même
fonction main(), mêmes options host.yaml, mêmes logs, même .apsave), en se branchant
uniquement via les points d'extension prévus (sous-classe de Context / ServerCommandProcessor,
handler de logging).

Tout ce qui est fait ici à l'import doit rester ultra léger et ne jamais lever
d'exception : ce fichier est importé par le Launcher, Generate, etc.
"""
import logging

HOSTPLUS_VERSION = "0.2.0"

try:
    from worlds.LauncherComponents import Component, Type, components, icon_paths, launch

    def launch_hostplus(*args: str) -> None:
        """Lance Host+ dans un sous-processus (comme le Text Client)."""
        from .app import run
        launch(run, name="HostPlus", args=args)

    icon_paths["hostplus"] = f"ap:{__name__}/assets/icon.png"

    if not any(c.display_name == "Host+" for c in components):
        components.append(Component(
            "Host+",
            func=launch_hostplus,
            component_type=Type.MISC,
            icon="hostplus",
            description="Héberger un multiworld avec une interface graphique : logs colorés, hints, joueurs, "
                        "sessions, quota de hints, autocomplétion.",
        ))
except Exception as e:  # ne jamais casser le chargement des worlds
    logging.getLogger("HostPlus").warning(f"Host+ n'a pas pu s'enregistrer dans le Launcher : {e}")
