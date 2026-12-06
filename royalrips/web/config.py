"""Web configuration and first-run credentials.

Credentials live in ``web.json`` under the data folder. The session secret is
kept in ``.secret_key`` (or supplied by ``ROYALRIPS_SECRET_KEY``) so restarting
the container does not log everyone out. Password hashes use scrypt in the
same self-describing format as JFTools.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

from .. import paths
from ..settings import get_bool, load_settings

_TRUE = ("1", "true", "yes", "on")


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt.encode("utf-8"),
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        algo, salt, expected = (stored or "").split("$", 2)
    except ValueError:
        return False
    if algo != "scrypt" or not salt or not expected:
        return False
    try:
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt.encode("utf-8"),
            n=2**14,
            r=8,
            p=1,
            dklen=32,
        )
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(digest.hex(), expected)


def _atomic_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    try:
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


@dataclass
class WebConfig:
    data_dir: Path = field(default_factory=lambda: paths.DATA_DIR)
    username: str = ""
    password_hash: str = ""
    secret_key: str = ""
    timezone: str = "Europe/Stockholm"
    cookie_secure: bool = False
    trust_proxy: bool = False
    is_new: bool = False

    def __post_init__(self) -> None:
        self.data_dir = Path(self.data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.config_file = self.data_dir / "web.json"
        # A missing web.json means this install has never completed first-run
        # setup. The scheduler uses this once to seed a new install without
        # touching an existing library.
        self.is_new = not self.config_file.exists()
        self._load()

    # -- files -----------------------------------------------------------

    @property
    def books_dir(self) -> Path:
        return paths.resolve_dir(self.data_dir, "books")

    @property
    def settings_file(self) -> Path:
        return self.data_dir / "Settings.ini"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def backup_dir(self) -> Path:
        return paths.resolve_dir(self.data_dir, "Backups")

    def _load(self) -> None:
        data: dict = {}
        try:
            data = json.loads(self.config_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}

        self.username = str(data.get("username") or "")
        self.password_hash = str(data.get("password_hash") or "")
        self.secret_key = str(data.get("secret_key") or "")
        self.timezone = str(data.get("timezone") or "Europe/Stockholm")
        self.cookie_secure = bool(data.get("cookie_secure") or False)
        self.trust_proxy = bool(data.get("trust_proxy") or False)

        # Environment wins for deployment-level values.
        self.timezone = _env("ROYALRIPS_TIMEZONE", self.timezone) or "Europe/Stockholm"
        if _env("ROYALRIPS_COOKIE_SECURE", "").lower() in _TRUE:
            self.cookie_secure = True
        if _env("ROYALRIPS_TRUST_PROXY", "").lower() in _TRUE:
            self.trust_proxy = True

        if not self.secret_key:
            self.secret_key = _env("ROYALRIPS_SECRET_KEY") or self._load_or_create_secret()

        # Optional bootstrap credentials: create the hash once, then normal
        # login and password changes take over.
        env_user = _env("ROYALRIPS_USERNAME")
        env_pass = _env("ROYALRIPS_PASSWORD")
        if not self.password_hash and env_user and env_pass:
            self.username = env_user
            self.password_hash = hash_password(env_pass)
            self.save()

        # Keep the timezone in Settings.ini in sync for the scheduler UI.
        try:
            settings = load_settings(self.settings_file)
            if not settings.has_section("Web"):
                settings.add_section("Web")
            settings.set("Web", "timezone", self.timezone)
            from ..settings import save_settings

            save_settings(settings, self.settings_file)
        except Exception:
            pass

    def _load_or_create_secret(self) -> str:
        path = self.data_dir / ".secret_key"
        try:
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        except OSError:
            pass
        value = secrets.token_hex(32)
        try:
            path.write_text(value + "\n", encoding="utf-8")
        except OSError:
            pass
        return value

    def save(self) -> None:
        _atomic_json(
            self.config_file,
            {
                "username": self.username,
                "password_hash": self.password_hash,
                "secret_key": self.secret_key,
                "timezone": self.timezone,
                "cookie_secure": self.cookie_secure,
                "trust_proxy": self.trust_proxy,
            },
        )

    # -- auth ------------------------------------------------------------

    @property
    def needs_setup(self) -> bool:
        return not self.password_hash

    def check_credentials(self, username: str, password: str) -> bool:
        if not self.password_hash:
            return False
        return hmac.compare_digest(str(username or ""), self.username) and check_password(
            password or "", self.password_hash
        )

    def save_auth(self, username: str, password: str) -> None:
        self.username = str(username).strip()
        self.password_hash = hash_password(password)
        self.save()

    def change_password(self, current: str, new: str) -> bool:
        if not check_password(current or "", self.password_hash):
            return False
        self.password_hash = hash_password(new)
        self.save()
        return True

    def set_timezone(self, value: str) -> None:
        self.timezone = str(value).strip() or "Europe/Stockholm"
        self.save()
