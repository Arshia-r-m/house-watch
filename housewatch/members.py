"""Who may use the bot.

- admin: the chat in TELEGRAM_CHAT_ID (.env). Fixed; cannot be changed via the bot.
- members: approved by the admin; stored in DATA_DIR/members.json.
- pending: asked to join, waiting for the admin.
- blocked: denied by the admin; ignored until the admin unblocks them.
"""
import json
import threading
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path


@dataclass
class Person:
    chat_id: str
    name: str
    username: str = ""
    since: str = ""     # when they asked / were approved / were blocked (ISO time)

    def __str__(self):  # what the core stores as "changed by"
        return self.name

    @property
    def label(self):
        return f"{self.name} (@{self.username})" if self.username else self.name

    @classmethod
    def from_message(cls, msg):
        u = msg.get("from") or {}
        name = " ".join(x for x in (u.get("first_name"), u.get("last_name")) if x) or "Someone"
        return cls(chat_id=str(msg["chat"]["id"]), name=name[:64],
                   username=(u.get("username") or "")[:64], since=_now())


def _now():
    return datetime.now().isoformat(timespec="seconds")


class MemberStore:
    MAX_PENDING = 5   # more waiting requests than this are refused (anti-spam)
    GROUPS = ("members", "pending", "blocked")

    def __init__(self, path, admin_id):
        self.path = Path(path)
        self.admin_id = str(admin_id)
        self._lock = threading.Lock()
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError) as error:
            raise MembershipError("Cannot read members.json; restore or move it aside before starting") from error
        try:
            if not isinstance(data, dict):
                raise ValueError
            self._groups = {group: self._load_group(data.get(group, {})) for group in self.GROUPS}
            entries = [chat for group in self._groups.values() for chat in group]
            if len(entries) != len(set(entries)):
                raise ValueError
        except (AttributeError, TypeError, ValueError):
            raise MembershipError("Invalid members.json; restore or move it aside before starting") from None

    @staticmethod
    def _load_group(group):
        result = {}
        for cid, entry in group.items():
            if not isinstance(entry, dict) or entry.get("chat_id") != cid:
                raise ValueError
            values = {key: entry.get(key, "") for key in ("name", "username", "since")}
            if not values["name"] or not all(isinstance(value, str) for value in values.values()):
                raise ValueError
            result[cid] = Person(cid, **values)
        return result

    def role(self, chat_id):
        """'admin', 'member', 'pending', 'blocked' or None (stranger)."""
        chat_id = str(chat_id)
        if chat_id == self.admin_id:
            return "admin"
        with self._lock:
            for g, role in (("members", "member"), ("pending", "pending"),
                            ("blocked", "blocked")):
                if chat_id in self._groups[g]:
                    return role
        return None

    def recipients(self):
        """Chat ids that get alerts and notices: the admin first, then members."""
        with self._lock:
            return [self.admin_id, *self._groups["members"]]

    def list(self, group):
        with self._lock:
            return list(self._groups[group].values())

    def request(self, person):
        """Add a join request. False if too many are already waiting."""
        with self._lock:
            if len(self._groups["pending"]) >= self.MAX_PENDING:
                return False
            groups = {**self._groups, "pending": {**self._groups["pending"], person.chat_id: person}}
            self._save(groups)
            return True

    def approve(self, chat_id):
        return self._move(chat_id, "pending", "members")

    def deny(self, chat_id):
        return self._move(chat_id, "pending", "blocked")

    def remove(self, chat_id):
        """Remove a member. Returns the Person, or None if not a member."""
        return self._move(chat_id, "members", None)

    def unblock(self, chat_id):
        """Forget a blocked person, so they can ask again."""
        return self._move(chat_id, "blocked", None)

    def _move(self, chat_id, src, dst):
        with self._lock:
            person = self._groups[src].get(str(chat_id))
            if person is None:
                return None
            groups = {**self._groups, src: self._groups[src].copy()}
            del groups[src][person.chat_id]
            if dst:
                person = replace(person, since=_now())
                groups[dst] = {**groups[dst], person.chat_id: person}
            self._save(groups)
            return person

    def _save(self, groups):  # caller holds the lock
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({g: {cid: asdict(p) for cid, p in grp.items()}
                                   for g, grp in groups.items()}, indent=2))
        tmp.replace(self.path)
        self._groups = groups


class MembershipError(RuntimeError):
    """A bad store must not silently reset permissions or overwrite the original."""
