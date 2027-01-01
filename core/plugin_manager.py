"""Discover and mount API plugins from the plugins directory."""
from importlib import import_module
from pathlib import Path
import logging
from fastapi import FastAPI

log = logging.getLogger("roh4napi.plugins")

def load_plugins(app: FastAPI) -> list[str]:
    loaded: list[str] = []
    folder = Path(__file__).resolve().parent.parent / "plugins"
    for file in sorted(folder.glob("*.py")):
        if file.name.startswith("_") or file.stem == "template":
            continue
        try:
            module = import_module(f"plugins.{file.stem}")
            subapp = getattr(module, "app", None)
            router = getattr(module, "router", None)
            if subapp is not None:
                mount_path = getattr(module, "mount_path", f"/{file.stem}")
                app.mount(mount_path, subapp, name=file.stem)
                startup = getattr(module, "startup", None)
                shutdown = getattr(module, "shutdown", None)
                if startup:
                    @app.on_event("startup")
                    async def _plugin_startup(callback=startup):
                        await callback()
                if shutdown:
                    @app.on_event("shutdown")
                    async def _plugin_shutdown(callback=shutdown):
                        await callback()
                loaded.append(file.stem)
            elif router is not None:
                app.include_router(router)
                loaded.append(file.stem)
            else:
                log.warning("Plugin %s exports neither app nor router; skipped", file.stem)
        except Exception:
            # An optional integration with a missing third-party dependency
            # must not prevent the Roh4nAPI core and other plugins from booting.
            log.exception("Plugin %s failed to load; skipping it", file.stem)
    app.state.loaded_plugins = loaded
    return loaded
