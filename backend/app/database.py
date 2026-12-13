"""Azure Cosmos DB NoSQL repository for SnapVault item metadata."""

from datetime import UTC, datetime

from azure.cosmos import CosmosClient
from azure.cosmos.exceptions import CosmosResourceNotFoundError


class CosmosItemRepository:
    """Data-access wrapper around an Azure Cosmos DB NoSQL container (/owner_id)."""

    def __init__(
        self,
        endpoint: str,
        key: str,
        database_name: str,
        container_name: str,
    ) -> None:
        self._client = CosmosClient(url=endpoint, credential=key)
        self._database = self._client.get_database_client(database_name)
        self._container = self._database.get_container_client(container_name)

    def create_item(self, doc: dict) -> dict:
        """Insert a new item document into Cosmos DB."""
        return self._container.create_item(body=doc)

    def list_items_by_owner(self, owner_id: str) -> list[dict]:
        """Return all items owned by a user, newest first."""
        query = (
            "SELECT * FROM c WHERE c.owner_id = @owner_id "
            "ORDER BY c.created_at DESC"
        )
        items = self._container.query_items(
            query=query,
            parameters=[{"name": "@owner_id", "value": owner_id}],
            partition_key=owner_id,
        )
        return list(items)

    def get_item(self, item_id: str, owner_id: str) -> dict | None:
        """Read a single item by ID and owner partition key."""
        try:
            return self._container.read_item(item=item_id, partition_key=owner_id)
        except CosmosResourceNotFoundError:
            return None

    def update_processed_metadata(
        self, item_id: str, owner_id: str, metadata: dict
    ) -> dict | None:
        """Mark an uploaded item READY and store metadata computed by AWS Lambda."""
        existing = self.get_item(item_id=item_id, owner_id=owner_id)
        if existing is None:
            return None

        existing.update(
            {
                "status": "READY",
                "size_bytes": metadata["size_bytes"],
                "content_type": metadata["content_type"],
                "sha256": metadata["sha256"],
                "width": metadata.get("width"),
                "height": metadata.get("height"),
                "processed_at": datetime.now(UTC).isoformat(),
            }
        )
        return self._container.replace_item(item=item_id, body=existing)

    def delete_item(self, item_id: str, owner_id: str) -> bool:
        """Delete an item document from Cosmos DB."""
        try:
            self._container.delete_item(item=item_id, partition_key=owner_id)
            return True
        except CosmosResourceNotFoundError:
            return False
