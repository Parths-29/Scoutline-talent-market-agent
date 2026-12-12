"""Optional MongoDB client and collections for accounts and run history."""

from __future__ import annotations

import threading
from typing import Any

from scoutline.config import Settings

_clients: dict[str, Any] = {}
_clients_lock = threading.Lock()


def get_mongo_client(uri: str) -> Any:
    """Return a process-wide, thread-safe PyMongo client without importing it by default."""
    if not uri:
        raise RuntimeError("MONGODB_URI must be set for MongoDB-backed features.")
    with _clients_lock:
        client = _clients.get(uri)
        if client is None:
            try:
                from pymongo import MongoClient
            except ImportError as exc:
                raise RuntimeError(
                    "MongoDB support is optional; install the Scoutline auth or mongo-checkpointer extra."
                ) from exc
            try:
                client = MongoClient(uri, tz_aware=True, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
            except Exception:  # noqa: BLE001 - driver errors may contain MONGODB_URI.
                raise RuntimeError("Invalid MongoDB connection configuration; check MONGODB_URI.") from None
            _clients[uri] = client
        return client


class MongoCollections:
    """Named application collections with the indexes required by the auth contract."""

    def __init__(self, database: Any) -> None:
        self.users = database["users"]
        self.sessions = database["sessions"]
        self.otp_challenges = database["otp_challenges"]
        self.usage = database["usage"]
        self.runs_index = database["runs_index"]

    def create_indexes(self) -> None:
        self.users.create_index("email", unique=True)
        self.sessions.create_index("token_hash", unique=True)
        self.sessions.create_index("expires_at", expireAfterSeconds=0)
        self.otp_challenges.create_index("challenge_id", unique=True)
        self.otp_challenges.create_index("expires_at", expireAfterSeconds=0)
        self.usage.create_index([("owner_id", 1), ("day", 1)], unique=True)
        self.runs_index.create_index("thread_id", unique=True)
        self.runs_index.create_index([("owner_id", 1), ("created_at", -1)])

    def get_usage(self, owner_id: str, day: str | None = None) -> int:
        """Return the current UTC-day run count for one owner."""
        from datetime import UTC, datetime

        current_day = day or datetime.now(UTC).date().isoformat()
        usage = self.usage.find_one({"owner_id": owner_id, "day": current_day})
        return int(usage.get("runs", 0)) if usage else 0


def create_mongo_collections(settings: Settings) -> MongoCollections:
    """Connect only when selected by the caller and initialize app collection indexes."""
    client = get_mongo_client(settings.mongodb_uri)
    try:
        client.admin.command("ping")
    except Exception:  # noqa: BLE001 - driver errors may contain MONGODB_URI.
        raise RuntimeError("Unable to connect to MongoDB; check the URI and network access.") from None
    collections = MongoCollections(client[settings.mongodb_db])
    try:
        collections.create_indexes()
    except Exception:  # noqa: BLE001 - driver exceptions can include connection details.
        raise RuntimeError("Unable to initialize MongoDB collections and indexes.") from None
    return collections
