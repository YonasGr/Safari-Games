"""Shared helpers for Firestore-backed repositories."""
from typing import Optional

from google.cloud.firestore import AsyncClient

from src.core.firebase import get_firestore_client


class BaseRepository:
    """Base class that gives repositories a Firestore client and a
    reference to their collection."""

    collection_name: str

    def __init__(self, client: Optional[AsyncClient] = None):
        self.client = client or get_firestore_client()

    @property
    def collection(self):
        return self.client.collection(self.collection_name)
