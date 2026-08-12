"""Device discovery: network, serial, BLE scanning."""
import logging
import subprocess
from typing import Any

logger = logging.getLogger(__name__)


def discover_network_devices() -> list[dict[str, Any]]:
    """Discover devices on the local network via ARP table."""
    devices = []
    try:
        result = subprocess.run(["arp", "-a"], capture_output=True, text=True, timeout=5)
        for line in result.stdout.splitlines():
            if "(" in line and ")" in line:
                parts = line.split()
                if len(parts) >= 4:
                    name = parts[0]
                    ip = parts[1].strip("()")
                    mac = parts[3] if len(parts) > 3 else "unknown"
                    devices.append({
                        "type": "network",
                        "name": name,
                        "address": ip,
                        "mac": mac,
                    })
    except Exception as e:
        logger.debug("Network discovery failed: %s", e)
    return devices


def discover_serial_ports() -> list[dict[str, Any]]:
    """List available serial ports."""
    ports = []
    try:
        import serial.tools.list_ports
        for port in serial.tools.list_ports.comports():
            ports.append({
                "type": "serial",
                "name": port.description,
                "address": port.device,
                "hwid": port.hwid,
            })
    except ImportError:
        logger.debug("pyserial not installed; serial discovery unavailable")
    except Exception as e:
        logger.debug("Serial discovery failed: %s", e)
    return ports


def discover_all() -> list[dict[str, Any]]:
    """Run all discovery methods."""
    devices = []
    devices.extend(discover_network_devices())
    devices.extend(discover_serial_ports())
    return devices
