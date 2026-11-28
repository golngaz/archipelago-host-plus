"""Point d'entrée de Host+ (exécuté dans un sous-processus lancé par le Launcher)."""
from __future__ import annotations

import asyncio
import logging
import os
import sys


def _find_multidata(args) -> str | None:
    for a in args or ():
        if isinstance(a, str) and a.lower().endswith((".zip", ".archipelago")) and os.path.exists(a):
            return os.path.abspath(a)
    return None


async def _main(initial_file: str | None):
    from .server_bridge import get_controller
    controller = get_controller()
    from .gui import HostPlusApp
    app = HostPlusApp(controller, initial_file)
    try:
        await app.async_run(async_lib="asyncio")
    finally:
        # fenêtre fermée : arrêt propre du serveur (même chemin que /exit), puis sauvegarde
        if controller.running:
            controller.stop()
            if controller.server_task:
                try:
                    await asyncio.wait_for(controller.server_task, timeout=10)
                except Exception:
                    pass
        controller.flush(force=True)


def run(*args: str) -> None:
    # kvui doit être importé avant kivy (compatibilité exe figé), et configure Kivy comme les autres clients AP.
    import kvui  # noqa: F401
    initial = _find_multidata(args)
    try:
        asyncio.run(_main(initial))
    except asyncio.CancelledError:
        pass
    except SystemExit:
        pass
    except Exception:
        logging.exception("Host+ s'est arrêté sur une erreur")
        raise


if __name__ == "__main__":
    run(*sys.argv[1:])
