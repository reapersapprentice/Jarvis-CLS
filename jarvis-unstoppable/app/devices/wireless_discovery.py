"""Wireless device auto-discovery via mDNS/Zeroconf and network scanning.

Discovers JARVIS-compatible devices on the local network and auto-registers
them with the device bridge.  Supports:
  - mDNS service discovery (zeroconf) for _jarvis._tcp, _http._tcp
  - Subnet ping sweep for devices responding on known ports
  - ESP32/RPi devices advertising JARVIS REST API
  - IP cameras (ONVIF, MJPEG) on common ports

Discovery runs as a daemon thread, checking for new devices every 60 seconds.
"""
import json
import logging
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from app.devices.adapters.wireless import WirelessAdapter
from app.devices.bridge import get_device, list_devices, register_device
from app.event_bus import emit_device_event

logger = logging.getLogger(__name__)

# JARVIS device service type for mDNS
JARVIS_SERVICE = "_jarvis._tcp.local."

# Common ports to probe for JARVIS-compatible REST API
PROBE_PORTS = [80, 8080, 5000, 3000, 8765]

# JARVIS API signature endpoint
PROBE_PATH = "/status"

_running = False
_thread: threading.Thread | None = None
_known_addresses: set[str] = set()


def _probe_device(address: str, port: int, timeout: float = 2.0) -> dict[str, Any] | None:
    """Probe a host:port for a JARVIS-compatible REST API."""
    url = f"http://{address}:{port}{PROBE_PATH}"
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
            # Valid JARVIS device must return at least device_id
            if isinstance(data, dict) and ("device_id" in data or "name" in data):
                return {
                    "address": address,
                    "port": port,
                    "device_id": data.get("device_id", f"wireless-{address}"),
                    "device_type": data.get("device_type", "wireless"),
                    "name": data.get("name", address),
                    "capabilities": data.get("capabilities", []),
                    "firmware": data.get("firmware", "unknown"),
                }
    except Exception:
        pass
    return None


def _get_local_subnet() -> str | None:
    """Get the local subnet prefix (e.g., '192.168.1.')."""
    try:
        # Connect to a public DNS to determine local IP
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.settimeout(1)
            s.connect(("8.8.8.8", 53))
            local_ip = s.getsockname()[0]
        finally:
            s.close()
        parts = local_ip.split(".")
        if len(parts) == 4:
            return f"{parts[0]}.{parts[1]}.{parts[2]}."
    except Exception:
        pass
    return None


def discover_zeroconf() -> list[dict[str, Any]]:
    """Discover devices via mDNS/Zeroconf (if zeroconf package available)."""
    devices = []
    try:
        from zeroconf import ServiceBrowser, Zeroconf

        zc = Zeroconf()
        found: list[dict] = []

        class Listener:
            def add_service(self, zc_instance, service_type, name):
                info = zc_instance.get_service_info(service_type, name)
                if info and info.addresses:
                    addr = socket.inet_ntoa(info.addresses[0])
                    found.append({
                        "address": addr,
                        "port": info.port,
                        "name": info.name,
                        "service_type": service_type,
                    })

            def remove_service(self, *args):
                pass

            def update_service(self, *args):
                pass

        listener = Listener()
        # Browse for JARVIS services and generic HTTP services
        for svc in [JARVIS_SERVICE, "_http._tcp.local."]:
            try:
                ServiceBrowser(zc, svc, listener)
            except Exception:
                pass

        time.sleep(3)  # Wait for responses
        zc.close()

        for f in found:
            result = _probe_device(f["address"], f["port"])
            if result:
                devices.append(result)

    except ImportError:
        logger.debug("zeroconf package not installed — mDNS discovery unavailable")
    except Exception as exc:
        logger.debug("Zeroconf discovery error: %s", exc)

    return devices


def discover_network_sweep(subnet: str | None = None) -> list[dict[str, Any]]:
    """Sweep local subnet for JARVIS-compatible devices on common ports."""
    if subnet is None:
        subnet = _get_local_subnet()
    if not subnet:
        return []

    devices = []
    # Check ARP table for known hosts first (faster than full sweep)
    try:
        result = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=5)
        for line in result.stdout.splitlines():
            if "(" in line and ")" in line:
                parts = line.split()
                if len(parts) >= 2:
                    ip = parts[1].strip("()")
                    if ip.startswith(subnet):
                        for port in PROBE_PORTS:
                            probe = _probe_device(ip, port, timeout=1.5)
                            if probe:
                                devices.append(probe)
                                break  # One hit per IP
    except Exception as exc:
        logger.debug("ARP sweep failed: %s", exc)

    return devices


def discover_all_wireless() -> list[dict[str, Any]]:
    """Run all wireless discovery methods and return unique results."""
    all_devices = []
    seen_ids = set()

    # Method 1: mDNS/Zeroconf
    for dev in discover_zeroconf():
        if dev["device_id"] not in seen_ids:
            all_devices.append(dev)
            seen_ids.add(dev["device_id"])

    # Method 2: Network sweep
    for dev in discover_network_sweep():
        if dev["device_id"] not in seen_ids:
            all_devices.append(dev)
            seen_ids.add(dev["device_id"])

    return all_devices


def auto_register_discovered(devices: list[dict[str, Any]]) -> list[str]:
    """Register newly discovered devices with the bridge.

    Returns list of newly registered device IDs.
    """
    registered = []
    existing = {d["device_id"] for d in list_devices()}

    for dev in devices:
        dev_id = dev["device_id"]
        if dev_id in existing:
            continue
        if dev["address"] in _known_addresses:
            continue

        adapter = WirelessAdapter(
            device_id=dev_id,
            address=dev["address"],
            port=dev.get("port", 80),
            device_type=dev.get("device_type", "wireless"),
        )
        register_device(adapter)
        _known_addresses.add(dev["address"])
        registered.append(dev_id)
        emit_device_event(dev_id, "discovered")
        logger.info("Auto-registered wireless device: %s at %s:%d",
                     dev_id, dev["address"], dev.get("port", 80))

    return registered


def connect_all_wireless() -> list[str]:
    """Discover and connect all wireless devices. Called on user instruction
    or when safety monitor triggers auto-arm.

    Returns list of connected device IDs.
    """
    devices = discover_all_wireless()
    auto_register_discovered(devices)  # side effect: registers discovered devices

    connected = []
    for dev in list_devices():
        dev_id = dev["device_id"]
        adapter = get_device(dev_id)
        if adapter is None:
            continue
        status = adapter.get_status()
        if status.get("connected", False):
            connected.append(dev_id)
            continue
        if adapter.connect():
            connected.append(dev_id)
            emit_device_event(dev_id, "connected")

    return connected


# ── Background discovery loop ───────────────────────────────────

def _discovery_loop() -> None:
    """Periodic device discovery (every 60 seconds)."""
    global _running
    while _running:
        try:
            devices = discover_all_wireless()
            if devices:
                newly_registered = auto_register_discovered(devices)
                if newly_registered:
                    logger.info("Discovered %d new wireless device(s)", len(newly_registered))
        except Exception as exc:
            logger.debug("Discovery loop error: %s", exc)
        time.sleep(60)


def start_wireless_discovery() -> None:
    """Start background wireless discovery daemon."""
    global _running, _thread
    if _running:
        return
    _running = True
    _thread = threading.Thread(target=_discovery_loop, daemon=True, name="wireless-discovery")
    _thread.start()
    logger.info("Wireless device discovery started")


def stop_wireless_discovery() -> None:
    """Stop wireless discovery."""
    global _running
    _running = False
