from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

from . import instances as instmod
from . import java as javamod
from . import modrinth, paths, utils

FORMAT = "fimple"
FORMAT_VERSION = 1
EXTENSION = ".fimple"
MANIFEST_NAME = "manifest.json"
FAILURES_FILE = "fimple_import_failures.json"
CANCEL_MESSAGE = "Операция отменена"

MAX_ENTRIES = 20_000
MAX_MANIFEST = 8 * 1024 * 1024
MAX_FILE = 1024 * 1024 * 1024
MAX_TOTAL = 4 * 1024 * 1024 * 1024
MAX_PACKAGE_SIZE = MAX_TOTAL + 128 * 1024 * 1024
RATIO_MIN_SIZE = 8 * 1024 * 1024
MAX_RATIO = 1000
TOTAL_RATIO_MIN_SIZE = 64 * 1024 * 1024

CHUNK_SIZE = 256 * 1024

ProgressFn = Callable[[int], None]
StatusFn = Callable[[str], None]
CancelFn = Callable[[], bool]


class FimpleError(RuntimeError):
    pass


class PackageError(FimpleError):
    pass


class ExportError(FimpleError):
    pass


class InstanceExistsError(FimpleError):
    pass


class OperationCancelled(FimpleError):
    pass


@dataclass
class LoaderInfo:
    base_mc: str
    loader: str
    loader_version: str
    version_id: str


@dataclass
class ExportMod:
    name: str
    filename: str
    disk_name: str
    path: Path
    enabled: bool = True
    size: int = 0
    hashes: Dict[str, str] = field(default_factory=dict)
    source: str = "local"
    project_id: str = ""
    version_id: str = ""
    version_number: str = ""
    title: str = ""
    slug: str = ""
    icon_url: str = ""
    error: str = ""

    @property
    def modrinth_available(self) -> bool:
        return self.source == "modrinth" and bool(self.project_id and self.version_id)

    @property
    def display_name(self) -> str:
        return self.title or self.filename


@dataclass
class ExportFile:
    category: str
    rel_path: str
    archive_path: str
    source_path: Path
    size: int = 0
    sha256: str = ""


@dataclass
class ExportAnalysis:
    instance_id: str
    name: str
    mc_version: str
    base_mc: str
    loader: str
    loader_version: str
    version_id: str
    java_version: int = 0
    mods: List[ExportMod] = field(default_factory=list)
    files: List[ExportFile] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)

    @property
    def modrinth_mods(self) -> List[ExportMod]:
        return [m for m in self.mods if m.modrinth_available]

    @property
    def other_mods(self) -> List[ExportMod]:
        return [m for m in self.mods if not m.modrinth_available]

    @property
    def config_count(self) -> int:
        return sum(1 for f in self.files if f.category == "config")

    @property
    def resourcepack_count(self) -> int:
        return sum(1 for f in self.files if f.category == "resourcepack")

    @property
    def shaderpack_count(self) -> int:
        return sum(1 for f in self.files if f.category == "shaderpack")

    @property
    def extra_file_count(self) -> int:
        return sum(1 for f in self.files if f.category == "file")


@dataclass
class ExportPlan:
    analysis: ExportAnalysis
    include_modrinth: bool
    include_local: bool
    modrinth_mods: List[ExportMod] = field(default_factory=list)
    archive_mods: List[ExportMod] = field(default_factory=list)
    omitted_mods: List[ExportMod] = field(default_factory=list)
    files: List[ExportFile] = field(default_factory=list)
    archive_size: int = 0
    manifest_name: str = ""
    description: str = ""

    @property
    def included_mods(self) -> List[ExportMod]:
        return list(self.modrinth_mods) + list(self.archive_mods)

    @property
    def incomplete(self) -> bool:
        return bool(self.omitted_mods)

    @property
    def local_eligible(self) -> List[ExportMod]:
        if self.include_modrinth:
            return [m for m in self.analysis.mods if not m.modrinth_available]
        return list(self.analysis.mods)


@dataclass
class PackageMod:
    name: str
    filename: str
    enabled: bool = True
    size: int = 0
    hashes: Dict[str, str] = field(default_factory=dict)
    source: str = "archive"
    project_id: str = ""
    version_id: str = ""
    version_number: str = ""
    archive_path: str = ""

    @property
    def is_modrinth(self) -> bool:
        return self.source == "modrinth"

    @property
    def disk_name(self) -> str:
        return self.filename + ("" if self.enabled else ".disabled")

    @property
    def display_name(self) -> str:
        return self.name or self.filename


@dataclass
class PackageFile:
    category: str
    path: str
    archive_path: str
    size: int
    sha256: str


@dataclass
class PackageInfo:
    path: Path
    name: str
    description: str
    minecraft_version: str
    loader: str
    loader_version: str
    version_id: str
    expected_version_id: str
    java_version: int
    mods: List[PackageMod]
    files: List[PackageFile]
    manifest: Dict[str, Any]
    archive_size: int = 0
    payload_size: int = 0
    deep_verified: bool = False
    created_at: str = ""
    launcher: Dict[str, Any] = field(default_factory=dict)
    warnings: List[str] = field(default_factory=list)
    loaded_hash_sums: Dict[str, Dict[str, str]] = field(default_factory=dict, repr=False)

    @property
    def mod_count(self) -> int:
        return len(self.mods)

    @property
    def modrinth_count(self) -> int:
        return sum(1 for m in self.mods if m.is_modrinth)

    @property
    def archive_mod_count(self) -> int:
        return sum(1 for m in self.mods if not m.is_modrinth)

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def config_count(self) -> int:
        return sum(1 for f in self.files if f.category == "config")

    @property
    def resourcepack_count(self) -> int:
        return sum(1 for f in self.files if f.category == "resourcepack")

    @property
    def shaderpack_count(self) -> int:
        return sum(1 for f in self.files if f.category == "shaderpack")

    @property
    def extra_file_count(self) -> int:
        return sum(1 for f in self.files if f.category == "file")


@dataclass
class ImportFailure:
    name: str
    filename: str
    project_id: str
    version_id: str
    version_number: str = ""
    enabled: bool = True
    size: int = 0
    hashes: Dict[str, str] = field(default_factory=dict)
    error: str = ""

    @property
    def disk_name(self) -> str:
        return self.filename + ("" if self.enabled else ".disabled")

    @property
    def display_name(self) -> str:
        return self.name or self.filename

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "filename": self.filename,
            "project_id": self.project_id,
            "version_id": self.version_id,
            "version_number": self.version_number,
            "enabled": bool(self.enabled),
            "size": int(self.size),
            "hashes": dict(self.hashes),
            "error": self.error,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "ImportFailure":
        if not isinstance(data, dict):
            raise ValueError("invalid failure record")
        filename = _validate_mod_filename(data.get("filename"), "запись ошибки")
        pid = _validate_modrinth_id(data.get("project_id"), "запись ошибки", "project_id")
        vid = _validate_modrinth_id(data.get("version_id"), "запись ошибки", "version_id")
        enabled = data.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("invalid enabled flag")
        size = data.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0 or size > MAX_FILE:
            raise ValueError("invalid size")
        hashes = _parse_hashes(data.get("hashes"), "запись ошибки")
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            name = filename
        vnum = data.get("version_number")
        if not isinstance(vnum, str):
            vnum = ""
        error = data.get("error")
        if not isinstance(error, str):
            error = ""
        return cls(name=name.strip()[:200], filename=filename, project_id=pid,
                   version_id=vid, version_number=vnum[:100], enabled=enabled,
                   size=size, hashes=hashes, error=error[:500])

    def to_package_mod(self) -> PackageMod:
        return PackageMod(name=self.name, filename=self.filename, enabled=self.enabled,
                          size=self.size, hashes=dict(self.hashes), source="modrinth",
                          project_id=self.project_id, version_id=self.version_id,
                          version_number=self.version_number)


@dataclass
class ImportResult:
    instance: instmod.Instance
    package_name: str = ""
    failures: List[ImportFailure] = field(default_factory=list)
    downloaded_mods: int = 0
    extracted_mods: int = 0
    restored_files: int = 0

    @property
    def instance_id(self) -> str:
        return self.instance.id

    @property
    def partial(self) -> bool:
        return bool(self.failures)


@dataclass
class RetryResult:
    instance_id: str
    fixed: int = 0
    failures: List[ImportFailure] = field(default_factory=list)

    @property
    def remaining(self) -> int:
        return len(self.failures)



_RESERVED_WINDOWS_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}
_INVALID_NAME_CHARS = set('<>:"/\\|?*')

_KNOWN_ROOT_DIRS = ("mods", "config", "resourcepacks", "shaderpacks", "files")

_ROOT_EXCLUDED_DIRS = {
    "mods", "saves", "screenshots", "logs", "crash-reports", "cache",
    "config", "resourcepacks", "shaderpacks", "versions", "libraries",
    "assets", "runtime", "natives", "debug", "replay_videos",
}
_ROOT_EXCLUDED_FILES = {
    "instance.json", "modrinth_mods.json", "modrinth_shaders.json",
    "modrinth_resourcepacks.json", "fimple_import_failures.json",
    "usercache.json", "usernamecache.json", "realms_persistence.json",
    "servers.dat", "servers.dat_old", "launcher_profiles.json",
    "launcher_accounts.json", "launcher_accounts.json.bak",
    "launcher_msa_credentials.json", "launcher_msa_credentials.json.bak",
    "launcher_quick_play.json", "launcher_profiles_microsoft_store.json",
}
_ANYWHERE_SKIP_DIRS = {"cache", "logs", "crash-reports"}
_JUNK_FILES = {".ds_store", "thumbs.db", "desktop.ini"}
_JUNK_SUFFIXES = (".tmp", ".part", ".lock", ".log", ".log.gz", ".bak",
                  ".lck", ".swp", ".crdownload")

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9._+\-]+$")
_MODRINTH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_HASH_LENGTHS = {"sha1": 40, "sha256": 64, "sha512": 128}
_CATEGORY_ALIASES = {
    "config": "config", "configs": "config",
    "resourcepack": "resourcepack", "resourcepacks": "resourcepack",
    "shaderpack": "shaderpack", "shaderpacks": "shaderpack",
    "file": "file", "files": "file", "root": "file",
}
_CATEGORY_ARCHIVE_PREFIX = {
    "config": "config/",
    "resourcepack": "resourcepacks/",
    "shaderpack": "shaderpacks/",
    "file": "files/",
}
_CATEGORY_INSTANCE_PREFIX = {
    "config": "config/",
    "resourcepack": "resourcepacks/",
    "shaderpack": "shaderpacks/",
}


def _iso_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _check_cancelled(cancelled: Optional[CancelFn]) -> None:
    if cancelled is not None and cancelled():
        raise OperationCancelled(CANCEL_MESSAGE)


def _report_status(status: Optional[StatusFn], key: str) -> None:
    if status is not None:
        status(key)


def _report_progress(progress: Optional[ProgressFn], value: float) -> None:
    if progress is not None:
        progress(max(0, min(100, int(value))))


def _range_progress(progress: Optional[ProgressFn], start: float, span: float) -> ProgressFn:
    def fn(pct: int) -> None:
        _report_progress(progress, start + span * max(0, min(100, int(pct))) / 100.0)
    return fn


def _human_size(num: float) -> str:
    try:
        return utils.human_size(num)
    except Exception:
        return f"{int(num)} B"


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _validate_version_token(value: Any, label: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise PackageError(f"Некорректное значение «{label}»")
    v = value.strip()
    if not v:
        if allow_empty:
            return ""
        raise PackageError(f"Не указано значение «{label}»")
    if (len(v) > 64 or not _SAFE_TOKEN_RE.fullmatch(v) or ".." in v
            or v.startswith(".") or v.endswith(".")):
        raise PackageError(f"Некорректное значение «{label}»: {v[:40]}")
    return v


def _validate_modrinth_id(value: Any, label: str, field_name: str) -> str:
    v = str(value or "").strip()
    if not _MODRINTH_ID_RE.fullmatch(v):
        raise PackageError(f"{label}: некорректный {field_name} Modrinth")
    return v


def _validate_component(name: str, label: str = "Путь") -> None:
    if not isinstance(name, str) or not name:
        raise PackageError(f"{label}: пустой компонент пути")
    if len(name) > 255:
        raise PackageError(f"{label}: слишком длинное имя компонента")
    if name in (".", ".."):
        raise PackageError(f"{label}: недопустимый элемент пути «{name}»")
    if name.startswith("."):
        raise PackageError(f"{label}: скрытые файлы и папки запрещены")
    if name != name.strip() or name.endswith("."):
        raise PackageError(f"{label}: недопустимые пробелы или точка в имени")
    for ch in name:
        code = ord(ch)
        if code < 32 or code == 127 or 0xD800 <= code <= 0xDFFF or ch in _INVALID_NAME_CHARS:
            raise PackageError(f"{label}: недопустимый символ в имени «{name}»")
    stem = name.split(".")[0].strip().upper()
    if stem in _RESERVED_WINDOWS_NAMES:
        raise PackageError(f"{label}: зарезервированное имя Windows «{name}»")


def _normalize_archive_name(raw: Any, *, is_dir: bool = False,
                            label: str = "Путь в архиве") -> str:
    if not isinstance(raw, str):
        raise PackageError(f"{label}: путь должен быть строкой")
    name = raw
    if not name or len(name) > 1000:
        raise PackageError(f"{label}: недопустимая длина пути")
    if "\\" in name:
        raise PackageError(f"{label}: обратные слэши в путях запрещены")
    if name.startswith("/"):
        raise PackageError(f"{label}: абсолютные пути запрещены")
    if is_dir:
        if not name.endswith("/"):
            raise PackageError(f"{label}: некорректная запись папки")
        name = name[:-1]
    elif name.endswith("/"):
        raise PackageError(f"{label}: файл не может оканчиваться на /")
    if not name or name.endswith("/") or "//" in name:
        raise PackageError(f"{label}: некорректный путь «{raw[:120]}»")
    parts = name.split("/")
    for part in parts:
        _validate_component(part, label)
    return "/".join(parts)


def _validate_mod_filename(raw: Any, label: str = "Имя мода") -> str:
    if not isinstance(raw, str) or not raw or raw != raw.strip():
        raise PackageError(f"{label}: некорректное имя файла")
    _validate_component(raw, label)
    low = raw.lower()
    if low.endswith(".disabled"):
        raise PackageError(f"{label}: имя файла не должно оканчиваться на .disabled")
    if not (low.endswith(".jar") or low.endswith(".zip")):
        raise PackageError(f"{label}: моды должны иметь расширение .jar или .zip")
    return raw


def _validate_hex(value: Any, length: int, label: str) -> str:
    if not isinstance(value, str):
        raise PackageError(f"{label}: контрольная сумма должна быть строкой")
    v = value.strip().lower()
    if len(v) != length or any(c not in "0123456789abcdef" for c in v):
        raise PackageError(f"{label}: некорректная контрольная сумма")
    return v


def _parse_hashes(raw: Any, label: str) -> Dict[str, str]:
    if not isinstance(raw, dict):
        raise PackageError(f"{label}: не указаны контрольные суммы")
    out: Dict[str, str] = {}
    for algo, length in _HASH_LENGTHS.items():
        if algo in raw and raw[algo] not in (None, ""):
            out[algo] = _validate_hex(raw[algo], length, label)
    if not out:
        raise PackageError(f"{label}: не указаны контрольные суммы")
    return out


def _is_within(path: Path, root_resolved: Path) -> bool:
    try:
        return path.resolve(strict=False).is_relative_to(root_resolved)
    except (OSError, RuntimeError, ValueError):
        return False


def _safe_join(root: Path, rel_path: str) -> Path:
    parts = rel_path.split("/")
    target = root.joinpath(*parts)
    try:
        root_resolved = root.resolve()
        resolved = target.resolve(strict=False)
    except (OSError, RuntimeError) as e:
        raise PackageError(f"Некорректный путь «{rel_path}»: {e}") from e
    if not resolved.is_relative_to(root_resolved):
        raise PackageError(f"Путь выходит за пределы папки экземпляра: {rel_path}")
    return target


def _find_tree_conflict(paths_in: Sequence[str]) -> Optional[str]:
    seen: Dict[str, str] = {}
    for p in paths_in:
        cf = p.casefold()
        if cf in seen:
            return f"Дублируется путь: {p}"
        seen[cf] = p
    for p in paths_in:
        parts = p.split("/")
        for i in range(1, len(parts)):
            ancestor = "/".join(parts[:i]).casefold()
            if ancestor in seen:
                return f"Конфликт путей: «{seen[ancestor]}» и «{p}»"
    return None


def _is_protected_root_name(name: str) -> bool:
    low = name.casefold()
    if low in _ROOT_EXCLUDED_DIRS or low in _ROOT_EXCLUDED_FILES:
        return True
    if low.startswith("modrinth_") and low.endswith(".json"):
        return True
    if low.startswith("authlib-injector") and low.endswith(".jar"):
        return True
    return False


def _is_junk_file(name: str) -> bool:
    low = name.casefold()
    if low in _JUNK_FILES:
        return True
    if low.endswith(_JUNK_SUFFIXES):
        return True
    if ".tmp." in low:
        return True
    return False


def _is_hidden_entry(path: Path, name: str) -> bool:
    if name.startswith("."):
        return True
    try:
        return bool(paths.is_hidden(path))
    except Exception:
        return False


def _hashers(algorithms: Iterable[str]) -> Dict[str, "hashlib._Hash"]:
    return {algo: hashlib.new(algo) for algo in algorithms}


def _hash_file(path: Path, algorithms: Iterable[str], *,
               cancelled: Optional[CancelFn] = None) -> Tuple[Dict[str, str], int, int]:
    algos = tuple(algorithms)
    hs = _hashers(algos)
    total = 0
    with open(path, "rb") as f:
        while True:
            _check_cancelled(cancelled)
            chunk = f.read(CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            for h in hs.values():
                h.update(chunk)
    return {a: h.hexdigest() for a, h in hs.items()}, total, 0


def _hashes_match(expected: Dict[str, str], actual: Dict[str, str]) -> bool:
    if not expected:
        return False
    for algo, value in expected.items():
        if str(actual.get(algo) or "").lower() != str(value).lower():
            return False
    return True


def _file_hashes_match(file_info: Dict[str, Any], local_hashes: Dict[str, str],
                       local_size: int = 0) -> bool:
    hashes = file_info.get("hashes")
    if not isinstance(hashes, dict):
        return False
    common = 0
    for algo in ("sha1", "sha256", "sha512"):
        lv = str(local_hashes.get(algo) or "").lower()
        fv = str(hashes.get(algo) or "").lower()
        if lv and fv:
            common += 1
            if lv != fv:
                return False
    if not common:
        return False
    size = file_info.get("size")
    if (isinstance(size, int) and not isinstance(size, bool) and size >= 0
            and local_size and size != local_size):
        return False
    return True



def _read_version_json(version_id: str) -> Optional[dict]:
    if not version_id or "/" in version_id or "\\" in version_id or ".." in version_id:
        return None
    p = paths.data_dir() / "versions" / version_id / f"{version_id}.json"
    data = utils.read_json(p, None)
    return data if isinstance(data, dict) else None


def _installed_version_ok(version_id: str) -> bool:
    if not version_id or any(ch in version_id for ch in "/\\") or ".." in version_id:
        return False
    p = paths.data_dir() / "versions" / version_id / f"{version_id}.json"
    return p.is_file()


def detect_base_mc(inst: instmod.Instance) -> str:
    v = (inst.mc_version or "").strip()
    if not v:
        return ""
    loader = (inst.loader or "vanilla").strip().lower()
    if loader == "vanilla":
        return v
    data = _read_version_json(v)
    if data:
        parent = data.get("inheritsFrom")
        if isinstance(parent, str) and parent.strip():
            return parent.strip()
    try:
        base = inst.base_mc
    except Exception:
        base = v
    return (base or v).strip()


def _parse_loader_version(loader: str, version_id: str, base_mc: str) -> str:
    v = version_id or ""
    base = base_mc or ""
    loader = (loader or "").lower()
    if loader == "vanilla":
        return ""
    if loader in ("fabric", "quilt"):
        prefix = f"{loader}-loader-"
        if base and v.startswith(prefix) and v.endswith("-" + base):
            middle = v[len(prefix): len(v) - len(base) - 1]
            if middle:
                return middle
        if v.startswith(prefix):
            rest = v[len(prefix):]
            if base and rest.endswith("-" + base):
                return rest[: -(len(base) + 1)]
            return rest
        return ""
    if loader == "neoforge":
        if v.lower().startswith("neoforge-"):
            return v[len("neoforge-"):]
        if base:
            prefix = f"{base}-forge-"
            if v.startswith(prefix):
                return v[len(prefix):]
        if "-forge-" in v:
            return v.split("-forge-", 1)[1]
        return ""
    if loader == "forge":
        marker = "-forge-"
        idx = v.find(marker)
        if idx >= 0:
            return v[idx + len(marker):]
        m = re.search(r"forge[-_]?(.+)$", v, re.IGNORECASE)
        return m.group(1) if m else ""
    if loader == "optifine":
        if base and v.lower().startswith(base.lower()):
            rest = v[len(base):].lstrip("-_ ")
            return rest or v
        return v
    return ""


def instance_loader_info(inst: instmod.Instance) -> LoaderInfo:
    loader = (inst.loader or "vanilla").strip().lower()
    version_id = (inst.mc_version or "").strip()
    base = detect_base_mc(inst)
    lv = _parse_loader_version(loader, version_id, base)
    return LoaderInfo(base_mc=base, loader=loader, loader_version=lv,
                      version_id=version_id)


def expected_version_id(loader: str, base_mc: str, loader_version: str) -> str:
    loader = (loader or "").strip().lower()
    mc = (base_mc or "").strip()
    lv = (loader_version or "").strip()
    if loader == "vanilla":
        return mc
    if loader == "fabric":
        return f"fabric-loader-{lv}-{mc}"
    if loader == "quilt":
        return f"quilt-loader-{lv}-{mc}"
    if loader == "forge":
        return f"{mc}-forge-{lv}"
    if loader == "neoforge":
        if mc == "1.20.1":
            v = lv
            if v.startswith(mc + "-"):
                v = v[len(mc) + 1:]
            return f"1.20.1-forge-{v}"
        return f"neoforge-{lv}"
    raise ExportError(f"Неизвестный загрузчик: {loader or '—'}")



def _collect_mods(inst_path: Path, warnings: List[str], skipped: List[str],
                  cancelled: Optional[CancelFn]) -> List[ExportMod]:
    root_resolved = inst_path.resolve()
    out: List[ExportMod] = []
    try:
        local = modrinth.list_local_mods(inst_path)
    except Exception as e:
        warnings.append(f"Не удалось прочитать папку mods: {e}")
        return out
    for name, path, enabled in local:
        _check_cancelled(cancelled)
        try:
            if path.is_symlink():
                skipped.append(path.name)
                continue
            if path.name.startswith("."):
                skipped.append(path.name)
                continue
            if not _is_within(path, root_resolved):
                warnings.append(f"Мод «{path.name}» находится вне папки инстанса и пропущен")
                continue
        except OSError as e:
            warnings.append(f"Не удалось проверить мод «{path.name}»: {e}")
            continue
        out.append(ExportMod(
            name=name, filename=name, disk_name=path.name, path=path,
            enabled=bool(enabled),
        ))
    return out


def _hash_mods(mods: Sequence[ExportMod], *, progress: Optional[ProgressFn] = None,
               cancelled: Optional[CancelFn] = None) -> None:
    n = len(mods)
    for i, mod in enumerate(mods):
        _check_cancelled(cancelled)
        try:
            hashes, size, _ = _hash_file(mod.path, ("sha1", "sha256", "sha512"),
                                         cancelled=cancelled)
            mod.hashes = hashes
            mod.size = size
        except OperationCancelled:
            raise
        except Exception as e:
            mod.error = str(e) or type(e).__name__
            mod.source = "local"
        _report_progress(progress, (i + 1) * 100.0 / n if n else 100)


def _walk_dir(directory: Path, rel_prefix: str, *, on_file,
              warnings: List[str], skipped: List[str], root_resolved: Path,
              skip_cache_dirs: bool, cancelled: Optional[CancelFn]) -> None:
    try:
        with os.scandir(directory) as it:
            entries = sorted(list(it), key=lambda e: e.name.casefold())
    except OSError as e:
        warnings.append(f"Не удалось открыть папку «{rel_prefix or directory.name}»: {e}")
        return
    for entry in entries:
        _check_cancelled(cancelled)
        name = entry.name
        rel = f"{rel_prefix}/{name}" if rel_prefix else name
        p = Path(entry.path)
        try:
            if entry.is_symlink():
                skipped.append(rel)
                continue
            if _is_hidden_entry(p, name):
                skipped.append(rel)
                continue
            if entry.is_dir(follow_symlinks=False):
                if skip_cache_dirs and name.casefold() in _ANYWHERE_SKIP_DIRS:
                    skipped.append(rel)
                    continue
                if not _is_within(p, root_resolved):
                    warnings.append(f"Папка «{rel}» находится вне папки инстанса и пропущена")
                    continue
                _walk_dir(p, rel, on_file=on_file, warnings=warnings, skipped=skipped,
                          root_resolved=root_resolved, skip_cache_dirs=skip_cache_dirs,
                          cancelled=cancelled)
            elif entry.is_file(follow_symlinks=False):
                if _is_junk_file(name):
                    skipped.append(rel)
                    continue
                if not _is_within(p, root_resolved):
                    warnings.append(f"Файл «{rel}» находится вне папки инстанса и пропущен")
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError as e:
                    warnings.append(f"Не удалось прочитать «{rel}»: {e}")
                    continue
                if st.st_size > MAX_FILE:
                    warnings.append(
                        f"Файл «{rel}» больше {_human_size(MAX_FILE)} и пропущен")
                    continue
                on_file(p, rel, st.st_size)
            else:
                skipped.append(rel)
        except OSError as e:
            warnings.append(f"Не удалось прочитать «{rel}»: {e}")


def _collect_export_files(inst_path: Path, warnings: List[str],
                          skipped: List[str],
                          cancelled: Optional[CancelFn]) -> List[ExportFile]:
    root_resolved = inst_path.resolve()
    out: List[ExportFile] = []

    def add_file(source: Path, rel: str, size: int, category: str,
                 archive_path: str) -> None:
        try:
            norm_rel = _normalize_archive_name(rel, label="Путь файла")
            norm_arch = _normalize_archive_name(archive_path, label="Путь в архиве")
        except PackageError as e:
            warnings.append(f"Файл «{rel}» пропущен: {e}")
            return
        out.append(ExportFile(category=category, rel_path=norm_rel,
                              archive_path=norm_arch, source_path=source,
                              size=size))

    for folder, category, prefix in (
        ("config", "config", "config/"),
        ("resourcepacks", "resourcepack", "resourcepacks/"),
        ("shaderpacks", "shaderpack", "shaderpacks/"),
    ):
        base = inst_path / folder
        try:
            if base.is_symlink() or not base.is_dir():
                continue
        except OSError:
            continue
        _walk_dir(
            base, folder,
            on_file=lambda p, rel, sz, c=category: add_file(p, rel, sz, c, rel),
            warnings=warnings, skipped=skipped, root_resolved=root_resolved,
            skip_cache_dirs=True, cancelled=cancelled)

    def root_file(p: Path, rel: str, size: int) -> None:
        add_file(p, rel, size, "file", "files/" + rel)

    try:
        with os.scandir(inst_path) as it:
            tops = sorted(list(it), key=lambda e: e.name.casefold())
    except OSError as e:
        warnings.append(f"Не удалось открыть папку инстанса: {e}")
        return out

    for entry in tops:
        _check_cancelled(cancelled)
        name = entry.name
        p = Path(entry.path)
        try:
            if entry.is_symlink() or _is_hidden_entry(p, name):
                skipped.append(name)
                continue
            if entry.is_dir(follow_symlinks=False):
                if name.casefold() in _ROOT_EXCLUDED_DIRS or _is_protected_root_name(name):
                    skipped.append(name)
                    continue
                if not _is_within(p, root_resolved):
                    warnings.append(f"Папка «{name}» находится вне папки инстанса и пропущена")
                    continue
                _walk_dir(p, name, on_file=root_file, warnings=warnings,
                          skipped=skipped, root_resolved=root_resolved,
                          skip_cache_dirs=True, cancelled=cancelled)
            elif entry.is_file(follow_symlinks=False):
                if _is_protected_root_name(name) or _is_junk_file(name):
                    skipped.append(name)
                    continue
                if not _is_within(p, root_resolved):
                    warnings.append(f"Файл «{name}» находится вне папки инстанса и пропущен")
                    continue
                try:
                    st = entry.stat(follow_symlinks=False)
                except OSError as e:
                    warnings.append(f"Не удалось прочитать «{name}»: {e}")
                    continue
                if st.st_size > MAX_FILE:
                    warnings.append(
                        f"Файл «{name}» больше {_human_size(MAX_FILE)} и пропущен")
                    continue
                root_file(p, name, st.st_size)
            else:
                skipped.append(name)
        except OSError as e:
            warnings.append(f"Не удалось прочитать «{name}»: {e}")

    out.sort(key=lambda f: f.archive_path.casefold())
    return out


def _hash_export_files(files: Sequence[ExportFile], *,
                       progress: Optional[ProgressFn] = None,
                       cancelled: Optional[CancelFn] = None,
                       warnings: Optional[List[str]] = None) -> List[ExportFile]:
    result: List[ExportFile] = []
    n = len(files)
    for i, item in enumerate(files):
        _check_cancelled(cancelled)
        try:
            hashes, size, _ = _hash_file(item.source_path, ("sha256",),
                                         cancelled=cancelled)
            item.sha256 = hashes["sha256"]
            item.size = size
            result.append(item)
        except OperationCancelled:
            raise
        except Exception as e:
            if warnings is not None:
                warnings.append(f"Не удалось прочитать файл «{item.rel_path}»: {e}")
        _report_progress(progress, (i + 1) * 100.0 / n if n else 100)
    return result


def _version_from_lookup(raw: Any, mod: ExportMod) -> Optional[Tuple[str, str, str, str]]:
    if not isinstance(raw, dict):
        return None
    vid = str(raw.get("id") or "").strip()
    pid = str(raw.get("project_id") or "").strip()
    if not _MODRINTH_ID_RE.fullmatch(vid) or not _MODRINTH_ID_RE.fullmatch(pid):
        return None
    files = raw.get("files")
    if not isinstance(files, list):
        return None
    matched = False
    for f in files:
        if isinstance(f, dict) and _file_hashes_match(f, mod.hashes, mod.size):
            matched = True
            break
    if not matched:
        return None
    return (pid, vid, str(raw.get("version_number") or ""),
            str(raw.get("name") or ""))


def _match_mods_modrinth(mods: Sequence[ExportMod], inst_path: Path, *,
                         warnings: List[str],
                         progress: Optional[ProgressFn] = None,
                         cancelled: Optional[CancelFn] = None) -> None:
    _report_status(None, "")
    candidates: Dict[str, Tuple[str, str]] = {}
    try:
        meta = modrinth.load_mod_metadata(inst_path)
    except Exception:
        meta = {}
    for mod in mods:
        if mod.error:
            continue
        entry = meta.get(mod.filename) or meta.get(mod.disk_name)
        if not isinstance(entry, dict):
            continue
        pid = str(entry.get("project_id") or "").strip()
        vid = str(entry.get("version_id") or "").strip()
        if _MODRINTH_ID_RE.fullmatch(pid) and _MODRINTH_ID_RE.fullmatch(vid):
            candidates[mod.filename] = (pid, vid)

    checked = 0
    total_checks = max(1, len(mods))
    progress_start = 0.0
    progress_span = 100.0

    if candidates:
        _check_cancelled(cancelled)
        try:
            fetched = modrinth.fetch_versions_by_ids(
                [vid for _pid, vid in candidates.values()])
        except Exception as e:
            fetched = {}
            warnings.append(f"Modrinth недоступен, метаданные модов не проверены: {e}")
        for mod in mods:
            cand = candidates.get(mod.filename)
            if not cand:
                continue
            pid, vid = cand
            version = fetched.get(vid)
            if (version is not None and version.id == vid
                    and version.project_id == pid
                    and _version_matches_local(version.files, mod.hashes, mod.size)):
                mod.source = "modrinth"
                mod.project_id = pid
                mod.version_id = vid
                mod.version_number = version.version_number or ""
                mod.title = mod.title or version.name or ""
                mod.icon_url = ""
            else:
                utils.log(
                    f"Fimple: метаданные {mod.filename} не подтвердились "
                    f"(project={pid}, version={vid})", "WARN")
            checked += 1
            _report_progress(progress, progress_start + progress_span * checked / total_checks)
    _check_cancelled(cancelled)

    def lookup_remaining(algorithm: str, hash_key: str, *, best_effort: bool = False) -> None:
        rem = [m for m in mods
               if not m.error and not m.modrinth_available
               and str(m.hashes.get(hash_key) or "")]
        if not rem:
            return
        _check_cancelled(cancelled)
        hashes = [m.hashes[hash_key].lower() for m in rem]
        try:
            found = modrinth.lookup_versions_by_hashes(hashes, algorithm)
        except Exception as e:
            if not best_effort:
                utils.log(f"Fimple: поиск модов по {algorithm} не удался: {e}", "WARN")
                warnings.append(
                    f"Не удалось проверить часть модов через Modrinth ({algorithm}): {e}")
            return
        for m in rem:
            raw = found.get(m.hashes[hash_key].lower())
            if not raw:
                continue
            info = _version_from_lookup(raw, m)
            if info is None:
                continue
            pid, vid, vnum, vname = info
            m.source = "modrinth"
            m.project_id = pid
            m.version_id = vid
            m.version_number = vnum
            m.title = m.title or vname or ""

    lookup_remaining("sha1", "sha1")
    lookup_remaining("sha512", "sha512")
    lookup_remaining("sha256", "sha256", best_effort=True)

    project_ids = sorted({m.project_id for m in mods if m.modrinth_available})
    if project_ids:
        _check_cancelled(cancelled)
        try:
            projects = modrinth.projects_by_ids(project_ids)
        except Exception as e:
            projects = {}
            utils.log(f"Fimple: не удалось загрузить названия проектов Modrinth: {e}", "WARN")
        for m in mods:
            if not m.modrinth_available:
                continue
            d = projects.get(m.project_id)
            if isinstance(d, dict):
                title = str(d.get("title") or "").strip()
                if title:
                    m.title = title
                m.slug = str(d.get("slug") or "")
                m.icon_url = str(d.get("icon_url") or "")
            if not m.title:
                m.title = m.filename
    _report_progress(progress, progress_start + progress_span)


def _version_matches_local(files: Any, hashes: Dict[str, str], size: int) -> bool:
    if not isinstance(files, list):
        return False
    for f in files:
        if isinstance(f, dict) and _file_hashes_match(f, hashes, size):
            return True
    return False


def analyze_export(instance: instmod.Instance, *,
                   progress: Optional[ProgressFn] = None,
                   status: Optional[StatusFn] = None,
                   cancelled: Optional[CancelFn] = None) -> ExportAnalysis:
    inst = instance
    info = instance_loader_info(inst)
    if not info.base_mc:
        raise ExportError(f"У инстанса «{inst.id}» не указана версия Minecraft")
    if not info.loader:
        raise ExportError(f"У инстанса «{inst.id}» не указан загрузчик")
    analysis = ExportAnalysis(
        instance_id=inst.id,
        name=inst.id,
        mc_version=info.base_mc,
        base_mc=info.base_mc,
        loader=info.loader,
        loader_version=info.loader_version,
        version_id=info.version_id,
        java_version=javamod.required_java(info.base_mc),
    )
    if not instmod.loader_enabled(analysis.loader):
        label = instmod.LOADER_LABELS.get(analysis.loader, analysis.loader)
        analysis.warnings.append(
            f"Загрузчик {label} пока не поддерживается импортом — сборку можно "
            f"экспортировать, но импорт будет недоступен")
    elif analysis.loader not in instmod.INSTALLERS:
        label = instmod.LOADER_LABELS.get(analysis.loader, analysis.loader)
        analysis.warnings.append(
            f"Неизвестный загрузчик {label}: импорт такой сборки не поддерживается")
    if analysis.loader != "vanilla" and not analysis.loader_version:
        analysis.warnings.append(
            "Не удалось точно определить версию загрузчика по версии установки")

    _report_status(status, "hash_mods")
    _report_progress(progress, 0)
    _check_cancelled(cancelled)
    analysis.mods = _collect_mods(inst.path, analysis.warnings, analysis.skipped, cancelled)

    def mods_progress(p: int) -> None:
        _report_progress(progress, p * 0.45)

    _hash_mods(analysis.mods, progress=mods_progress, cancelled=cancelled)
    _check_cancelled(cancelled)

    _report_status(status, "hash_files")
    _report_progress(progress, 45)
    files = _collect_export_files(inst.path, analysis.warnings, analysis.skipped,
                                  cancelled)

    def files_progress(p: int) -> None:
        _report_progress(progress, 45 + p * 0.30)

    analysis.files = _hash_export_files(files, progress=files_progress,
                                        cancelled=cancelled,
                                        warnings=analysis.warnings)
    _check_cancelled(cancelled)

    _report_status(status, "modrinth")
    _report_progress(progress, 75)
    _match_mods_modrinth(analysis.mods, inst.path, warnings=analysis.warnings,
                         progress=lambda p: _report_progress(progress, 75 + p * 0.25),
                         cancelled=cancelled)
    _report_progress(progress, 100)
    return analysis


def estimate_export_size(analysis: ExportAnalysis, include_modrinth: bool = True,
                         include_local: bool = True) -> int:
    total = sum(f.size for f in analysis.files)
    for m in analysis.mods:
        if m.modrinth_available and include_modrinth:
            continue
        if include_local and not m.error:
            total += m.size
    overhead = 2048 + 280 * (len(analysis.mods) + len(analysis.files))
    return total + overhead


def _validate_plan(plan: ExportPlan) -> None:
    analysis = plan.analysis
    if len(plan.archive_mods) + len(plan.files) + 6 > MAX_ENTRIES:
        raise ExportError(
            f"Слишком много файлов для упаковки (лимит {MAX_ENTRIES})")
    mod_filenames: List[str] = []
    dest_paths: List[str] = []
    archive_paths: List[str] = []
    seen_mod_names: Dict[str, str] = {}
    for mod in plan.included_mods:
        try:
            filename = _validate_mod_filename(mod.filename, "Имя мода")
        except PackageError as e:
            raise ExportError(str(e)) from e
        cf = filename.casefold()
        if cf in seen_mod_names:
            raise ExportError(
                f"Дублируются имена модов: «{seen_mod_names[cf]}» и «{mod.path.name}». "
                f"Переименуйте или уберите один из файлов.")
        seen_mod_names[cf] = mod.path.name
        if mod.size <= 0 or mod.size > MAX_FILE:
            raise ExportError(
                f"Недопустимый размер мода «{mod.filename}» "
                f"(лимит {_human_size(MAX_FILE)})")
        if not mod.hashes:
            raise ExportError(
                f"Не удалось проверить контрольные суммы мода «{mod.filename}»")
        mod_filenames.append(filename)
        disk_name = filename + ("" if mod.enabled else ".disabled")
        dest_paths.append(f"mods/{disk_name}")
        if mod in plan.archive_mods:
            archive_paths.append(f"mods/{disk_name}")
    for f in plan.files:
        try:
            _normalize_archive_name(f.rel_path, label="Путь файла")
            _normalize_archive_name(f.archive_path, label="Путь в архиве")
        except PackageError as e:
            raise ExportError(str(e)) from e
        dest_paths.append(f.rel_path)
        archive_paths.append(f.archive_path)
        if f.size > MAX_FILE:
            raise ExportError(f"Файл «{f.rel_path}» слишком большой")
    conflict = _find_tree_conflict(dest_paths)
    if conflict:
        raise ExportError(conflict)
    conflict = _find_tree_conflict(archive_paths)
    if conflict:
        raise ExportError(f"Конфликт имён в архиве: {conflict}")
    payload = sum(m.size for m in plan.archive_mods) + sum(f.size for f in plan.files)
    if payload > MAX_TOTAL:
        raise ExportError(
            f"Сборка слишком большая: {_human_size(payload)} "
            f"(лимит {_human_size(MAX_TOTAL)})")
    plan.archive_size = estimate_export_size(
        analysis, plan.include_modrinth, plan.include_local)


def resolve_export_selection(analysis: ExportAnalysis, include_modrinth: bool,
                             include_local: bool) -> ExportPlan:
    plan = ExportPlan(analysis=analysis, include_modrinth=bool(include_modrinth),
                      include_local=bool(include_local),
                      files=list(analysis.files),
                      manifest_name=analysis.name)
    for mod in analysis.mods:
        if mod.modrinth_available and plan.include_modrinth:
            plan.modrinth_mods.append(mod)
        elif plan.include_local:
            if mod.error:
                raise ExportError(
                    f"Не удалось прочитать мод «{mod.filename}»: {mod.error}")
            plan.archive_mods.append(mod)
        else:
            plan.omitted_mods.append(mod)
    _validate_plan(plan)
    return plan


def build_manifest(plan: ExportPlan, name: str, description: str = "") -> Dict[str, Any]:
    analysis = plan.analysis
    clean_name = (name or "").strip() or (plan.manifest_name or analysis.name or
                                          analysis.instance_id)
    if not clean_name:
        raise ExportError("Не указано название сборки")
    clean_name = clean_name[:200]
    clean_desc = (description or "").strip()[:4000]
    mods: List[Dict[str, Any]] = []
    for mod in plan.modrinth_mods:
        mods.append({
            "name": mod.display_name,
            "filename": mod.filename,
            "enabled": bool(mod.enabled),
            "size": int(mod.size),
            "hashes": dict(mod.hashes),
            "source": {
                "type": "modrinth",
                "project_id": mod.project_id,
                "version_id": mod.version_id,
                "version_number": mod.version_number or "",
            },
            "project_id": mod.project_id,
            "version_id": mod.version_id,
        })
    for mod in plan.archive_mods:
        disk_name = mod.filename + ("" if mod.enabled else ".disabled")
        mods.append({
            "name": mod.display_name,
            "filename": mod.filename,
            "enabled": bool(mod.enabled),
            "size": int(mod.size),
            "hashes": dict(mod.hashes),
            "source": {"type": "archive"},
            "archive_path": f"mods/{disk_name}",
        })
    files: List[Dict[str, Any]] = []
    for f in plan.files:
        files.append({
            "category": f.category,
            "path": f.rel_path,
            "archive_path": f.archive_path,
            "size": int(f.size),
            "sha256": f.sha256,
        })
    sources: List[Dict[str, Any]] = []
    if plan.modrinth_mods:
        sources.append({
            "type": "modrinth",
            "url": "https://modrinth.com",
            "count": len(plan.modrinth_mods),
        })
    if plan.archive_mods:
        sources.append({"type": "archive", "count": len(plan.archive_mods)})
    payload = sum(m.size for m in plan.archive_mods) + sum(f.size for f in plan.files)
    summary = {
        "mods": len(plan.included_mods),
        "modrinth_mods": len(plan.modrinth_mods),
        "archive_mods": len(plan.archive_mods),
        "files": len(plan.files),
        "configs": analysis.config_count,
        "resourcepacks": analysis.resourcepack_count,
        "shaderpacks": analysis.shaderpack_count,
        "extra_files": analysis.extra_file_count,
        "payload_bytes": int(payload),
    }
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "name": clean_name,
        "description": clean_desc,
        "minecraft_version": analysis.mc_version,
        "loader": analysis.loader,
        "loader_version": analysis.loader_version,
        "version_id": analysis.version_id,
        "java_version": int(analysis.java_version),
        "created_at": _iso_now(),
        "launcher": {"name": "Fimple Launcher", "version": paths.app_version()},
        "summary": summary,
        "sources": sources,
        "mods": mods,
        "files": files,
    }


def _copy_file_to_zip(zf: zipfile.ZipFile, arcname: str, source: Path,
                      *, expected_size: int, expected_hashes: Dict[str, str],
                      label: str, on_bytes: Callable[[int], None],
                      cancelled: Optional[CancelFn]) -> None:
    hs = _hashers(expected_hashes.keys())
    written = 0
    try:
        with open(source, "rb") as src:
            with zf.open(arcname, "w", force_zip64=True) as dst:
                while True:
                    _check_cancelled(cancelled)
                    chunk = src.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_FILE or written > expected_size:
                        raise ExportError(
                            f"Файл «{label}» изменился во время экспорта")
                    dst.write(chunk)
                    for h in hs.values():
                        h.update(chunk)
                    on_bytes(len(chunk))
    except OperationCancelled:
        raise
    except ExportError:
        raise
    except Exception as e:
        raise ExportError(f"Не удалось упаковать «{label}»: {e}") from e
    if written != expected_size:
        raise ExportError(f"Файл «{label}» изменился во время экспорта")
    actual = {a: h.hexdigest() for a, h in hs.items()}
    if not _hashes_match(expected_hashes, actual):
        raise ExportError(f"Файл «{label}» изменился во время экспорта "
                          f"(контрольная сумма не совпадает)")


def export_package(plan: ExportPlan, destination: Any, name: str = "",
                   description: str = "", *,
                   progress: Optional[ProgressFn] = None,
                   status: Optional[StatusFn] = None,
                   cancelled: Optional[CancelFn] = None) -> Path:
    dest = Path(destination)
    clean_name = (name or "").strip() or (plan.manifest_name or plan.analysis.name or
                                          plan.analysis.instance_id)
    manifest = build_manifest(plan, clean_name, description)
    manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(manifest_bytes) > MAX_MANIFEST:
        raise ExportError(
            f"manifest.json слишком большой ({_human_size(len(manifest_bytes))})")
    payload_total = sum(m.size for m in plan.archive_mods) + sum(f.size for f in plan.files)
    if payload_total + len(manifest_bytes) > MAX_TOTAL:
        raise ExportError(
            f"Сборка слишком большая: превышен лимит {_human_size(MAX_TOTAL)}")
    entries = 1 + 5 + len(plan.archive_mods) + len(plan.files)
    if entries > MAX_ENTRIES:
        raise ExportError(f"Слишком много файлов для упаковки (лимит {MAX_ENTRIES})")
    if dest.exists() and dest.is_dir():
        raise ExportError("Нельзя сохранить сборку поверх папки")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise ExportError(f"Не удалось создать папку для сохранения: {e}") from e

    tmp = dest.with_name(dest.name + ".part")
    _unlink_quiet(tmp)
    _check_cancelled(cancelled)
    _report_status(status, "prepare")
    _report_progress(progress, 0)

    done_bytes = 0

    def on_bytes(count: int) -> None:
        nonlocal done_bytes
        done_bytes += count
        if payload_total > 0:
            _report_progress(progress, 2 + 97.0 * min(done_bytes, payload_total) / payload_total)
        else:
            _report_progress(progress, 99)

    def write_dir(zf: zipfile.ZipFile, name_: str) -> None:
        zi = zipfile.ZipInfo(name_ + "/")
        zi.external_attr = (0o40755 << 16) | 0x10
        zi.compress_type = zipfile.ZIP_STORED
        zf.writestr(zi, b"")

    try:
        _check_cancelled(cancelled)
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED,
                             compresslevel=6, allowZip64=True) as zf:
            for d in _KNOWN_ROOT_DIRS:
                write_dir(zf, d)
            zf.writestr(MANIFEST_NAME, manifest_bytes)
            _report_status(status, "files")
            _report_progress(progress, 2 if payload_total else 99)
            for mod in plan.archive_mods:
                _check_cancelled(cancelled)
                arcname = f"mods/{mod.filename}" + ("" if mod.enabled else ".disabled")
                _copy_file_to_zip(
                    zf, arcname, mod.path, expected_size=mod.size,
                    expected_hashes=mod.hashes,
                    label=mod.filename, on_bytes=on_bytes, cancelled=cancelled)
            for f in plan.files:
                _check_cancelled(cancelled)
                _copy_file_to_zip(
                    zf, f.archive_path, f.source_path, expected_size=f.size,
                    expected_hashes={"sha256": f.sha256},
                    label=f.rel_path, on_bytes=on_bytes, cancelled=cancelled)
        _check_cancelled(cancelled)
        os.replace(tmp, dest)
        _report_progress(progress, 100)
        return dest
    except OperationCancelled:
        _unlink_quiet(tmp)
        raise
    except FimpleError:
        _unlink_quiet(tmp)
        raise
    except Exception as e:
        _unlink_quiet(tmp)
        raise ExportError(f"Не удалось сохранить сборку: {e}") from e



def _read_manifest_from_zip(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> Dict[str, Any]:
    if info.file_size > MAX_MANIFEST:
        raise PackageError(
            f"manifest.json слишком большой (лимит {_human_size(MAX_MANIFEST)})")
    try:
        with zf.open(info) as f:
            raw = f.read(MAX_MANIFEST + 1)
    except OperationCancelled:
        raise
    except Exception as e:
        raise PackageError(f"Не удалось прочитать manifest.json: {e}") from e
    if len(raw) > MAX_MANIFEST:
        raise PackageError("manifest.json превышает допустимый размер")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise PackageError("manifest.json не является корректным UTF-8") from e
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise PackageError(f"manifest.json повреждён: {e.msg}") from e
    if not isinstance(data, dict):
        raise PackageError("manifest.json должен содержать JSON-объект")
    return data


def _parse_manifest_data(data: Dict[str, Any], archive_path: Path) -> Tuple[
        str, str, str, str, str, str, str, int, List[PackageMod], List[PackageFile]]:
    fmt = str(data.get("format") or "").strip().lower()
    if fmt != FORMAT:
        raise PackageError("Это не сборка Fimple Launcher (поле format не равно «fimple»)")
    fv = data.get("format_version")
    if isinstance(fv, bool) or not isinstance(fv, int):
        raise PackageError("В manifest.json не указан format_version")
    if fv < 1:
        raise PackageError("Некорректная версия формата сборки")
    if fv > FORMAT_VERSION:
        raise PackageError(
            f"Формат сборки v{fv} новее поддерживаемого (v{FORMAT_VERSION}). "
            f"Обновите лаунчер.")

    name_raw = data.get("name")
    if name_raw is None:
        name_raw = ""
    if not isinstance(name_raw, str):
        raise PackageError("Некорректное название сборки в manifest.json")
    name = name_raw.strip()[:200] or archive_path.stem
    desc_raw = data.get("description")
    description = desc_raw.strip()[:4000] if isinstance(desc_raw, str) else ""

    mc_sec = data.get("minecraft")
    if not isinstance(mc_sec, dict):
        mc_sec = {}

    mc_raw = data.get("minecraft_version")
    if mc_raw is None:
        mc_raw = mc_sec.get("version")
    if mc_raw is None:
        mc_raw = mc_sec.get("mc_version")
    if mc_raw is None:
        mc_raw = mc_sec.get("version_id")
    if mc_raw is None:
        mc_raw = mc_sec.get("minecraft_version")
    minecraft_version = _validate_version_token(mc_raw, "версия Minecraft")

    loader_nested: Dict[str, Any] = {}
    loader_raw: Any = data.get("loader")
    if loader_raw is None:
        loader_raw = mc_sec.get("loader")
    if isinstance(loader_raw, dict):
        loader_nested = loader_raw
        loader_raw = (loader_nested.get("type") or loader_nested.get("name")
                      or loader_nested.get("id") or "")
    if loader_raw is None:
        loader_raw = "vanilla"
    if not isinstance(loader_raw, str) or not loader_raw.strip():
        raise PackageError("В manifest.json не указан загрузчик")
    loader = loader_raw.strip().lower()
    label = instmod.LOADER_LABELS.get(loader, loader)
    if loader in instmod.DISABLED_LOADERS:
        raise PackageError(
            f"Загрузчик {label} пока не поддерживается импортом — "
            f"установка этой сборки недоступна")
    if not instmod.loader_enabled(loader) or loader not in instmod.INSTALLERS:
        raise PackageError(f"Неподдерживаемый загрузчик сборки: {label}")

    lv_raw: Any = data.get("loader_version")
    if lv_raw is None:
        lv_raw = mc_sec.get("loader_version")
    if lv_raw is None:
        lv_raw = loader_nested.get("version")
    if lv_raw is None:
        lv_raw = ""
    if loader == "vanilla":
        loader_version = ""
    else:
        loader_version = _validate_version_token(lv_raw, "версия загрузчика")

    vid_raw: Any = data.get("version_id")
    if vid_raw is None:
        vid_raw = mc_sec.get("version_id")
    if vid_raw is None:
        vid_raw = mc_sec.get("installed_version")
    if vid_raw is None or vid_raw == "":
        version_id = ""
    else:
        version_id = _validate_version_token(vid_raw, "version_id")

    expected = expected_version_id(loader, minecraft_version, loader_version)
    if version_id and version_id != expected:
        raise PackageError(
            f"version_id «{version_id}» не соответствует загрузчику "
            f"{label} {loader_version} для Minecraft {minecraft_version} "
            f"(ожидается {expected})")

    jv_raw = data.get("java_version")
    if jv_raw is None:
        jv_raw = mc_sec.get("java_version")
    java_version = 0
    if isinstance(jv_raw, int) and not isinstance(jv_raw, bool) and 1 <= jv_raw <= 100:
        java_version = jv_raw
    else:
        try:
            java_version = javamod.required_java(minecraft_version)
        except Exception:
            java_version = 0

    mods_raw = data.get("mods", [])
    if mods_raw is None:
        mods_raw = []
    if not isinstance(mods_raw, list):
        raise PackageError("Поле mods в manifest.json должно быть списком")
    mods: List[PackageMod] = []
    seen_filenames: Dict[str, str] = {}
    seen_disk: Dict[str, str] = {}
    for idx, item in enumerate(mods_raw):
        if not isinstance(item, dict):
            raise PackageError(f"Мод #{idx + 1}: некорректная запись")
        filename = _validate_mod_filename(item.get("filename"), f"Мод #{idx + 1}")
        label_mod = f"Мод «{filename}»"
        enabled = item.get("enabled", True)
        if not isinstance(enabled, bool):
            raise PackageError(f"{label_mod}: поле enabled должно быть true/false")
        size = item.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size <= 0 or size > MAX_FILE:
            raise PackageError(f"{label_mod}: некорректный размер")
        hashes = _parse_hashes(item.get("hashes"), label_mod)
        disp = item.get("name")
        if not isinstance(disp, str) or not disp.strip():
            disp = filename
        disp = disp.strip()[:200]

        src = item.get("source")
        top_pid = item.get("project_id") or ""
        top_vid = item.get("version_id") or ""
        src_type = ""
        src_pid = src_vid = src_vnum = ""
        if isinstance(src, dict):
            src_type = str(src.get("type") or "").strip().lower()
            src_pid = src.get("project_id") or ""
            src_vid = src.get("version_id") or ""
            src_vnum = src.get("version_number") or ""
        elif isinstance(src, str):
            src_type = src.strip().lower()
        elif src is None:
            src_type = "modrinth" if (top_pid and top_vid) else "archive"
        else:
            raise PackageError(f"{label_mod}: некорректный источник")
        if src_type in ("", "archive", "local", "embedded"):
            if top_pid or top_vid or src_pid or src_vid:
                raise PackageError(
                    f"{label_mod}: идентификаторы Modrinth указаны для встроенного мода")
            arch_raw = item.get("archive_path")
            if not isinstance(arch_raw, str) or not arch_raw:
                raise PackageError(f"{label_mod}: не указан archive_path")
            arch = _normalize_archive_name(arch_raw, label=label_mod)
            parts = arch.split("/")
            if len(parts) != 2 or parts[0] != "mods":
                raise PackageError(f"{label_mod}: archive_path должен быть внутри mods/")
            base = parts[1]
            expected_arch = f"mods/{filename}" + ("" if enabled else ".disabled")
            if base not in (filename, filename + ".disabled") or arch != expected_arch:
                raise PackageError(
                    f"{label_mod}: archive_path не соответствует имени файла")
            mod = PackageMod(name=disp, filename=filename, enabled=enabled,
                             size=size, hashes=hashes, source="archive",
                             archive_path=arch)
        elif src_type == "modrinth":
            if src_pid and top_pid and str(src_pid) != str(top_pid):
                raise PackageError(f"{label_mod}: project_id не совпадает с источником")
            if src_vid and top_vid and str(src_vid) != str(top_vid):
                raise PackageError(f"{label_mod}: version_id не совпадает с источником")
            pid = _validate_modrinth_id(src_pid or top_pid, label_mod, "project_id")
            vid = _validate_modrinth_id(src_vid or top_vid, label_mod, "version_id")
            if item.get("archive_path") not in (None, ""):
                raise PackageError(
                    f"{label_mod}: у мода с источником Modrinth не должно быть archive_path")
            vnum = src_vnum or item.get("version_number") or ""
            if not isinstance(vnum, str):
                vnum = ""
            mod = PackageMod(name=disp, filename=filename, enabled=enabled,
                             size=size, hashes=hashes, source="modrinth",
                             project_id=pid, version_id=vid,
                             version_number=vnum[:100])
        else:
            raise PackageError(f"{label_mod}: неизвестный источник «{src_type}»")

        cf = filename.casefold()
        if cf in seen_filenames:
            raise PackageError(f"Дублируется мод: {filename}")
        seen_filenames[cf] = filename
        disk_cf = mod.disk_name.casefold()
        if disk_cf in seen_disk:
            raise PackageError(
                f"Конфликт имён файлов модов: {seen_disk[disk_cf]} и {mod.disk_name}")
        seen_disk[disk_cf] = mod.disk_name
        mods.append(mod)

    files_raw = data.get("files", [])
    if files_raw is None:
        files_raw = []
    if not isinstance(files_raw, list):
        raise PackageError("Поле files в manifest.json должно быть списком")
    files: List[PackageFile] = []
    for idx, item in enumerate(files_raw):
        if not isinstance(item, dict):
            raise PackageError(f"Файл #{idx + 1}: некорректная запись")
        cat_raw = item.get("category")
        cat_key = _CATEGORY_ALIASES.get(str(cat_raw or "").strip().lower())
        if not cat_key:
            raise PackageError(f"Файл #{idx + 1}: неизвестная категория «{cat_raw}»")
        raw_path = item.get("path")
        if not isinstance(raw_path, str) or not raw_path:
            raise PackageError(f"Файл #{idx + 1}: не указан путь")
        rel = _normalize_archive_name(raw_path, label=f"Файл #{idx + 1}")
        if cat_key == "file":
            first = rel.split("/", 1)[0]
            if _is_protected_root_name(first):
                raise PackageError(
                    f"Файл «{rel}»: путь относится к служебным или личным файлам")
            archive = "files/" + rel
        else:
            prefix = _CATEGORY_INSTANCE_PREFIX[cat_key]
            if not rel.startswith(prefix) or len(rel) <= len(prefix):
                raise PackageError(
                    f"Файл «{rel}»: путь должен находиться в папке {prefix.rstrip('/')}/")
            archive = rel
        arch_raw = item.get("archive_path")
        if not isinstance(arch_raw, str) or not arch_raw:
            raise PackageError(f"Файл «{rel}»: не указан archive_path")
        arch = _normalize_archive_name(arch_raw, label=f"Файл «{rel}»")
        if arch != archive:
            raise PackageError(
                f"Файл «{rel}»: archive_path «{arch}» не соответствует категории")
        size = item.get("size")
        if isinstance(size, bool) or not isinstance(size, int) or size < 0 or size > MAX_FILE:
            raise PackageError(f"Файл «{rel}»: некорректный размер")
        sha = _validate_hex(item.get("sha256"), 64, f"Файл «{rel}»")
        files.append(PackageFile(category=cat_key, path=rel, archive_path=arch,
                                 size=size, sha256=sha))

    return (name, description, minecraft_version, loader, loader_version,
            version_id, expected, java_version, mods, files)


def _inspect_zip_entries(zf: zipfile.ZipFile) -> Tuple[Dict[str, zipfile.ZipInfo],
                                                        set, List[str]]:
    entries = zf.infolist()
    if len(entries) > MAX_ENTRIES:
        raise PackageError(
            f"В архиве слишком много файлов ({len(entries)}, лимит {MAX_ENTRIES})")
    seen: Dict[str, str] = {}
    payload_entries: Dict[str, zipfile.ZipInfo] = {}
    dir_names: set = set()
    dir_paths: List[str] = []
    total_declared = 0
    total_compressed = 0
    for info in entries:
        raw_name = info.filename
        if info.flag_bits & 0x1:
            raise PackageError("Зашифрованные файлы в архиве не поддерживаются")
        mode = (info.external_attr >> 16) & 0xFFFF
        ftype = stat.S_IFMT(mode)
        if ftype == stat.S_IFLNK:
            raise PackageError(f"Символическая ссылка в архиве запрещена: {raw_name[:120]}")
        if ftype and ftype not in (stat.S_IFREG, stat.S_IFDIR):
            raise PackageError(
                f"Специальный файл в архиве запрещён: {raw_name[:120]}")
        raw_is_dir = raw_name.endswith("/")
        is_dir = raw_is_dir or (ftype == stat.S_IFDIR and info.file_size == 0)
        norm = _normalize_archive_name(raw_name, is_dir=raw_is_dir)
        cf = norm.casefold()
        if cf in seen:
            raise PackageError(f"Дублирующийся путь в архиве: {norm}")
        seen[cf] = norm
        if is_dir:
            if info.file_size != 0:
                raise PackageError(f"Папка в архиве имеет ненулевой размер: {norm}")
            dir_names.add(norm)
            dir_paths.append(norm)
            continue
        if info.file_size < 0 or info.file_size > MAX_FILE:
            raise PackageError(f"Файл «{norm}» превышает допустимый размер")
        if info.file_size > 0 and info.compress_size <= 0:
            raise PackageError(f"Подозрительный файл в архиве: {norm}")
        if info.file_size >= RATIO_MIN_SIZE:
            ratio = info.file_size / max(info.compress_size, 1)
            if ratio > MAX_RATIO:
                raise PackageError(
                    f"Подозрительная степень сжатия файла «{norm}» "
                    f"({ratio:.0f}:1) — архив отклонён")
        total_declared += info.file_size
        total_compressed += max(0, info.compress_size)
        if total_declared > MAX_TOTAL:
            raise PackageError(
                f"Распакованный размер сборки превышает лимит {_human_size(MAX_TOTAL)}")
        payload_entries[norm] = info
    if (total_declared >= TOTAL_RATIO_MIN_SIZE and total_compressed > 0
            and total_declared / total_compressed > MAX_RATIO):
        raise PackageError("Подозрительная степень сжатия архива — сборка отклонена")
    if MANIFEST_NAME not in payload_entries:
        raise PackageError("В архиве нет manifest.json — это не сборка .fimple")
    return payload_entries, dir_names, dir_paths


def _verify_entries_deep(zf: zipfile.ZipFile, info: PackageInfo,
                         payload_entries: Dict[str, zipfile.ZipInfo],
                         *, progress: Optional[ProgressFn] = None,
                         cancelled: Optional[CancelFn] = None) -> None:
    checks: List[Tuple[str, zipfile.ZipInfo, int, Dict[str, str], str]] = []
    for mod in info.mods:
        if mod.source != "archive":
            continue
        zi = payload_entries.get(mod.archive_path)
        if zi is None:
            raise PackageError(f"В архиве отсутствует мод: {mod.filename}")
        checks.append((mod.archive_path, zi, mod.size, dict(mod.hashes),
                       f"мод «{mod.filename}»"))
    for f in info.files:
        zi = payload_entries.get(f.archive_path)
        if zi is None:
            raise PackageError(f"В архиве отсутствует файл: {f.path}")
        checks.append((f.archive_path, zi, f.size, {"sha256": f.sha256},
                       f"файл «{f.path}»"))
    total = sum(size for _p, _zi, size, _h, _l in checks)
    done = 0
    _report_progress(progress, 0)
    for path, zi, expected_size, expected_hashes, label in checks:
        _check_cancelled(cancelled)
        hs = _hashers(expected_hashes.keys())
        count = 0
        try:
            with zf.open(zi) as src:
                while True:
                    _check_cancelled(cancelled)
                    chunk = src.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    count += len(chunk)
                    if count > expected_size:
                        raise PackageError(
                            f"Размер {label} превышает заявленный в manifest.json")
                    for h in hs.values():
                        h.update(chunk)
                    done += len(chunk)
                    if total > 0:
                        _report_progress(progress, 100.0 * done / total)
        except OperationCancelled:
            raise
        except PackageError:
            raise
        except Exception as e:
            raise PackageError(f"Архив повреждён ({label}): {e}") from e
        if count != expected_size:
            raise PackageError(
                f"Размер {label} не совпадает с manifest.json "
                f"({count} вместо {expected_size})")
        actual = {a: h.hexdigest() for a, h in hs.items()}
        if not _hashes_match(expected_hashes, actual):
            raise PackageError(
                f"Контрольная сумма не совпадает: {label}")
    _report_progress(progress, 100)


def inspect_package(package_path: Any, deep: bool = False, *,
                    progress: Optional[ProgressFn] = None,
                    status: Optional[StatusFn] = None,
                    cancelled: Optional[CancelFn] = None) -> PackageInfo:
    src = Path(package_path)
    _check_cancelled(cancelled)
    try:
        st = src.stat()
    except OSError as e:
        raise PackageError(f"Не удалось открыть файл сборки: {e}") from e
    if not src.is_file():
        raise PackageError("Указанный путь не является файлом сборки")
    if st.st_size <= 0:
        raise PackageError("Файл сборки пуст")
    if st.st_size > MAX_PACKAGE_SIZE:
        raise PackageError(
            f"Файл сборки слишком большой ({_human_size(st.st_size)})")
    try:
        zf = zipfile.ZipFile(src, "r")
    except (zipfile.BadZipFile, OSError) as e:
        raise PackageError(
            "Не удалось открыть архив .fimple: файл повреждён или не является ZIP") from e
    with zf:
        payload_entries, dir_names, dir_paths = _inspect_zip_entries(zf)
        manifest_info = payload_entries[MANIFEST_NAME]
        data = _read_manifest_from_zip(zf, manifest_info)
        (name, description, mc_version, loader, loader_version, version_id,
         expected, java_version, mods, files) = _parse_manifest_data(data, src)

        referenced: Dict[str, Tuple[int, str, Optional[Dict[str, str]]]] = {}

        def add_ref(archive_name: str, size: int, label: str,
                    hashes: Optional[Dict[str, str]] = None) -> None:
            cf = archive_name.casefold()
            if cf in referenced:
                raise PackageError(f"Дублируется ссылка на файл в архиве: {archive_name}")
            referenced[cf] = (size, label, hashes)
            if archive_name not in payload_entries:
                raise PackageError(
                    f"В архиве отсутствует {label} ({archive_name})")
            zi = payload_entries[archive_name]
            if zi.file_size != size:
                raise PackageError(
                    f"Размер {label} в архиве не совпадает с manifest.json")

        for mod in mods:
            if mod.source == "archive":
                add_ref(mod.archive_path, mod.size, f"мод «{mod.filename}»", mod.hashes)
        for f in files:
            add_ref(f.archive_path, f.size, f"файл «{f.path}»", {"sha256": f.sha256})

        for norm in payload_entries:
            if norm == MANIFEST_NAME:
                continue
            if norm.casefold() not in referenced:
                raise PackageError(f"Архив содержит неописанный файл: {norm}")

        referenced_paths = [k for k in payload_entries if k != MANIFEST_NAME]
        for d in dir_paths:
            if d in _KNOWN_ROOT_DIRS:
                continue
            prefix = d + "/"
            if not any(p.startswith(prefix) for p in referenced_paths):
                raise PackageError(f"Архив содержит неописанную папку: {d}")

        target_paths: List[str] = []
        for mod in mods:
            target_paths.append(f"mods/{mod.disk_name}")
        for f in files:
            target_paths.append(f.path)
        conflict = _find_tree_conflict(target_paths)
        if conflict:
            raise PackageError(f"Конфликт путей в сборке: {conflict}")

        target_set = {p.casefold() for p in target_paths}
        for d in dir_paths:
            if d in _KNOWN_ROOT_DIRS:
                continue
            cf = d.casefold()
            if cf in target_set:
                raise PackageError(
                    f"Конфликт путей в сборке: папка «{d}» совпадает с файлом")
            parts = d.split("/")
            for i in range(1, len(parts)):
                anc = "/".join(parts[:i]).casefold()
                if anc in target_set:
                    raise PackageError(
                        f"Конфликт путей в сборке: файл «{anc}» и папка «{d}»")

        payload_size = sum(zi.file_size for norm, zi in payload_entries.items()
                           if norm != MANIFEST_NAME)
        info = PackageInfo(
            path=src,
            name=name,
            description=description,
            minecraft_version=mc_version,
            loader=loader,
            loader_version=loader_version,
            version_id=version_id,
            expected_version_id=expected,
            java_version=java_version,
            mods=mods,
            files=files,
            manifest=data,
            archive_size=st.st_size,
            payload_size=payload_size,
            created_at=str(data.get("created_at") or ""),
            launcher=data.get("launcher") if isinstance(data.get("launcher"), dict) else {},
        )
        if deep:
            _report_status(status, "verify")
            _verify_entries_deep(zf, info, payload_entries, progress=progress,
                                 cancelled=cancelled)
            info.deep_verified = True
        return info



def failures_file(inst_dir: Path) -> Path:
    return Path(inst_dir) / FAILURES_FILE


def load_import_failures(inst_dir: Any) -> List[ImportFailure]:
    p = failures_file(Path(inst_dir))
    data = utils.read_json(p, None)
    if data is None:
        return []
    raw_list = data.get("failures") if isinstance(data, dict) else data
    if not isinstance(raw_list, list):
        return []
    out: List[ImportFailure] = []
    for item in raw_list:
        try:
            out.append(ImportFailure.from_dict(item))
        except Exception as e:
            utils.log(f"Fimple: пропущена повреждённая запись об ошибке мода: {e}", "WARN")
    return out


def save_import_failures(inst_dir: Any, failures: Sequence[ImportFailure]) -> None:
    p = failures_file(Path(inst_dir))
    if not failures:
        _unlink_quiet(p)
        return
    data = {
        "version": 1,
        "updated_at": _iso_now(),
        "failures": [f.to_dict() for f in failures],
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    utils.write_json(p, data)



def _extract_entry(zf: zipfile.ZipFile, zi: zipfile.ZipInfo, dest: Path, *,
                   expected_size: int, expected_hashes: Dict[str, str],
                   label: str, on_bytes: Optional[Callable[[int], None]] = None,
                   cancelled: Optional[CancelFn] = None) -> None:
    _check_cancelled(cancelled)
    parent = dest.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise PackageError(f"Не удалось создать папку для {label}: {e}") from e
    tmp: Optional[Path] = None
    hs = _hashers(expected_hashes.keys())
    count = 0
    try:
        with tempfile.NamedTemporaryFile(prefix=".fimple-", suffix=".part",
                                         dir=str(parent), delete=False) as tf:
            tmp = Path(tf.name)
            try:
                with zf.open(zi) as src:
                    while True:
                        _check_cancelled(cancelled)
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        count += len(chunk)
                        if count > expected_size or count > MAX_FILE:
                            raise PackageError(
                                f"Размер {label} превышает заявленный в manifest.json")
                        tf.write(chunk)
                        for h in hs.values():
                            h.update(chunk)
                        if on_bytes is not None:
                            on_bytes(len(chunk))
            except OperationCancelled:
                raise
            except PackageError:
                raise
            except Exception as e:
                raise PackageError(f"Архив повреждён ({label}): {e}") from e
        if count != expected_size:
            raise PackageError(
                f"Размер {label} не совпадает с manifest.json "
                f"({count} вместо {expected_size})")
        actual = {a: h.hexdigest() for a, h in hs.items()}
        if not _hashes_match(expected_hashes, actual):
            raise PackageError(f"Контрольная сумма не совпадает: {label}")
        os.replace(tmp, dest)
        tmp = None
    finally:
        if tmp is not None:
            _unlink_quiet(tmp)


def _select_version_file(version: modrinth.ModVersion, hashes: Dict[str, str],
                         size: int) -> Optional[Dict[str, Any]]:
    if not version.files:
        return None
    matched = [f for f in version.files if _file_hashes_match(f, hashes, size)]
    if matched:
        primary = [f for f in matched if f.get("primary")]
        chosen = primary[0] if primary else matched[0]
        return chosen
    shared_any = False
    for f in version.files:
        fh = f.get("hashes") if isinstance(f.get("hashes"), dict) else {}
        if any(str(fh.get(a) or "").strip() and str(hashes.get(a) or "").strip()
               for a in ("sha1", "sha256", "sha512")):
            shared_any = True
            break
    if shared_any:
        return None
    primary = [x for x in version.files if x.get("primary")]
    return (primary or version.files)[0]


def _download_modrinth_mod(inst_path: Path, mod: PackageMod, *,
                           progress: Optional[ProgressFn] = None,
                           cancelled: Optional[CancelFn] = None) -> Path:
    if not mod.project_id or not mod.version_id:
        raise FimpleError("Не указаны идентификаторы Modrinth")
    try:
        filename = _validate_mod_filename(mod.filename)
    except PackageError as e:
        raise FimpleError(str(e)) from e
    if mod.size <= 0 or not mod.hashes:
        raise FimpleError("В сборке нет контрольных сумм для этого мода")
    _check_cancelled(cancelled)
    version = modrinth.fetch_version(mod.version_id)
    if version.id != mod.version_id:
        raise FimpleError(
            f"Modrinth вернул другую версию мода (ожидалась {mod.version_id})")
    if version.project_id != mod.project_id:
        raise FimpleError(
            f"Project ID не совпадает: в сборке {mod.project_id}, "
            f"в Modrinth {version.project_id}")
    file_info = _select_version_file(version, mod.hashes, mod.size)
    if file_info is None:
        raise FimpleError(
            "Файл этой версии на Modrinth не совпадает с контрольными суммами сборки")
    url = str(file_info.get("url") or "")
    if not (url.startswith("https://") or url.startswith("http://")):
        raise FimpleError("Modrinth вернул некорректную ссылку на файл")
    _check_cancelled(cancelled)
    disk_name = mod.disk_name
    info = dict(file_info)
    info["filename"] = disk_name
    mods_dir = inst_path / "mods"
    try:
        target = _safe_join(inst_path, f"mods/{disk_name}")
    except PackageError as e:
        raise FimpleError(str(e)) from e
    if target.resolve(strict=False).parent != mods_dir.resolve(strict=False):
        raise FimpleError("Некорректный путь файла мода")

    def download_progress(_downloaded: int, _total: int, percent: int) -> None:
        _report_progress(progress, percent)

    try:
        downloaded = modrinth.download_file(
            info, mods_dir,
            progress=download_progress,
            cancelled=(lambda: bool(cancelled and cancelled())),
        )
    except OperationCancelled:
        raise
    except Exception as e:
        msg = str(e) or type(e).__name__
        if "отменена" in msg.lower():
            raise OperationCancelled(CANCEL_MESSAGE) from e
        raise FimpleError(f"Не удалось скачать мод: {msg}") from e
    _check_cancelled(cancelled)
    try:
        hashes, size, _ = _hash_file(downloaded, mod.hashes.keys(), cancelled=cancelled)
    except OperationCancelled:
        _unlink_quiet(downloaded)
        raise
    except Exception as e:
        _unlink_quiet(downloaded)
        raise FimpleError(f"Не удалось проверить скачанный мод: {e}") from e
    if size != mod.size or not _hashes_match(mod.hashes, hashes):
        _unlink_quiet(downloaded)
        raise FimpleError(
            "Контрольная сумма скачанного мода не совпадает с указанной в сборке")
    try:
        modrinth.update_mod_metadata(inst_path, {
            filename: {
                "project_id": mod.project_id,
                "icon": "",
                "icon_checked": False,
                "title": mod.name or filename,
                "version": version.version_number or mod.version_number or "",
                "version_id": mod.version_id,
            }
        })
    except Exception as e:
        utils.log(f"Fimple: не удалось сохранить метаданные мода {filename}: {e}", "WARN")
    _report_progress(progress, 100)
    return downloaded


def _download_failure_mod(inst_path: Path, failure: ImportFailure, *,
                          progress: Optional[ProgressFn] = None,
                          cancelled: Optional[CancelFn] = None) -> Path:
    return _download_modrinth_mod(inst_path, failure.to_package_mod(),
                                  progress=progress, cancelled=cancelled)


def _cleanup_instance(inst_path: Path) -> None:
    try:
        if inst_path.exists():
            shutil.rmtree(inst_path, ignore_errors=True)
    except OSError:
        pass
    try:
        instmod.repo().invalidate()
    except Exception:
        pass


def _sanitize_instance_candidate(name: str) -> str:
    try:
        cand = instmod.sanitize_id(name or "")
    except Exception:
        cand = ""
    cand = (cand or "").strip().strip(".")
    if not cand:
        return ""
    if cand.split(".")[0].strip().upper() in _RESERVED_WINDOWS_NAMES:
        cand = "_" + cand
    if len(cand) > 64:
        cand = cand[:64]
    if cand.strip(".") == "":
        return ""
    return cand


def make_instance_id(name: str) -> str:
    return _sanitize_instance_candidate(name)


def instance_id_available(instance_id: str) -> bool:
    candidate = _sanitize_instance_candidate(instance_id)
    if not candidate:
        return False
    try:
        instmod.repo().invalidate()
        if instmod.repo().get(candidate) is not None:
            return False
    except Exception:
        pass
    try:
        if (paths.instances_dir() / candidate).exists():
            return False
    except OSError:
        return False
    return True


def suggest_instance_id(name: str) -> str:
    base = _sanitize_instance_candidate(name) or "modpack"
    if instance_id_available(base):
        return base
    for i in range(2, 1000):
        suffix = f"-{i}"
        candidate = base[: max(1, 64 - len(suffix))] + suffix
        if instance_id_available(candidate):
            return candidate
    return base[:48] + "-" + _iso_now().replace("-", "").replace(":", "")[-10:]


def import_package(package_path: Any, instance_id: Optional[str] = None, *,
                   progress: Optional[ProgressFn] = None,
                   status: Optional[StatusFn] = None,
                   cancelled: Optional[CancelFn] = None) -> ImportResult:
    _check_cancelled(cancelled)
    _report_status(status, "verify")
    _report_progress(progress, 0)

    def verify_progress(p: int) -> None:
        _report_progress(progress, 8.0 * max(0, min(100, int(p))) / 100.0)

    info = inspect_package(package_path, deep=True, progress=verify_progress,
                           status=lambda _key: None, cancelled=cancelled)
    _check_cancelled(cancelled)
    _report_progress(progress, 8)

    if instance_id is None or str(instance_id).strip() == "":
        wanted = suggest_instance_id(info.name)
    else:
        wanted = _sanitize_instance_candidate(str(instance_id))
        if not wanted:
            raise FimpleError("Некорректное имя экземпляра")
    _report_status(status, "prepare")
    _report_progress(progress, 8)
    try:
        instmod.repo().invalidate()
        if instmod.repo().get(wanted) is not None:
            raise InstanceExistsError(
                f"Экземпляр «{wanted}» уже существует — выберите другое имя")
    except InstanceExistsError:
        raise
    except Exception:
        pass
    inst_path = paths.instances_dir() / wanted
    if inst_path.exists():
        raise InstanceExistsError(
            f"Экземпляр «{wanted}» уже существует — выберите другое имя")
    created_dir = False
    try:
        try:
            inst_path.mkdir(parents=False, exist_ok=False)
        except FileExistsError as e:
            raise InstanceExistsError(
                f"Экземпляр «{wanted}» уже существует — выберите другое имя") from e
        except OSError as e:
            raise FimpleError(f"Не удалось создать папку экземпляра: {e}") from e
        created_dir = True
        _report_progress(progress, 10)
        _check_cancelled(cancelled)

        base_mc = info.minecraft_version
        loader = info.loader
        loader_version = info.loader_version
        expected_vid = info.expected_version_id or expected_version_id(
            loader, base_mc, loader_version)

        _report_status(status, "minecraft")
        _report_progress(progress, 10)
        if not _installed_version_ok(base_mc):
            _check_cancelled(cancelled)
            try:
                instmod.install_vanilla(
                    base_mc, progress=_mll_progress(progress, 10, 22, cancelled),
                    status=None, log_cb=None)
            except OperationCancelled:
                raise
            except Exception as e:
                raise FimpleError(
                    f"Не удалось установить Minecraft {base_mc}: {e}") from e
        if not _installed_version_ok(base_mc):
            raise FimpleError(
                f"Minecraft {base_mc} не установлен после завершения установки")
        _check_cancelled(cancelled)
        _report_progress(progress, 32)

        _report_status(status, "loader")
        _report_progress(progress, 32)
        if loader == "vanilla":
            installed_vid = base_mc
        else:
            if info.version_id and info.version_id != expected_vid:
                raise PackageError(
                    f"version_id «{info.version_id}» не совпадает с ожидаемой "
                    f"версией {expected_vid}")
            if _installed_version_ok(expected_vid):
                installed_vid = expected_vid
            else:
                _check_cancelled(cancelled)
                try:
                    installed_vid = instmod.install_loader(
                        loader, base_mc, loader_version,
                        progress=_mll_progress(progress, 32, 18, cancelled),
                        status=None, log_cb=None)
                except OperationCancelled:
                    raise
                except Exception as e:
                    label = instmod.LOADER_LABELS.get(loader, loader)
                    raise FimpleError(
                        f"Не удалось установить {label} {loader_version} "
                        f"для Minecraft {base_mc}: {e}") from e
                installed_vid = str(installed_vid or "")
                if not _installed_version_ok(installed_vid):
                    if _installed_version_ok(expected_vid):
                        installed_vid = expected_vid
                    else:
                        raise FimpleError(
                            f"Загрузчик установлен, но версия «{installed_vid}» "
                            f"не найдена в папке versions")
            if info.version_id and installed_vid != info.version_id:
                raise FimpleError(
                    f"Установленная версия «{installed_vid}» не совпадает с "
                    f"указанной в сборке «{info.version_id}»")
        _check_cancelled(cancelled)
        _report_progress(progress, 50)

        try:
            inst = instmod.repo().create(wanted, installed_vid, loader)
        except Exception as e:
            raise FimpleError(f"Не удалось создать экземпляр «{wanted}»: {e}") from e

        failures: List[ImportFailure] = []
        downloaded_count = 0
        extracted_count = 0
        restored_files = 0

        _report_status(status, "mods")
        _report_progress(progress, 50)
        mods = list(info.mods)
        n_mods = len(mods)
        for idx, mod in enumerate(mods):
            _check_cancelled(cancelled)
            slice_start = 50.0 + 35.0 * idx / n_mods if n_mods else 85.0
            slice_span = 35.0 / n_mods if n_mods else 0.0
            if mod.source == "archive":
                try:
                    with zipfile.ZipFile(info.path, "r") as zf:
                        try:
                            zi = zf.getinfo(mod.archive_path)
                        except KeyError as e:
                            raise PackageError(
                                f"В архиве отсутствует мод: {mod.filename}") from e
                        dest = _safe_join(inst_path, f"mods/{mod.disk_name}")
                        _extract_entry(
                            zf, zi, dest, expected_size=mod.size,
                            expected_hashes=mod.hashes,
                            label=f"мод «{mod.filename}»",
                            on_bytes=_bytes_progress(
                                progress, slice_start, slice_span, mod.size),
                            cancelled=cancelled)
                    extracted_count += 1
                    _report_progress(progress, slice_start + slice_span)
                except OperationCancelled:
                    raise
                except PackageError:
                    raise
                except Exception as e:
                    raise PackageError(
                        f"Не удалось распаковать мод «{mod.filename}»: {e}") from e
            else:
                try:
                    _download_modrinth_mod(
                        inst_path, mod,
                        progress=_range_progress(progress, slice_start, slice_span),
                        cancelled=cancelled)
                    downloaded_count += 1
                except OperationCancelled:
                    raise
                except Exception as e:
                    err = str(e) or type(e).__name__
                    utils.log(
                        f"Fimple: мод {mod.filename} ({mod.project_id}/{mod.version_id}) "
                        f"не загружен: {err}", "WARN")
                    failures.append(ImportFailure(
                        name=mod.name, filename=mod.filename,
                        project_id=mod.project_id, version_id=mod.version_id,
                        version_number=mod.version_number, enabled=mod.enabled,
                        size=mod.size, hashes=dict(mod.hashes), error=err[:500]))
                _report_progress(progress, slice_start + slice_span)
        _report_progress(progress, 85)
        _check_cancelled(cancelled)

        _report_status(status, "files")
        _report_progress(progress, 85)
        files = list(info.files)
        total_file_bytes = sum(f.size for f in files)
        done_file_bytes = 0
        with zipfile.ZipFile(info.path, "r") as zf:
            for f in files:
                _check_cancelled(cancelled)
                try:
                    zi = zf.getinfo(f.archive_path)
                except KeyError as e:
                    raise PackageError(
                        f"В архиве отсутствует файл: {f.path}") from e
                dest = _safe_join(inst_path, f.path)
                if dest.exists() and dest.is_dir():
                    raise PackageError(
                        f"Нельзя восстановить файл «{f.path}»: путь занят папкой")

                def on_file_bytes(count: int) -> None:
                    nonlocal done_file_bytes
                    done_file_bytes += count
                    if total_file_bytes > 0:
                        _report_progress(
                            progress,
                            85 + 14.5 * min(done_file_bytes, total_file_bytes) / total_file_bytes)
                    else:
                        _report_progress(progress, 99)

                _extract_entry(
                    zf, zi, dest, expected_size=f.size,
                    expected_hashes={"sha256": f.sha256},
                    label=f"файл «{f.path}»",
                    on_bytes=on_file_bytes, cancelled=cancelled)
                restored_files += 1
        _report_progress(progress, 100)

        if failures:
            try:
                save_import_failures(inst.path, failures)
            except Exception as e:
                utils.log(f"Fimple: не удалось сохранить список ошибок модов: {e}",
                          "WARN")
        _report_status(status, "done")
        _report_progress(progress, 100)
        return ImportResult(
            instance=inst, package_name=info.name, failures=failures,
            downloaded_mods=downloaded_count, extracted_mods=extracted_count,
            restored_files=restored_files)
    except OperationCancelled:
        if created_dir:
            _cleanup_instance(inst_path)
        raise
    except Exception:
        if created_dir:
            _cleanup_instance(inst_path)
        raise


def _mll_progress(progress: Optional[ProgressFn], start: float, span: float,
                  cancelled: Optional[CancelFn]) -> Callable[[int, int, int], None]:
    def cb(_value: int, _maximum: int, percent: int) -> None:
        _check_cancelled(cancelled)
        _report_progress(progress, start + span * max(0, min(100, int(percent))) / 100.0)
    return cb


def _bytes_progress(progress: Optional[ProgressFn], start: float,
                    span: float, total_size: int) -> Callable[[int], None]:
    total = max(0, int(total_size or 0))
    state = {"done": 0}

    def cb(count: int) -> None:
        state["done"] += max(0, int(count or 0))
        if total > 0:
            value = start + span * min(state["done"], total) / total
        else:
            value = start
        _report_progress(progress, value)

    return cb


def retry_failed_mods(instance: Any, *,
                      progress: Optional[ProgressFn] = None,
                      status: Optional[StatusFn] = None,
                      cancelled: Optional[CancelFn] = None) -> RetryResult:
    if isinstance(instance, str):
        inst_id = instance
        obj = None
        try:
            obj = instmod.repo().get(inst_id)
        except Exception:
            obj = None
        inst_path = obj.path if obj is not None else paths.instances_dir() / inst_id
    else:
        inst_id = getattr(instance, "id", "")
        inst_path = getattr(instance, "path", paths.instances_dir() / inst_id)
    failures = load_import_failures(inst_path)
    if not failures:
        _report_status(status, "done")
        _report_progress(progress, 100)
        return RetryResult(instance_id=inst_id, fixed=0, failures=[])
    _report_status(status, "retry")
    _report_progress(progress, 0)
    _check_cancelled(cancelled)
    _report_progress(progress, 5)
    _report_status(status, "mods")
    remaining: List[ImportFailure] = []
    fixed = 0
    total = len(failures)
    for idx, failure in enumerate(failures):
        rest = list(failures[idx + 1:])
        slice_start = 5.0 + 95.0 * idx / total
        slice_span = 95.0 / total
        try:
            _check_cancelled(cancelled)
            _download_failure_mod(
                inst_path, failure,
                progress=_range_progress(progress, slice_start, slice_span),
                cancelled=cancelled)
            fixed += 1
            try:
                save_import_failures(inst_path, remaining + rest)
            except Exception as e:
                utils.log(f"Fimple: не удалось обновить список ошибок модов: {e}", "WARN")
        except OperationCancelled:
            try:
                save_import_failures(inst_path, remaining + [failure] + rest)
            except Exception:
                pass
            raise
        except Exception as e:
            err = str(e) or type(e).__name__
            utils.log(
                f"Fimple: повторная загрузка {failure.filename} не удалась: {err}",
                "WARN")
            updated = replace(failure, error=err[:500])
            remaining.append(updated)
            try:
                save_import_failures(inst_path, remaining + rest)
            except Exception as e2:
                utils.log(f"Fimple: не удалось обновить список ошибок модов: {e2}",
                          "WARN")
        _report_progress(progress, slice_start + slice_span)
    try:
        save_import_failures(inst_path, remaining)
    except Exception as e:
        utils.log(f"Fimple: не удалось сохранить список ошибок модов: {e}", "WARN")
    _report_status(status, "done")
    _report_progress(progress, 100)
    return RetryResult(instance_id=inst_id, fixed=fixed, failures=remaining)
