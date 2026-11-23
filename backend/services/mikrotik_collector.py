"""Collect live registration-table and system statistics from the MikroTik radios."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_DIR / ".env"

_RATE_PATTERN = re.compile(
    r"(?P<number>\d+(?:\.\d+)?)\s*(?P<unit>gbps|gbit/s|mbps|mbit/s|kbps|kbit/s|bps|bit/s)",
    re.IGNORECASE,
)
_RATE_MULTIPLIERS = {
    "bps": 1,
    "bit/s": 1,
    "kbps": 1_000,
    "kbit/s": 1_000,
    "mbps": 1_000_000,
    "mbit/s": 1_000_000,
    "gbps": 1_000_000_000,
    "gbit/s": 1_000_000_000,
}

radio_link_snapshot: dict[str, Any] | None = None


def get_radio_link() -> dict[str, Any] | None:
    return radio_link_snapshot


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def load_env_file() -> None:
    """Load simple KEY=VALUE settings without adding a dependency."""
    if not ENV_FILE.is_file():
        logger.warning("MikroTik .env file not found: %s", ENV_FILE)
        return

    for raw_line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator:
            continue
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class RouterConfig:
    name: str
    ip: str
    username: str
    password: str
    ca_certificate: Path
    wifi_interface: str


def make_router_config(prefix: str, name: str, default_ip: str) -> RouterConfig | None:
    ip = os.getenv(f"{prefix}_IP", default_ip).strip()
    username = os.getenv(f"{prefix}_USERNAME", "").strip()
    password = os.getenv(f"{prefix}_PASSWORD", "")
    cert_setting = os.getenv(f"{prefix}_CA_CERT", "").strip()
    wifi_interface = os.getenv(f"{prefix}_WIFI_INTERFACE", "5ghzmikro").strip()

    if not username or not password or not cert_setting:
        logger.error("%s credentials or CA certificate setting is missing.", name)
        return None

    cert_path = Path(cert_setting)
    if not cert_path.is_absolute():
        cert_path = BACKEND_DIR / cert_path
    if not cert_path.is_file():
        logger.error("%s CA certificate not found: %s", name, cert_path)
        return None

    return RouterConfig(
        name=name,
        ip=ip,
        username=username,
        password=password,
        ca_certificate=cert_path,
        wifi_interface=wifi_interface,
    )


def to_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None


def to_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def to_bool(value: Any) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    value_text = str(value).strip().lower()
    if value_text in ("true", "yes", "1"):
        return True
    if value_text in ("false", "no", "0"):
        return False
    return None


def parse_rate_bps(value: Any) -> int | None:
    """Convert RouterOS strings such as 866.7Mbps into bits/second."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return int(value)

    text = str(value).strip()
    match = _RATE_PATTERN.search(text)
    if match:
        return int(float(match.group("number")) * _RATE_MULTIPLIERS[match.group("unit").lower()])
    try:
        return int(float(text))
    except ValueError:
        return None


def parse_frequency_mhz(value: Any) -> int | None:
    """Parse monitor channel strings such as '5180/ax' into 5180."""
    if value is None:
        return None
    match = re.search(r"(?<!\d)(\d{4})(?!\d)", str(value))
    return int(match.group(1)) if match else None


def normalize_system(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        data = {}
    return {
        "board_name": data.get("board-name"),
        "version": data.get("version"),
        "uptime": data.get("uptime"),
        "cpu_load_percent": to_int(data.get("cpu-load")),
        "free_memory_bytes": to_int(data.get("free-memory")),
        "total_memory_bytes": to_int(data.get("total-memory")),
    }


def normalize_wireless(data: Any) -> dict[str, Any]:
    """Normalize this router's received signal from its registered peer."""
    records = data if isinstance(data, list) else ([data] if isinstance(data, dict) else [])
    records = [item for item in records if isinstance(item, dict)]

    peer = next(
        (item for item in records if to_bool(item.get("authorized")) is True),
        records[0] if records else {},
    )
    authorized = to_bool(peer.get("authorized"))

    if not records:
        link_status = "disconnected"
    elif authorized is True:
        link_status = "connected"
    else:
        link_status = "unauthorized"

    signal_dbm = to_int(peer.get("signal"))
    # Optional aliases are retained for RouterOS builds that expose them.
    # On the current Wi-Fi 6 registration-table output these are normally absent.
    noise_floor_dbm = to_int(
        peer.get("noise-floor", peer.get("noise_floor", peer.get("nf")))
    )
    snr_db = to_int(
        peer.get("signal-to-noise", peer.get("signal_to_noise", peer.get("snr")))
    )
    if snr_db is None and signal_dbm is not None and noise_floor_dbm is not None:
        snr_db = signal_dbm - noise_floor_dbm

    tx_rate_raw = peer.get("tx-rate")
    rx_rate_raw = peer.get("rx-rate")

    return {
        "link_status": link_status,
        "interface": peer.get("interface"),
        "ssid": peer.get("ssid"),
        "peer_mac_address": peer.get("mac-address"),
        "authorized": authorized,
        "signal_dbm": signal_dbm,
        "noise_floor_dbm": noise_floor_dbm,
        "snr_db": snr_db,
        "snr_is_estimated": False if snr_db is not None else None,
        "noise_floor_source": "registration_table" if noise_floor_dbm is not None else None,
        "tx_rate_bps": parse_rate_bps(tx_rate_raw),
        "rx_rate_bps": parse_rate_bps(rx_rate_raw),
        "tx_rate_raw": tx_rate_raw,
        "rx_rate_raw": rx_rate_raw,
        "tx_throughput_bps": to_int(peer.get("tx-bits-per-second")),
        "rx_throughput_bps": to_int(peer.get("rx-bits-per-second")),
        "last_activity": peer.get("last-activity"),
        "uptime": peer.get("uptime"),
    }


async def fetch_json(
    client: httpx.AsyncClient,
    endpoint: str,
    fields: str | None = None,
) -> Any:
    params = {".proplist": fields} if fields else None
    response = await client.get(f"/rest/{endpoint}", params=params)
    response.raise_for_status()
    return response.json()


async def poll_system(client: httpx.AsyncClient) -> dict[str, Any]:
    data = await fetch_json(
        client,
        "system/resource",
        "board-name,version,uptime,cpu-load,free-memory,total-memory",
    )
    return normalize_system(data)


async def poll_wireless(
    client: httpx.AsyncClient,
    config: RouterConfig,
) -> dict[str, Any]:
    # Do not specify .proplist here: keep any extra fields a future RouterOS
    # version may add, including possible noise/SNR aliases.
    data = await fetch_json(client, "interface/wifi/registration-table")
    normalized = normalize_wireless(data)
    normalized["observed_at"] = utc_now_iso()
    return normalized


async def poll_wifi_monitor(
    client: httpx.AsyncClient,
    config: RouterConfig,
) -> dict[str, Any]:
    """Read the current radio channel at a slower cadence (not at 10 Hz)."""
    response = await client.post(
        "/rest/interface/wifi/monitor",
        json={"numbers": config.wifi_interface, "once": ""},
    )
    response.raise_for_status()
    data = response.json() if response.content else []
    if isinstance(data, list):
        record = next((item for item in data if isinstance(item, dict)), {})
    elif isinstance(data, dict):
        record = data
    else:
        record = {}

    return {
        "state": record.get("state"),
        "channel": record.get("channel"),
        "channel_mhz": parse_frequency_mhz(record.get("channel")),
        "ap_address": record.get("ap-address"),
        "tx_power_dbm": to_int(record.get("tx-power")),
        "observed_at": utc_now_iso(),
    }


def build_router_payload(
    config: RouterConfig,
    state: dict[str, Any],
) -> dict[str, Any]:
    system_ok = state["system_ok"]
    wireless_ok = state["wireless_ok"]
    if system_ok and wireless_ok:
        api_status = "online"
    elif system_ok or wireless_ok:
        api_status = "partial"
    else:
        api_status = "offline"

    wireless = dict(state["wireless"])
    monitor = state["radio_monitor"]
    wireless["current_channel_mhz"] = monitor.get("channel_mhz")
    return {
        "name": config.name,
        "ip": config.ip,
        "api_status": api_status,
        "last_updated": wireless.get("observed_at") or state["system_updated_at"],
        "system_updated_at": state["system_updated_at"],
        "system": state["system"],
        "radio_monitor": monitor,
        "wireless": wireless,
        "errors": {
            "system": state["system_error"],
            "wireless": state["wireless_error"],
            "radio_monitor": state["radio_monitor_error"],
        },
    }


async def run_mikrotik_collector() -> None:
    """Background task: quick wireless polling and slower system polling."""
    global radio_link_snapshot
    load_env_file()

    enabled = os.getenv("MIKROTIK_ENABLED", "true").strip().lower() in ("true", "1", "yes")
    if not enabled:
        logger.info("MikroTik collector is disabled.")
        return

    try:
        legacy_interval = os.getenv("MIKROTIK_POLL_INTERVAL_S", "1")
        radio_interval = max(0.1, float(os.getenv("MIKROTIK_RADIO_POLL_INTERVAL_S", legacy_interval)))
        system_interval = max(1.0, float(os.getenv("MIKROTIK_SYSTEM_POLL_INTERVAL_S", "5")))
        request_timeout = max(0.2, float(os.getenv("MIKROTIK_REQUEST_TIMEOUT_S", "1")))
    except ValueError:
        logger.exception("Invalid MikroTik polling configuration.")
        return

    configs = [
        make_router_config("MANTBOX", "mANTBox", "192.168.88.1"),
        make_router_config("NETMETAL", "NetMetal", "192.168.88.2"),
    ]
    configs = [config for config in configs if config is not None]
    if not configs:
        logger.error("No valid MikroTik router configurations found.")
        return

    clients: dict[str, httpx.AsyncClient] = {}
    router_locks: dict[str, asyncio.Lock] = {}
    states: dict[str, dict[str, Any]] = {}
    last_error_log: dict[str, float] = {}

    # Reset public runtime registries each time the collector starts.

    for config in configs:
        key = config.name.lower()
        client = httpx.AsyncClient(
            base_url=f"https://{config.ip}",
            auth=(config.username, config.password),
            verify=str(config.ca_certificate),
            timeout=httpx.Timeout(request_timeout, connect=min(request_timeout, 0.5)),
        )
        clients[key] = client
        router_locks[key] = asyncio.Lock()
        states[key] = {
            "system": {},
            "wireless": {
                "link_status": "unknown",
                "signal_dbm": None,
                "noise_floor_dbm": None,
                "snr_db": None,
                "observed_at": None,
            },
            "radio_monitor": {},
            "system_ok": False,
            "wireless_ok": False,
            "system_error": "No system sample received yet",
            "wireless_error": "No wireless sample received yet",
            "radio_monitor_error": "No radio monitor sample received yet",
            "system_updated_at": None,
        }

    async def update_system(config: RouterConfig) -> None:
        key = config.name.lower()
        state = states[key]
        try:
            state["system"] = await poll_system(clients[key])
            state["system_ok"] = True
            state["system_error"] = None
            state["system_updated_at"] = utc_now_iso()
        except Exception as exc:
            state["system"] = {}
            state["system_ok"] = False
            state["system_error"] = f"{type(exc).__name__}: {exc}"
            state["system_updated_at"] = None
            logger.debug("%s system poll failed: %s", config.name, exc)

    async def update_wireless(config: RouterConfig) -> None:
        key = config.name.lower()
        state = states[key]
        try:
            async with router_locks[key]:
                state["wireless"] = await poll_wireless(clients[key], config)
            state["wireless_ok"] = True
            state["wireless_error"] = None
        except Exception as exc:
            state["wireless"] = {
                "link_status": "unknown",
                "interface": config.wifi_interface,
                "peer_mac_address": None,
                "authorized": None,
                "signal_dbm": None,
                "noise_floor_dbm": None,
                "snr_db": None,
                "tx_rate_bps": None,
                "rx_rate_bps": None,
                "tx_throughput_bps": None,
                "rx_throughput_bps": None,
                "observed_at": None,
            }
            state["wireless_ok"] = False
            state["wireless_error"] = f"{type(exc).__name__}: {exc}"
            now = asyncio.get_running_loop().time()
            previous_log = last_error_log.get(key, 0.0)
            if now - previous_log >= 5.0:
                logger.warning("%s wireless poll failed: %s", config.name, exc)
                last_error_log[key] = now

    async def update_radio_monitor(config: RouterConfig) -> None:
        key = config.name.lower()
        state = states[key]
        try:
            async with router_locks[key]:
                state["radio_monitor"] = await poll_wifi_monitor(clients[key], config)
            state["radio_monitor_error"] = None
        except Exception as exc:
            # Keep the last successful channel for diagnostics, but note the
            # failed refresh explicitly. Do not synthesize a new channel.
            state["radio_monitor_error"] = f"{type(exc).__name__}: {exc}"
            logger.debug("%s Wi-Fi monitor poll failed: %s", config.name, exc)

    logger.info(
        "MikroTik collector started for %s; radio target=%.0f ms; system/monitor interval=%.1f s",
        ", ".join(config.name for config in configs),
        radio_interval * 1000,
        system_interval,
    )

    loop = asyncio.get_running_loop()
    next_system_poll = 0.0
    last_wireless_poll_started: float | None = None

    try:
        while True:
            cycle_started = loop.time()
            if cycle_started >= next_system_poll:
                await asyncio.gather(
                    *(update_system(config) for config in configs),
                    *(update_radio_monitor(config) for config in configs),
                )
                next_system_poll = loop.time() + system_interval

            wireless_poll_started = loop.time()
            actual_interval_ms = (
                None if last_wireless_poll_started is None
                else (wireless_poll_started - last_wireless_poll_started) * 1000.0
            )
            last_wireless_poll_started = wireless_poll_started

            await asyncio.gather(*(update_wireless(config) for config in configs))
            wireless_poll_duration_ms = (loop.time() - wireless_poll_started) * 1000.0

            routers = {
                config.name.lower(): build_router_payload(config, states[config.name.lower()])
                for config in configs
            }
            radio_link_snapshot = {
                "updated_at": utc_now_iso(),
                "poll_interval_s": radio_interval,
                "sample_interval_ms": radio_interval * 1000.0,
                "system_poll_interval_s": system_interval,
                "poll_duration_ms": round(wireless_poll_duration_ms, 1),
                "actual_interval_ms": round(actual_interval_ms, 1) if actual_interval_ms is not None else None,
                "routers": routers,
            }

            elapsed = loop.time() - cycle_started
            await asyncio.sleep(max(0.0, radio_interval - elapsed))

    finally:
        for client in clients.values():
            await client.aclose()
        radio_link_snapshot = None
        logger.info("MikroTik collector stopped.")
