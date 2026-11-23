"""Pi-hole API client."""

import asyncio
from contextlib import asynccontextmanager
from typing import Any

import httpx
from pydantic import BaseModel, Field


class InstanceUnreachable(Exception):
    """Raised when an instance is unreachable."""
    pass


class PiholeItem(BaseModel):
    """Normalized Pi-hole item for comparison."""

    setting: str = Field(..., description="Shared setting category")
    key: tuple[Any, ...] = Field(..., description="Identity key for this item")
    fields: dict[str, Any] = Field(default_factory=dict, description="Comparable fields")


class PiholeClient:
    """Async client for Pi-hole API operations."""

    def __init__(
        self,
        instance_name: str,
        url: str,
        password_env: str,
        ca_cert: Path | None = None,
        verify_tls: bool = True,
        allow_insecure_http: bool = False,
    ):
        self.name = instance_name
        self.url = url.rstrip("/")
        self.password_env = password_env
        self.ca_cert = ca_cert
        self.verify_tls = verify_tls
        self.allow_insecure_http = allow_insecure_http

        # Determine TLS settings based on URL scheme
        if url.startswith("http://"):
            self.verify_ssl = False
            self.timeout = 10.0
        else:
            self.verify_ssl = verify_tls
            self.timeout = 10.0

    @property
    def session(self) -> httpx.AsyncClient:
        """Create HTTP client with appropriate settings."""
        return httpx.AsyncClient(
            base_url=self.url,
            timeout=httpx.Timeout(timeout=20.0, connect=5.0),
            verify=self.verify_ssl if not self.allow_insecure_http else False,
            headers={"Accept": "application/json"},
        )

    async def __aenter__(self) -> "PiholeClient":
        """Enter context manager and login."""
        self._client = self.session
        await self._login()
        return self

    async def __aexit__(self, *args: Any) -> None:
        """Exit context manager and logout."""
        if hasattr(self, "_client"):
            try:
                await self._logout()
            except Exception:
                pass  # Ignore errors on logout
            finally:
                await self._client.aclose()

    async def _login(self) -> None:
        """Login and get session ID."""
        password = __import__("os").environ.get(self.password_env)
        if not password:
            raise RuntimeError(f"Password env var not set: {self.password_env}")

        try:
            response = await self._client.post("/api/auth", json={"password": password})
            response.raise_for_status()
            self.sid = response.json().get("sid")
            if not self.sid:
                raise ValueError("Login response missing sid")
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to login to {self.name}: {e}")

    async def _logout(self) -> None:
        """Logout and clear session."""
        try:
            await self._client.delete("/api/auth")
        except Exception:
            pass  # Ignore logout errors

    @property
    def headers(self) -> dict[str, str]:
        """Get request headers with session ID."""
        return {"X-FTL-SID": self.sid} if hasattr(self, "sid") else {}

    async def get_blocklists(self) -> list[dict[str, Any]]:
        """Fetch blocklists from Pi-hole."""
        try:
            response = await self._client.get("/api/lists")
            response.raise_for_status()
            return response.json().get("lists", [])
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to get blocklists from {self.name}: {e}")

    async def create_blocklist(self, address: str, blocktype: str) -> dict[str, Any]:
        """Create or update a blocklist."""
        try:
            response = await self._client.post(
                f"/api/lists?type={blocktype}",
                json={"address": address},
                headers=self.headers,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to create blocklist on {self.name}: {e}")

    async def update_blocklist(self, address: str, blocktype: str, data: dict[str, Any]) -> None:
        """Update a blocklist."""
        try:
            response = await self._client.put(
                f"/api/lists/{address}?type={blocktype}",
                json=data,
                headers=self.headers,
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to update blocklist on {self.name}: {e}")

    async def delete_blocklist(self, address: str, blocktype: str) -> None:
        """Delete a blocklist."""
        try:
            await self._client.delete(
                f"/api/lists/{address}?type={blocktype}",
                headers=self.headers,
            )
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to delete blocklist on {self.name}: {e}")

    async def get_domain_rules(self) -> list[dict[str, Any]]:
        """Fetch domain rules from Pi-hole."""
        try:
            response = await self._client.get("/api/domains")
            response.raise_for_status()
            return response.json().get("domains", [])
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to get domain rules from {self.name}: {e}")

    async def create_domain_rule(self, type_: str, kind: str, domain: str) -> dict[str, Any]:
        """Create a domain rule."""
        try:
            response = await self._client.post(
                f"/api/domains/{type_}/{kind}",
                json={"domain": domain},
                headers=self.headers,
            )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to create domain rule on {self.name}: {e}")

    async def update_domain_rule(
        self, type_: str, kind: str, domain: str, data: dict[str, Any]
    ) -> None:
        """Update a domain rule."""
        try:
            response = await self._client.put(
                f"/api/domains/{type_}/{kind}/{domain}",
                json=data,
                headers=self.headers,
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to update domain rule on {self.name}: {e}")

    async def delete_domain_rule(self, type_: str, kind: str, domain: str) -> None:
        """Delete a domain rule."""
        try:
            await self._client.delete(
                f"/api/domains/{type_}/{kind}/{domain}",
                headers=self.headers,
            )
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to delete domain rule on {self.name}: {e}")

    async def get_groups(self) -> list[dict[str, Any]]:
        """Fetch groups from Pi-hole."""
        try:
            response = await self._client.get("/api/groups")
            response.raise_for_status()
            return response.json().get("groups", [])
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to get groups from {self.name}: {e}")

    async def create_group(self, name: str) -> dict[str, Any]:
        """Create a group."""
        try:
            response = await self._client.post("/api/groups", json={"name": name}, headers=self.headers)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to create group on {self.name}: {e}")

    async def update_group(self, name: str, data: dict[str, Any]) -> None:
        """Update a group."""
        try:
            response = await self._client.put(
                f"/api/groups/{name}", json=data, headers=self.headers
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to update group on {self.name}: {e}")

    async def delete_group(self, name: str) -> None:
        """Delete a group."""
        try:
            await self._client.delete(f"/api/groups/{name}", headers=self.headers)
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to delete group on {self.name}: {e}")

    async def get_clients(self) -> list[dict[str, Any]]:
        """Fetch clients from Pi-hole."""
        try:
            response = await self._client.get("/api/clients")
            response.raise_for_status()
            return response.json().get("clients", [])
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to get clients from {self.name}: {e}")

    async def create_client(self, client: str) -> dict[str, Any]:
        """Create a client."""
        try:
            response = await self._client.post("/api/clients", json={"client": client}, headers=self.headers)
            response.raise_for_status()
            return response.json()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to create client on {self.name}: {e}")

    async def update_client(self, client: str, data: dict[str, Any]) -> None:
        """Update a client."""
        try:
            response = await self._client.put(
                f"/api/clients/{client}", json=data, headers=self.headers
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to update client on {self.name}: {e}")

    async def delete_client(self, client: str) -> None:
        """Delete a client."""
        try:
            await self._client.delete(f"/api/clients/{client}", headers=self.headers)
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to delete client on {self.name}: {e}")

    async def get_local_dns(self) -> list[str]:
        """Fetch local DNS hosts from Pi-hole."""
        try:
            response = await self._client.get("/api/config/dns/hosts")
            response.raise_for_status()
            return response.json().get("hosts", [])
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to get local DNS from {self.name}: {e}")

    async def update_local_dns(self, value: str) -> None:
        """Update a local DNS entry."""
        try:
            response = await self._client.put(
                f"/api/config/dns/hosts",
                json={"value": value},
                headers=self.headers,
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to update local DNS on {self.name}: {e}")

    async def delete_local_dns(self, value: str) -> None:
        """Delete a local DNS entry."""
        try:
            await self._client.delete(
                f"/api/config/dns/hosts",
                json={"value": value},
                headers=self.headers,
            )
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to delete local DNS on {self.name}: {e}")

    async def get_cnames(self) -> list[str]:
        """Fetch CNAME records from Pi-hole."""
        try:
            response = await self._client.get("/api/config/dns/cnameRecords")
            response.raise_for_status()
            return response.json().get("cnameRecords", [])
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to get CNAMEs from {self.name}: {e}")

    async def update_cname(self, value: str) -> None:
        """Update a CNAME record."""
        try:
            response = await self._client.put(
                f"/api/config/dns/cnameRecords",
                json={"value": value},
                headers=self.headers,
            )
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to update CNAME on {self.name}: {e}")

    async def delete_cname(self, value: str) -> None:
        """Delete a CNAME record."""
        try:
            await self._client.delete(
                f"/api/config/dns/cnameRecords",
                json={"value": value},
                headers=self.headers,
            )
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to delete CNAME on {self.name}: {e}")

    async def rebuild_gravity(self) -> None:
        """Rebuild gravity in the background."""
        try:
            await self._client.post("/api/action/gravity")
        except httpx.HTTPError as e:
            raise InstanceUnreachable(f"Failed to rebuild gravity on {self.name}: {e}")

    async def get_session_count(self) -> int:
        """Get current session count for debugging."""
        try:
            response = await self._client.get("/api/auth/sessions")
            response.raise_for_status()
            return len(response.json().get("sessions", []))
        except Exception:
            return 0