"""S3/R2-compatible BlobStore adapter using SigV4 and httpx (SPEC-15 LIB-01)."""

from __future__ import annotations

import hashlib
import hmac
import io
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from typing import BinaryIO
from urllib.parse import quote, urlsplit

import httpx

from ..platform.clock import Clock, SystemClock
from .models import (
    DEFAULT_SIGNED_PUT_TTL_SECONDS,
    MAX_SIGNED_GET_TTL_SECONDS,
    BlobIntegrityError,
    BlobKey,
    BlobNotFoundError,
    Disposition,
    PresignedUpload,
    format_content_disposition,
    read_and_verify_bytes,
    validate_blob_key,
    validate_blob_prefix,
    validate_get_ttl,
    validate_put_ttl,
)

_EMPTY_SHA256 = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"


def _rfc3986_quote(value: str, *, safe: str = "-_.~") -> str:
    return quote(value, safe=safe)


def _signing_key(
    secret_key: str, date_stamp: str, region: str, service: str = "s3"
) -> bytes:
    k_date = hmac.new(
        f"AWS4{secret_key}".encode(), date_stamp.encode("ascii"), hashlib.sha256
    ).digest()
    k_region = hmac.new(k_date, region.encode("ascii"), hashlib.sha256).digest()
    k_service = hmac.new(k_region, service.encode("ascii"), hashlib.sha256).digest()
    return hmac.new(k_service, b"aws4_request", hashlib.sha256).digest()


def _canonical_query(params: dict[str, str]) -> str:
    encoded = sorted((_rfc3986_quote(k), _rfc3986_quote(v)) for k, v in params.items())
    return "&".join(f"{k}={v}" for k, v in encoded)


class S3BlobStore:
    """S3 and Cloudflare R2 compatible object store with SigV4 presigned URLs."""

    def __init__(
        self,
        *,
        bucket: str,
        endpoint: str,
        access_key: str,
        secret_key: str,
        region: str = "auto",
        public_endpoint: str | None = None,
        clock: Clock | None = None,
        timeout_seconds: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not bucket.strip():
            raise ValueError("STORAGE_BUCKET is required for S3BlobStore.")
        if not endpoint.strip():
            raise ValueError("STORAGE_ENDPOINT is required for S3BlobStore.")
        if not access_key or not secret_key:
            raise ValueError(
                "STORAGE_ACCESS_KEY and STORAGE_SECRET_KEY are required for S3BlobStore."
            )
        self._bucket = bucket.strip()
        self._endpoint = endpoint.strip().rstrip("/")
        self._public_endpoint = (
            public_endpoint.strip().rstrip("/") if public_endpoint else self._endpoint
        )
        self._access_key = access_key
        self._secret_key = secret_key
        self._region = region.strip() or "auto"
        self._clock = clock or SystemClock()
        self._client = httpx.Client(
            timeout=timeout_seconds,
            transport=transport,
            follow_redirects=False,
        )

        ep_parts = urlsplit(self._endpoint)
        pub_parts = urlsplit(self._public_endpoint)
        self._host = ep_parts.netloc
        self._public_host = pub_parts.netloc
        self._base_path = ep_parts.path.rstrip("/")
        self._public_base_path = pub_parts.path.rstrip("/")

    def close(self) -> None:
        self._client.close()

    def _object_uri(self, key: BlobKey | None, *, base_path: str) -> str:
        if key is None:
            return f"{base_path}/{_rfc3986_quote(self._bucket)}"
        clean_key = validate_blob_key(key)
        encoded_key = _rfc3986_quote(clean_key, safe="/-_.~")
        return f"{base_path}/{_rfc3986_quote(self._bucket)}/{encoded_key}"

    def _sign_headers(
        self,
        method: str,
        canonical_uri: str,
        query: dict[str, str],
        headers: dict[str, str],
        payload_sha256: str,
    ) -> dict[str, str]:
        now = self._clock.now().astimezone(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")

        normalized: dict[str, str] = {
            k.lower(): " ".join(v.strip().split()) for k, v in headers.items()
        }
        normalized["host"] = self._host
        normalized["x-amz-date"] = amz_date
        normalized["x-amz-content-sha256"] = payload_sha256

        signed_header_names = sorted(normalized.keys())
        canonical_headers = "".join(
            f"{name}:{normalized[name]}\n" for name in signed_header_names
        )
        signed_headers_str = ";".join(signed_header_names)
        canonical_qs = _canonical_query(query)

        canonical_request = "\n".join(
            [
                method.upper(),
                canonical_uri,
                canonical_qs,
                canonical_headers,
                signed_headers_str,
                payload_sha256,
            ]
        )
        scope = f"{date_stamp}/{self._region}/s3/aws4_request"
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        signing_key = _signing_key(self._secret_key, date_stamp, self._region)
        signature = hmac.new(
            signing_key, string_to_sign.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        auth_header = (
            f"AWS4-HMAC-SHA256 Credential={self._access_key}/{scope}, "
            f"SignedHeaders={signed_headers_str}, Signature={signature}"
        )
        out = dict(headers)
        out["Host"] = self._host
        out["x-amz-date"] = amz_date
        out["x-amz-content-sha256"] = payload_sha256
        out["Authorization"] = auth_header
        return out

    def _request(
        self,
        method: str,
        key: BlobKey | None = None,
        *,
        query: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        content: bytes = b"",
    ) -> httpx.Response:
        q = dict(query or {})
        uri = self._object_uri(key, base_path=self._base_path)
        payload_hash = hashlib.sha256(content).hexdigest() if content else _EMPTY_SHA256
        signed = self._sign_headers(method, uri, q, dict(headers or {}), payload_hash)
        qs = _canonical_query(q)
        url = f"{self._endpoint}{uri}" + (f"?{qs}" if qs else "")
        return self._client.request(
            method=method,
            url=url,
            headers=signed,
            content=content if content else None,
        )

    def put(
        self,
        key: BlobKey,
        data: bytes | BinaryIO,
        *,
        content_type: str,
        sha256: str,
    ) -> None:
        clean_key = validate_blob_key(key)
        raw = read_and_verify_bytes(data, sha256)
        resp = self._request(
            "PUT",
            clean_key,
            headers={"Content-Type": content_type},
            content=raw,
        )
        if resp.status_code not in {200, 201, 204}:
            raise RuntimeError(
                f"S3 PUT failed for {clean_key!r} with HTTP {resp.status_code}."
            )
        # Re-verify server ETag when single-part MD5 ETag is returned
        etag = resp.headers.get("etag", "").strip('"').lower()
        if etag and "-" not in etag:
            expected_md5 = hashlib.md5(raw).hexdigest()
            if etag != expected_md5:
                raise BlobIntegrityError(
                    f"S3 ETag mismatch on {clean_key!r}: expected {expected_md5}, got {etag}."
                )

    def get(self, key: BlobKey) -> bytes:
        clean_key = validate_blob_key(key)
        resp = self._request("GET", clean_key)
        if resp.status_code == 404:
            raise BlobNotFoundError(clean_key)
        if resp.status_code != 200:
            raise RuntimeError(
                f"S3 GET failed for {clean_key!r} with HTTP {resp.status_code}."
            )
        return resp.content

    def open(self, key: BlobKey) -> BinaryIO:
        return io.BytesIO(self.get(key))

    def exists(self, key: BlobKey) -> bool:
        clean_key = validate_blob_key(key)
        resp = self._request("HEAD", clean_key)
        if resp.status_code == 200:
            return True
        if resp.status_code == 404:
            return False
        raise RuntimeError(
            f"S3 HEAD failed for {clean_key!r} with HTTP {resp.status_code}."
        )

    def list_prefix(self, prefix: str) -> tuple[BlobKey, ...]:
        clean_prefix = validate_blob_prefix(prefix)
        keys: list[BlobKey] = []
        continuation: str | None = None
        while True:
            query: dict[str, str] = {"list-type": "2", "prefix": clean_prefix}
            if continuation is not None:
                query["continuation-token"] = continuation
            resp = self._request("GET", None, query=query)
            if resp.status_code != 200:
                raise RuntimeError(
                    f"S3 ListObjectsV2 failed with HTTP {resp.status_code}."
                )
            root = ET.fromstring(resp.content)
            ns = ""
            if root.tag.startswith("{"):
                ns = root.tag.split("}", 1)[0] + "}"
            for item in root.findall(f"{ns}Contents"):
                key_el = item.find(f"{ns}Key")
                if key_el is not None and key_el.text:
                    keys.append(key_el.text)
            truncated_el = root.find(f"{ns}IsTruncated")
            is_truncated = (
                truncated_el is not None
                and (truncated_el.text or "").strip().lower() == "true"
            )
            if not is_truncated:
                break
            token_el = root.find(f"{ns}NextContinuationToken")
            if token_el is None or not token_el.text:
                break
            continuation = token_el.text
        return tuple(sorted(keys))

    def delete_prefix(self, prefix: str) -> int:
        keys = self.list_prefix(prefix)
        deleted = 0
        for key in keys:
            resp = self._request("DELETE", key)
            if resp.status_code in {200, 204, 404}:
                if resp.status_code != 404:
                    deleted += 1
            else:
                raise RuntimeError(
                    f"S3 DELETE failed for {key!r} with HTTP {resp.status_code}."
                )
        return deleted

    def _presign(
        self,
        *,
        method: str,
        key: BlobKey,
        ttl_s: int,
        extra_query: dict[str, str] | None = None,
        signed_headers: dict[str, str] | None = None,
    ) -> tuple[str, datetime]:
        now = self._clock.now().astimezone(UTC)
        amz_date = now.strftime("%Y%m%dT%H%M%SZ")
        date_stamp = now.strftime("%Y%m%d")
        scope = f"{date_stamp}/{self._region}/s3/aws4_request"
        uri = self._object_uri(key, base_path=self._public_base_path)

        headers_norm: dict[str, str] = {"host": self._public_host}
        for hk, hv in (signed_headers or {}).items():
            headers_norm[hk.lower()] = " ".join(hv.strip().split())
        signed_names = sorted(headers_norm.keys())
        canonical_headers = "".join(f"{n}:{headers_norm[n]}\n" for n in signed_names)
        signed_headers_str = ";".join(signed_names)

        query: dict[str, str] = {
            "X-Amz-Algorithm": "AWS4-HMAC-SHA256",
            "X-Amz-Credential": f"{self._access_key}/{scope}",
            "X-Amz-Date": amz_date,
            "X-Amz-Expires": str(ttl_s),
            "X-Amz-SignedHeaders": signed_headers_str,
        }
        if extra_query:
            query.update(extra_query)

        canonical_qs = _canonical_query(query)
        canonical_request = "\n".join(
            [
                method.upper(),
                uri,
                canonical_qs,
                canonical_headers,
                signed_headers_str,
                "UNSIGNED-PAYLOAD",
            ]
        )
        string_to_sign = "\n".join(
            [
                "AWS4-HMAC-SHA256",
                amz_date,
                scope,
                hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
            ]
        )
        signing_key = _signing_key(self._secret_key, date_stamp, self._region)
        signature = hmac.new(
            signing_key, string_to_sign.encode("utf-8"), hashlib.sha256
        ).hexdigest()

        final_qs = f"{canonical_qs}&X-Amz-Signature={signature}"
        return f"{self._public_endpoint}{uri}?{final_qs}", now + timedelta(
            seconds=ttl_s
        )

    def signed_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int = MAX_SIGNED_GET_TTL_SECONDS,
        filename: str | None = None,
        disposition: Disposition = "inline",
        content_type: str | None = None,
    ) -> str:
        clean_key = validate_blob_key(key)
        validate_get_ttl(ttl_s)
        extra: dict[str, str] = {
            "response-content-disposition": format_content_disposition(
                disposition, filename
            )
        }
        if content_type:
            extra["response-content-type"] = content_type
        url, _ = self._presign(
            method="GET",
            key=clean_key,
            ttl_s=ttl_s,
            extra_query=extra,
        )
        return url

    def signed_put_url(
        self,
        key: BlobKey,
        *,
        ttl_s: int = DEFAULT_SIGNED_PUT_TTL_SECONDS,
        content_length: int,
        content_type: str = "application/octet-stream",
    ) -> PresignedUpload:
        clean_key = validate_blob_key(key)
        validate_put_ttl(ttl_s)
        if content_length < 1:
            raise ValueError("content_length must be positive.")
        url, expires_at = self._presign(
            method="PUT",
            key=clean_key,
            ttl_s=ttl_s,
            signed_headers={"content-length": str(content_length)},
        )
        return PresignedUpload(
            url=url,
            headers={
                "Content-Length": str(content_length),
                "Content-Type": content_type,
            },
            expires_at=expires_at,
        )

    def ping(self) -> None:
        resp = self._request("GET", None, query={"list-type": "2", "max-keys": "1"})
        if resp.status_code != 200:
            raise RuntimeError(
                f"S3 bucket {self._bucket!r} readiness check failed with HTTP {resp.status_code}."
            )
