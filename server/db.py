import logging
import os
from pathlib import Path

from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import PyMongoError

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)

DEFAULT_SERVER_SELECTION_TIMEOUT_MS = 3000
DEFAULT_CONNECT_TIMEOUT_MS = 3000
DEFAULT_SOCKET_TIMEOUT_MS = 10000


def _get_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(100, int(raw))
    except ValueError:
        return default


mongo_uri = os.getenv("MONGODB_URI", "mongodb://localhost:27017")
database_name = os.getenv("MONGODB_DATABASE", "terravyn")


def _create_client() -> MongoClient:
    return MongoClient(
        mongo_uri,
        serverSelectionTimeoutMS=_get_int_env(
            "MONGODB_SERVER_SELECTION_TIMEOUT_MS",
            DEFAULT_SERVER_SELECTION_TIMEOUT_MS,
        ),
        connectTimeoutMS=_get_int_env(
            "MONGODB_CONNECT_TIMEOUT_MS",
            DEFAULT_CONNECT_TIMEOUT_MS,
        ),
        socketTimeoutMS=_get_int_env(
            "MONGODB_SOCKET_TIMEOUT_MS",
            DEFAULT_SOCKET_TIMEOUT_MS,
        ),
    )


client = _create_client()
db: Database = client[database_name]


def get_client() -> MongoClient:
    global client, db
    if getattr(client, "_closed", False):
        client = _create_client()
        db = client[database_name]
    return client


def get_db() -> Database:
    get_client()
    return db


def close_client() -> None:
    try:
        client.close()
    except PyMongoError as error:
        logger.warning("Error closing MongoDB client: %s", error)


def ping_database() -> tuple[bool, str | None]:
    try:
        get_client().admin.command("ping")
        return True, None
    except PyMongoError as error:
        logger.warning("MongoDB health check failed: %s", error)
        return False, "unavailable"


def ensure_indexes() -> bool:
    try:
        database = get_db()
        database["users"].create_index("email", unique=True)
        database["sessions"].create_index([("user_id", 1), ("created_at", -1)])
        return True
    except PyMongoError as error:
        logger.warning("Could not ensure MongoDB indexes on startup: %s", error)
        return False
