from __future__ import annotations

import hashlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import paths, utils
from .config import get_config

API = "https://api.modrinth.com/v2"
HEADERS = {"User-Agent": "FimpleLauncher/1.0 (minecraft launcher)"}
MOD_META_FILE = "modrinth_mods.json"
_META_LOCK = threading.Lock()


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
        return f"https://modrinth.com/mod/{self.slug or self.id}"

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
        project_type=hit.get("project_type", "mod"),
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


def versions(project_id: str) -> List[ModVersion]:
    s = _session()
    r = s.get(f"{API}/project/{project_id}/version", timeout=15)
    r.raise_for_status()
    out = []
    for v in r.json():
        out.append(ModVersion(
            id=v.get("id", ""),
            project_id=v.get("project_id", project_id),
            name=v.get("name", ""),
            version_number=v.get("version_number", ""),
            game_versions=v.get("game_versions", []),
            loaders=v.get("loaders", []),
            version_type=v.get("version_type", "release"),
            downloads=int(v.get("downloads") or 0),
            files=v.get("files", []),
            dependencies=v.get("dependencies", []),
            date_published=v.get("date_published", "") or "",
        ))
    return out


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
    s = _session()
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


def download_file(file_info: dict, dest_dir: Path, progress=None) -> Path:
    import requests

    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / file_info["filename"]
    tmp = target.with_suffix(target.suffix + ".part")
    total = int(file_info.get("size") or 0)
    downloaded = 0
    with requests.get(file_info["url"], stream=True, timeout=60, headers=HEADERS) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1024 * 256):
                if not chunk:
                    continue
                f.write(chunk)
                downloaded += len(chunk)
                if progress:
                    progress(downloaded, total, int(downloaded * 100 / total) if total else 0)
    tmp.replace(target)
    return target


def install_mod(inst_dir: Path, version: ModVersion, progress=None,
                with_deps: bool = True, loaders: Sequence[str] = (),
                game_version: str = "",
                project: Optional[Project] = None) -> List[Path]:
    mods_dir = inst_dir / "mods"
    out: List[Path] = []
    targets = [version]
    if with_deps:
        targets += resolve_dependencies(version, loaders, game_version)
    for i, v in enumerate(targets):
        f = v.file
        if not f:
            continue
        path = download_file(f, mods_dir, progress)
        out.append(path)
        meta = _version_metadata(v, project if i == 0 else None)
        update_mod_metadata(inst_dir, {path.name: meta})
    return out


def install_project(inst_dir: Path, project_id: str, loaders: Sequence[str],
                    game_version: str, progress=None, with_deps: bool = True) -> List[Path]:
    v = best_version(project_id, loaders, game_version)
    if not v:
        raise RuntimeError("Подходящая версия мода не найдена")
    return install_mod(inst_dir, v, progress, with_deps, loaders, game_version)


def _meta_file(inst_dir: Path) -> Path:
    return inst_dir / MOD_META_FILE


def load_mod_metadata(inst_dir: Path) -> Dict[str, dict]:
    data = utils.read_json(_meta_file(inst_dir), {})
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)}


def update_mod_metadata(inst_dir: Path, updates: Dict[str, dict]) -> Dict[str, dict]:
    if not updates:
        return load_mod_metadata(inst_dir)
    with _META_LOCK:
        data = load_mod_metadata(inst_dir)
        data.update(updates)
        try:
            inst_dir.mkdir(parents=True, exist_ok=True)
            utils.write_json(_meta_file(inst_dir), data)
        except OSError as e:
            utils.log(f"Не удалось сохранить метаданные модов: {e}", "WARN")
    return data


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
    if not hashes:
        return {}
    s = _session()
    r = s.post(f"{API}/version_files",
               json={"hashes": list(hashes), "algorithm": "sha1"},
               timeout=20)
    r.raise_for_status()
    data = r.json()
    if not isinstance(data, dict):
        return {}
    return {str(k).lower(): v for k, v in data.items() if isinstance(v, dict)}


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


def resolve_installed_mods(inst_dir: Path) -> Dict[str, dict]:
    meta = load_mod_metadata(inst_dir)
    mods = list_local_mods(inst_dir)
    updates: Dict[str, dict] = {}

    missing = [(name, path) for name, path, _enabled in mods if name not in meta]
    if missing:
        hashes: List[str] = []
        by_hash: Dict[str, str] = {}
        for name, path in missing:
            try:
                digest = _sha1(path)
            except OSError:
                updates[name] = {"project_id": "", "icon": "", "title": "",
                                 "version": "", "checked": True,
                                 "icon_checked": True}
                continue
            hashes.append(digest)
            by_hash[digest] = name

        found = _lookup_versions_by_hash(hashes) if hashes else {}
        for digest, name in by_hash.items():
            version_data = found.get(digest)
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
    for name, _path, _enabled in mods:
        entry = merged.get(name)
        if not mod_needs_resolution(entry):
            continue
        pid = str((entry or {}).get("project_id") or "")
        if pid:
            need_icons.append((name, pid))

    if need_icons:
        details = _fetch_projects([pid for _name, pid in need_icons])
        for name, pid in need_icons:
            entry = dict(merged.get(name) or {})
            d = details.get(pid)
            if d:
                entry["icon"] = str(d.get("icon_url") or "")
                if not entry.get("title"):
                    entry["title"] = str(d.get("title") or "")
                if d.get("slug"):
                    entry["slug"] = str(d.get("slug") or "")
            entry["icon_checked"] = True
            updates[name] = entry

    if updates:
        return update_mod_metadata(inst_dir, updates)
    return meta


def list_local_mods(inst_dir: Path) -> List[Tuple[str, Path, bool]]:
    mods_dir = inst_dir / "mods"
    if not mods_dir.exists():
        return []
    out = []
    for p in sorted(mods_dir.iterdir()):
        if p.is_dir():
            continue
        name = p.name
        disabled = name.endswith(".disabled")
        if disabled:
            name = name[: -len(".disabled")]
        if not (name.endswith(".jar") or name.endswith(".zip")):
            continue
        out.append((name, p, not disabled))
    return out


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


def mod_icon_url(project_id: str) -> str:
    return f"https://cdn.modrinth.com/data/{project_id}/icon.png"
