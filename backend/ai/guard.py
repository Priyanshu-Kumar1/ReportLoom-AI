"""Resource guard: never let AI work fill RAM or disk."""
import os
import shutil

import psutil

from . import config


class ResourceLimit(Exception):
    """Raised when the machine is too low on RAM or disk to start AI work."""


def snapshot() -> dict:
    vm = psutil.virtual_memory()
    os.makedirs(config.CACHE_DIR, exist_ok=True)
    du = shutil.disk_usage(config.CACHE_DIR)
    return {
        "ram_free_mb": int(vm.available / 1024 / 1024),
        "ram_percent": vm.percent,
        "disk_free_gb": round(du.free / 1024**3, 1),
    }


def check() -> dict:
    s = snapshot()
    if s["ram_free_mb"] < config.MIN_FREE_RAM_MB:
        raise ResourceLimit(
            f"Only {s['ram_free_mb']} MB RAM free (need {config.MIN_FREE_RAM_MB} MB). Close some apps and retry."
        )
    if s["disk_free_gb"] < config.MIN_FREE_DISK_GB:
        raise ResourceLimit(
            f"Only {s['disk_free_gb']} GB disk free (need {config.MIN_FREE_DISK_GB} GB)."
        )
    return s
