from __future__ import annotations

import errno
import hashlib
import hmac
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urljoin, urlsplit

from . import fimple, instances as instmod, paths, utils
from .config import get_config

EXTENSION = ".mrpack"
MANIFEST_NAME = "modrinth.index.json"
FORMAT_VERSION = 1
SUPPORTED_GAME = "minecraft"

OVERRIDE_ROOTS = ("overrides", "client-overrides", "server-overrides")
APPLIED_OVERRIDE_ROOTS = ("overrides", "client-overrides")

MAX_ENTRIES = 20_000
MAX_MANIFEST = 4 * 1024 * 1024
MAX_FILE = 1024 * 1024 * 1024
MAX_TOTAL = 4 * 1024 * 1024 * 1024
MAX_ARCHIVE_SIZE = MAX_TOTAL + 128 * 1024 * 1024
RATIO_MIN_SIZE = 8 * 1024 * 1024
MAX_RATIO = 1000
TOTAL_RATIO_MIN_SIZE = 64 * 1024 * 1024
CHUNK_SIZE = 256 * 1024
MAX_REDIRECTS = 5
DOWNLOAD_TIMEOUT = (15, 60)

ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "cdn.modrinth.com",
    "cdn-raw.modrinth.com",
    "api.modrinth.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "raw.githubusercontent.com",
    "codeload.github.com",
    "maven.minecraftforge.net",
    "files.minecraftforge.net",
    "maven.neoforged.net",
    "maven.fabricmc.net",
    "meta.fabricmc.net",
})

LOADER_KEYS = {
    "fabric-loader": "fabric",
    "forge": "forge",
    "neoforge": "neoforge",
    "quilt-loader": "quilt",
}

ALLOWED_ENV_VALUES = ("required", "optional", "unsupported")
HASH_LENGTHS = {"sha1": 40, "sha512": 128}
OPTIONAL_HASH_LENGTHS = {"sha256": 64}

_RESERVED_WINDOWS_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *{f"COM{i}" for i in range(1, 10)},
    *{f"LPT{i}" for i in range(1, 10)},
}
_INVALID_NAME_CHARS = set('<>:"/\\|?*')

_PROTECTED_ROOT_FILES = {
    "instance.json",
    "fimple_import_failures.json",
    "modrinth_mods.json",
    "modrinth_shaders.json",
    "modrinth_resourcepacks.json",
}

_PROGRESS_CALLBACK = Callable[[int, int, int], None]
_STATUS_CALLBACK = Callable[[str], None]
_DETAIL_CALLBACK = Callable[[str], None]
_CANCEL_CALLBACK = Callable[[], bool]


class MrpackError(RuntimeError):
    pass


class OperationCancelled(MrpackError):
    pass


class InstanceExistsError(MrpackError):
    pass


class _DiskSpaceError(MrpackError):
    pass


def _t(key: str, *args) -> str:
    return get_config().t(key, *args)


def _check_cancelled(cancelled: Optional[_CANCEL_CALLBACK]) -> None:
    if cancelled is not None and cancelled():
        raise OperationCancelled(_t("mrp_cancelled"))


def _report_status(status: Optional[_STATUS_CALLBACK], key: str) -> None:
    if status is not None:
        status(key)


def _report_detail(detail: Optional[_DETAIL_CALLBACK], text: str) -> None:
    if detail is not None:
        detail(text)


def _report_progress(progress: Optional[_PROGRESS_CALLBACK], done: int,
                     total: int, percent: float) -> None:
    if progress is not None:
        progress(max(0, int(done)), max(0, int(total)),
                 max(0, min(100, int(percent))))


def _short(value: Any, limit: int = 180) -> str:
    text = str(value or "").replace("\n", " ").replace("\r", " ").strip()
    if len(text) > limit:
        return text[:limit - 1] + "…"
    return text


def _unlink_quiet(path: Optional[Path]) -> None:
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


@dataclass
class MrpackFile:
    path: str
    hashes: Dict[str, str]
    downloads: List[str]
    file_size: Optional[int] = None
    client_env: str = "required"
    server_env: str = ""
    index: int = 0

    @property
    def is_required(self) -> bool:
        return self.client_env == "required"

    @property
    def is_optional(self) -> bool:
        return self.client_env == "optional"

    @property
    def is_unsupported(self) -> bool:
        return self.client_env == "unsupported"


@dataclass
class MrpackInfo:
    path: Path
    name: str
    summary: str
    version_id: str
    format_version: int
    game: str
    minecraft_version: str
    loader: str
    loader_version: str
    loader_key: str
    dependencies: Dict[str, str]
    files: List[MrpackFile] = field(default_factory=list)
    archive_size: int = 0
    overrides_size: int = 0
    overrides_count: int = 0

    @property
    def required_files(self) -> List[MrpackFile]:
        return [f for f in self.files if f.is_required]

    @property
    def optional_files(self) -> List[MrpackFile]:
        return [f for f in self.files if f.is_optional]

    @property
    def unsupported_files(self) -> List[MrpackFile]:
        return [f for f in self.files if f.is_unsupported]

    @property
    def required_count(self) -> int:
        return len(self.required_files)

    @property
    def optional_count(self) -> int:
        return len(self.optional_files)

    @property
    def unsupported_count(self) -> int:
        return len(self.unsupported_files)

    @property
    def total_files(self) -> int:
        return len(self.files)


@dataclass
class MrpackResult:
    instance: instmod.Instance
    modpack_name: str = ""
    version_id: str = ""
    downloaded_files: int = 0
    applied_overrides: int = 0
    skipped_files: int = 0

    @property
    def instance_id(self) -> str:
        return self.instance.id


def _validate_component(part: str, raw: str) -> None:
    if not part or part in (".", ".."):
        raise MrpackError(_t("mrp_err_path_traversal", _short(raw)))
    if len(part) > 255:
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    if part != part.strip() or part.endswith("."):
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    for ch in part:
        code = ord(ch)
        if (code < 32 or code == 127 or 0xD800 <= code <= 0xDFFF
                or ch in _INVALID_NAME_CHARS):
            raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    stem = part.split(".")[0].strip().upper()
    if stem in _RESERVED_WINDOWS_NAMES:
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))


def normalize_relative_path(raw: Any, *, is_dir: bool = False) -> str:
    if not isinstance(raw, str):
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    name = raw
    if not name or len(name) > 1000:
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in name):
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    if "\\" in name:
        raise MrpackError(_t("mrp_err_path_backslash", _short(raw)))
    if name.startswith("/"):
        raise MrpackError(_t("mrp_err_path_absolute", _short(raw)))
    if re.match(r"^[A-Za-z]:", name):
        raise MrpackError(_t("mrp_err_path_drive", _short(raw)))
    if is_dir:
        if name.endswith("/"):
            name = name[:-1]
    elif name.endswith("/"):
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    if not name or name.endswith("/") or "//" in name:
        raise MrpackError(_t("mrp_err_path_unsafe", _short(raw)))
    parts = name.split("/")
    for part in parts:
        _validate_component(part, raw)
    return "/".join(parts)


def _ensure_not_protected_target(rel_path: str) -> None:
    if "/" not in rel_path and rel_path.casefold() in _PROTECTED_ROOT_FILES:
        raise MrpackError(_t("mrp_err_path_protected", _short(rel_path)))


def _safe_join(root: Path, rel_path: str) -> Path:
    parts = rel_path.split("/")
    target = root.joinpath(*parts)
    try:
        root_resolved = root.resolve(strict=False)
        resolved = target.resolve(strict=False)
    except (OSError, RuntimeError, ValueError) as e:
        raise MrpackError(_t("mrp_err_path_outside", _short(rel_path))) from e
    if resolved == root_resolved or not resolved.is_relative_to(root_resolved):
        raise MrpackError(_t("mrp_err_path_outside", _short(rel_path)))
    return target


def _prepare_target(root: Path, rel_path: str) -> Path:
    dest = _safe_join(root, rel_path)
    if dest.exists() and dest.is_dir():
        raise MrpackError(_t("mrp_err_path_conflict", _short(rel_path)))
    parent = dest.parent
    while parent != root and parent.parent != parent:
        if parent.exists():
            if not parent.is_dir():
                raise MrpackError(_t("mrp_err_path_conflict", _short(rel_path)))
            break
        parent = parent.parent
    return dest


def _find_tree_conflict(paths_in: Sequence[str], *,
                        check_duplicates: bool = True
                        ) -> Optional[Tuple[str, str]]:
    seen: Dict[str, str] = {}
    for p in paths_in:
        cf = p.casefold()
        if cf in seen:
            if check_duplicates:
                return ("duplicate", p)
            continue
        seen[cf] = p
    for p in paths_in:
        parts = p.split("/")
        for i in range(1, len(parts)):
            ancestor = "/".join(parts[:i]).casefold()
            if ancestor in seen:
                return ("conflict", f"{seen[ancestor]} ↔ {p}")
    return None


def validate_download_url(url: Any) -> str:
    if not isinstance(url, str) or not url.strip():
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(url)))
    value = url.strip()
    if any(ch in value for ch in "\r\n\t \\"):
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(value)))
    try:
        parsed = urlsplit(value)
    except ValueError as e:
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(value))) from e
    if parsed.scheme.lower() != "https":
        raise MrpackError(_t("mrp_err_https", _short(value)))
    if parsed.username or parsed.password:
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(value)))
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host or host not in ALLOWED_DOWNLOAD_HOSTS:
        raise MrpackError(_t("mrp_err_domain", host or _short(value)))
    try:
        port = parsed.port
    except ValueError as e:
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(value))) from e
    if port not in (None, 443):
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(value)))
    if not parsed.path or parsed.path == "/":
        raise MrpackError(_t("mrp_err_download_url_invalid", _short(value)))
    return value


def _is_trusted_url(url: Any) -> bool:
    try:
        validate_download_url(url)
        return True
    except MrpackError:
        return False


def _is_no_space_error(exc: BaseException) -> bool:
    code = getattr(exc, "errno", None)
    if code in (errno.ENOSPC, errno.EDQUOT):
        return True
    if getattr(exc, "winerror", None) in (39, 112):
        return True
    text = str(exc).lower()
    return "no space left" in text or "not enough space" in text or "disk full" in text


def _ensure_disk_space(path: Path, needed: int) -> None:
    if needed <= 0:
        return
    probe = Path(path)
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        free = shutil.disk_usage(probe).free
    except Exception:
        return
    if free < int(needed):
        raise _DiskSpaceError(_t("mrp_err_disk"))


def _validate_version_token(value: Any, error_key: str, *extra) -> str:
    if not isinstance(value, str):
        raise MrpackError(_t(error_key, *extra, _short(value)))
    token = value.strip()
    if (not token or len(token) > 64
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+\-]*", token)
            or ".." in token):
        raise MrpackError(_t(error_key, *extra, _short(token)))
    return token


def _parse_hashes(raw: Any, label: str) -> Dict[str, str]:
    if not isinstance(raw, dict):
        raise MrpackError(_t("mrp_err_hashes_missing", label))
    out: Dict[str, str] = {}
    for algo, length in HASH_LENGTHS.items():
        if algo not in raw:
            raise MrpackError(_t("mrp_err_hashes_missing", label))
        value = raw.get(algo)
        if not isinstance(value, str):
            raise MrpackError(_t("mrp_err_hash_invalid", label, algo))
        normalized = value.strip().lower()
        if (len(normalized) != length
                or any(ch not in "0123456789abcdef" for ch in normalized)):
            raise MrpackError(_t("mrp_err_hash_invalid", label, algo))
        out[algo] = normalized
    for algo, length in OPTIONAL_HASH_LENGTHS.items():
        if algo not in raw or raw.get(algo) in (None, ""):
            continue
        value = raw.get(algo)
        if not isinstance(value, str):
            raise MrpackError(_t("mrp_err_hash_invalid", label, algo))
        normalized = value.strip().lower()
        if (len(normalized) != length
                or any(ch not in "0123456789abcdef" for ch in normalized)):
            raise MrpackError(_t("mrp_err_hash_invalid", label, algo))
        out[algo] = normalized
    return out


def _sanitize_downloads(raw: Any, label: str) -> List[str]:
    if not isinstance(raw, list) or not raw:
        raise MrpackError(_t("mrp_err_downloads_missing", label))
    out: List[str] = []
    for entry in raw:
        if not isinstance(entry, str) or not entry.strip():
            utils.log(f"mrpack: {label}: пропущена некорректная ссылка", "WARN")
            continue
        value = entry.strip()
        try:
            validate_download_url(value)
        except MrpackError as e:
            utils.log(f"mrpack: {label}: ссылка отклонена: {e}", "WARN")
            continue
        if value not in out:
            out.append(value)
    if not out:
        raise MrpackError(_t("mrp_err_downloads_unavailable", label))
    return out


def _parse_env(item: Dict[str, Any], label: str) -> Tuple[str, str]:
    client = "required"
    server = ""
    if "env" not in item or item.get("env") is None:
        return client, server
    env = item.get("env")
    if not isinstance(env, dict):
        raise MrpackError(_t("mrp_err_env_invalid", label))

    def read_key(key: str) -> Optional[str]:
        if key not in env or env.get(key) is None:
            return None
        value = env.get(key)
        if not isinstance(value, str) or value not in ALLOWED_ENV_VALUES:
            raise MrpackError(_t("mrp_err_env_value", label, f"env.{key}",
                                 _short(value)))
        return value

    client_value = read_key("client")
    server_value = read_key("server")
    if client_value is not None:
        client = client_value
    if server_value is not None:
        server = server_value
    return client, server


def parse_manifest(data: Any, archive_path: Optional[Path] = None) -> MrpackInfo:
    if not isinstance(data, dict):
        raise MrpackError(_t("mrp_err_json_not_object"))

    if "formatVersion" not in data:
        raise MrpackError(_t("mrp_err_format_missing"))
    fv = data.get("formatVersion")
    if isinstance(fv, bool) or not isinstance(fv, int):
        raise MrpackError(_t("mrp_err_format_invalid"))
    if fv != FORMAT_VERSION:
        raise MrpackError(_t("mrp_err_format_unsupported", fv, FORMAT_VERSION))

    if "game" not in data or data.get("game") is None:
        raise MrpackError(_t("mrp_err_game_missing"))
    game = data.get("game")
    if not isinstance(game, str):
        raise MrpackError(_t("mrp_err_game_missing"))
    if game.strip().lower() != SUPPORTED_GAME:
        raise MrpackError(_t("mrp_err_game_unsupported", _short(game)))

    if "versionId" not in data or data.get("versionId") is None:
        raise MrpackError(_t("mrp_err_version_id_missing"))
    raw_vid = data.get("versionId")
    if not isinstance(raw_vid, str) or not raw_vid.strip():
        raise MrpackError(_t("mrp_err_version_id_missing"))
    version_id = raw_vid.strip()
    if len(version_id) > 200 or any(ord(c) < 32 for c in version_id):
        raise MrpackError(_t("mrp_err_field_invalid", "versionId"))

    if "name" not in data or data.get("name") is None:
        raise MrpackError(_t("mrp_err_name_missing"))
    raw_name = data.get("name")
    if not isinstance(raw_name, str):
        raise MrpackError(_t("mrp_err_name_missing"))
    name = raw_name.strip()
    if not name:
        raise MrpackError(_t("mrp_err_name_missing"))
    name = name[:200]

    raw_summary = data.get("summary", "")
    if raw_summary is None:
        summary = ""
    elif isinstance(raw_summary, str):
        summary = raw_summary.strip()[:4000]
    else:
        raise MrpackError(_t("mrp_err_field_invalid", "summary"))

    files_raw = data.get("files")
    if not isinstance(files_raw, list):
        raise MrpackError(_t("mrp_err_files_invalid"))

    deps_raw = data.get("dependencies")
    if deps_raw is None:
        raise MrpackError(_t("mrp_err_dependencies_missing"))
    if not isinstance(deps_raw, dict):
        raise MrpackError(_t("mrp_err_dependencies_invalid"))
    if "minecraft" not in deps_raw or deps_raw.get("minecraft") is None:
        raise MrpackError(_t("mrp_err_minecraft_missing"))
    minecraft_version = _validate_version_token(
        deps_raw.get("minecraft"), "mrp_err_minecraft_invalid")

    dependencies: Dict[str, str] = {"minecraft": minecraft_version}
    loader_keys_present: List[str] = []
    for key, value in deps_raw.items():
        if key == "minecraft":
            continue
        if not isinstance(key, str):
            raise MrpackError(_t("mrp_err_dependency_unsupported", _short(key)))
        if key not in LOADER_KEYS:
            raise MrpackError(_t("mrp_err_dependency_unsupported", _short(key)))
        loader_keys_present.append(key)
        if not isinstance(value, str) or not value.strip():
            raise MrpackError(_t("mrp_err_loader_version_invalid", key,
                                 _short(value)))
        dependencies[key] = value.strip()

    if len(loader_keys_present) > 1:
        raise MrpackError(_t("mrp_err_loader_conflict",
                             ", ".join(loader_keys_present)))

    loader = "vanilla"
    loader_version = ""
    loader_key = ""
    if loader_keys_present:
        loader_key = loader_keys_present[0]
        loader = LOADER_KEYS[loader_key]
        loader_version = _validate_version_token(
            dependencies.get(loader_key), "mrp_err_loader_version_invalid",
            loader_key)
        label = instmod.LOADER_LABELS.get(loader, loader.capitalize())
        if (not instmod.loader_enabled(loader)
                or loader not in instmod.INSTALLERS):
            raise MrpackError(_t("mrp_err_loader_unsupported", label))

    files: List[MrpackFile] = []
    for idx, item in enumerate(files_raw):
        if not isinstance(item, dict):
            raise MrpackError(_t("mrp_err_file_invalid", idx + 1))
        rel_path = normalize_relative_path(item.get("path"))
        _ensure_not_protected_target(rel_path)
        label = _t("mrp_file_label", rel_path)
        hashes = _parse_hashes(item.get("hashes"), label)
        downloads = _sanitize_downloads(item.get("downloads"), label)
        raw_size = item.get("fileSize")
        if raw_size is None:
            file_size: Optional[int] = None
        else:
            if isinstance(raw_size, bool) or not isinstance(raw_size, int):
                raise MrpackError(_t("mrp_err_file_size_invalid", label))
            if raw_size < 0 or raw_size > MAX_FILE:
                raise MrpackError(_t("mrp_err_file_size_invalid", label))
            file_size = raw_size
        client_env, server_env = _parse_env(item, label)
        files.append(MrpackFile(
            path=rel_path,
            hashes=hashes,
            downloads=downloads,
            file_size=file_size,
            client_env=client_env,
            server_env=server_env,
            index=idx,
        ))

    conflict = _find_tree_conflict([f.path for f in files])
    if conflict is not None:
        kind, what = conflict
        if kind == "duplicate":
            raise MrpackError(_t("mrp_err_duplicate_path", _short(what)))
        raise MrpackError(_t("mrp_err_path_conflict", _short(what)))

    return MrpackInfo(
        path=Path(archive_path) if archive_path is not None else Path(""),
        name=name,
        summary=summary,
        version_id=version_id,
        format_version=fv,
        game="minecraft",
        minecraft_version=minecraft_version,
        loader=loader,
        loader_version=loader_version,
        loader_key=loader_key,
        dependencies=dependencies,
        files=files,
    )


def _inspect_zip_entries(zf: zipfile.ZipFile,
                         cancelled: Optional[_CANCEL_CALLBACK] = None) -> Tuple[
        Dict[str, zipfile.ZipInfo], set, int]:
    entries = zf.infolist()
    if len(entries) > MAX_ENTRIES:
        raise MrpackError(_t("mrp_err_zip_too_many", len(entries), MAX_ENTRIES))
    seen: Dict[str, str] = {}
    files: Dict[str, zipfile.ZipInfo] = {}
    dirs: set = set()
    total_declared = 0
    total_compressed = 0
    for info in entries:
        _check_cancelled(cancelled)
        raw_name = info.filename
        if info.flag_bits & 0x1:
            raise MrpackError(_t("mrp_err_zip_encrypted"))
        mode = (info.external_attr >> 16) & 0xFFFF
        ftype = stat.S_IFMT(mode)
        if ftype == stat.S_IFLNK:
            raise MrpackError(_t("mrp_err_zip_symlink", _short(raw_name)))
        if ftype and ftype not in (stat.S_IFREG, stat.S_IFDIR):
            raise MrpackError(_t("mrp_err_zip_special", _short(raw_name)))
        raw_is_dir = raw_name.endswith("/")
        is_dir = raw_is_dir or (ftype == stat.S_IFDIR and info.file_size == 0)
        norm = normalize_relative_path(raw_name, is_dir=is_dir)
        cf = norm.casefold()
        if cf in seen:
            raise MrpackError(_t("mrp_err_duplicate_path", _short(norm)))
        seen[cf] = norm

        if is_dir:
            allowed = (norm in OVERRIDE_ROOTS
                       or any(norm.startswith(root + "/")
                              for root in OVERRIDE_ROOTS))
            if not allowed:
                raise MrpackError(_t("mrp_err_zip_unexpected", _short(norm)))
            if info.file_size not in (0, None):
                raise MrpackError(_t("mrp_err_zip_bad_entry", _short(norm)))
            dirs.add(norm)
            continue

        if norm == MANIFEST_NAME:
            pass
        elif any(norm.startswith(root + "/") for root in OVERRIDE_ROOTS):
            pass
        else:
            raise MrpackError(_t("mrp_err_zip_unexpected", _short(norm)))

        if info.file_size < 0 or info.file_size > MAX_FILE:
            raise MrpackError(_t("mrp_err_zip_entry_large", _short(norm)))
        if info.file_size > 0 and info.compress_size <= 0:
            raise MrpackError(_t("mrp_err_zip_bad_entry", _short(norm)))
        if info.file_size >= RATIO_MIN_SIZE:
            ratio = info.file_size / max(info.compress_size, 1)
            if ratio > MAX_RATIO:
                raise MrpackError(_t("mrp_err_zip_bomb", _short(norm)))
        total_declared += info.file_size
        total_compressed += max(0, info.compress_size)
        if total_declared > MAX_TOTAL:
            raise MrpackError(_t("mrp_err_zip_total_large",
                                 utils.human_size(MAX_TOTAL)))
        files[norm] = info

    if (total_declared >= TOTAL_RATIO_MIN_SIZE and total_compressed > 0
            and total_declared / total_compressed > MAX_RATIO):
        raise MrpackError(_t("mrp_err_zip_ratio"))
    if MANIFEST_NAME not in files:
        raise MrpackError(_t("mrp_err_manifest_missing"))
    return files, dirs, total_declared


def _read_manifest_from_zip(zf: zipfile.ZipFile,
                            info: zipfile.ZipInfo) -> Dict[str, Any]:
    if info.file_size > MAX_MANIFEST:
        raise MrpackError(_t("mrp_err_manifest_large",
                             utils.human_size(MAX_MANIFEST)))
    try:
        with zf.open(info) as src:
            raw = src.read(MAX_MANIFEST + 1)
    except Exception as e:
        raise MrpackError(_t("mrp_err_manifest_read", _short(e))) from e
    if len(raw) > MAX_MANIFEST:
        raise MrpackError(_t("mrp_err_manifest_large",
                             utils.human_size(MAX_MANIFEST)))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise MrpackError(_t("mrp_err_json_invalid", "UTF-8")) from e
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise MrpackError(_t("mrp_err_json_invalid", e.msg)) from e
    if not isinstance(data, dict):
        raise MrpackError(_t("mrp_err_json_not_object"))
    return data


def inspect_mrpack(package_path: Any, *,
                   cancelled: Optional[_CANCEL_CALLBACK] = None) -> MrpackInfo:
    _check_cancelled(cancelled)
    src = Path(package_path)
    try:
        st = src.stat()
    except OSError as e:
        raise MrpackError(_t("mrp_err_open", _short(e))) from e
    if not src.is_file():
        raise MrpackError(_t("mrp_err_not_file"))
    if st.st_size <= 0:
        raise MrpackError(_t("mrp_err_zip_empty"))
    if st.st_size > MAX_ARCHIVE_SIZE:
        raise MrpackError(_t("mrp_err_zip_too_large",
                             utils.human_size(st.st_size)))
    try:
        zf = zipfile.ZipFile(src, "r")
    except Exception as e:
        raise MrpackError(_t("mrp_err_zip_invalid")) from e
    try:
        with zf:
            files_map, _dirs, _total = _inspect_zip_entries(
                zf, cancelled=cancelled)
            data = _read_manifest_from_zip(zf, files_map[MANIFEST_NAME])
            info = parse_manifest(data, archive_path=src)
            info.archive_size = st.st_size
            override_count = 0
            override_size = 0
            override_paths: List[str] = []
            for norm, zi in files_map.items():
                if norm == MANIFEST_NAME:
                    continue
                for root in APPLIED_OVERRIDE_ROOTS:
                    prefix = root + "/"
                    if norm.startswith(prefix):
                        rel = norm[len(prefix):]
                        _ensure_not_protected_target(rel)
                        override_paths.append(rel)
                        override_count += 1
                        override_size += max(0, int(zi.file_size))
                        break
            conflict = _find_tree_conflict(
                [f.path for f in info.files] + override_paths,
                check_duplicates=False)
            if conflict is not None:
                raise MrpackError(_t("mrp_err_path_conflict",
                                     _short(conflict[1])))
            info.overrides_count = override_count
            info.overrides_size = override_size
            return info
    except MrpackError:
        raise
    except Exception as e:
        raise MrpackError(_t("mrp_err_archive_read", _short(e))) from e


def detect_pack_format(package_path: Any) -> str:
    path = Path(package_path)
    suffix = path.suffix.lower()
    roots: set = set()
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for zi in zf.infolist():
                name = zi.filename
                if "/" not in name and name in (MANIFEST_NAME, "manifest.json"):
                    roots.add(name)
    except Exception:
        roots = set()
    if suffix == EXTENSION:
        if "manifest.json" in roots and MANIFEST_NAME not in roots:
            return "fimple"
        return "mrpack"
    if suffix == fimple.EXTENSION:
        if MANIFEST_NAME in roots and "manifest.json" not in roots:
            return "mrpack"
        return "fimple"
    if MANIFEST_NAME in roots:
        return "mrpack"
    if "manifest.json" in roots:
        return "fimple"
    return ""


def _new_session():
    import requests

    session = requests.Session()
    session.headers.update({
        "User-Agent": "FimpleLauncher/1.0 (minecraft launcher)",
    })
    return session


def _close_session(session: Any) -> None:
    if session is None:
        return
    try:
        close = getattr(session, "close", None)
        if callable(close):
            close()
    except Exception:
        pass


def _close_response(resp: Any) -> None:
    if resp is None:
        return
    try:
        close = getattr(resp, "close", None)
        if callable(close):
            close()
    except Exception:
        pass


def _request_follow(session: Any, url: str, *,
                    cancelled: Optional[_CANCEL_CALLBACK] = None):
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        _check_cancelled(cancelled)
        current = validate_download_url(current)
        resp = session.get(current, stream=True, timeout=DOWNLOAD_TIMEOUT,
                           allow_redirects=False)
        try:
            status = int(getattr(resp, "status_code", 0) or 0)
            if status in (301, 302, 303, 307, 308):
                headers = getattr(resp, "headers", {}) or {}
                location = headers.get("Location") or headers.get("location")
                _close_response(resp)
                resp = None
                if not location:
                    raise MrpackError(_t("mrp_err_redirect_invalid"))
                current = urljoin(current, str(location))
                validate_download_url(current)
                continue
            if status != 200:
                raise _HttpStatusError(status)
            result = resp
            resp = None
            return result
        finally:
            _close_response(resp)
    raise MrpackError(_t("mrp_err_redirects"))


class _HttpStatusError(MrpackError):
    def __init__(self, status: int):
        super().__init__(_t("mrp_err_http", status))
        self.status = status


def _download_from_url(session: Any, url: str, dest: Path,
                       expected_hashes: Dict[str, str],
                       expected_size: Optional[int], label: str, *,
                       progress: Optional[_PROGRESS_CALLBACK] = None,
                       cancelled: Optional[_CANCEL_CALLBACK] = None) -> int:
    resp = None
    tmp: Optional[Path] = None
    total = 0
    try:
        resp = _request_follow(session, url, cancelled=cancelled)
        headers = getattr(resp, "headers", {}) or {}
        raw_cl = headers.get("Content-Length") or headers.get("content-length")
        content_length = 0
        if raw_cl not in (None, ""):
            try:
                content_length = int(str(raw_cl).strip())
            except (TypeError, ValueError):
                content_length = 0
        if content_length > 0:
            if content_length > MAX_FILE:
                raise MrpackError(_t("mrp_err_file_size", label))
            if expected_size is not None and content_length > expected_size:
                raise MrpackError(_t("mrp_err_file_size", label))

        parent = dest.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            if _is_no_space_error(e):
                raise _DiskSpaceError(_t("mrp_err_disk")) from e
            raise MrpackError(_t("mrp_err_path_conflict", label)) from e
        if dest.exists() and dest.is_dir():
            raise MrpackError(_t("mrp_err_path_conflict", label))
        _ensure_disk_space(dest, expected_size or 0)

        hashers = {algo: hashlib.new(algo) for algo in expected_hashes}
        try:
            with tempfile.NamedTemporaryFile(
                    prefix=".mrp-", suffix=".part", dir=str(parent),
                    delete=False) as tf:
                tmp = Path(tf.name)
                try:
                    iterator = resp.iter_content(chunk_size=CHUNK_SIZE)
                except Exception as e:
                    raise MrpackError(_t("mrp_err_download_failed",
                                         _short(e))) from e
                for chunk in iterator:
                    _check_cancelled(cancelled)
                    if not chunk:
                        continue
                    total += len(chunk)
                    if total > MAX_FILE:
                        raise MrpackError(_t("mrp_err_file_size", label))
                    if expected_size is not None and total > expected_size:
                        raise MrpackError(_t("mrp_err_file_size", label))
                    try:
                        tf.write(chunk)
                    except OSError as e:
                        if _is_no_space_error(e):
                            raise _DiskSpaceError(_t("mrp_err_disk")) from e
                        raise
                    for hasher in hashers.values():
                        hasher.update(chunk)
                    if progress is not None:
                        if expected_size and expected_size > 0:
                            denom = expected_size
                        elif content_length > 0:
                            denom = content_length
                        else:
                            denom = 0
                        pct = int(min(total, denom) * 100 / denom) if denom else 0
                        progress(total, denom, min(99, pct))
        except OSError as e:
            if _is_no_space_error(e):
                raise _DiskSpaceError(_t("mrp_err_disk")) from e
            raise MrpackError(_t("mrp_err_download_failed", _short(e))) from e

        _close_response(resp)
        resp = None

        if expected_size is not None and total != expected_size:
            raise MrpackError(_t("mrp_err_file_size", label))

        actual = {algo: hasher.hexdigest() for algo, hasher in hashers.items()}
        for algo, expected in expected_hashes.items():
            if not hmac.compare_digest(
                    str(actual.get(algo, "")).lower(), str(expected).lower()):
                raise MrpackError(_t("mrp_err_file_hash", label))

        try:
            if dest.exists() and dest.is_dir():
                raise MrpackError(_t("mrp_err_path_conflict", label))
            os.replace(tmp, dest)
            tmp = None
        except OSError as e:
            if _is_no_space_error(e):
                raise _DiskSpaceError(_t("mrp_err_disk")) from e
            raise MrpackError(_t("mrp_err_download_failed", _short(e))) from e
        if progress is not None:
            progress(total, total, 100)
        return total
    finally:
        _close_response(resp)
        _unlink_quiet(tmp)


def _download_with_fallback(session: Any, urls: Sequence[str], dest: Path,
                            file_info: MrpackFile, label: str, *,
                            progress: Optional[_PROGRESS_CALLBACK] = None,
                            cancelled: Optional[_CANCEL_CALLBACK] = None) -> int:
    errors: List[str] = []
    for url in urls:
        _check_cancelled(cancelled)
        try:
            return _download_from_url(
                session, url, dest, file_info.hashes, file_info.file_size,
                label, progress=progress, cancelled=cancelled)
        except OperationCancelled:
            raise
        except _DiskSpaceError:
            raise
        except Exception as e:
            message = str(e) or type(e).__name__
            utils.log(
                f"mrpack: файл {file_info.path}: ошибка загрузки с {url}: {message}",
                "WARN")
            errors.append(_short(message, 240))
    reason = "; ".join(errors[-3:]) if errors else _t("mrp_err_download_failed")
    raise MrpackError(_t("mrp_err_file_download", file_info.path,
                         _short(reason, 420)))


def _extract_override_entry(zf: zipfile.ZipFile, zi: zipfile.ZipInfo,
                            dest: Path, *, cancelled: Optional[_CANCEL_CALLBACK],
                            progress: Optional[_PROGRESS_CALLBACK] = None) -> None:
    _check_cancelled(cancelled)
    expected_size = max(0, int(zi.file_size))
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        if _is_no_space_error(e):
            raise _DiskSpaceError(_t("mrp_err_disk")) from e
        raise MrpackError(_t("mrp_err_path_conflict",
                             _short(str(dest.name)))) from e
    if dest.exists() and dest.is_dir():
        raise MrpackError(_t("mrp_err_path_conflict", _short(str(dest.name))))
    _ensure_disk_space(dest, expected_size)
    tmp: Optional[Path] = None
    total = 0
    try:
        with tempfile.NamedTemporaryFile(
                prefix=".mrp-", suffix=".part", dir=str(dest.parent),
                delete=False) as tf:
            tmp = Path(tf.name)
            try:
                with zf.open(zi) as src:
                    while True:
                        _check_cancelled(cancelled)
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > expected_size or total > MAX_FILE:
                            raise MrpackError(_t("mrp_err_zip_bad_entry",
                                                 _short(zi.filename)))
                        try:
                            tf.write(chunk)
                        except OSError as e:
                            if _is_no_space_error(e):
                                raise _DiskSpaceError(_t("mrp_err_disk")) from e
                            raise
                        if progress is not None:
                            pct = int(total * 100 / expected_size) if expected_size else 100
                            progress(total, expected_size, min(99, pct))
            except (OperationCancelled, MrpackError):
                raise
            except Exception as e:
                raise MrpackError(_t("mrp_err_archive_read",
                                     _short(e))) from e
        if total != expected_size:
            raise MrpackError(_t("mrp_err_archive_read",
                                 _short(zi.filename)))
        try:
            os.replace(tmp, dest)
            tmp = None
        except OSError as e:
            if _is_no_space_error(e):
                raise _DiskSpaceError(_t("mrp_err_disk")) from e
            raise MrpackError(_t("mrp_err_archive_read",
                                 _short(e))) from e
        if progress is not None:
            progress(total, total, 100)
    finally:
        _unlink_quiet(tmp)


def _apply_overrides(zf: zipfile.ZipFile,
                     files_map: Dict[str, zipfile.ZipInfo], inst_path: Path, *,
                     cancelled: Optional[_CANCEL_CALLBACK] = None,
                     detail: Optional[_DETAIL_CALLBACK] = None,
                     progress: Optional[_PROGRESS_CALLBACK] = None) -> int:
    entries: List[Tuple[str, str, zipfile.ZipInfo]] = []
    for root in APPLIED_OVERRIDE_ROOTS:
        prefix = root + "/"
        for norm in sorted(files_map):
            if norm.startswith(prefix):
                entries.append((root, norm[len(prefix):], files_map[norm]))
    total = len(entries)
    applied = 0
    for idx, (_root, rel, zi) in enumerate(entries):
        _check_cancelled(cancelled)
        _ensure_not_protected_target(rel)
        _report_detail(detail, _t("mrp_current_file", rel))
        dest = _prepare_target(inst_path, rel)
        slice_start = 90.0 + 9.0 * idx / total if total else 99.0
        slice_span = 9.0 / total if total else 0.0

        def on_bytes(downloaded: int, size: int, _pct: int,
                     _start: float = slice_start,
                     _span: float = slice_span) -> None:
            if size > 0:
                frac = max(0.0, min(1.0, downloaded / size))
            else:
                frac = 1.0
            _report_progress(progress, applied, total, _start + _span * frac)

        _extract_override_entry(zf, zi, dest, cancelled=cancelled,
                                progress=on_bytes)
        applied += 1
        _report_progress(progress, applied, total,
                         90.0 + 9.0 * applied / total if total else 99.0)
    return applied


def _installed_version_ok(version_id: str) -> bool:
    if not version_id or any(ch in version_id for ch in "/\\") or ".." in version_id:
        return False
    p = paths.data_dir() / "versions" / version_id / f"{version_id}.json"
    return p.is_file()


def _mll_progress(progress: Optional[_PROGRESS_CALLBACK], start: float,
                  span: float,
                  cancelled: Optional[_CANCEL_CALLBACK]) -> Callable[
                      [int, int, int], None]:
    def cb(_value: int, _maximum: int, percent: int) -> None:
        _check_cancelled(cancelled)
        pct = max(0, min(100, int(percent)))
        _report_progress(progress, 0, 0, start + span * pct / 100.0)

    return cb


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


def _selected_files(info: MrpackInfo,
                    include_optional: Optional[Iterable[str]]) -> Tuple[
                        List[MrpackFile], int]:
    optional_set: Optional[set] = None
    if include_optional is not None:
        optional_set = {str(p) for p in include_optional}
    selected: List[MrpackFile] = []
    skipped = 0
    for f in info.files:
        if f.client_env == "required":
            selected.append(f)
        elif f.client_env == "optional":
            if optional_set is None or f.path in optional_set:
                selected.append(f)
            else:
                skipped += 1
        else:
            skipped += 1
    return selected, skipped


def _selection_estimate(info: MrpackInfo, selected: Sequence[MrpackFile]) -> int:
    total = sum(max(0, f.file_size or 0) for f in selected)
    total += max(0, info.overrides_size)
    return total


def import_mrpack(package_path: Any, instance_id: Optional[str] = None, *,
                  include_optional: Optional[Iterable[str]] = None,
                  progress: Optional[_PROGRESS_CALLBACK] = None,
                  status: Optional[_STATUS_CALLBACK] = None,
                  detail: Optional[_DETAIL_CALLBACK] = None,
                  cancelled: Optional[_CANCEL_CALLBACK] = None,
                  session_factory: Optional[Callable[[], Any]] = None
                  ) -> MrpackResult:
    _check_cancelled(cancelled)
    _report_status(status, "analyze")
    _report_progress(progress, 0, 0, 0)

    info = inspect_mrpack(package_path, cancelled=cancelled)
    _report_progress(progress, 0, 0, 6)
    _check_cancelled(cancelled)

    if instance_id is None or not str(instance_id).strip():
        wanted = fimple.suggest_instance_id(info.name)
    else:
        wanted = fimple.make_instance_id(str(instance_id))
        if not wanted:
            raise MrpackError(_t("mrp_err_instance_invalid"))

    try:
        instmod.repo().invalidate()
        if instmod.repo().get(wanted) is not None:
            raise InstanceExistsError(_t("mrp_err_instance_exists", wanted))
    except InstanceExistsError:
        raise
    except Exception:
        pass
    inst_path = paths.instances_dir() / wanted
    if inst_path.exists():
        raise InstanceExistsError(_t("mrp_err_instance_exists", wanted))

    selected, skipped = _selected_files(info, include_optional)
    _ensure_disk_space(paths.instances_dir(),
                       _selection_estimate(info, selected))

    created_dir = False
    session = None
    try:
        try:
            inst_path.mkdir(parents=False, exist_ok=False)
        except FileExistsError as e:
            raise InstanceExistsError(
                _t("mrp_err_instance_exists", wanted)) from e
        except OSError as e:
            if _is_no_space_error(e):
                raise _DiskSpaceError(_t("mrp_err_disk")) from e
            raise MrpackError(_t("mrp_err_instance_create", wanted,
                                 _short(e))) from e
        created_dir = True
        _report_progress(progress, 0, 0, 8)
        _check_cancelled(cancelled)

        base_mc = info.minecraft_version
        loader = info.loader
        loader_version = info.loader_version
        loader_label = instmod.LOADER_LABELS.get(loader, loader.capitalize())

        _report_status(status, "minecraft")
        _report_progress(progress, 0, 0, 8)
        if not _installed_version_ok(base_mc):
            _check_cancelled(cancelled)
            _report_detail(detail, f"Minecraft {base_mc}")
            try:
                instmod.install_vanilla(
                    base_mc,
                    progress=_mll_progress(progress, 8, 22, cancelled),
                    status=None, log_cb=None)
            except OperationCancelled:
                raise
            except Exception as e:
                raise MrpackError(_t("mrp_err_mc_install", base_mc,
                                     _short(e))) from e
        if not _installed_version_ok(base_mc):
            raise MrpackError(_t("mrp_err_mc_missing", base_mc))
        _check_cancelled(cancelled)
        _report_progress(progress, 0, 0, 32)

        _report_status(status, "loader")
        _report_progress(progress, 0, 0, 32)
        if loader == "vanilla":
            installed_vid = base_mc
        else:
            expected_vid = fimple.expected_version_id(
                loader, base_mc, loader_version)
            _report_detail(detail, f"{loader_label} {loader_version}")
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
                    raise MrpackError(_t(
                        "mrp_err_loader_install", loader_label,
                        loader_version, base_mc, _short(e))) from e
                installed_vid = str(installed_vid or "")
                if not _installed_version_ok(installed_vid):
                    if _installed_version_ok(expected_vid):
                        installed_vid = expected_vid
                    else:
                        raise MrpackError(_t("mrp_err_loader_missing",
                                             _short(installed_vid)))
            if not _installed_version_ok(installed_vid):
                raise MrpackError(_t("mrp_err_loader_missing",
                                     _short(installed_vid)))
        _check_cancelled(cancelled)
        _report_progress(progress, 0, 0, 50)

        try:
            inst = instmod.repo().create(wanted, installed_vid, loader)
        except Exception as e:
            raise MrpackError(_t("mrp_err_instance_create", wanted,
                                 _short(e))) from e

        total_files = len(selected)
        _report_status(status, "files")
        _report_progress(progress, 0, total_files, 50)
        if selected:
            try:
                session = (session_factory() if session_factory is not None
                           else _new_session())
            except Exception as e:
                raise MrpackError(_t("mrp_err_download_failed",
                                     _short(e))) from e
            try:
                for idx, f in enumerate(selected):
                    _check_cancelled(cancelled)
                    _report_detail(detail, _t("mrp_current_file", f.path))
                    dest = _prepare_target(inst_path, f.path)
                    label = _t("mrp_file_label", f.path)
                    slice_start = 50.0 + 38.0 * idx / total_files
                    slice_span = 38.0 / total_files

                    def on_file_progress(downloaded: int, size: int,
                                         percent: int,
                                         _idx: int = idx,
                                         _start: float = slice_start,
                                         _span: float = slice_span) -> None:
                        if size > 0:
                            frac = max(0.0, min(1.0, downloaded / size))
                        else:
                            frac = max(0.0, min(1.0, percent / 100.0))
                        _report_progress(progress, _idx, total_files,
                                         _start + _span * frac)

                    _download_with_fallback(
                        session, f.downloads, dest, f, label,
                        progress=on_file_progress, cancelled=cancelled)
                    _report_progress(progress, idx + 1, total_files,
                                     slice_start + slice_span)
            finally:
                _close_session(session)
                session = None
        else:
            _report_progress(progress, 0, 0, 88)

        _report_status(status, "verify")
        _check_cancelled(cancelled)
        for f in selected:
            _check_cancelled(cancelled)
            target = _safe_join(inst_path, f.path)
            if not target.is_file():
                raise MrpackError(_t("mrp_err_file_missing", f.path))
            if f.file_size is not None:
                try:
                    size = target.stat().st_size
                except OSError as e:
                    raise MrpackError(_t("mrp_err_file_missing",
                                         f.path)) from e
                if size != f.file_size:
                    raise MrpackError(_t("mrp_err_file_size",
                                         _t("mrp_file_label", f.path)))
        _report_progress(progress, len(selected), total_files, 89)

        _report_status(status, "overrides")
        _check_cancelled(cancelled)
        try:
            zf = zipfile.ZipFile(info.path, "r")
        except Exception as e:
            raise MrpackError(_t("mrp_err_zip_invalid")) from e
        try:
            with zf:
                files_map, _dirs, _total = _inspect_zip_entries(
                    zf, cancelled=cancelled)
                applied = _apply_overrides(
                    zf, files_map, inst_path, cancelled=cancelled,
                    detail=detail,
                    progress=lambda done, total, pct: _report_progress(
                        progress, len(selected), total_files, pct))
        except MrpackError:
            raise
        except Exception as e:
            raise MrpackError(_t("mrp_err_overrides",
                                 _short(e))) from e

        _report_status(status, "done")
        _report_progress(progress, len(selected), total_files, 100)
        return MrpackResult(
            instance=inst,
            modpack_name=info.name,
            version_id=info.version_id,
            downloaded_files=len(selected),
            applied_overrides=applied,
            skipped_files=skipped,
        )
    except OperationCancelled:
        if created_dir:
            _cleanup_instance(inst_path)
        raise
    except Exception:
        if created_dir:
            _cleanup_instance(inst_path)
        raise
    finally:
        _close_session(session)
