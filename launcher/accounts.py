from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from . import paths, utils
from .config import get_config

ELY_AUTH_URL = "https://authserver.ely.by/auth/authenticate"
ELY_SKIN_URL = "https://skinsystem.ely.by/skins/{nickname}.png"
USER_AGENT = "FimpleLauncher/1.0 (ely.by client)"


def _skin_head_png(data: bytes) -> Optional[bytes]:
    try:
        from PySide6.QtCore import QBuffer, QIODevice, QRect, Qt
        from PySide6.QtGui import QImage, QPainter
    except Exception:
        return None
    img = QImage()
    if not img.loadFromData(data) or img.isNull():
        return None
    if img.width() < 64 or img.height() < 32:
        return None
    scale = max(1, min(img.width() // 64, img.height() // 32))
    px = 8 * scale
    face = img.copy(QRect(8 * scale, 8 * scale, px, px))
    if face.isNull():
        return None
    if img.width() >= 48 * scale and img.height() >= 16 * scale:
        hat = img.copy(QRect(40 * scale, 8 * scale, px, px))
        if not hat.isNull():
            face = face.convertToFormat(QImage.Format.Format_ARGB32)
            p = QPainter(face)
            p.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_SourceOver)
            p.drawImage(0, 0, hat)
            p.end()
    face = face.scaled(64, 64, Qt.AspectRatioMode.IgnoreAspectRatio,
                       Qt.TransformationMode.FastTransformation)
    buf = QBuffer()
    if not buf.open(QIODevice.OpenModeFlag.WriteOnly):
        return None
    if not face.save(buf, "PNG"):
        return None
    return bytes(buf.data())


@dataclass
class Account:
    id: str
    username: str
    type: str = "offline"
    uuid: str = ""
    accessToken: str = ""
    avatar: str = ""
    created: float = field(default_factory=time.time)

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Account":
        return Account(
            id=d.get("id") or uuid.uuid4().hex[:12],
            username=d.get("username", "Player"),
            type=d.get("type", "offline"),
            uuid=d.get("uuid", ""),
            accessToken=d.get("accessToken", ""),
            avatar=d.get("avatar", ""),
            created=d.get("created", time.time()),
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id, "username": self.username, "type": self.type,
            "uuid": self.uuid, "accessToken": self.accessToken,
            "avatar": self.avatar, "created": self.created,
        }

    @property
    def display(self) -> str:
        return f"{self.username} ({'Ely.by' if self.type == 'ely' else 'offline'})"


class AccountStore:
    def __init__(self) -> None:
        self._cfg = get_config()

    def all(self) -> List[Account]:
        return [Account.from_dict(a) for a in (self._cfg.get("accounts") or [])]

    def current(self) -> Optional[Account]:
        accounts = self.all()
        cur_id = self._cfg.get("current_account")
        for a in accounts:
            if a.id == cur_id:
                return a
        return accounts[0] if accounts else None

    def select(self, account_id: str) -> None:
        self._cfg.set("current_account", account_id)
        acc = next((a for a in self.all() if a.id == account_id), None)
        if acc:
            self._cfg.set("nickname", acc.username)
        self._cfg.save()

    def add(self, account: Account, make_current: bool = True) -> None:
        accounts = [a for a in (self._cfg.get("accounts") or []) if a.get("id") != account.id]
        accounts.append(account.to_dict())
        self._cfg.set("accounts", accounts)
        if make_current:
            self._cfg.set("current_account", account.id)
            self._cfg.set("nickname", account.username)
        if account.type == "ely":
            self._cfg.set("ely", {"accessToken": account.accessToken,
                                  "uuid": account.uuid,
                                  "username": account.username})
        self._cfg.save()

    def remove(self, account_id: str) -> None:
        accounts = [a for a in (self._cfg.get("accounts") or []) if a.get("id") != account_id]
        self._cfg.set("accounts", accounts)
        if self._cfg.get("current_account") == account_id:
            self._cfg.set("current_account", accounts[0].get("id") if accounts else None)
        self._cfg.save()

    def add_offline(self, username: str) -> Account:
        username = username.strip()
        if not username:
            raise ValueError("Пустой ник")
        for a in self.all():
            if a.username.lower() == username.lower() and a.type == "offline":
                self.select(a.id)
                return a
        acc = Account(id=uuid.uuid4().hex[:12], username=username, type="offline",
                      uuid=utils.offline_uuid(username))
        self.add(acc)
        return acc

    def login_ely(self, email: str, password: str) -> Account:
        import requests

        payload = {"username": email, "password": password, "requestUser": True}
        r = requests.post(ELY_AUTH_URL, json=payload, headers={"User-Agent": USER_AGENT},
                          timeout=15)
        if r.status_code != 200:
            try:
                err = r.json()
                msg = err.get("errorMessage") or err.get("error") or r.text
            except Exception:
                msg = r.text
            raise RuntimeError(str(msg))
        data = r.json()
        profile = data.get("selectedProfile") or {}
        if not profile:
            raise RuntimeError("У аккаунта нет выбранного профиля")
        acc = Account(
            id=uuid.uuid4().hex[:12],
            username=profile.get("name", ""),
            type="ely",
            uuid=profile.get("id", "").replace("-", ""),
            accessToken=data.get("accessToken", ""),
            avatar=profile.get("textures", {}).get("SKIN", {}).get("url", ""),
        )
        self.add(acc)
        return acc

    def avatar_path(self, account: Account) -> Optional[Path]:
        if account.type != "ely":
            return None
        key = account.uuid[:12] or account.id
        cached = paths.cache_dir() / f"head_{key}.png"
        return cached if cached.exists() else None

    def fetch_avatar(self, account: Account, force: bool = False) -> Optional[Path]:
        if account.type != "ely":
            return None
        key = account.uuid[:12] or account.id
        target = paths.cache_dir() / f"head_{key}.png"
        if target.exists() and not force:
            return target
        urls: List[str] = []
        if account.avatar and account.avatar.startswith(("http://", "https://")):
            urls.append(account.avatar)
        if account.username:
            urls.append(ELY_SKIN_URL.format(
                nickname=quote(account.username.strip(), safe="")))
        for url in urls:
            try:
                import requests

                r = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=10)
                if r.status_code != 200 or r.content[:8] != b"\x89PNG\r\n\x1a\n":
                    continue
                head = _skin_head_png(r.content)
                if head:
                    target.write_bytes(head)
                    return target
            except Exception:
                pass
        return target if target.exists() else None


def mask_account_text(text: str) -> str:
    """Mask nicknames and UUIDs of every saved account inside a text."""
    cfg = get_config()
    if not cfg.streamer_mode or not text:
        return text
    tokens = set()
    for a in cfg.get("accounts") or []:
        username = str(a.get("username") or "").strip()
        if username:
            tokens.add(username)
        uid = str(a.get("uuid") or "").strip()
        if uid:
            tokens.add(uid)
            compact = uid.replace("-", "")
            if compact:
                tokens.add(compact)
                if len(compact) == 32:
                    tokens.add(f"{compact[:8]}-{compact[8:12]}-{compact[12:16]}-"
                               f"{compact[16:20]}-{compact[20:32]}")
    nickname = str(cfg.get("nickname") or "").strip()
    if nickname:
        tokens.add(nickname)
    if not tokens:
        return text
    pattern = re.compile(
        r"(?<!\w)(?:" + "|".join(re.escape(t) for t in sorted(
            tokens, key=len, reverse=True)) + r")(?!\w)",
        re.IGNORECASE,
    )
    return pattern.sub(lambda m: "*" * len(m.group(0)), text)


def store() -> AccountStore:
    return AccountStore()
