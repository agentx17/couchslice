"""The HTTP API the phone app talks to.

Every route needs ``Authorization: Bearer <token>`` with a paired phone's own
token, except ``POST /pair``, which works only while pairing is open and only
from home or Tailscale. A request without a valid token is refused before its
body is read. The helper is served over HTTPS only. Uploads are untrusted:
their size is bounded, they are stored under generated ids, and the uploaded
name is only ever shown, never used as a path.

One job at a time: slicing, reading the AMS slots and sending share one lock,
and a second job while one runs gets 409. A send's outcome is stored on disk
by its ``request_id``, written as ``unknown`` before the send starts, so a
repeated request (also after a restart) never sends again.
"""

import asyncio
import gzip
import hashlib
import json
import logging
import math
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path, PurePosixPath
from typing import Annotated, Callable

import trimesh
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field
from python_multipart.multipart import MultipartParser, parse_options_header

from . import model as _model
from . import netinfo, safety, sender
from .ams import Slot, slots_from
from .catalog import Setting, load_catalog
from .config import Config
from .model import Transform, UnsupportedFile, inspect, preview_stl
from .profiles import UnknownPreset, flatten, list_presets
from .security import (Accounts, Pairing, Refusals, accounts_path, fits_sign_in,
                       in_extra_subnet, pair_source_allowed)
from .slicer import SliceError, SliceRequest, project_process_settings, slice_model
from .studio import Studio, StudioError

log = logging.getLogger(__name__)

# Sent in /health so the app can tell what this helper can do (an older one sends
# none): a picked filament profile at slice, travel in the layers, kinds of addresses.
FEATURES = ("filament_pick", "travel", "kinds")
MAX_UPLOAD_BYTES = 300 * 1024 * 1024
MAX_BODY_BYTES = 64 * 1024  # every route but POST /files
MAX_PAIR_BYTES = 4 * 1024
_PAIR_BODY_S = 10
_PAIR_FIELDS = ("code", "username", "password", "device")  # the body cap bounds them
# What a proxy adds for the client it passes on: such a request is not local.
_PROXY_HEADERS = (b"forwarded", b"x-forwarded-for", b"x-real-ip", b"cf-connecting-ip",
                  b"tailscale-funnel-request")
_REFUSAL_LOG_S = 60
_WRONG = "Wrong code, username or password"
MAX_SCALE = 10.0
MAX_ROTATION = 360.0
_MULTIPART_SLACK = 1024 * 1024  # headers and boundaries around the file
_ID = re.compile(r"[0-9a-f]{16}")
_KINDS = ("stl", "3mf")
_PRESET_KINDS = ("machine", "process", "filament")
_PROBE_PROCESS = "0.20mm Standard"
_PROBE_FILAMENT = "Generic PLA"
_UNKNOWN_BEFORE = ("The helper stopped while sending; "
                   + sender.CHECK_HANDY)


class SendConflict(Exception):
    """409 for a send that may be running or done: a print may have started.

    ``send_status`` in the body tells the app so: in_progress, sent or unknown.
    """

    def __init__(self, message: str, send_status: str):
        super().__init__(message)
        self.message, self.send_status = message, send_status


class SliceBody(BaseModel):
    file_id: str
    plate: int = 1
    slot: str
    process: str
    filament: str | None = None  # a system filament profile; unset = the slot's own
    overrides: dict[str, str] = Field(default_factory=dict)
    transform: "TransformBody" = Field(default_factory=lambda: TransformBody())


_Angle = Annotated[float, Field(ge=-MAX_ROTATION, le=MAX_ROTATION, allow_inf_nan=False)]


class TransformBody(BaseModel):
    scale: float = Field(1.0, gt=0, le=MAX_SCALE, allow_inf_nan=False)
    rotate_deg: tuple[_Angle, _Angle, _Angle] = (0, 0, 0)
    copies: int = 1
    auto_orient: bool = False


SliceBody.model_rebuild()


class SendBody(BaseModel):
    request_id: str = Field(pattern=r"^[A-Za-z0-9_-]{4,64}$")
    bed_clear: bool
    bed_leveling: bool = True
    flow_calibration: bool = True
    timelapse: bool = False
    accept_warnings: bool = False  # "I have read the warnings"


class Refused(Exception):
    """422 with what is wrong, setting by setting."""

    def __init__(self, detail, notices: list[dict]):
        super().__init__(str(detail))
        self.detail, self.notices = detail, notices


def _new_id() -> str:
    return secrets.token_hex(8)


def _check_id(value: str) -> str:
    if not _ID.fullmatch(value):
        raise HTTPException(404, "Not found")
    return value


def _write_json(path: Path, data) -> None:
    """Write whole or not at all."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def _read_json_or_none(path: Path):
    try:
        return _read_json(path)
    except (OSError, ValueError):
        return None


def _id_folders(parent: Path) -> list[Path]:
    if not parent.is_dir():
        return []
    return [p for p in parent.iterdir() if p.is_dir() and _ID.fullmatch(p.name)]


def _newest_mtime(folder: Path) -> float:
    times = [folder.stat().st_mtime]
    for f in folder.rglob("*"):
        try:
            times.append(f.stat().st_mtime)
        except OSError:
            pass
    return max(times)


def _file_reply(record: dict) -> dict:
    reply = {k: record[k] for k in ("file_id", "name", "kind", "size", "plates")}
    reply["settings"] = record.get("settings")
    return reply


def _shown_name(filename: str) -> str:
    """The uploaded name, for display only."""
    name = PurePosixPath(filename.replace("\\", "/")).name
    return "".join(c for c in name if c.isprintable())[:200]


class _Upload:
    """Streams one multipart file field to disk, counting its bytes."""

    def __init__(self, boundary: bytes, dest: Path, limit: int):
        self.dest, self.limit = dest, limit
        self.filename: str | None = None
        self.size = 0
        self.too_big = False
        self._out = None
        self._headers: dict[bytes, bytes] = {}
        self._field = self._value = b""
        self.parser = MultipartParser(boundary, {
            "on_part_begin": self._begin,
            "on_header_field": lambda d, s, e: self._add("_field", d[s:e]),
            "on_header_value": lambda d, s, e: self._add("_value", d[s:e]),
            "on_header_end": self._header_end,
            "on_headers_finished": self._headers_done,
            "on_part_data": self._data,
            "on_part_end": self._end,
        })

    def _add(self, attr: str, data: bytes) -> None:
        setattr(self, attr, getattr(self, attr) + data)

    def _begin(self) -> None:
        self._headers = {}

    def _header_end(self) -> None:
        self._headers[self._field.lower()] = self._value
        self._field = self._value = b""

    def _headers_done(self) -> None:
        _, params = parse_options_header(self._headers.get(b"content-disposition", b""))
        if params.get(b"name") == b"file" and b"filename" in params and self.filename is None:
            self.filename = params[b"filename"].decode("utf-8", "replace")
            if self.filename.lower().endswith(".stl"):
                self.limit = min(self.limit, _model.MAX_STL_BYTES)
            self.dest.parent.mkdir(parents=True, exist_ok=True)
            self._out = open(self.dest, "wb")

    def _data(self, data: bytes, start: int, end: int) -> None:
        if self._out is None or self.too_big:
            return
        self.size += end - start
        if self.size > self.limit:
            self.too_big = True
            return
        self._out.write(data[start:end])

    def _end(self) -> None:
        self.close()

    def close(self) -> None:
        if self._out is not None:
            self._out.close()
            self._out = None


class _App:
    def __init__(self, cfg: Config, studio: Studio, run: Callable, sleep: Callable):
        self.cfg, self.studio, self.run, self.sleep = cfg, studio, run, sleep
        self.data = Path(cfg.data_dir).resolve()
        self.files_dir = self.data / "files"
        self.slices_dir = self.data / "slices"
        self.sends_dir = self.data / "sends"
        self.ams_dir = self.data / "ams"
        self.profiles = Path(cfg.studio_dir) / "resources" / "profiles" / "BBL"
        self.job = threading.Lock()
        self.sending: str | None = None
        self.ams: dict[str, Slot] = {}
        self.ams_read_at: float | None = None
        self._catalog: list[Setting] | None = None
        self._presets: dict[str, list[str]] = {}
        self._allowed: frozenset[str] | None = None

    # -- shared

    @contextmanager
    def one_job(self):
        if not self.job.acquire(blocking=False):
            raise HTTPException(409, "PC is busy with another job; try again shortly")
        try:
            yield
        finally:
            self.job.release()

    def catalog(self) -> list[Setting]:
        if self._catalog is None:
            try:
                self._catalog = load_catalog(self.data)
            except FileNotFoundError:
                raise HTTPException(503, "The settings list (catalog.json) is missing; "
                                         "on the PC, open Phone Print and press "
                                         "\"Rebuild settings list\"") from None
        return self._catalog

    def allowed(self) -> frozenset[str]:
        """The settings the phone may change."""
        if self._allowed is None:
            self._allowed = safety.allowed_keys(self.profiles, self.catalog())
        return self._allowed

    def presets(self, kind: str) -> list[str]:
        if kind not in self._presets:
            self._presets[kind] = list_presets(self.profiles, kind, self.cfg.machine)
        return self._presets[kind]

    def own_settings(self, project: dict | None) -> dict | None:
        """A file's own settings that win over the process preset, for the phone to show.

        None when they cannot be told (no settings list, or unreadable profiles).
        """
        if not project:
            return {}
        try:
            found = project_process_settings(self.profiles, project, self.catalog())
        except Exception as error:  # the upload itself is fine
            log.warning("a file's own settings cannot be told (%s)", type(error).__name__)
            return None
        return {k: [str(x) for x in v] if isinstance(v, list) else str(v)
                for k, v in found.items()}

    def file_record(self, file_id: str) -> dict:
        record = _read_json(self.files_dir / _check_id(file_id) / "file.json")
        if record is None:
            raise HTTPException(404, "No such file")
        return record

    def slice_record(self, slice_id: str) -> dict:
        record = _read_json(self.slices_dir / _check_id(slice_id) / "slice.json")
        if record is None:
            raise HTTPException(404, "No such slice")
        return record

    def check_space(self) -> None:
        used = sum(f.stat().st_size for f in self.files_dir.rglob("*") if f.is_file()) \
            if self.files_dir.exists() else 0
        if used >= self.cfg.max_files_mb * 1024 * 1024:
            raise HTTPException(507, "The helper's file store is full; remove old files "
                                     f"from {self.files_dir.name}/ on the PC")
        self.check_free_disk()

    def check_free_disk(self) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.data).free < self.cfg.min_free_mb * 1024 * 1024:
            raise HTTPException(507, "The PC's disk is nearly full")

    # -- cleanup

    def cleanup_if_idle(self) -> None:
        """Clean up unless a job runs (it may be using what would be removed)."""
        if self.job.acquire(blocking=False):
            try:
                self.cleanup()
            finally:
                self.job.release()

    def cleanup(self) -> None:
        """Remove uploads and slices older than keep_days. Call with the job lock held.

        A slice whose send outcome is unknown (or still being sent) is kept, as
        are all send records: they keep a repeated request from sending again.
        """
        if not self.cfg.keep_days or self.cfg.keep_days <= 0:
            return
        cutoff = time.time() - self.cfg.keep_days * 24 * 3600
        for folder in _id_folders(self.files_dir):
            record = _read_json_or_none(folder / "file.json")
            created = record.get("created") if isinstance(record, dict) else None
            if not isinstance(created, (int, float)):
                created = _newest_mtime(folder)
            if created < cutoff:
                shutil.rmtree(folder, ignore_errors=True)
        for folder in _id_folders(self.slices_dir):
            record = _read_json_or_none(folder / "slice.json")
            if not isinstance(record, dict):
                if (folder / "slice.json").exists():
                    continue  # unreadable: its send state is not known
                created = _newest_mtime(folder)
            else:
                send = record.get("send") or {}
                if send.get("status") not in (None, "sent", "not_sent"):
                    continue  # unknown or in progress: may have printed
                created = record.get("created")
                if not isinstance(created, (int, float)):
                    continue
            if created < cutoff:
                shutil.rmtree(folder, ignore_errors=True)

    # -- AMS

    def _probe(self) -> Path:
        """A small sliced cube: Studio shows the AMS slots only for an open, sliced file."""
        folder = self.ams_dir / "probe"
        done = folder / "probe.gcode.3mf"
        if done.exists():
            return done
        folder.mkdir(parents=True, exist_ok=True)
        stl = folder / "probe.stl"
        trimesh.creation.box((10, 10, 10)).export(stl)

        def pick(kind: str, prefer: str) -> str:
            names = self.presets(kind)
            if not names:
                raise HTTPException(503, f"No {kind} presets for {self.cfg.machine}")
            return next((n for n in names if n.startswith(prefer)), names[0])

        req = SliceRequest(file=stl, plate=1, process=pick("process", _PROBE_PROCESS),
                           filament=pick("filament", _PROBE_FILAMENT))
        try:
            # A project: Studio's AMS sync works on the open project's filaments.
            result = slice_model(self.cfg, req, folder / "work", self.catalog(), run=self.run,
                                 sliced_only=False)
        except SliceError as error:
            raise HTTPException(503, f"Could not prepare the AMS check: {error.message}")
        os.replace(result.gcode_3mf, done)
        return done

    def read_ams(self) -> list[dict]:
        busy = self.studio.busy_reason()
        if busy:
            raise StudioError(busy if busy.startswith("PC is busy") else f"PC is busy: {busy}")
        probe = self._probe()
        # Each read opens a new file: Studio syncs the AMS once per opened file,
        # and the helper owns an open project by its file name.
        copy = self.ams_dir / f"a{_new_id()}.gcode.3mf"
        shutil.copyfile(probe, copy)
        window = None
        try:
            self.studio.open_file(copy)
            synced = self.studio.sync_ams()
            # Only to look at the slots: Studio may slice the probe itself.
            window = self.studio.open_send_window(allow_slice=True)
            name = self._printer_name(window)
            if name != self.cfg.printer_name:
                raise StudioError(f"Bambu Studio shows printer {name!r}, "
                                  f"not {self.cfg.printer_name!r}. If the name was typed "
                                  "wrong, fix it on the PC with \"Change printer name\" "
                                  "in the Phone Print window")
            slots = slots_from(window.slot_list_picture(), synced)
        finally:
            if window is not None:
                try:
                    window.close()
                except Exception as error:
                    log.warning("AMS check: the send window did not close (%s)",
                                type(error).__name__)
            for old in self.ams_dir.glob("a*.gcode.3mf"):
                if old != copy:
                    try:
                        old.unlink()
                    except OSError:
                        pass
        self.ams = {s.id: s for s in slots}
        self.ams_read_at = time.time()
        return [asdict(s) for s in slots]

    def _printer_name(self, window) -> str:
        tries = max(1, sender.PRINTER_TRIES)
        for attempt in range(tries):
            try:
                return window.printer_name()
            except StudioError:
                if attempt + 1 >= tries:
                    raise
                self.sleep(sender.PRINTER_WAIT_S)
        raise AssertionError("unreachable")

    def check_ams_age(self, read_at: float | None) -> None:
        """Types come only from the AMS read; a spool may have changed since."""
        limit = self.cfg.ams_max_age_min * 60
        if read_at is None or time.time() - read_at > limit:
            raise HTTPException(409, f"The AMS slots were read more than "
                                     f"{self.cfg.ams_max_age_min} minutes ago and a spool may "
                                     "have changed: check the filament slot again, then "
                                     "slice again")

    # -- slicing

    def make_slice(self, body: SliceBody) -> dict:
        file = self.file_record(body.file_id)
        with self.one_job():
            if not self.ams:
                raise HTTPException(409, "Read the AMS slots first: check the filament slot, then slice")
            slot = self.ams.get(body.slot)
            if slot is None:
                raise HTTPException(422, f"No slot {body.slot!r}; slots are "
                                         + ", ".join(self.ams))
            picked = body.filament is not None
            # A picked profile is for a spool the printer did not name: the slot
            # needs only its colour. Without one the slot's own preset slices.
            if slot.color is None or (slot.filament is None and not picked):
                raise HTTPException(422, f"The filament in slot {slot.id} is not known; "
                                         "check it in Bambu Studio and read the AMS again")
            system_slot = slot.filament in self.presets("filament")
            if not system_slot and not picked:
                raise HTTPException(422, f"Slot {slot.id} is set to '{slot.filament}', which "
                                         f"is not one of Bambu's system filament presets for "
                                         f"{self.cfg.machine}; the helper slices only with "
                                         "those. Set the slot to a system preset in Bambu "
                                         "Studio or Bambu Handy and read the AMS again")
            catalog = self.catalog()
            self.check_ams_age(self.ams_read_at)
            self.cleanup()
            self.check_free_disk()
            if body.process not in self.presets("process"):
                raise HTTPException(422, f"No process preset {body.process!r} for "
                                         f"{self.cfg.machine}")
            if picked and body.filament not in self.presets("filament"):
                raise HTTPException(422, f"'{body.filament}' is not one of Bambu's filament "
                                         "settings for this printer")
            profile = body.filament if picked else slot.filament
            # Told now, from the profiles this slice used: the send checks them
            # without looking the presets up again. A slot that is not a
            # system preset has no known material (None).
            profile_type = self._type_of(profile)
            slot_type = self._type_of(slot.filament) if system_slot else None
            slice_id = _new_id()
            folder = self.slices_dir / slice_id
            t = body.transform
            req = SliceRequest(
                file=self.files_dir / file["file_id"] / file["stored"],
                plate=body.plate, process=body.process, filament=profile,
                overrides=dict(body.overrides),
                transform=Transform(scale=t.scale, rotate_deg=tuple(t.rotate_deg),
                                    copies=t.copies, auto_orient=t.auto_orient))
            try:
                result = slice_model(self.cfg, req, folder / "work", catalog, run=self.run)
            except SliceError as error:
                shutil.rmtree(folder, ignore_errors=True)
                if error.notices:
                    raise Refused([n["message"] for n in error.notices
                                   if n["level"] == "block"], error.notices) from None
                raise HTTPException(422, error.message) from None
            except BaseException:
                shutil.rmtree(folder, ignore_errors=True)
                raise
            # A name of its own: the Studio driver tells its open project by it.
            gcode = folder / f"p{slice_id}.gcode.3mf"
            os.replace(result.gcode_3mf, gcode)
            record = {
                "slice_id": slice_id, "file_id": file["file_id"], "file_name": file["name"],
                "plate": body.plate, "slot": slot.id, "color": slot.color,
                "filament": slot.filament, "profile": profile, "profile_picked": picked,
                "profile_type": profile_type, "slot_type": slot_type,
                "process": body.process,
                "overrides": dict(body.overrides), "transform": t.model_dump(),
                "seconds": result.seconds, "grams": result.grams,
                "warnings": list(result.warnings), "created": time.time(),
                "notices": result.notices, "checked": result.checked,
                "sha256": result.sha256,
                "ams_read_at": self.ams_read_at,
                "gcode": gcode.name,
                "thumbnail": result.thumbnail.relative_to(folder).as_posix(),
                "send": None,
            }
            _write_json(folder / "slice.json", record)
        log.info("sliced file %s plate %s into %s", file["file_id"], body.plate, slice_id)
        return record

    # -- sending

    def current_filament(self, record: dict) -> str | None:
        """The slot's filament by the latest AMS read, if newer than the slice's (else None).

        A read is current only for the helper's run that made it; None means
        not known, which sends on colour alone.
        """
        read_at, sliced_at = self.ams_read_at, record.get("ams_read_at")
        if read_at is None or sliced_at is None or read_at <= sliced_at:
            return None
        slot = self.ams.get(record["slot"])
        return slot.filament if slot else None

    def _type_of(self, preset: str | None) -> str | None:
        """A filament preset's material (PLA, PETG...), None when it cannot be told."""
        if not preset:
            return None
        try:
            kind = flatten(self.profiles, "filament", preset).get("filament_type")
        except (UnknownPreset, OSError, ValueError):  # missing, unreadable or bad JSON
            return None
        if isinstance(kind, list):
            kind = kind[0] if kind else None
        if kind is None:
            return None
        return str(kind).strip() or None

    def _send_path(self, request_id: str) -> Path:
        return self.sends_dir / (hashlib.sha256(request_id.encode()).hexdigest()[:32] + ".json")

    def _stored(self, path: Path, slice_id: str) -> dict | None:
        stored = _read_json(path)
        if stored is None:
            return None
        if stored["slice_id"] != slice_id:
            raise HTTPException(409, "This request_id was used for another slice")
        return stored["outcome"]

    def send(self, slice_id: str, body: SendBody) -> dict:
        _check_id(slice_id)
        if not body.bed_clear:
            raise HTTPException(422, "Confirm that the print bed is clear")
        path = self._send_path(body.request_id)
        # Before the stored record, which reads "unknown" while the send runs.
        if self.sending == body.request_id:
            raise SendConflict("This send is still in progress; ask again shortly",
                               "in_progress")
        # Before the slice: a cleaned-up slice's send record still answers.
        if (done := self._stored(path, slice_id)) is not None:
            return done
        self.slice_record(slice_id)
        with self.one_job():
            if (done := self._stored(path, slice_id)) is not None:
                return done
            record = self.slice_record(slice_id)
            previous = record.get("send") or {}
            if previous.get("status") in ("sent", "unknown"):
                raise SendConflict(f"This slice was already sent ({previous['status']}); "
                                   "slice again to print another copy",
                                   previous["status"])
            if record.get("notices") and not body.accept_warnings:
                raise Refused("This slice has warnings: read them and tick that you have, "
                              "then print", record["notices"])
            self.check_ams_age(record.get("ams_read_at"))
            folder = self.slices_dir / slice_id
            pending = {"status": "unknown", "reason": _UNKNOWN_BEFORE, "warnings": []}
            # Set first: once the pending record exists, a repeat must read
            # "in progress", not the pending "unknown".
            self.sending = body.request_id
            try:
                # Written before the send starts: a crash from here on reads as
                # "may have printed", and the same request never sends again.
                _write_json(path, {"slice_id": slice_id, "request_id": body.request_id,
                                   "outcome": pending})
                record["send"] = {"request_id": body.request_id, "status": "unknown"}
                _write_json(folder / "slice.json", record)
                outcome = sender.send(self.studio, self.cfg, sender.SendRequest(
                    gcode_3mf=folder / record["gcode"], slot=record["slot"],
                    slot_color=record["color"], bed_leveling=body.bed_leveling,
                    flow_calibration=body.flow_calibration, timelapse=body.timelapse,
                    seconds=record["seconds"], grams=record["grams"],
                    filament=record["filament"],
                    # A slice from before files were checked has none: not sent.
                    sha256=record.get("sha256") or "",
                    slot_filament=self.current_filament(record),
                    # Stored at the slice; a slice from before then has none,
                    # and a picked profile without one is not sent.
                    profile_picked=bool(record.get("profile_picked")),
                    profile=record.get("profile"),
                    profile_type=record.get("profile_type"),
                    slot_type=record.get("slot_type")),
                    sleep=self.sleep)
            finally:
                self.sending = None
            result = {"status": outcome.status, "reason": outcome.reason,
                      "warnings": list(outcome.warnings)}
            _write_json(path, {"slice_id": slice_id, "request_id": body.request_id,
                               "outcome": result})
            record["send"] = {"request_id": body.request_id, "status": outcome.status}
            _write_json(folder / "slice.json", record)
        # The reason is logged by the sender, in its own words.
        log.info("send %s: %s", slice_id, outcome.status)
        return result


def _bearer(scope) -> str:
    """The token of the one Authorization header, "" if it is not exactly that."""
    given = [value for name, value in scope["headers"] if name == b"authorization"]
    if len(given) != 1 or len(given[0]) > 256 or not given[0].startswith(b"Bearer "):
        return ""
    return given[0][len(b"Bearer "):].decode("latin-1")


async def _read_body(receive, headers: dict, limit: int) -> tuple[int, bytes]:
    """(0, the body) within ``limit``; else (status to answer, b"")."""
    try:
        claimed = int(headers.get(b"content-length", b"0"))
    except ValueError:
        return 400, b""
    if claimed > limit:
        return 413, b""
    body, more = b"", True
    while more:
        message = await receive()
        if message["type"] != "http.request":
            return 400, b""
        body += message.get("body", b"")
        more = message.get("more_body", False)
        if len(body) > limit:
            return 413, b""
    return 0, body


def _pair_fields(body: bytes) -> dict | None:
    try:
        data = json.loads(body.decode("utf-8"))
        if not isinstance(data, dict):
            return None
        for name in _PAIR_FIELDS:
            value = data.get(name)
            if not isinstance(value, str):
                return None
            value.encode("utf-8")  # a lone surrogate cannot be typed
        if not fits_sign_in(data["username"], data["password"]):
            return None
    except (ValueError, RecursionError):
        return None
    return data


class _Gate:
    """Lets nothing past without a paired phone's token, and bounds the body.

    Runs before anything reads the body. ``POST /pair`` is answered here: it is
    the one request a stranger may make. POST /files streams its own (bounded)
    upload; every other body is read here, up to MAX_BODY_BYTES, and handed on.
    """

    def __init__(self, app, *, accounts: Accounts, pairing: Pairing, reach: Callable,
                 adapters: Callable, route: Callable, clock: Callable, away: str = "",
                 extra_subnets=()):
        self.app = app
        self.away, self.extra_subnets = away, tuple(extra_subnets)
        self.accounts, self.pairing, self.reach = accounts, pairing, reach
        self.adapters, self.route = adapters, route
        self.refusals = Refusals(clock)
        self.clock, self.logged_refusal = clock, -math.inf

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        if scope["type"] != "http":
            return await send({"type": "websocket.close", "code": 1008})
        address = scope["client"][0] if scope.get("client") else ""
        if scope["path"] == "/pair" and scope["method"] == "POST":
            return await self.pair(scope, receive, send, address)
        token = _bearer(scope)
        # In a thread: it waits for the account file.
        if not (token and await run_in_threadpool(self.accounts.verify, token)):
            return await self.refuse(send, address, 401, "Missing or wrong token",
                                     [(b"www-authenticate", b"Bearer")])
        if scope["path"] == "/files" and scope["method"] == "POST":
            return await self.app(scope, receive, send)
        status, body = await _read_body(receive, dict(scope["headers"]), MAX_BODY_BYTES)
        if status:
            return await _reply(send, status, "Request body too large" if status == 413
                                else "Bad request", [(b"connection", b"close")])
        done = False

        async def replay():
            nonlocal done
            if not done:
                done = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)

    async def refuse(self, send, address: str, status: int, detail: str, extra=()):
        """Answer a request from someone not (yet) let in, and count it."""
        blocked = self.refusals.refuse(address)
        if blocked:
            status, detail = 429, "Too many refused requests; try again later"
            extra = [_retry_after(blocked)]
        # Closed, so an unread body cannot keep the connection busy.
        await _reply(send, status, detail, [*extra, (b"connection", b"close")])

    async def pair(self, scope, receive, send, address: str):
        if self.refusals.blocked_for(address):  # no more work, no more log lines
            return await self.refuse(send, address, 429, "")
        server = scope["server"][0] if scope.get("server") else ""
        proxied = any(name in _PROXY_HEADERS for name, _ in scope["headers"])
        if proxied or not pair_source_allowed(address, server, self.adapters(),
                                              self.route(), away=self.away,
                                              extra_subnets=self.extra_subnets):
            # Anyone can cause this line, from many addresses: once a minute.
            if self.clock() - self.logged_refusal >= _REFUSAL_LOG_S:
                self.logged_refusal = self.clock()
                log.warning("pairing refused: %s is not at home or on the chosen VPN",
                            address)
            return await self.refuse(send, address, 403,
                                     "Pair while on your home Wi-Fi, Tailscale or the "
                                     "VPN chosen on the PC")
        if wait := self.pairing.locked_for(address):
            return await self.refuse(send, address, 429, "Too many wrong tries; wait",
                                     [_retry_after(wait)])
        closed = "Pairing is not open: on the PC, press \"Pair a phone\""
        if not self.pairing.is_open():
            return await self.refuse(send, address, 409, closed)
        try:
            status, body = await asyncio.wait_for(
                _read_body(receive, dict(scope["headers"]), MAX_PAIR_BYTES), _PAIR_BODY_S)
        except TimeoutError:
            status, body = 400, b""
        if status:
            return await self.refuse(send, address, status,
                                     "Request body too large" if status == 413
                                     else "Bad request")
        if (given := _pair_fields(body)) is None:
            return await self.refuse(send, address, 400, "Bad request")
        status, value = await run_in_threadpool(self._judge, address, given)
        if status == 429:
            return await self.refuse(send, address, status, "Too many wrong tries; wait",
                                     [_retry_after(value)])
        if status:
            return await self.refuse(send, address, status,
                                     closed if status == 409 else _WRONG)
        log.info("paired a phone from %s", address)
        await _reply_json(send, 200, {"token": value, **self.reach()})

    def _judge(self, address: str, given: dict) -> tuple[int, object]:
        """(0, token), or (status, seconds to wait). One attempt at a time, so
        guesses sent together cannot slip past the lockout."""
        pairing = self.pairing
        with pairing.attempt:
            if wait := pairing.locked_for(address):
                return 429, wait
            if not pairing.is_open():
                return 409, None
            sign_in = (given["username"], given["password"])
            if pairing.check(given["code"]):
                token = self.accounts.sign_in(*sign_in, given["device"])
                if token:
                    pairing.close()
                    pairing.clear(address)
                    return 0, token
                pairing.fail()
            else:
                self.accounts.check_password(*sign_in)  # takes as long as a right code
            pairing.record_failure(address)
            log.warning("pairing: wrong code, name or password from %s", address)
            return 401, None


def _retry_after(seconds: float) -> tuple[bytes, bytes]:
    return (b"retry-after", str(math.ceil(seconds)).encode())


async def _reply_json(send, status: int, data: dict, extra=()) -> None:
    payload = json.dumps(data).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"),
                            (b"content-length", str(len(payload)).encode()),
                            (b"cache-control", b"no-store"), *extra]})
    await send({"type": "http.response.body", "body": payload})


async def _reply(send, status: int, detail: str, extra=()) -> None:
    await _reply_json(send, status, {"detail": detail}, extra)


def create_app(cfg: Config, studio: Studio, *, accounts: Accounts | None = None,
               pairing: Pairing | None = None, urls: Callable[[], list[str]] = lambda: [],
               addresses: Callable[[], list[tuple[str, str]]] | None = None,
               direct: Callable[[], bool] | None = None,
               adapters: Callable | None = None, route: Callable | None = None,
               clock: Callable[[], float] = time.monotonic, run: Callable = subprocess.run,
               sleep: Callable[[float], None] = time.sleep) -> FastAPI:
    """``urls``: the addresses a paired phone is told; ``addresses``, if given, is
    used instead and also says the kind of each ("home", "tailscale", "zerotier",
    "netbird", "direct"), sent as ``kinds`` next to ``urls``. ``direct``: whether it can be
    reached over the internet without Tailscale. ``adapters`` and ``route``
    say what this PC's networks are (for the pairing rule); ``clock`` for tests."""
    state = _App(cfg, studio, run, sleep)
    state.cleanup_if_idle()
    accounts = accounts or Accounts(accounts_path(state.data))
    pairing = pairing or Pairing()  # closed: nobody can pair
    if adapters is None:
        adapters, route = netinfo.adapters, route or netinfo.route_address
    route = route or (lambda: None)

    def auth(request: Request) -> None:
        # The gate has checked this already; checked again in case it is bypassed.
        if not accounts.verify(_bearer(request.scope)):
            raise HTTPException(401, "Missing or wrong token",
                                headers={"WWW-Authenticate": "Bearer"})

    app = FastAPI(title="Phone Print helper", docs_url=None, redoc_url=None,
                  openapi_url=None, dependencies=[Depends(auth)])
    app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=6)
    # Outermost: runs before any route, dependency or body parsing.
    def reach() -> dict:
        """``urls``, and ``kinds`` when each is known (an older app ignores it)."""
        if addresses is None:
            return {"urls": urls()}
        found = addresses()
        told = {"urls": [url for url, _ in found]}
        if all(kind for _, kind in found):
            told["kinds"] = [kind for _, kind in found]
        return told

    app.add_middleware(_Gate, accounts=accounts, pairing=pairing, reach=reach,
                       adapters=adapters, route=route, clock=clock, away=cfg.away_method,
                       extra_subnets=cfg.extra_vpn_subnets)
    app.state.helper = state

    @app.exception_handler(StudioError)
    async def studio_error(request: Request, error: StudioError):
        return JSONResponse({"detail": error.message}, status_code=409)

    @app.exception_handler(Refused)
    async def refused(request: Request, error: Refused):
        return JSONResponse({"detail": error.detail, "notices": error.notices},
                            status_code=422)

    @app.exception_handler(SendConflict)
    async def send_conflict(request: Request, error: SendConflict):
        return JSONResponse({"detail": error.message, "send_status": error.send_status},
                            status_code=409)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        # Without the given values: a raw NaN or Infinity cannot be sent back as JSON.
        details = [{"loc": [str(p) for p in e.get("loc", ())], "msg": str(e.get("msg", "")),
                    "type": str(e.get("type", ""))} for e in error.errors()]
        return JSONResponse({"detail": details}, status_code=422)

    # -- status and settings

    @app.get("/health")
    def health(request: Request):
        try:
            version = studio.version()
        except Exception as error:
            log.warning("could not read Bambu Studio's version (%s)", type(error).__name__)
            version = None
        # On the router's VPN the phone uses the home address: only the PC can tell,
        # from where the request came from (never for a phone on the home network).
        client = request.client.host if request.client else ""
        via = bool(cfg.extra_vpn_subnets) and in_extra_subnet(
            client, cfg.extra_vpn_subnets, adapters(), route())
        return {"studio_version": version, "tested_version": cfg.tested_version,
                "version_ok": version == cfg.tested_version, "allow_send": cfg.allow_send,
                "printer_name": cfg.printer_name, "machine": cfg.machine,
                "busy": state.job.locked(), **reach(),
                "direct": direct() if direct else cfg.remote,
                # What this helper can do; an older one sends no list.
                "features": list(FEATURES),
                **({"via": "router_vpn"} if via else {})}

    @app.get("/catalog")
    def catalog():
        allowed = state.allowed()
        return [asdict(s) for s in state.catalog() if s.key in allowed]

    @app.get("/presets")
    def presets():
        return {"machine": cfg.machine, "process": state.presets("process"),
                "filament": state.presets("filament")}

    @app.get("/presets/{kind}/{name}")
    def preset(kind: str, name: str):
        if kind not in _PRESET_KINDS:
            raise HTTPException(404, "No such kind of preset")
        allowed = [cfg.machine] if kind == "machine" else state.presets(kind)
        if name not in allowed:
            raise HTTPException(404, f"No {kind} preset {name!r} for {cfg.machine}")
        try:
            values = flatten(state.profiles, kind, name)
        except UnknownPreset:
            raise HTTPException(404, f"No {kind} preset {name!r}") from None
        keys = {s.key for s in state.catalog()}
        return {"kind": kind, "name": name,
                "values": {k: v for k, v in values.items() if k in keys}}

    # -- AMS

    @app.get("/ams")
    def ams():
        with state.one_job():
            return state.read_ams()

    # -- files

    @app.post("/files")
    async def upload(request: Request):
        ctype = request.headers.get("content-type", "")
        kind, params = parse_options_header(ctype)
        if kind != b"multipart/form-data" or not params.get(b"boundary"):
            raise HTTPException(415, "Send the file as multipart/form-data, field 'file'")
        limit = MAX_UPLOAD_BYTES
        try:
            claimed = int(request.headers.get("content-length", "0"))
        except ValueError:
            raise HTTPException(400, "Bad Content-Length") from None
        if claimed > limit + _MULTIPART_SLACK:
            raise HTTPException(413, f"Files up to {limit // (1024 * 1024)} MB")

        def too_big() -> HTTPException:
            if up.limit < limit:  # the STL limit applied
                return HTTPException(413, f"STL files up to {up.limit // (1024 * 1024)} MB")
            return HTTPException(413, f"Files up to {limit // (1024 * 1024)} MB")

        state.cleanup_if_idle()
        state.check_space()
        file_id = _new_id()
        folder = state.files_dir / file_id
        part = folder / "upload.part"
        up = _Upload(params[b"boundary"], part, limit)
        total = 0
        try:
            try:
                async for chunk in request.stream():
                    total += len(chunk)
                    if up.too_big or total > limit + _MULTIPART_SLACK:
                        raise too_big()
                    up.parser.write(chunk)
                up.parser.finalize()
            finally:
                up.close()
            if up.too_big:
                raise too_big()
            if up.filename is None:
                raise HTTPException(422, "No file in field 'file'")
            name = _shown_name(up.filename)
            ext = PurePosixPath(name).suffix.lower().lstrip(".")
            if ext not in _KINDS:
                raise HTTPException(415, "Only STL and 3MF files are supported")
            stored = f"model.{ext}"
            os.replace(part, folder / stored)
            try:
                info = await run_in_threadpool(inspect, folder / stored)
            except UnsupportedFile as error:
                raise HTTPException(422, str(error).replace(stored, name)) from None
            except Exception as error:
                log.warning("upload %s could not be read (%s)", file_id,
                            type(error).__name__)
                raise HTTPException(422, f"{name} could not be read") from None
            record = {"file_id": file_id, "name": name, "kind": info.kind,
                      "stored": stored, "size": up.size, "created": time.time(),
                      "plates": [{"index": p.index, "colors": p.colors} for p in info.plates],
                      "settings": await run_in_threadpool(state.own_settings, info.settings)}
            _write_json(folder / "file.json", record)
        except BaseException:
            up.close()
            shutil.rmtree(folder, ignore_errors=True)
            raise
        log.info("uploaded %s %s (%d bytes)", ext, file_id, up.size)
        return _file_reply(record)

    @app.get("/files/{file_id}")
    def file_info(file_id: str):
        return _file_reply(state.file_record(file_id))

    @app.get("/files/{file_id}/preview.stl")
    def file_preview(file_id: str, plate: int = 1):
        record = state.file_record(file_id)
        folder = state.files_dir / record["file_id"]
        dst = folder / f"preview_{plate}.capped.stl"
        if not dst.exists():
            tmp = folder / f"preview_{plate}.{_new_id()}.stl.tmp"
            try:
                preview_stl(folder / record["stored"], plate, tmp)
            except UnsupportedFile as error:
                tmp.unlink(missing_ok=True)
                raise HTTPException(422, str(error).replace(record["stored"],
                                                            record["name"])) from None
            except Exception as error:
                tmp.unlink(missing_ok=True)
                log.warning("preview of %s plate %s failed (%s)", file_id, plate,
                            type(error).__name__)
                raise HTTPException(422, f"No preview for plate {plate}") from None
            os.replace(tmp, dst)
        return FileResponse(dst, media_type="model/stl")

    # -- slices

    @app.post("/slices")
    def make_slice(body: SliceBody):
        record = state.make_slice(body)
        return {k: record[k] for k in ("slice_id", "seconds", "grams", "warnings", "notices",
                                       "checked", "slot", "color", "filament", "plate",
                                       "process", "profile", "profile_picked")}

    @app.get("/slices/{slice_id}")
    def slice_info(slice_id: str):
        record = state.slice_record(slice_id)
        return {k: v for k, v in record.items() if k not in ("gcode", "thumbnail")}

    @app.get("/slices/{slice_id}/thumbnail.png")
    def thumbnail(slice_id: str):
        record = state.slice_record(slice_id)
        return FileResponse(state.slices_dir / record["slice_id"] / record["thumbnail"],
                            media_type="image/png")

    @app.get("/slices/{slice_id}/layers")
    def layers(slice_id: str, request: Request):
        from .layers import parse_layers

        record = state.slice_record(slice_id)
        folder = state.slices_dir / record["slice_id"]
        packed = folder / "layers.v2.json.gz"  # v2: with travel moves
        if not packed.exists():
            try:
                data = parse_layers(folder / record["gcode"], record["plate"])
            except SliceError as error:
                raise HTTPException(422, error.message) from None
            tmp = folder / f"layers.{_new_id()}.json.gz.tmp"
            tmp.write_bytes(gzip.compress(
                json.dumps(data, separators=(",", ":")).encode(), compresslevel=6))
            os.replace(tmp, packed)
        body = packed.read_bytes()
        headers = {"Vary": "Accept-Encoding"}
        if "gzip" in request.headers.get("accept-encoding", "").lower():
            headers["Content-Encoding"] = "gzip"
        else:
            body = gzip.decompress(body)
        return Response(body, media_type="application/json", headers=headers)

    @app.get("/slices/{slice_id}/settings")
    def slice_settings(slice_id: str):
        """The settings the slice was made with, as given to the slicer."""
        record = state.slice_record(slice_id)
        work = state.slices_dir / record["slice_id"] / "work"
        keys = {s.key for s in state.catalog()} | {"name"}
        result = {}
        for kind in _PRESET_KINDS:
            values = _read_json(work / f"{kind}.json") or {}
            result[kind] = {k: v for k, v in values.items() if k in keys}
        return result

    @app.post("/slices/{slice_id}/send")
    def send(slice_id: str, body: SendBody):
        return state.send(slice_id, body)

    return app
