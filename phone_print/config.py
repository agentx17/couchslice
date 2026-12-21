"""Service settings, read from a TOML file."""

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .netinfo import vpn_subnet

# How the phone reaches this PC away from home, as chosen in the window: the four
# guided ways, direct access through the router, or not chosen ("").
AWAY_METHODS = ("", "tailscale", "zerotier", "netbird", "router_wireguard", "direct")


@dataclass(frozen=True)
class Config:
    studio_dir: Path
    data_dir: Path
    machine: str
    printer_name: str
    host: str = "127.0.0.1"
    port: int = 8790
    allow_send: bool = False
    tested_version: str = "02.09.02.65"
    max_files_mb: int = 5000  # uploads kept in data_dir/files
    min_free_mb: int = 2000  # free disk below which uploads are refused
    ams_max_age_min: int = 60  # a slice older than its AMS read by this is not sent
    # Uploads and slices older than this are removed (0: never). A slice whose
    # send outcome is unknown is always kept; send records are always kept.
    keep_days: float = 7
    remote: bool = False  # also reachable from the internet, through the router
    remote_port: int = 8790
    remote_host: str = ""  # an own host name, instead of the home's public address
    away_method: str = ""  # one of AWAY_METHODS
    # Subnets the owner added in the window (a VPN on the router); empty unless added.
    extra_vpn_subnets: tuple[str, ...] = ()

    @property
    def listen_host(self) -> str:
        """With direct access on, every adapter, whatever the network choice."""
        return "0.0.0.0" if self.remote else self.host


def load_config(path: Path) -> Config:
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    # A quoted "false" is truthy and would switch sending on.
    if not isinstance(raw.get("allow_send", False), bool):
        raise ValueError("allow_send must be true or false, without quotes")
    raw.pop("token", None)  # the single shared token of earlier versions
    if not isinstance(raw.get("remote", False), bool):
        raise ValueError("remote must be true or false, without quotes")
    port = raw.get("remote_port", 8790)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("remote_port must be a port number, without quotes")
    if not isinstance(raw.get("remote_host", ""), str):
        raise ValueError("remote_host must be text in quotes")
    if raw.get("away_method", "") not in AWAY_METHODS:
        raise ValueError("away_method must be one of: "
                         + ", ".join(f'"{m}"' for m in AWAY_METHODS))
    subnets = raw.get("extra_vpn_subnets", [])
    if not isinstance(subnets, list) or not all(isinstance(s, str) for s in subnets):
        raise ValueError('extra_vpn_subnets must be a list such as ["10.6.0.0/24"]')
    raw["extra_vpn_subnets"] = tuple(dict.fromkeys(vpn_subnet(s) for s in subnets))
    if "studio_dir" in raw:
        raw["studio_dir"] = Path(raw["studio_dir"])
    if "data_dir" in raw:
        # Relative to the config file, wherever the service is started from.
        raw["data_dir"] = Path(path).resolve().parent / raw["data_dir"]
    return Config(**raw)


def replace_line(path: Path, key: str, value: str, check: Callable[[Config], bool]) -> None:
    """Set ``key = value`` in config.toml, changing only that line (added if missing)."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    pattern = re.compile(rf"^[ \t]*{key}[ \t]*=.*$", re.M)
    line = f"{key} = {value}"
    if pattern.search(text):
        new = pattern.sub(lambda m: line, text, count=1)
    else:
        new = text + ("" if text.endswith("\n") or not text else "\n") + line + "\n"
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(new, encoding="utf-8")
    try:
        if not check(load_config(tmp)):
            raise ValueError(f"{key} was not changed")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()
