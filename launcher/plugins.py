from __future__ import annotations

import hashlib
import importlib.util
import inspect
import io
import json
import os
import re
import shutil
import sys
import time
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from . import paths, utils
from .config import get_config

PLUGIN_API_VERSION = 1
MANIFEST_NAME = "plugin.json"
DEFAULT_ENTRY = "main.py"

CATALOG_URL = (
    "https://raw.githubusercontent.com/Forki404/Fimple-Launcher/main/"
    "catalog/plugins.json"
)
CATALOG_CACHE_NAME = "plugin_catalog.json"
USER_AGENT = "FimpleLauncher-PluginManager/1.0"

MAX_ARCHIVE_BYTES = 50 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_ARCHIVE_FILES = 1000

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

OFFICIAL_DEVELOPERS = frozenset({
    "forki404",
    "forki303",
    "fimple launcher",
    "fimple launcher community",
})


def is_official_developer(author: str) -> bool:
    normalized = " ".join((author or "").split()).casefold()
    return normalized in OFFICIAL_DEVELOPERS


class PluginError(Exception):
    pass


class PluginValidationError(PluginError):
    pass


class PluginNotFound(PluginError):
    def __init__(self, plugin_id: str) -> None:
        super().__init__(f"Плагин «{plugin_id}» не найден")
        self.plugin_id = plugin_id


class PluginAlreadyInstalled(PluginError):
    def __init__(self, plugin_id: str, manifest: Optional["PluginManifest"] = None) -> None:
        super().__init__(f"Плагин «{plugin_id}» уже установлен")
        self.plugin_id = plugin_id
        self.manifest = manifest


@dataclass
class PluginManifest:
    id: str
    name: str
    version: str
    author: str
    description: str = ""
    entry: str = DEFAULT_ENTRY
    api_version: int = PLUGIN_API_VERSION
    homepage: str = ""

    @classmethod
    def from_dict(cls, data: Any, base_dir: Optional[Path] = None) -> "PluginManifest":
        if not isinstance(data, dict):
            raise PluginValidationError("plugin.json должен содержать объект JSON")

        def required_text(key: str, label: str) -> str:
            value = data.get(key)
            if not isinstance(value, str) or not value.strip():
                raise PluginValidationError(f"В plugin.json не указано поле «{label}»")
            return value.strip()

        plugin_id = required_text("id", "id")
        if not _ID_RE.fullmatch(plugin_id):
            raise PluginValidationError(
                "id плагина может содержать только строчные латинские буквы, "
                "цифры, «_» и «-» (до 64 символов)")
        name = required_text("name", "name")
        version = required_text("version", "version")
        author = required_text("author", "author")
        description = str(data.get("description") or "").strip()
        homepage = str(data.get("homepage") or "").strip()

        raw_entry = data.get("entry") or data.get("main") or DEFAULT_ENTRY
        if not isinstance(raw_entry, str):
            raise PluginValidationError("Поле entry должно быть строкой")
        entry = _safe_rel_path(raw_entry)
        if not entry or not entry.lower().endswith(".py"):
            raise PluginValidationError("Точка входа плагина должна быть .py-файлом")
        if entry == MANIFEST_NAME:
            raise PluginValidationError("Точка входа плагина не может быть plugin.json")

        raw_api = data.get("api_version", PLUGIN_API_VERSION)
        try:
            if isinstance(raw_api, bool):
                raise ValueError
            api_version = int(raw_api)
        except (TypeError, ValueError):
            raise PluginValidationError("api_version должен быть целым числом")
        if api_version < 1:
            raise PluginValidationError("api_version должен быть положительным числом")
        if api_version > PLUGIN_API_VERSION:
            raise PluginValidationError(
                f"Плагин требует API версии {api_version}, "
                f"лаунчер поддерживает версию {PLUGIN_API_VERSION}")

        if base_dir is not None:
            root = Path(base_dir).resolve()
            entry_path = (root / entry).resolve()
            try:
                entry_path.relative_to(root)
            except ValueError:
                raise PluginValidationError("Файл плагина выходит за пределы папки плагина")
            if not entry_path.is_file():
                raise PluginValidationError(f"Не найден файл плагина: {entry}")

        return cls(
            id=plugin_id,
            name=name,
            version=version,
            author=author,
            description=description,
            entry=entry,
            api_version=api_version,
            homepage=homepage,
        )


@dataclass
class InstalledPlugin:
    manifest: PluginManifest
    path: Path
    enabled: bool = False
    verified: bool = False
    source: str = "local"
    content_sha256: str = ""
    archive_sha256: str = ""
    catalog_id: str = ""
    installed_at: float = 0.0
    last_error: str = ""

    @property
    def id(self) -> str:
        return self.manifest.id


@dataclass
class CatalogEntry:
    id: str
    name: str
    version: str
    author: str
    description: str
    download: str
    sha256: str = ""
    homepage: str = ""
    size: int = 0
    verified: bool = True


@dataclass
class CatalogResult:
    entries: List[CatalogEntry] = field(default_factory=list)
    source: str = "none"
    error: str = ""


@dataclass
class PluginContributions:
    home_actions: List[Dict[str, Any]] = field(default_factory=list)
    settings_sections: List[Dict[str, Any]] = field(default_factory=list)
    events: Dict[str, List[Callable[..., Any]]] = field(default_factory=dict)
    shutdown: List[Callable[[], Any]] = field(default_factory=list)


@dataclass
class LoadedPlugin:
    manifest: PluginManifest
    module: Any
    module_name: str
    api: "PluginAPI"
    submodules: List[str] = field(default_factory=list)


def _safe_rel_path(raw: str) -> str:
    text = str(raw).replace("\\", "/").strip()
    if not text:
        raise PluginValidationError("Путь внутри плагина не может быть пустым")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text):
        raise PluginValidationError("Путь внутри плагина должен быть относительным")
    parts = [p for p in text.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise PluginValidationError("Путь внутри плагина не может содержать «..»")
    return "/".join(parts)


def read_manifest(folder: Path | str) -> PluginManifest:
    folder = Path(folder)
    manifest_path = folder / MANIFEST_NAME
    if not manifest_path.is_file():
        raise PluginValidationError(f"В папке нет файла {MANIFEST_NAME}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise PluginValidationError(f"Не удалось прочитать {MANIFEST_NAME}: {exc}")
    return PluginManifest.from_dict(data, base_dir=folder)


def directory_digest(folder: Path | str) -> str:
    root = Path(folder)
    h = hashlib.sha256()
    files: List[Tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in ("__pycache__", ".git"))
        for filename in sorted(filenames):
            if filename.endswith((".pyc", ".pyo")):
                continue
            full = Path(dirpath) / filename
            if full.is_symlink():
                continue
            rel = full.relative_to(root).as_posix()
            files.append((rel, full))
    for rel, full in sorted(files):
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        try:
            data = full.read_bytes()
        except OSError:
            data = b""
        h.update(len(data).to_bytes(8, "big"))
        h.update(data)
    return h.hexdigest()


def _zip_entries(zf: zipfile.ZipFile) -> Tuple[List[Tuple[zipfile.ZipInfo, str]], str]:
    infos = zf.infolist()
    if len(infos) > MAX_ARCHIVE_FILES:
        raise PluginValidationError("В ZIP-архиве слишком много файлов")
    entries: List[Tuple[zipfile.ZipInfo, str]] = []
    total = 0
    for info in infos:
        raw = info.filename.replace("\\", "/")
        if not raw:
            continue
        if raw.startswith("/") or re.match(r"^[A-Za-z]:", raw):
            raise PluginValidationError("ZIP-архив содержит недопустимый абсолютный путь")
        parts = [p for p in raw.split("/") if p]
        if any(p == ".." for p in parts):
            raise PluginValidationError("ZIP-архив содержит путь с «..»")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise PluginValidationError("ZIP-архив не должен содержать символические ссылки")
        total += max(0, int(info.file_size or 0))
        if total > MAX_UNCOMPRESSED_BYTES:
            raise PluginValidationError("Архив плагина слишком большой")
        entries.append((info, "/".join(parts)))

    candidates: List[List[str]] = []
    for info, name in entries:
        if not info.is_dir() and name.split("/")[-1] == MANIFEST_NAME:
            candidates.append(name.split("/"))
    if not candidates:
        raise PluginValidationError(f"В архиве не найден {MANIFEST_NAME}")
    min_depth = min(len(c) for c in candidates)
    top = [c for c in candidates if len(c) == min_depth]
    if len(top) != 1:
        raise PluginValidationError(
            "Архив должен содержать один плагин — один файл plugin.json")
    prefix_parts = top[0][:-1]
    prefix = "/".join(prefix_parts) + "/" if prefix_parts else ""
    return entries, prefix


def inspect_zip(data: bytes) -> PluginManifest:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            entries, prefix = _zip_entries(zf)
            manifest_name = prefix + MANIFEST_NAME
            raw: Optional[bytes] = None
            for info, name in entries:
                if name == manifest_name and not info.is_dir():
                    raw = zf.read(info)
                    break
            if raw is None:
                raise PluginValidationError(f"В архиве не найден {MANIFEST_NAME}")
    except zipfile.BadZipFile as exc:
        raise PluginValidationError("Некорректный ZIP-архив") from exc
    try:
        data_obj = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PluginValidationError(f"Не удалось прочитать {MANIFEST_NAME}: {exc}")
    return PluginManifest.from_dict(data_obj)


def _extract_zip(data: bytes, destination: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        entries, prefix = _zip_entries(zf)
        written = 0
        for info, name in entries:
            parts = name.split("/")
            if not parts:
                continue
            if parts[0] == "__MACOSX" or parts[-1] == ".DS_Store":
                continue
            if prefix and not name.startswith(prefix):
                continue
            rel = name[len(prefix):] if prefix else name
            rel_parts = [p for p in rel.split("/") if p]
            if not rel_parts:
                continue
            if any(p in (".", "..") for p in rel_parts):
                raise PluginValidationError("ZIP-архив содержит недопустимый путь")
            target = destination.joinpath(*rel_parts)
            try:
                target.resolve().relative_to(destination.resolve())
            except ValueError:
                raise PluginValidationError("ZIP-архив выходит за пределы папки плагина")
            target.parent.mkdir(parents=True, exist_ok=True)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            with zf.open(info) as src, open(target, "wb") as out:
                while True:
                    chunk = src.read(65536)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > MAX_UNCOMPRESSED_BYTES:
                        raise PluginValidationError("Архив плагина слишком большой")
                    out.write(chunk)


def _bundled_catalog_candidates() -> List[Path]:
    out: List[Path] = []
    for base in (paths.resource_dir(), paths.base_dir()):
        p = base / "catalog" / "plugins.json"
        if p not in out:
            out.append(p)
    return out


def parse_catalog(data: Any, base_url: str = "") -> List[CatalogEntry]:
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        items = data.get("plugins")
        if items is None:
            items = data.get("items", [])
    else:
        items = []
    if not isinstance(items, list):
        return []

    result: List[CatalogEntry] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        plugin_id = str(item.get("id") or "").strip()
        if not _ID_RE.fullmatch(plugin_id) or plugin_id in seen:
            continue
        download = str(item.get("download") or item.get("url") or "").strip()
        if not download:
            continue
        if base_url and not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", download):
            download = urljoin(base_url, download)
        sha256 = str(item.get("sha256") or item.get("archive_sha256") or "").strip().lower()
        try:
            size = int(item.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        entry = CatalogEntry(
            id=plugin_id,
            name=str(item.get("name") or plugin_id).strip() or plugin_id,
            version=str(item.get("version") or "").strip(),
            author=str(item.get("author") or "").strip(),
            description=str(item.get("description") or "").strip(),
            download=download,
            sha256=sha256,
            homepage=str(item.get("homepage") or "").strip(),
            size=max(0, size),
            verified=True,
        )
        seen.add(plugin_id)
        result.append(entry)
    return result


def fetch_catalog() -> CatalogResult:
    error = ""
    cache_path = paths.cache_dir() / CATALOG_CACHE_NAME
    try:
        import requests

        response = requests.get(
            CATALOG_URL,
            timeout=12,
            headers={"User-Agent": USER_AGENT},
        )
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code}")
        raw = response.content
        data = json.loads(raw.decode("utf-8-sig"))
        entries = parse_catalog(data, base_url=CATALOG_URL)
        try:
            cache_path.write_bytes(raw)
        except OSError:
            pass
        return CatalogResult(entries=entries, source="network", error="")
    except Exception as exc:
        error = str(exc) or type(exc).__name__

    try:
        raw = cache_path.read_bytes()
        data = json.loads(raw.decode("utf-8-sig"))
        entries = parse_catalog(data, base_url=CATALOG_URL)
        utils.log(f"Каталог плагинов: используется кэш ({error})", "WARN")
        return CatalogResult(entries=entries, source="cache", error="")
    except Exception:
        pass

    for candidate in _bundled_catalog_candidates():
        if not candidate.is_file():
            continue
        try:
            data = json.loads(candidate.read_text(encoding="utf-8-sig"))
            entries = parse_catalog(data, base_url=CATALOG_URL)
            utils.log(f"Каталог плагинов: используется встроенный файл ({error})", "WARN")
            return CatalogResult(entries=entries, source="bundled", error="")
        except Exception:
            continue

    return CatalogResult(entries=[], source="none", error=error)


def download_catalog_archive(entry: CatalogEntry) -> bytes:
    if not entry.download:
        raise PluginError("У плагина не указана ссылка для скачивания")
    import requests

    response = requests.get(
        entry.download,
        timeout=30,
        headers={"User-Agent": USER_AGENT},
    )
    if response.status_code != 200:
        raise PluginError(f"Не удалось скачать плагин: HTTP {response.status_code}")
    data = response.content
    if len(data) > MAX_ARCHIVE_BYTES:
        raise PluginError("Архив плагина слишком большой")
    digest = hashlib.sha256(data).hexdigest()
    if entry.sha256 and digest.lower() != entry.sha256.lower():
        raise PluginError(
            "Контрольная сумма архива не совпадает с указанной в официальном каталоге")
    return data


class PluginAPI:
    def __init__(self, manager: "PluginManager", manifest: PluginManifest,
                 plugin_dir: Path) -> None:
        self._manager = manager
        self._manifest = manifest
        self.plugin_dir = Path(plugin_dir)
        self.data_dir = paths.plugin_data_dir(manifest.id)
        self._settings_path = self.data_dir / "settings.json"
        data = utils.read_json(self._settings_path, {})
        self._settings: Dict[str, Any] = data if isinstance(data, dict) else {}

    @property
    def plugin_id(self) -> str:
        return self._manifest.id

    @property
    def name(self) -> str:
        return self._manifest.name

    @property
    def version(self) -> str:
        return self._manifest.version

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    def log(self, message: Any, level: str = "INFO") -> None:
        utils.log(f"[plugin:{self.plugin_id}] {message}", str(level).upper())

    def notify(self, text: str, kind: str = "info") -> None:
        self._manager.notify(str(text), str(kind))

    def get_setting(self, key: str, default: Any = None) -> Any:
        return self._settings.get(str(key), default)

    def set_setting(self, key: str, value: Any) -> None:
        self._settings[str(key)] = value
        utils.write_json(self._settings_path, self._settings)

    def get_config(self, key: str, default: Any = None) -> Any:
        return get_config().get(key, default)

    def set_config(self, key: str, value: Any) -> None:
        cfg = get_config()
        cfg.set(key, value)
        cfg.save()

    def launcher_version(self) -> str:
        return paths.app_version()

    def list_instances(self) -> List[Dict[str, Any]]:
        from . import instances as instmod

        return [self._manager.instance_payload(i) for i in instmod.repo().all()]

    def selected_instance(self) -> Optional[Dict[str, Any]]:
        w = self._manager.window
        if w is None:
            return None
        try:
            inst = w.selected_instance()
        except Exception:
            return None
        return self._manager.instance_payload(inst) if inst is not None else None

    def launch_instance(self, instance_id: str) -> bool:
        return self._manager.launch_instance(str(instance_id))

    def open_path(self, path: str) -> None:
        self._manager.open_path(path)

    def register_home_action(self, label: str, callback: Callable[[], Any],
                             tooltip: str = "", icon: str = "") -> None:
        self._manager.register_home_action(
            self.plugin_id, label, callback, tooltip=tooltip, icon=icon)

    def register_settings_section(self, title: str,
                                  factory: Callable[..., Any]) -> None:
        self._manager.register_settings_section(self.plugin_id, title, factory)

    add_settings_section = register_settings_section

    def on(self, event: str, callback: Callable[..., Any]) -> None:
        self._manager.register_event(self.plugin_id, event, callback)

    register_event_handler = on

    def on_shutdown(self, callback: Callable[[], Any]) -> None:
        self._manager.register_shutdown(self.plugin_id, callback)

    register_shutdown = on_shutdown


class PluginManager:
    def __init__(self, window: Any = None) -> None:
        self.window = window
        self._registry: Dict[str, Dict[str, Any]] = self._read_registry()
        self._loaded: Dict[str, LoadedPlugin] = {}
        self._contribs: Dict[str, PluginContributions] = {}
        self._errors: Dict[str, str] = {}
        self._path_added: Dict[str, str] = {}

    def _read_registry(self) -> Dict[str, Dict[str, Any]]:
        data = utils.read_json(paths.plugin_state_file(), {})
        if not isinstance(data, dict):
            return {}
        plugins = data.get("plugins")
        if not isinstance(plugins, dict):
            return {}
        out: Dict[str, Dict[str, Any]] = {}
        for key, value in plugins.items():
            if isinstance(key, str) and isinstance(value, dict):
                out[key] = dict(value)
        return out

    def _save_registry(self) -> None:
        utils.write_json(paths.plugin_state_file(), {"plugins": self._registry})

    def _set_state(self, plugin_id: str, **values: Any) -> None:
        state = self._registry.setdefault(plugin_id, {})
        state.update(values)
        self._save_registry()

    def list_installed(self) -> List[InstalledPlugin]:
        root = paths.plugins_dir()
        result: List[InstalledPlugin] = []
        seen: set[str] = set()
        dirty = False
        try:
            children = sorted(root.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            return []
        for child in children:
            if not child.is_dir():
                continue
            try:
                manifest = read_manifest(child)
            except Exception as exc:
                utils.log(f"Плагин в {child.name}: {exc}", "WARN")
                continue
            if manifest.id in seen:
                utils.log(f"Плагин {manifest.id}: обнаружена дублирующая папка {child.name}", "WARN")
                continue
            seen.add(manifest.id)
            state = self._registry.get(manifest.id)
            if not isinstance(state, dict):
                state = {}
            source = str(state.get("source") or "local")
            stored_hash = str(state.get("content_sha256") or "")
            verified = bool(state.get("verified")) and source == "catalog"
            content_hash = ""
            if verified:
                content_hash = directory_digest(child)
                if not stored_hash or content_hash != stored_hash:
                    verified = False
                    state["verified"] = False
                    self._registry[manifest.id] = state
                    dirty = True
                    utils.log(
                        f"Плагин {manifest.id}: файлы изменены после установки из каталога, "
                        "отметка «Проверено разработчиком» снята", "WARN")
            elif stored_hash and source == "catalog":
                content_hash = directory_digest(child)

            enabled = bool(state.get("enabled", False))
            last_error = self._errors.get(manifest.id, str(state.get("last_error") or ""))
            result.append(InstalledPlugin(
                manifest=manifest,
                path=child,
                enabled=enabled,
                verified=verified,
                source=source,
                content_sha256=content_hash or stored_hash,
                archive_sha256=str(state.get("archive_sha256") or ""),
                catalog_id=str(state.get("catalog_id") or ""),
                installed_at=float(state.get("installed_at") or 0.0),
                last_error=last_error,
            ))
        if dirty:
            try:
                self._save_registry()
            except Exception:
                pass
        result.sort(key=lambda p: p.manifest.name.lower())
        return result

    def get_installed(self, plugin_id: str) -> Optional[InstalledPlugin]:
        for plugin in self.list_installed():
            if plugin.manifest.id == plugin_id:
                return plugin
        return None

    def is_installed(self, plugin_id: str) -> bool:
        return self.get_installed(plugin_id) is not None

    def get_error(self, plugin_id: str) -> str:
        return self._errors.get(plugin_id) or str(
            (self._registry.get(plugin_id) or {}).get("last_error") or "")

    def is_loaded(self, plugin_id: str) -> bool:
        return plugin_id in self._loaded

    def instance_payload(self, inst: Any) -> Dict[str, Any]:
        return {
            "id": getattr(inst, "id", ""),
            "label": getattr(inst, "label", ""),
            "version": getattr(inst, "mc_version", ""),
            "mc_version": getattr(inst, "mc_version", ""),
            "base_mc": getattr(inst, "base_mc", ""),
            "loader": getattr(inst, "loader", ""),
            "path": str(getattr(inst, "path", "")),
            "last_played": float(getattr(inst, "last_played", 0.0) or 0.0),
            "playtime": float(getattr(inst, "playtime", 0.0) or 0.0),
        }

    def install_local_zip(self, data: bytes, replace: bool = False) -> InstalledPlugin:
        return self._install_zip_bytes(
            bytes(data), source="local", verified=False, replace=replace)

    def install_local_folder(self, folder: Path | str, replace: bool = False) -> InstalledPlugin:
        source_path = Path(folder)
        if not source_path.is_dir():
            raise PluginValidationError("Выбранная папка не найдена")
        manifest = read_manifest(source_path)
        target = (paths.plugins_dir() / manifest.id).resolve()
        try:
            if source_path.resolve() == target:
                raise PluginError("Эта папка уже является установленным плагином")
        except OSError:
            pass

        staging = paths.temp_dir() / f"plugin_stage_{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        try:
            shutil.copytree(
                source_path, staging,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo", ".git"),
                dirs_exist_ok=True)
            manifest = read_manifest(staging)
            return self._finalize_install(
                staging, manifest, source="local", verified=False, replace=replace)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def install_catalog_archive(self, entry: CatalogEntry, data: bytes,
                                replace: bool = False) -> InstalledPlugin:
        archive_sha = hashlib.sha256(data).hexdigest()
        if entry.sha256 and archive_sha.lower() != entry.sha256.lower():
            raise PluginValidationError(
                "Контрольная сумма архива не совпадает с официальным каталогом")
        return self._install_zip_bytes(
            bytes(data),
            source="catalog",
            verified=True,
            expected_id=entry.id,
            expected_version=entry.version,
            catalog_id=entry.id,
            archive_sha_expected=archive_sha,
            replace=replace,
        )

    def _install_zip_bytes(self, data: bytes, *, source: str, verified: bool,
                           expected_id: str = "", expected_version: str = "",
                           catalog_id: str = "", archive_sha_expected: str = "",
                           replace: bool = False) -> InstalledPlugin:
        archive_sha = hashlib.sha256(data).hexdigest()
        if archive_sha_expected and archive_sha.lower() != archive_sha_expected.lower():
            raise PluginValidationError("Контрольная сумма архива не совпадает")
        staging = paths.temp_dir() / f"plugin_stage_{uuid.uuid4().hex}"
        staging.mkdir(parents=True, exist_ok=False)
        try:
            try:
                _extract_zip(data, staging)
            except zipfile.BadZipFile as exc:
                raise PluginValidationError("Некорректный ZIP-архив") from exc
            manifest = read_manifest(staging)
            if expected_id and manifest.id != expected_id:
                raise PluginValidationError(
                    "ID плагина в архиве не совпадает с официальным каталогом")
            if expected_version and manifest.version != expected_version:
                raise PluginValidationError(
                    "Версия плагина в архиве не совпадает с официальным каталогом")
            return self._finalize_install(
                staging, manifest,
                source=source,
                verified=bool(verified and source == "catalog"),
                catalog_id=catalog_id or (manifest.id if source == "catalog" else ""),
                archive_sha256=archive_sha,
                replace=replace,
            )
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def _finalize_install(self, staging: Path, manifest: PluginManifest, *,
                          source: str, verified: bool, catalog_id: str = "",
                          archive_sha256: str = "",
                          replace: bool = False) -> InstalledPlugin:
        existing = self.get_installed(manifest.id)
        target = paths.plugins_dir() / manifest.id
        if existing is not None or target.exists():
            if not replace:
                raise PluginAlreadyInstalled(manifest.id, manifest)
            self.unload_plugin(manifest.id, rebind=False)
            if existing is not None and existing.path.exists():
                self._remove_dir(existing.path)
            if target.exists():
                self._remove_dir(target)

        try:
            shutil.copytree(staging, target)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise

        content_sha = directory_digest(target)
        installed_at = time.time()
        state = self._registry.get(manifest.id)
        state = dict(state) if isinstance(state, dict) else {}
        state.update({
            "enabled": True,
            "source": source,
            "verified": bool(verified and source == "catalog"),
            "content_sha256": content_sha,
            "archive_sha256": archive_sha256,
            "catalog_id": catalog_id,
            "installed_at": installed_at,
            "last_error": "",
        })
        self._registry[manifest.id] = state
        self._errors.pop(manifest.id, None)
        self._save_registry()
        utils.log(f"Плагин установлен: {manifest.id} {manifest.version} ({source})")
        self.load_plugin(manifest.id)
        installed = self.get_installed(manifest.id)
        if installed is None:
            raise PluginError("Не удалось сохранить установленный плагин")
        return installed

    def _remove_dir(self, path: Path) -> None:
        root = paths.plugins_dir().resolve()
        try:
            target = Path(path).resolve()
            target.relative_to(root)
        except Exception:
            utils.log(f"Отказ удаления пути вне папки плагинов: {path}", "WARN")
            return
        if target == root:
            return
        if target.exists():
            shutil.rmtree(target, ignore_errors=False)

    def uninstall_plugin(self, plugin_id: str, remove_data: bool = False) -> bool:
        plugin = self.get_installed(plugin_id)
        if plugin is None:
            raise PluginNotFound(plugin_id)
        self.unload_plugin(plugin_id, rebind=False)
        self._remove_dir(plugin.path)
        self._registry.pop(plugin_id, None)
        self._errors.pop(plugin_id, None)
        if remove_data:
            shutil.rmtree(paths.plugin_data_dir(plugin_id), ignore_errors=True)
        self._save_registry()
        utils.log(f"Плагин удалён: {plugin_id}")
        self.rebind_ui()
        return True

    remove_plugin = uninstall_plugin

    def set_enabled(self, plugin_id: str, enabled: bool) -> bool:
        plugin = self.get_installed(plugin_id)
        if plugin is None:
            raise PluginNotFound(plugin_id)
        state = dict(self._registry.get(plugin_id) or {})
        state.setdefault("source", plugin.source)
        state.setdefault("verified", plugin.verified)
        if plugin.verified and not state.get("content_sha256"):
            state["content_sha256"] = directory_digest(plugin.path)
        state.setdefault("installed_at", plugin.installed_at or time.time())
        state["enabled"] = bool(enabled)
        self._registry[plugin_id] = state
        self._save_registry()
        if enabled:
            return self.load_plugin(plugin_id) is not None
        self.unload_plugin(plugin_id)
        return True

    def load_enabled(self) -> None:
        for plugin in self.list_installed():
            if plugin.enabled and plugin.manifest.id not in self._loaded:
                self.load_plugin(plugin.manifest.id)
        self.refresh_ui()

    def load_plugin(self, plugin_id: str) -> Optional[LoadedPlugin]:
        if plugin_id in self._loaded:
            return self._loaded[plugin_id]
        plugin = self.get_installed(plugin_id)
        if plugin is None:
            self._errors[plugin_id] = "Плагин не найден"
            return None
        manifest = plugin.manifest
        plugin_dir = plugin.path.resolve()
        entry_file = (plugin_dir / manifest.entry).resolve()
        safe_name = re.sub(r"[^a-zA-Z0-9_]", "_", manifest.id)
        module_name = f"fimple_plugin_{safe_name}_{uuid.uuid4().hex[:8]}"
        path_str = str(plugin_dir)
        added_path = False
        before_modules = set(sys.modules)
        loaded: Optional[LoadedPlugin] = None
        try:
            try:
                entry_file.relative_to(plugin_dir)
            except ValueError:
                raise PluginValidationError("Точка входа выходит за пределы папки плагина")
            if not entry_file.is_file():
                raise PluginValidationError(f"Не найден файл плагина: {manifest.entry}")

            if path_str not in sys.path:
                sys.path.insert(0, path_str)
                added_path = True
            spec = importlib.util.spec_from_file_location(
                module_name, entry_file, submodule_search_locations=[path_str])
            if spec is None or spec.loader is None:
                raise PluginError("Не удалось загрузить модуль плагина")
            module = importlib.util.module_from_spec(spec)
            sys.modules[module_name] = module
            self._contribs[plugin_id] = PluginContributions()

            spec.loader.exec_module(module)

            submodules: List[str] = []
            for name in set(sys.modules) - before_modules:
                mod = sys.modules.get(name)
                filename = getattr(mod, "__file__", None)
                if not filename:
                    continue
                try:
                    if Path(filename).resolve().is_relative_to(plugin_dir):
                        submodules.append(name)
                except Exception:
                    pass
            if module_name not in submodules:
                submodules.append(module_name)

            api = PluginAPI(self, manifest, plugin_dir)
            loaded = LoadedPlugin(
                manifest=manifest,
                module=module,
                module_name=module_name,
                api=api,
                submodules=submodules,
            )
            self._loaded[plugin_id] = loaded
            if added_path:
                self._path_added[plugin_id] = path_str

            register = getattr(module, "register", None)
            if not callable(register):
                raise PluginError(
                    f"В {manifest.entry} не найдена функция register(api)")
            register(api)

            self._errors.pop(plugin_id, None)
            state = dict(self._registry.get(plugin_id) or {})
            state.setdefault("source", plugin.source)
            state.setdefault("verified", plugin.verified)
            if plugin.verified and not state.get("content_sha256"):
                state["content_sha256"] = directory_digest(plugin.path)
            state["last_error"] = ""
            self._registry[plugin_id] = state
            self._save_registry()
            utils.log(f"Плагин загружен: {manifest.id} {manifest.version}")
            self.rebind_ui()
            return loaded
        except Exception as exc:
            self._loaded.pop(plugin_id, None)
            self._contribs.pop(plugin_id, None)
            self._path_added.pop(plugin_id, None)
            if loaded is not None:
                for name in loaded.submodules:
                    sys.modules.pop(name, None)
            sys.modules.pop(module_name, None)
            for name in set(sys.modules) - before_modules:
                mod = sys.modules.get(name)
                filename = getattr(mod, "__file__", None)
                if not filename:
                    continue
                try:
                    if Path(filename).resolve().is_relative_to(plugin_dir):
                        sys.modules.pop(name, None)
                except Exception:
                    pass
            if added_path:
                try:
                    sys.path.remove(path_str)
                except ValueError:
                    pass
            message = f"{type(exc).__name__}: {exc}"
            self._errors[plugin_id] = message
            state = dict(self._registry.get(plugin_id) or {})
            state.setdefault("source", plugin.source)
            state.setdefault("verified", plugin.verified)
            state["last_error"] = message
            self._registry[plugin_id] = state
            try:
                self._save_registry()
            except Exception:
                pass
            utils.log(f"Плагин {plugin_id}: ошибка загрузки: {message}", "ERROR")
            self.rebind_ui()
            return None

    def unload_plugin(self, plugin_id: str, rebind: bool = True) -> None:
        loaded = self._loaded.pop(plugin_id, None)
        contrib = self._contribs.pop(plugin_id, None)
        self._path_added.pop(plugin_id, None)
        if loaded is not None:
            if contrib is not None:
                for callback in reversed(contrib.shutdown):
                    self._safe_call(plugin_id, callback, "завершение работы")
            unregister = getattr(loaded.module, "unregister", None)
            if callable(unregister):
                self._safe_call(plugin_id, unregister, "unregister")
            for name in loaded.submodules:
                sys.modules.pop(name, None)
            sys.modules.pop(loaded.module_name, None)
            try:
                plugin_dir = loaded.api.plugin_dir.resolve()

                def _belongs(mod: Any) -> bool:
                    filename = getattr(mod, "__file__", None)
                    if not filename:
                        return False
                    try:
                        return Path(filename).resolve().is_relative_to(plugin_dir)
                    except Exception:
                        return False

                for name in [n for n, m in list(sys.modules.items()) if _belongs(m)]:
                    sys.modules.pop(name, None)
                while str(plugin_dir) in sys.path:
                    sys.path.remove(str(plugin_dir))
            except Exception:
                pass
        if rebind:
            self.rebind_ui()

    def unload_all(self) -> None:
        for plugin_id in list(self._loaded):
            self.unload_plugin(plugin_id, rebind=False)
        for plugin_id in list(self._contribs):
            self._contribs.pop(plugin_id, None)
        if self.window is not None:
            try:
                self.rebind_ui()
            except Exception:
                pass

    def _contrib_for(self, plugin_id: str) -> PluginContributions:
        contrib = self._contribs.get(plugin_id)
        if contrib is None:
            raise PluginError("Плагин не активен")
        return contrib

    def register_home_action(self, plugin_id: str, label: str,
                             callback: Callable[[], Any], tooltip: str = "",
                             icon: str = "") -> None:
        if not callable(callback):
            raise TypeError("callback должен быть вызываемой функцией")
        text = str(label or "").strip()
        if not text:
            raise ValueError("Название действия не может быть пустым")
        contrib = self._contrib_for(plugin_id)
        contrib.home_actions.append({
            "label": text,
            "callback": callback,
            "tooltip": str(tooltip or ""),
            "icon": str(icon or ""),
        })
        self._rebind_home_actions()

    def register_settings_section(self, plugin_id: str, title: str,
                                  factory: Callable[..., Any]) -> None:
        if not callable(factory):
            raise TypeError("factory должен быть вызываемой функцией")
        text = str(title or "").strip()
        if not text:
            raise ValueError("Название раздела не может быть пустым")
        contrib = self._contrib_for(plugin_id)
        contrib.settings_sections.append({"title": text, "factory": factory})
        self._rebind_settings_sections()

    def register_event(self, plugin_id: str, event: str,
                       callback: Callable[..., Any]) -> None:
        if not callable(callback):
            raise TypeError("callback должен быть вызываемой функцией")
        contrib = self._contrib_for(plugin_id)
        contrib.events.setdefault(str(event), []).append(callback)

    def register_shutdown(self, plugin_id: str, callback: Callable[[], Any]) -> None:
        if not callable(callback):
            raise TypeError("callback должен быть вызываемой функцией")
        contrib = self._contrib_for(plugin_id)
        contrib.shutdown.append(callback)

    def emit_event(self, event: str, payload: Optional[Dict[str, Any]] = None) -> None:
        data = dict(payload or {})
        for plugin_id, contrib in list(self._contribs.items()):
            callbacks = list(contrib.events.get(event, []))
            for callback in callbacks:
                try:
                    try:
                        sig = inspect.signature(callback)
                        params = [
                            p for p in sig.parameters.values()
                            if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                                          inspect.Parameter.POSITIONAL_OR_KEYWORD)
                        ]
                        has_var = any(
                            p.kind == inspect.Parameter.VAR_POSITIONAL
                            for p in sig.parameters.values())
                    except (TypeError, ValueError):
                        params, has_var = [], True
                    if has_var or len(params) >= 1:
                        callback(data)
                    else:
                        callback()
                except Exception as exc:
                    utils.log(
                        f"[plugin:{plugin_id}] ошибка в обработчике события "
                        f"«{event}»: {type(exc).__name__}: {exc}", "ERROR")

    def _safe_call(self, plugin_id: str, callback: Callable[..., Any], what: str) -> None:
        try:
            callback()
        except Exception as exc:
            utils.log(
                f"[plugin:{plugin_id}] ошибка ({what}): {type(exc).__name__}: {exc}",
                "ERROR")

    def _page(self, key: str) -> Any:
        window = self.window
        if window is None:
            return None
        pages = getattr(window, "pages", None)
        if isinstance(pages, dict):
            return pages.get(key)
        return None

    def notify(self, text: str, kind: str = "info") -> None:
        def do() -> None:
            window = self.window
            if window is None:
                return
            try:
                if hasattr(window, "show_message"):
                    window.show_message(text, kind)
            except Exception:
                utils.log(f"Уведомление плагина: {text}")

        self._schedule_ui(do)

    def open_path(self, path: str) -> None:
        text = str(path)
        if re.match(r"^https?://", text, re.IGNORECASE):
            import webbrowser

            webbrowser.open(text)
            return
        utils.open_path(Path(text))

    def launch_instance(self, instance_id: str) -> bool:
        from . import instances as instmod

        inst = instmod.repo().get(instance_id)
        if inst is None:
            return False

        def do() -> None:
            window = self.window
            if window is not None and hasattr(window, "launch_instance"):
                window.launch_instance(inst)
            else:
                instmod.launch(inst)

        self._schedule_ui(do)
        return True

    def _schedule_ui(self, fn: Callable[[], Any]) -> None:
        try:
            from PySide6.QtCore import QTimer
            from PySide6.QtWidgets import QApplication

            if QApplication.instance() is not None:
                QTimer.singleShot(0, fn)
                return
        except Exception:
            pass
        fn()

    def refresh_ui(self) -> None:
        self.rebind_ui()
        page = self._page("settings")
        section = getattr(page, "plugins_section", None) if page is not None else None
        if section is not None and hasattr(section, "refresh_from_manager"):
            try:
                section.refresh_from_manager()
            except Exception as exc:
                utils.log(f"Обновление раздела плагинов: {exc}", "WARN")

    def rebind_ui(self) -> None:
        self._rebind_home_actions()
        self._rebind_settings_sections()

    def _rebind_home_actions(self) -> None:
        page = self._page("home")
        if page is None:
            return
        layout = getattr(page, "plugin_actions_lay", None)
        bar = getattr(page, "plugin_actions_bar", None)
        if layout is None or bar is None:
            return
        self._clear_layout(layout)
        actions: List[Tuple[str, Dict[str, Any]]] = []
        for plugin_id, contrib in self._contribs.items():
            for action in contrib.home_actions:
                actions.append((plugin_id, action))
        if not actions:
            bar.setVisible(False)
            return
        from .ui.widgets import GhostButton

        for plugin_id, action in actions:
            button = GhostButton(action["label"], icon_name=action.get("icon") or "puzzle")
            if action.get("tooltip"):
                button.setToolTip(action["tooltip"])
            callback = action["callback"]
            button.clicked.connect(
                lambda _checked=False, pid=plugin_id, cb=callback:
                self._safe_call(pid, cb, "действие на главной"))
            layout.addWidget(button)
        layout.addStretch(1)
        bar.setVisible(True)

    def _clear_layout(self, layout: Any) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def _rebind_settings_sections(self) -> None:
        page = self._page("settings")
        if page is None:
            return
        layout = getattr(page, "plugin_sections_lay", None)
        if layout is None:
            return
        self._clear_layout(layout)
        for plugin_id, contrib in list(self._contribs.items()):
            loaded = self._loaded.get(plugin_id)
            if loaded is None:
                continue
            for section in list(contrib.settings_sections):
                try:
                    widget = self._make_section_widget(loaded.api, section["factory"])
                except Exception as exc:
                    utils.log(
                        f"[plugin:{plugin_id}] ошибка создания раздела "
                        f"«{section.get('title', '')}»: {type(exc).__name__}: {exc}",
                        "ERROR")
                    continue
                if widget is None:
                    continue
                try:
                    from PySide6.QtWidgets import QVBoxLayout, QWidget

                    if not isinstance(widget, QWidget):
                        raise TypeError("фабрика раздела должна вернуть QWidget")
                    from .ui.widgets import FlatCard, label

                    card = FlatCard()
                    box = QVBoxLayout(card)
                    box.setContentsMargins(14, 11, 14, 12)
                    box.setSpacing(10)
                    box.addWidget(label(section["title"], size=15, bold=True))
                    box.addWidget(widget)
                    layout.addWidget(card)
                except Exception as exc:
                    utils.log(
                        f"[plugin:{plugin_id}] ошибка добавления раздела "
                        f"«{section.get('title', '')}»: {type(exc).__name__}: {exc}",
                        "ERROR")

    def _make_section_widget(self, api: PluginAPI, factory: Callable[..., Any]) -> Any:
        try:
            sig = inspect.signature(factory)
            params = [
                p for p in sig.parameters.values()
                if p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                              inspect.Parameter.POSITIONAL_OR_KEYWORD)
            ]
            has_var = any(
                p.kind == inspect.Parameter.VAR_POSITIONAL
                for p in sig.parameters.values())
            if has_var or len(params) >= 1:
                return factory(api)
            return factory()
        except (TypeError, ValueError):
            return factory(api)
