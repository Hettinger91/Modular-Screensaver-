"""Modular Screensaver – konfigurierbarer Bildschirmschoner für Home-Assistant-Dashboards."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import frontend, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HassJob, HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import (
    CONF_DIM_BRIGHTNESS,
    CONF_DISPLAY_ENTITY,
    CONF_NIGHT_ACTION,
    CONF_NIGHT_END,
    CONF_NIGHT_START,
    CONF_NORMAL_BRIGHTNESS,
    CONF_USERS,
    DEFAULTS,
    DOMAIN,
    FRONTEND_KEYS,
    JS_FILE,
    NIGHT_DIM,
    NIGHT_OFF,
    SIGNAL_ACTIVE,
    SIGNAL_COMMAND,
    SIGNAL_UPDATE,
    URL_BASE,
    VERSION,
)

_LOGGER = logging.getLogger(__name__)

RECONNECT_GRACE = 20  # Sekunden
DISPLAY_TIMEOUT = 10  # Sekunden
FAILED = "failed"

PLATFORMS = [Platform.SWITCH, Platform.BINARY_SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type ScreensaverConfigEntry = ConfigEntry[ScreensaverRuntime]


def merged_options(entry: ConfigEntry) -> dict[str, Any]:
    """Optionen mit Standardwerten zusammenführen."""
    return {**DEFAULTS, **entry.options}


@dataclass
class ScreensaverRuntime:
    """Laufzeitzustand der Integration."""

    hass: HomeAssistant
    entry: ConfigEntry
    enabled: bool = True
    active_clients: set[str] = field(default_factory=set)
    applied_mode: str | None = None  # None = unberührt | "normal" | "dim" | "off" | FAILED
    _controlled: str | None = None
    _start_checked: bool = False
    _drops: dict[str, Callable[[], None]] = field(default_factory=dict)
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    @property
    def options(self) -> dict[str, Any]:
        return merged_options(self.entry)

    @property
    def any_active(self) -> bool:
        return bool(self.active_clients)

    # ------------------------------------------------------------------ Frontend
    def user_applies(self, user_id: str | None) -> bool:
        users = self.options.get(CONF_USERS) or []
        return not users or (user_id in users)

    def frontend_payload(self, user_id: str | None) -> dict[str, Any]:
        opts = self.options
        return {
            "type": "config",
            "version": VERSION,
            "enabled": self.enabled,
            "applies": self.user_applies(user_id),
            "config": {key: opts.get(key) for key in FRONTEND_KEYS},
        }

    @callback
    def notify_update(self) -> None:
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    @callback
    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        if not enabled:
            for client in list(self.active_clients):
                self.set_client_active(client, False)
        self.notify_update()

    @callback
    def set_client_active(self, client: str, active: bool) -> None:
        self.cancel_drop(client)
        before = self.any_active
        if active and self.enabled:
            if client in self.active_clients:
                return
            self.active_clients.add(client)
        else:
            if client not in self.active_clients:
                return
            self.active_clients.discard(client)
        async_dispatcher_send(self.hass, SIGNAL_ACTIVE)
        if before != self.any_active:
            self.hass.async_create_task(self.async_apply_display())

    # Verbindungsabbrüche (WLAN, Neuladen) kurz überbrücken, sonst würde das
    # Display bei jedem Aussetzer – auch nachts – kurz hell werden.
    @callback
    def client_disconnected(self, client: str) -> None:
        if client not in self.active_clients:
            return
        self.cancel_drop(client)

        @callback
        def _drop(_now: datetime) -> None:
            self._drops.pop(client, None)
            self.set_client_active(client, False)

        self._drops[client] = async_call_later(
            self.hass, RECONNECT_GRACE, HassJob(_drop, cancel_on_shutdown=True)
        )

    @callback
    def cancel_drop(self, client: str) -> None:
        if (cancel := self._drops.pop(client, None)) is not None:
            cancel()

    @callback
    def cancel_all_drops(self) -> None:
        for client in list(self._drops):
            self.cancel_drop(client)

    # ------------------------------------------------------------------- Display
    def _is_night(self, now: datetime) -> bool:
        opts = self.options
        start = _parse_time(opts.get(CONF_NIGHT_START))
        end = _parse_time(opts.get(CONF_NIGHT_END))
        if start is None or end is None or start == end:
            return False
        cur = now.time()
        if start < end:
            return start <= cur < end
        return cur >= start or cur < end

    def _desired_mode(self) -> str:
        if not self.any_active:
            return "normal"
        if self._is_night(dt_util.now()):
            action = self.options.get(CONF_NIGHT_ACTION)
            if action == NIGHT_OFF:
                return "off"
            if action == NIGHT_DIM:
                return "dim"
            return "none"
        return "dim"

    async def async_apply_display(self, force: bool = False) -> None:
        # Nacheinander ausführen: schnelles Starten/Beenden darf sich nicht überholen
        async with self._lock:
            opts = self.options
            entity_id = opts.get(CONF_DISPLAY_ENTITY)
            normal = opts.get(CONF_NORMAL_BRIGHTNESS)

            # Display-Entität gewechselt/entfernt -> altes Display wieder hell machen
            if self._controlled and self._controlled != entity_id:
                if self.applied_mode not in (None, "normal"):
                    await self._set_brightness(self._controlled, normal)
                self._controlled = None
                self.applied_mode = None
            if not entity_id:
                self.applied_mode = None
                return

            mode = self._desired_mode()
            if mode == "none":
                return
            if mode == "normal" and self.applied_mode in (None, "normal"):
                # Der Schoner hat nichts verändert -> Helligkeit des Nutzers belassen
                return
            if mode == self.applied_mode and not force:
                return
            pct = {"off": 0, "dim": opts.get(CONF_DIM_BRIGHTNESS), "normal": normal}[mode]
            self._controlled = entity_id
            ok = await self._set_brightness(entity_id, pct)
            self.applied_mode = mode if ok else FAILED

    async def async_restore_after_start(self) -> None:
        """Nach einem HA-Neustart ein noch gedimmtes Display einmalig aufhellen."""
        if self._start_checked or self.any_active or self.applied_mode is not None:
            return
        opts = self.options
        entity_id = opts.get(CONF_DISPLAY_ENTITY)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        self._start_checked = True
        brightness = state.attributes.get("brightness")
        dim = int(opts.get(CONF_DIM_BRIGHTNESS) or 0)
        normal = int(opts.get(CONF_NORMAL_BRIGHTNESS) or 0)
        if state.state != STATE_ON or brightness is None or not 0 < dim < normal:
            return
        if abs(brightness / 255 * 100 - dim) <= 1.5:
            async with self._lock:
                if not self.any_active:
                    await self._set_brightness(entity_id, normal)

    async def _set_brightness(self, entity_id: str, pct: Any) -> bool:
        """Helligkeit setzen; False = nicht erreichbar, wird später wiederholt."""
        state = self.hass.states.get(entity_id)
        if state is None or state.state == STATE_UNAVAILABLE:
            _LOGGER.debug("Display %s ist nicht erreichbar", entity_id)
            return False
        pct = min(int(pct or 0), 100)
        data: dict[str, Any] = {ATTR_ENTITY_ID: entity_id}
        if pct > 0:
            data["brightness_pct"] = pct
        try:
            async with asyncio.timeout(DISPLAY_TIMEOUT):
                await self.hass.services.async_call(
                    "light", "turn_on" if pct > 0 else "turn_off", data, blocking=True
                )
        except Exception as err:  # noqa: BLE001 – Display-Fehler dürfen den Schoner nicht stoppen
            _LOGGER.warning("Display %s konnte nicht gesteuert werden: %r", entity_id, err)
            return False
        return True


def _parse_time(value: Any) -> time | None:
    if not value:
        return None
    if isinstance(value, time):
        return value
    return dt_util.parse_time(str(value))


def _runtime(hass: HomeAssistant) -> ScreensaverRuntime | None:
    return hass.data.get(DOMAIN)


def _connections(hass: HomeAssistant) -> dict[str, set[object]]:
    """Offene Abos je Gerät (überlebt ein Neuladen der Integration)."""
    return hass.data.setdefault(f"{DOMAIN}_connections", {})


def _client_id(connection: websocket_api.ActiveConnection, msg: dict) -> str:
    return msg.get("client_id") or f"conn-{id(connection)}"


CLIENT_ID = vol.All(str, vol.Length(min=1, max=64))


# ----------------------------------------------------------------------- Setup
async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Websocket-Befehle und Dienste einmalig registrieren."""
    websocket_api.async_register_command(hass, ws_subscribe)
    websocket_api.async_register_command(hass, ws_report)

    async def _command(call: ServiceCall) -> None:
        async_dispatcher_send(hass, SIGNAL_COMMAND, call.service)

    for service in ("show", "hide"):
        hass.services.async_register(DOMAIN, service, _command, schema=vol.Schema({}))
    return True


async def _async_register_frontend(hass: HomeAssistant) -> str:
    url = f"{URL_BASE}/{JS_FILE}"
    if not hass.data.get(f"{DOMAIN}_static"):
        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(
                    URL_BASE, str(Path(__file__).parent / "frontend"), False
                )
            ]
        )
        hass.data[f"{DOMAIN}_static"] = True
    full = f"{url}?v={VERSION}"
    frontend.add_extra_js_url(hass, full)
    return full


async def async_setup_entry(hass: HomeAssistant, entry: ScreensaverConfigEntry) -> bool:
    runtime = ScreensaverRuntime(hass=hass, entry=entry)
    entry.runtime_data = runtime
    hass.data[DOMAIN] = runtime

    js_url = await _async_register_frontend(hass)
    entry.async_on_unload(lambda: frontend.remove_extra_js_url(hass, js_url))

    async def _tick(_now: datetime) -> None:
        if runtime.any_active or runtime.applied_mode == FAILED:
            await runtime.async_apply_display()

    entry.async_on_unload(
        async_track_time_interval(hass, _tick, timedelta(seconds=30))
    )
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    runtime.notify_update()
    return True


async def _async_options_updated(hass: HomeAssistant, entry: ScreensaverConfigEntry) -> None:
    runtime = entry.runtime_data
    runtime.notify_update()
    await runtime.async_apply_display(force=runtime.any_active)


async def async_unload_entry(hass: HomeAssistant, entry: ScreensaverConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        runtime = entry.runtime_data
        was_active = runtime.any_active
        runtime.cancel_all_drops()
        runtime.active_clients.clear()
        if hass.data.get(DOMAIN) is runtime:
            hass.data.pop(DOMAIN)
        if was_active:
            await runtime.async_apply_display(force=True)
        async_dispatcher_send(hass, SIGNAL_UPDATE)
    return unloaded


# ------------------------------------------------------------------- Websocket
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/subscribe",
        vol.Optional("client_id"): CLIENT_ID,
    }
)
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Konfiguration abonnieren; liefert sofort und bei jeder Änderung."""
    msg_id = msg["id"]
    user_id = connection.user.id if connection.user else None
    client = _client_id(connection, msg)
    token = object()
    connections = _connections(hass)

    @callback
    def _send_config() -> None:
        runtime = _runtime(hass)
        if runtime is None:
            payload = {"type": "config", "version": VERSION, "enabled": False, "applies": False, "config": {}}
        else:
            payload = runtime.frontend_payload(user_id)
        connection.send_message(websocket_api.event_message(msg_id, payload))

    @callback
    def _send_command(command: str) -> None:
        runtime = _runtime(hass)
        if runtime is None or not runtime.enabled or not runtime.user_applies(user_id):
            return
        connection.send_message(
            websocket_api.event_message(msg_id, {"type": "command", "command": command})
        )

    unsub_update = async_dispatcher_connect(hass, SIGNAL_UPDATE, _send_config)
    unsub_cmd = async_dispatcher_connect(hass, SIGNAL_COMMAND, _send_command)

    @callback
    def _unsub() -> None:
        unsub_update()
        unsub_cmd()
        tokens = connections.get(client, set())
        tokens.discard(token)
        if tokens:  # Gerät ist bereits über eine neue Verbindung da
            return
        connections.pop(client, None)
        runtime = _runtime(hass)
        if runtime is not None:
            runtime.client_disconnected(client)

    connections.setdefault(client, set()).add(token)
    connection.subscriptions[msg_id] = _unsub
    connection.send_result(msg_id)
    _send_config()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/report",
        vol.Required("active"): bool,
        vol.Optional("client_id"): CLIENT_ID,
    }
)
@callback
def ws_report(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict
) -> None:
    """Frontend meldet, ob der Schoner gerade sichtbar ist."""
    runtime = _runtime(hass)
    if runtime is not None:
        applies = runtime.user_applies(connection.user.id if connection.user else None)
        runtime.set_client_active(_client_id(connection, msg), msg["active"] and applies)
        if applies and not msg["active"]:
            hass.async_create_task(runtime.async_restore_after_start())
    connection.send_result(msg["id"])
