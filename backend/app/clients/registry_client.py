import base64
import hashlib
import json

import httpx2 as httpx

MANIFEST_TYPE = "application/vnd.oci.image.manifest.v1+json"

# every manifest type the registry may hold; Docker-Content-Digest is only right when the stored type is accepted
ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


class RegistryError(Exception):
    pass


class RegistryClient:
    """Docker registry HTTP API v2 of the local registry."""

    def __init__(self, base_url: str, transport=None):
        self._http = httpx.Client(base_url=base_url, transport=transport, timeout=30)

    def close(self) -> None:
        self._http.close()

    def ping(self) -> bool:
        try:
            return self._http.get("/v2/", timeout=5).status_code == 200
        except httpx.HTTPError:
            return False

    def _pages(self, path: str, key: str) -> list[str]:
        out, url = [], path
        while url:
            r = self._http.get(url)
            if r.status_code == 404:
                return out
            if not r.is_success:
                raise RegistryError(f"GET {url} -> {r.status_code}: {r.text[:300]}")
            out += r.json().get(key) or []
            url = r.links.get("next", {}).get("url")
        return out

    def catalog(self) -> list[str]:
        return self._pages("/v2/_catalog", "repositories")

    def tags(self, repo: str) -> list[str]:
        return self._pages(f"/v2/{repo}/tags/list", "tags")

    def digest(self, repo: str, tag: str) -> str | None:
        r = self._http.head(f"/v2/{repo}/manifests/{tag}", headers={"Accept": ACCEPT})
        if r.status_code == 404:
            return None
        digest = r.headers.get("Docker-Content-Digest")
        if not r.is_success or not digest:
            raise RegistryError(f"HEAD {repo}:{tag} -> {r.status_code}, digest {digest!r}")
        return digest

    def delete(self, repo: str, digest: str) -> None:
        r = self._http.delete(f"/v2/{repo}/manifests/{digest}")
        if r.status_code not in (202, 404):
            raise RegistryError(f"DELETE {repo}@{digest} -> {r.status_code}: {r.text[:300]}")

    def _upload_blob(self, repo: str, data: bytes) -> str:
        digest = "sha256:" + hashlib.sha256(data).hexdigest()
        r = self._http.post(f"/v2/{repo}/blobs/uploads/")
        if r.status_code != 202 or not r.headers.get("Location"):
            raise RegistryError(f"POST {repo} blob upload -> {r.status_code}: {r.text[:300]}")
        # Location may be relative or absolute and may already carry a query
        url = httpx.URL(r.headers["Location"]).copy_add_param("digest", digest)
        r = self._http.put(url, content=data, headers={"Content-Type": "application/octet-stream"})
        if r.status_code != 201:
            raise RegistryError(f"PUT {repo} blob {digest} -> {r.status_code}: {r.text[:300]}")
        return digest

    def push_artifact(self, repo: str, tag: str, files: dict[str, bytes], artifact_type: str, file_type: str) -> str:
        """Push files as an OCI artifact (one layer per file, the shape oras makes); returns the manifest digest."""
        empty = b"{}"
        layers = [{"mediaType": file_type, "digest": self._upload_blob(repo, data), "size": len(data),
                   "annotations": {"org.opencontainers.image.title": name}} for name, data in sorted(files.items())]
        manifest = json.dumps({
            "schemaVersion": 2,
            "mediaType": MANIFEST_TYPE,
            "artifactType": artifact_type,
            "config": {"mediaType": "application/vnd.oci.empty.v1+json", "digest": self._upload_blob(repo, empty),
                       "size": len(empty), "data": base64.b64encode(empty).decode()},
            "layers": layers,
        }, separators=(",", ":")).encode()
        r = self._http.put(f"/v2/{repo}/manifests/{tag}", content=manifest, headers={"Content-Type": MANIFEST_TYPE})
        if r.status_code != 201:
            raise RegistryError(f"PUT {repo}:{tag} manifest -> {r.status_code}: {r.text[:300]}")
        return "sha256:" + hashlib.sha256(manifest).hexdigest()  # the bytes we sent, which the registry stores as is
