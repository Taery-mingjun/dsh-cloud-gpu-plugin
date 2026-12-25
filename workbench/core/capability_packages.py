# -*- coding: utf-8 -*-
"""GPU specialty package encryption, publisher signatures and device-key binding.

Device keys are supplied by an OS-keystore/TPM provider. This module does not
generate, persist, or embed publisher secrets or device private keys.
"""
import base64
import hashlib
import json
from datetime import datetime, timezone


def _crypto():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives import serialization, hashes
        from cryptography.hazmat.primitives.asymmetric import padding, rsa, ed25519
        return AESGCM, serialization, hashes, padding, rsa, ed25519
    except ImportError as exc:
        raise RuntimeError("install cloud-gpu-workbench[security] to use encrypted packages") from exc


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _aad(manifest):
    return (str(manifest.get("package_id", "")) + ":" +
            str(manifest.get("package_version", ""))).encode("utf-8")


def _device_key_id(public_key, serialization, hashes):
    from cryptography.hazmat.primitives import serialization as ser
    encoded = public_key.public_bytes(encoding=ser.Encoding.DER,
                                      format=ser.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(encoded).hexdigest()


def _validate_gpu_payload(package_type, payload):
    from core.gpu_specialty_cards import _validate_measurement
    if package_type == "gpu_specialty_card":
        if not isinstance(payload, dict) or set(payload) != {"measurement"}:
            raise ValueError("GPU specialty card package payload must contain measurement only")
        _validate_measurement(payload["measurement"])
        return
    if package_type in ("gpu_model_matrix", "efficiency_dataset"):
        if not isinstance(payload, dict) or set(payload) != {"measurements"} or not isinstance(payload["measurements"], list):
            raise ValueError("GPU dataset payload must contain measurements only")
        if not payload["measurements"]:
            raise ValueError("GPU dataset must contain at least one measurement")
        for measurement in payload["measurements"]:
            _validate_measurement(measurement)
            if measurement.get("evidence_status") == "UNMEASURED":
                raise ValueError("unmeasured templates cannot be packaged as contribution datasets")
        return
    raise ValueError("unsupported GPU package type")


def seal_payload(payload, manifest, encryption_key, signing_private_key_pem, device_public_key_pem):
    """Encrypt GPU-only JSON for one device and sign canonical metadata."""
    AESGCM, serialization, hashes, padding, rsa, ed25519 = _crypto()
    if not isinstance(encryption_key, bytes) or len(encryption_key) != 32:
        raise ValueError("encryption_key must be exactly 32 bytes")
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be an object")
    required = ("package_id", "package_version", "package_type", "license", "key_id", "publisher", "created_at")
    if any(not manifest.get(key) for key in required):
        raise ValueError("manifest missing package identity, publisher or license")
    _validate_gpu_payload(manifest["package_type"], payload)
    device_public_key = serialization.load_pem_public_key(device_public_key_pem)
    if not isinstance(device_public_key, rsa.RSAPublicKey) or device_public_key.key_size < 2048:
        raise ValueError("device public key must be RSA 2048-bit or stronger")
    device_id = _device_key_id(device_public_key, serialization, hashes)
    if (manifest.get("license") or {}).get("device_key_id") != device_id:
        raise ValueError("license device_key_id does not match recipient public key")
    result = json.loads(json.dumps(manifest))
    nonce = __import__("os").urandom(12)
    ciphertext = AESGCM(encryption_key).encrypt(nonce, _canonical(payload), _aad(result))
    wrapped_key = device_public_key.encrypt(encryption_key, padding.OAEP(
        mgf=padding.MGF1(algorithm=hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    result["payload"] = {
        "file": "payload.enc", "encryption": "AES-256-GCM",
        "nonce": nonce.hex(), "ciphertext_sha256": hashlib.sha256(ciphertext).hexdigest(),
        "wrapped_key_b64": base64.b64encode(wrapped_key).decode("ascii"),
        "plaintext_schema": "gpu-measurement-payload.v1"
    }
    private_key = serialization.load_pem_private_key(signing_private_key_pem, password=None)
    if not isinstance(private_key, ed25519.Ed25519PrivateKey):
        raise ValueError("signing key must be Ed25519")
    result["signature"] = {"algorithm": "Ed25519",
                            "value": base64.b64encode(private_key.sign(_canonical(result))).decode("ascii")}
    return {"manifest": result, "payload_b64": base64.b64encode(ciphertext).decode("ascii")}


def verify_and_open(envelope, signing_public_key_pem, device_key_provider, now=None):
    """Verify publisher signature, device identity, license and ciphertext before opening."""
    AESGCM, serialization, hashes, padding, rsa, ed25519 = _crypto()
    if not isinstance(envelope, dict) or not isinstance(envelope.get("manifest"), dict):
        raise ValueError("invalid package envelope")
    manifest = json.loads(json.dumps(envelope["manifest"]))
    signature = manifest.pop("signature", None)
    if not isinstance(signature, dict) or signature.get("algorithm") != "Ed25519":
        raise ValueError("package signature missing or unsupported")
    publisher_key = serialization.load_pem_public_key(signing_public_key_pem)
    if not isinstance(publisher_key, ed25519.Ed25519PublicKey):
        raise ValueError("publisher verification key must be Ed25519")
    try:
        publisher_key.verify(base64.b64decode(signature.get("value", ""), validate=True), _canonical(manifest))
    except Exception as exc:
        raise ValueError("package signature verification failed") from exc
    license_data = manifest.get("license") or {}
    device_id = getattr(device_key_provider, "device_key_id", None)
    if not isinstance(device_id, str) or device_id != license_data.get("device_key_id"):
        raise PermissionError("package is not licensed for this device")
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    current = current.astimezone(timezone.utc)
    def parse_time(value):
        if not isinstance(value, str) or not value:
            raise ValueError("license timestamp missing")
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError("license timestamp must include timezone")
        return parsed.astimezone(timezone.utc)
    if current < parse_time(license_data.get("not_before")):
        raise PermissionError("package license is not active yet")
    expires = license_data.get("expires_at")
    if expires and current >= parse_time(expires):
        raise PermissionError("package license expired")
    payload_meta = manifest.get("payload") or {}
    if payload_meta.get("encryption") != "AES-256-GCM":
        raise ValueError("unsupported payload encryption")
    ciphertext = base64.b64decode(envelope.get("payload_b64", ""), validate=True)
    if hashlib.sha256(ciphertext).hexdigest() != payload_meta.get("ciphertext_sha256"):
        raise ValueError("ciphertext digest mismatch")
    wrapped_key = base64.b64decode(payload_meta.get("wrapped_key_b64", ""), validate=True)
    encryption_key = device_key_provider.unwrap_key(wrapped_key)
    if not isinstance(encryption_key, bytes) or len(encryption_key) != 32:
        raise PermissionError("device key provider returned invalid content key")
    nonce = bytes.fromhex(payload_meta.get("nonce", ""))
    plaintext = AESGCM(encryption_key).decrypt(nonce, ciphertext, _aad(manifest))
    payload = json.loads(plaintext.decode("utf-8"))
    _validate_gpu_payload(manifest.get("package_type"), payload)
    return payload
