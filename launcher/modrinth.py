from __future__ import annotations

import hashlib
import json
import shutil
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import paths, utils
from .config import get_config

API = "https://api.modrinth.com/v2"
HEADERS = {"User-Agent": "FimpleLauncher/1.0 (minecraft launcher)"}
MOD_META_FILE = "modrinth_mods.json"
SHADER_META_FILE = "modrinth_shaders.json"
RESOURCEPACK_META_FILE = "modrinth_resourcepacks.json"
_META_LOCK = threading.Lock()

CONTENT_DIRS: Dict[str, str] = {
    "mod": "mods",
    "shader": "shaderpacks",
    "resourcepack": "resourcepacks",
}

CONTENT_META_FILES: Dict[str, str] = {
    "mod": MOD_META_FILE,
    "shader": SHADER_META_FILE,
    "resourcepack": RESOURCEPACK_META_FILE,
}

_CONTENT_ALIASES = {
    "mod": "mod",
    "mods": "mod",
    "shader": "shader",
    "shaders": "shader",
    "resourcepack": "resourcepack",
    "resourcepacks": "resourcepack",
    "resource_pack": "resourcepack",
    "resource_packs": "resourcepack",
    "resource-pack": "resourcepack",
    "resource-packs": "resourcepack",
}

_PROJECT_URL_PATHS = {
    "mod": "mod",
    "shader": "shader",
    "resourcepack": "resourcepack",
}


def content_type_key(content_type: str) -> str:
    key = _CONTENT_ALIASES.get((content_type or "mod").strip().lower())
    if key is None:
        raise ValueError(f"Unknown content type: {content_type}")
    return key


@dataclass
class Project:
    id: str
    title: str
    description: str = ""
    icon: str = ""
    author: str = ""
    downloads: int = 0
    follows: int = 0
    versions: List[str] = field(default_factory=list)
    client_side: str = ""
    server_side: str = ""
    project_type: str = "mod"
    slug: str = ""

    @property
    def url(self) -> str:
        kind = _PROJECT_URL_PATHS.get((self.project_type or "mod").lower(), "mod")
        return f"https://modrinth.com/{kind}/{self.slug or self.id}"

    def downloads_text(self) -> str:
        d = self.downloads
        if d >= 1_000_000:
            return f"{d / 1_000_000:.1f}M"
        if d >= 1_000:
            return f"{d / 1_000:.0f}K"
        return str(d)


@dataclass
class ModVersion:
    id: str
    project_id: str
    name: str
    version_number: str
    game_versions: List[str]
    loaders: List[str]
    version_type: str = "release"
    downloads: int = 0
    files: List[dict] = field(default_factory=list)
    dependencies: List[dict] = field(default_factory=list)
    date_published: str = ""

    @property
    def file(self) -> Optional[dict]:
        primary = [f for f in self.files if f.get("primary")]
        return (primary or self.files or [None])[0]

    def loader_text(self) -> str:
        return ", ".join(l.capitalize() for l in self.loaders)

    def mc_text(self) -> str:
        gv = self.game_versions
        if len(gv) > 4:
            return f"{gv[0]}…{gv[-1]} ({len(gv)})"
        return ", ".join(gv)

    def downloads_text(self) -> str:
        d = self.downloads
        if d >= 1_000_000:
            return f"{d / 1_000_000:.1f}M"
        if d >= 1_000:
            return f"{d / 1_000:.0f}K"
        return str(d)


@dataclass
class InstalledItem:
    name: str
    path: Path
    enabled: bool = True
    is_dir: bool = False


def _session():
    import requests

    s = requests.Session()
    s.headers.update(HEADERS)
    return s


def _project_from_hit(hit: dict) -> Project:
    return Project(
        id=hit.get("project_id", ""),
        slug=hit.get("slug", ""),
        title=hit.get("title", ""),
        description=hit.get("description", ""),
        icon=hit.get("icon_url") or "",
        author=hit.get("author", ""),
        downloads=int(hit.get("downloads") or 0),
        follows=int(hit.get("follows") or 0),
        versions=hit.get("versions") or [],
        client_side=hit.get("client_side", ""),
        server_side=hit.get("server_side", ""),
        project_type=hit.get("project_type", "mod") or "mod",
    )


def search(query: str, loaders: Sequence[str] = (), game_version: str = "",
           project_type: str = "mod", limit: int = 40) -> List[Project]:
    s = _session()
    facets = [[f"project_type:{project_type}"]]
    if loaders:
        facets.append(["categories:" + l for l in loaders])
    if game_version:
        facets.append([f"versions:{game_version}"])
    r = s.get(f"{API}/search", params={
        "query": query,
        "facets": json.dumps(facets),
        "limit": limit,
        "index": "relevance",
    }, timeout=15)
    r.raise_for_status()
    return [_project_from_hit(h) for h in r.json().get("hits", [])]


def project(project_id: str) -> Project:
    s = _session()
    r = s.get(f"{API}/project/{project_id}", timeout=15)
    r.raise_for_status()
    d = r.json()
    return Project(
        id=d.get("id", project_id),
        slug=d.get("slug", ""),
        title=d.get("title", ""),
        description=d.get("description", ""),
        icon=d.get("icon_url") or "",
        author=d.get("display_name") or d.get("team", "") and ", ".join(
            t.get("name", "") for t in d.get("team", [])) or "",
        downloads=int(d.get("downloads") or 0),
        follows=int(d.get("follows") or 0),
        versions=[v["version_number"] for v in d.get("versions", [])],
        client_side=d.get("client_side", ""),
        server_side=d.get("server_side", ""),
        project_type=d.get("project_type", "mod"),
    )


def _mod_version_from_dict(v: dict, project_id: str = "") -> ModVersion:
    return ModVersion(
        id=str(v.get("id", "") or ""),
        project_id=str(v.get("project_id", project_id) or project_id),
        name=str(v.get("name", "") or ""),
        version_number=str(v.get("version_number", "") or ""),
        game_versions=list(v.get("game_versions") or []),
        loaders=list(v.get("loaders") or []),
        version_type=str(v.get("version_type", "release") or "release"),
        downloads=int(v.get("downloads") or 0),
        files=[f for f in (v.get("files") or []) if isinstance(f, dict)],
        dependencies=[d for d in (v.get("dependencies") or []) if isinstance(d, dict)],
        date_published=str(v.get("date_published", "") or ""),
    )


def versions(project_id: str) -> List[ModVersion]:
    s = _session()
    r = s.get(f"{API}/project/{project_id}/version", timeout=15)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, list):
        return []
    return [_mod_version_from_dict(v, project_id) for v in data if isinstance(v, dict)]


def _valid_api_id(value: str) -> str:
    value = str(value or "").strip()
    if not value or len(value) > 120:
        raise ValueError("Некорректный идентификатор Modrinth")
    if any(ch.isspace() or ch in "/\\?#&%" for ch in value):
        raise ValueError("Некорректный идентификатор Modrinth")
    return value


def fetch_version(version_id: str) -> ModVersion:
    vid = _valid_api_id(version_id)
    s = _session()
    r = s.get(f"{API}/version/{vid}", timeout=20)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        raise RuntimeError("Modrinth вернул некорректный ответ")
    version = _mod_version_from_dict(data)
    if not version.id:
        version.id = vid
    return version


def fetch_versions_by_ids(version_ids: Sequence[str]) -> Dict[str, ModVersion]:
    ids = sorted({str(v).strip() for v in version_ids if str(v or "").strip()})
    if not ids:
        return {}
    from concurrent.futures import ThreadPoolExecutor

    def load(vid: str):
        try:
            return vid, fetch_version(vid)
        except Exception as e:
            utils.log(f"Modrinth version {vid}: {e}", "WARN")
            return vid, None

    out: Dict[str, ModVersion] = {}
    workers = min(8, len(ids))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for vid, version in pool.map(load, ids):
            if version is not None:
                out[vid] = version
    return out


def lookup_versions_by_hashes(hashes: Sequence[str], algorithm: str = "sha1") -> Dict[str, dict]:
    algo = str(algorithm or "sha1").strip().lower()
    if algo not in ("sha1", "sha256", "sha512"):
        raise ValueError(f"Неподдерживаемый алгоритм хеша: {algorithm}")
    unique: List[str] = []
    seen = set()
    for h in hashes:
        value = str(h or "").strip().lower()
        if value and value not in seen:
            seen.add(value)
            unique.append(value)
    if not unique:
        return {}
    s = _session()
    out: Dict[str, dict] = {}
    for i in range(0, len(unique), 100):
        chunk = unique[i:i + 100]
        r = s.post(f"{API}/version_files",
                   json={"hashes": chunk, "algorithm": algo}, timeout=25)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            if isinstance(value, dict):
                out[str(key).lower()] = value
    return out


def projects_by_ids(project_ids: Sequence[str]) -> Dict[str, dict]:
    return _fetch_projects(project_ids)


def is_compatible(version: ModVersion, loaders: Sequence[str],
                  game_version: str) -> bool:
    if game_version and game_version not in version.game_versions:
        return False
    if loaders and not (set(version.loaders) & set(loaders)):
        return False
    return True


def compatible_versions(items: Sequence[ModVersion], loaders: Sequence[str],
                        game_version: str) -> List[ModVersion]:
    out = [v for v in items if is_compatible(v, loaders, game_version)]
    type_rank = {"release": 3, "beta": 2, "alpha": 1}
    out.sort(key=lambda v: (v.date_published or "",
                            type_rank.get(v.version_type, 0), v.downloads),
             reverse=True)
    return out


def best_version(project_id: str, loaders: Sequence[str], game_version: str) -> Optional[ModVersion]:
    all_v = versions(project_id)
    if not all_v:
        return None
    compatible = compatible_versions(all_v, loaders, game_version)
    pool = compatible or all_v

    def score(v: ModVersion) -> tuple:
        loader_match = 1 if (not loaders or set(v.loaders) & set(loaders)) else 0
        mc_match = 1 if (not game_version or game_version in v.game_versions) else 0
        type_rank = {"release": 3, "beta": 2, "alpha": 1}.get(v.version_type, 0)
        return (mc_match, loader_match, type_rank, v.date_published or "", v.downloads)

    return sorted(pool, key=score, reverse=True)[0]


def resolve_dependencies(version: ModVersion, loaders: Sequence[str],
                         game_version: str) -> List[ModVersion]:
    if not version.dependencies:
        return []
    result: Dict[str, ModVersion] = {}

    def walk(project_id: str, seen: set):
        if project_id in seen:
            return
        seen.add(project_id)
        try:
            best = best_version(project_id, loaders, game_version)
        except Exception:
            return
        if not best:
            return
        result[project_id] = best
        for dep in best.dependencies:
            if dep.get("version_id") and dep.get("project_id"):
                walk(dep["project_id"], seen)

    seen = {version.project_id}
    for dep in version.dependencies:
        pid = dep.get("project_id")
        if pid:
            walk(pid, seen)
    return list(result.values())


def download_file(file_info: dict, dest_dir: Path, progress=None,
                  cancelled: Optional[Callable[[], bool]] = None) -> Path:
    import requests

    dest_dir = Path(dest_dir)
    filename = Path(str(file_info.get("filename") or "")).name
    if not filename or filename in (".", ".."):
        raise RuntimeError("Некорректное имя файла")
    dest_dir.mkdir(parents=True, exist_ok=True)
    folder = dest_dir.resolve()
    target = dest_dir / filename
    try:
        if target.resolve().parent != folder:
            raise RuntimeError("Некорректный путь файла")
    except OSError:
        raise RuntimeError("Некорректный путь файла")
    tmp = target.with_name(target.name + ".part")
    total = int(file_info.get("size") or 0)
    downloaded = 0
    try:
        with requests.get(file_info["url"], stream=True, timeout=60, headers=HEADERS) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1024 * 256):
                    if cancelled and cancelled():
                        raise RuntimeError("Операция отменена")
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress:
                        progress(downloaded, total,
                                 int(downloaded * 100 / total) if total else 0)
        tmp.replace(target)
        return target
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _download(file_info: dict, dest_dir: Path, progress=None,
              cancelled: Optional[Callable[[], bool]] = None) -> Path:
    if cancelled is None:
        return download_file(file_info, dest_dir, progress)
    return download_file(file_info, dest_dir, progress, cancelled)


def install_mod(inst_dir: Path, version: ModVersion, progress=None,
                with_deps: bool = True, loaders: Sequence[str] = (),
                game_version: str = "",
                project: Optional[Project] = None,
                cancelled: Optional[Callable[[], bool]] = None) -> List[Path]:
    inst_dir = Path(inst_dir)
    mods_dir = inst_dir / CONTENT_DIRS["mod"]
    out: List[Path] = []
    targets = [version]
    if with_deps:
        targets += resolve_dependencies(version, loaders, game_version)
    for i, v in enumerate(targets):
        if cancelled and cancelled():
            raise RuntimeError("Операция отменена")
        f = v.file
        if not f:
            continue
        path = _download(f, mods_dir, progress, cancelled)
        out.append(path)
        meta = _version_metadata(v, project if i == 0 else None)
        update_mod_metadata(inst_dir, {path.name: meta})
    return out


def install_project(inst_dir: Path, project_id: str, loaders: Sequence[str],
                    game_version: str, progress=None, with_deps: bool = True,
                    cancelled: Optional[Callable[[], bool]] = None) -> List[Path]:
    v = best_version(project_id, loaders, game_version)
    if not v:
        raise RuntimeError("Подходящая версия мода не найдена")
    return install_mod(inst_dir, v, progress, with_deps, loaders, game_version,
                       cancelled=cancelled)


def install_content(inst_dir: Path, content_type: str, version: ModVersion,
                    progress=None, with_deps: bool = True,
                    loaders: Sequence[str] = (), game_version: str = "",
                    project: Optional[Project] = None,
                    cancelled: Optional[Callable[[], bool]] = None) -> List[Path]:
    key = content_type_key(content_type)
    inst_dir = Path(inst_dir)
    if key == "mod":
        return install_mod(inst_dir, version, progress=progress,
                           with_deps=with_deps, loaders=loaders,
                           game_version=game_version, project=project,
                           cancelled=cancelled)
    folder = inst_dir / CONTENT_DIRS[key]
    f = version.file
    if not f:
        raise RuntimeError("В выбранной версии нет доступного файла")
    if cancelled and cancelled():
        raise RuntimeError("Операция отменена")
    path = _download(f, folder, progress, cancelled)
    meta = _version_metadata(version, project)
    update_content_metadata(inst_dir, {path.name: meta}, key)
    return [path]


def install_project_content(inst_dir: Path, content_type: str, project_id: str,
                            loaders: Sequence[str], game_version: str,
                            progress=None, with_deps: bool = True,
                            project: Optional[Project] = None,
                            cancelled: Optional[Callable[[], bool]] = None) -> List[Path]:
    key = content_type_key(content_type)
    if key == "mod":
        return install_project(inst_dir, project_id, loaders, game_version,
                               progress, with_deps, cancelled)
    v = best_version(project_id, loaders, game_version)
    if not v:
        raise RuntimeError("Подходящая версия не найдена")
    return install_content(inst_dir, key, v, progress=progress,
                           with_deps=False, loaders=loaders,
                           game_version=game_version, project=project,
                           cancelled=cancelled)


def _meta_file(inst_dir: Path, content_type: str = "mod") -> Path:
    key = content_type_key(content_type)
    return Path(inst_dir) / CONTENT_META_FILES[key]


def load_content_metadata(inst_dir: Path, content_type: str = "mod") -> Dict[str, dict]:
    data = utils.read_json(_meta_file(inst_dir, content_type), {})
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def update_content_metadata(inst_dir: Path, updates: Dict[str, dict],
                            content_type: str = "mod") -> Dict[str, dict]:
    key = content_type_key(content_type)
    if not updates:
        return load_content_metadata(inst_dir, key)
    with _META_LOCK:
        data = load_content_metadata(inst_dir, key)
        data.update(updates)
        try:
            Path(inst_dir).mkdir(parents=True, exist_ok=True)
            utils.write_json(_meta_file(inst_dir, key), data)
        except OSError as e:
            utils.log(f"Не удалось сохранить метаданные ({key}): {e}", "WARN")
    return data


def remove_content_metadata(inst_dir: Path, name: str,
                            content_type: str = "mod") -> None:
    key = content_type_key(content_type)
    with _META_LOCK:
        data = load_content_metadata(inst_dir, key)
        if name not in data:
            return
        data.pop(name, None)
        try:
            utils.write_json(_meta_file(inst_dir, key), data)
        except OSError as e:
            utils.log(f"Не удалось обновить метаданные ({key}): {e}", "WARN")


def load_mod_metadata(inst_dir: Path) -> Dict[str, dict]:
    return load_content_metadata(inst_dir, "mod")


def update_mod_metadata(inst_dir: Path, updates: Dict[str, dict]) -> Dict[str, dict]:
    return update_content_metadata(inst_dir, updates, "mod")


def _version_metadata(version: ModVersion, project: Optional[Project] = None) -> dict:
    pid = version.project_id or ""
    icon = ""
    title = ""
    if project is not None and project.id == pid:
        icon = project.icon or ""
        title = project.title or ""
    return {
        "project_id": pid,
        "icon": icon,
        "icon_checked": bool(icon),
        "title": title,
        "version": version.version_number or "",
        "version_id": version.id or "",
    }


def mod_icon_for(meta: Optional[dict]) -> str:
    if not isinstance(meta, dict):
        return ""
    icon = str(meta.get("icon") or "").strip()
    if icon:
        return icon
    if meta.get("icon_checked"):
        return ""
    pid = str(meta.get("project_id") or "").strip()
    return mod_icon_url(pid) if pid else ""


def content_icon_for(meta: Optional[dict]) -> str:
    return mod_icon_for(meta)


def mod_needs_resolution(meta: Optional[dict]) -> bool:
    if not isinstance(meta, dict):
        return True
    pid = str(meta.get("project_id") or "").strip()
    if not pid:
        return False
    return not bool(meta.get("icon_checked"))


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _lookup_versions_by_hash(hashes: Sequence[str]) -> Dict[str, dict]:
    return lookup_versions_by_hashes(hashes, "sha1")


def _fetch_projects(project_ids: Sequence[str]) -> Dict[str, dict]:
    ids = sorted({str(p) for p in project_ids if p})
    out: Dict[str, dict] = {}
    if not ids:
        return out
    s = _session()
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        r = s.get(f"{API}/projects", params={"ids": json.dumps(chunk)}, timeout=20)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, list):
            continue
        for d in data:
            if isinstance(d, dict) and d.get("id"):
                out[str(d["id"])] = d
    return out


def resolve_installed_content(inst_dir: Path, content_type: str = "mod") -> Dict[str, dict]:
    key = content_type_key(content_type)
    inst_dir = Path(inst_dir)
    meta = load_content_metadata(inst_dir, key)
    items = list_installed_content(inst_dir, key)
    updates: Dict[str, dict] = {}

    hash_to_names: Dict[str, List[str]] = {}
    for item in items:
        if item.name in meta:
            continue
        if item.is_dir:
            updates[item.name] = {"project_id": "", "icon": "", "title": "",
                                  "version": "", "checked": True,
                                  "icon_checked": True}
            continue
        try:
            digest = _sha1(item.path)
        except OSError:
            updates[item.name] = {"project_id": "", "icon": "", "title": "",
                                  "version": "", "checked": True,
                                  "icon_checked": True}
            continue
        hash_to_names.setdefault(digest, []).append(item.name)

    found = _lookup_versions_by_hash(list(hash_to_names.keys())) \
        if hash_to_names else {}
    for digest, names in hash_to_names.items():
        version_data = found.get(digest)
        for name in names:
            if not version_data:
                updates[name] = {"project_id": "", "icon": "", "title": "",
                                 "version": "", "checked": True,
                                 "icon_checked": True}
                continue
            pid = str(version_data.get("project_id") or "")
            updates[name] = {
                "project_id": pid,
                "icon": "",
                "icon_checked": False,
                "title": str(version_data.get("name") or ""),
                "version": str(version_data.get("version_number") or ""),
                "version_id": str(version_data.get("id") or ""),
            }

    merged = dict(meta)
    merged.update(updates)
    need_icons: List[Tuple[str, str]] = []
    for item in items:
        entry = merged.get(item.name)
        if not mod_needs_resolution(entry):
            continue
        pid = str((entry or {}).get("project_id") or "")
        if pid:
            need_icons.append((item.name, pid))

    if need_icons:
        details = _fetch_projects([pid for _name, pid in need_icons])
        for name, pid in need_icons:
            entry = dict(merged.get(name) or {})
            d = details.get(pid)
            if d:
                entry["icon"] = str(d.get("icon_url") or "")
                if d.get("title"):
                    entry["title"] = str(d.get("title") or "")
                if d.get("slug"):
                    entry["slug"] = str(d.get("slug") or "")
            entry["icon_checked"] = True
            updates[name] = entry

    if updates:
        return update_content_metadata(inst_dir, updates, key)
    return meta


def resolve_installed_mods(inst_dir: Path) -> Dict[str, dict]:
    return resolve_installed_content(inst_dir, "mod")


def resolve_installed_shaders(inst_dir: Path) -> Dict[str, dict]:
    return resolve_installed_content(inst_dir, "shader")


def resolve_installed_resourcepacks(inst_dir: Path) -> Dict[str, dict]:
    return resolve_installed_content(inst_dir, "resourcepack")


def list_local_mods(inst_dir: Path) -> List[Tuple[str, Path, bool]]:
    mods_dir = Path(inst_dir) / CONTENT_DIRS["mod"]
    if not mods_dir.exists():
        return []
    try:
        children = sorted(mods_dir.iterdir())
    except OSError:
        return []
    out = []
    for p in children:
        try:
            if p.is_dir():
                continue
        except OSError:
            continue
        name = p.name
        disabled = name.endswith(".disabled")
        if disabled:
            name = name[: -len(".disabled")]
        if not (name.endswith(".jar") or name.endswith(".zip")):
            continue
        out.append((name, p, not disabled))
    return out


def list_installed_content(inst_dir: Path, content_type: str = "mod") -> List[InstalledItem]:
    key = content_type_key(content_type)
    inst_dir = Path(inst_dir)
    if key == "mod":
        return [InstalledItem(name=name, path=path, enabled=enabled, is_dir=False)
                for name, path, enabled in list_local_mods(inst_dir)]
    folder = inst_dir / CONTENT_DIRS[key]
    if not folder.is_dir():
        return []
    try:
        children = sorted(folder.iterdir(), key=lambda p: p.name.casefold())
    except OSError:
        return []
    out: List[InstalledItem] = []
    for p in children:
        try:
            if p.name.startswith("."):
                continue
            if p.is_dir():
                out.append(InstalledItem(name=p.name, path=p, enabled=True, is_dir=True))
            elif p.name.lower().endswith(".zip"):
                out.append(InstalledItem(name=p.name, path=p, enabled=True, is_dir=False))
        except OSError:
            continue
    return out


def list_installed_shaders(inst_dir: Path) -> List[InstalledItem]:
    return list_installed_content(inst_dir, "shader")


def list_installed_resourcepacks(inst_dir: Path) -> List[InstalledItem]:
    return list_installed_content(inst_dir, "resourcepack")


def set_mod_enabled(path: Path, enabled: bool) -> None:
    if enabled and path.name.endswith(".disabled"):
        path.rename(path.with_name(path.name[: -len(".disabled")]))
    elif not enabled and not path.name.endswith(".disabled"):
        path.rename(path.with_name(path.name + ".disabled"))


def remove_mod(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def remove_content(inst_dir: Path, content_type: str, path: Path) -> bool:
    key = content_type_key(content_type)
    folder = Path(inst_dir) / CONTENT_DIRS[key]
    path = Path(path)
    if path.name in ("", ".", ".."):
        return False
    try:
        if path.parent.resolve() != folder.resolve():
            return False
    except OSError:
        return False
    try:
        exists = path.exists() or path.is_symlink()
    except OSError:
        return False
    if not exists:
        return False
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        else:
            path.unlink()
    except OSError as e:
        utils.log(f"Не удалось удалить {path}: {e}", "WARN")
        return False
    remove_content_metadata(inst_dir, path.name, key)
    if key == "mod" and path.name.endswith(".disabled"):
        remove_content_metadata(inst_dir, path.name[: -len(".disabled")], key)
    return True


def mod_icon_url(project_id: str) -> str:
    return f"https://cdn.modrinth.com/data/{project_id}/icon.png"
