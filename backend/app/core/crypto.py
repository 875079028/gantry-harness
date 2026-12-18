"""Symmetric encryption for model API keys (Fernet)."""

from cryptography.fernet import Fernet

from app.core.config import settings

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    global _fernet
    if _fernet is None:
        path = settings.data_dir / ".fernet_key"
        if path.exists():
            key = path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            path.write_bytes(key)
            path.chmod(0o600)
        _fernet = Fernet(key)
    return _fernet


def encrypt_secret(plain: str) -> str:
    return _get_fernet().encrypt(plain.encode()).decode()


def decrypt_secret(encrypted: str) -> str:
    return _get_fernet().decrypt(encrypted.encode()).decode()


def mask_secret(plain: str) -> str:
    """Mask an API key for display, keeping only the last 4 characters."""
    if len(plain) <= 4:
        return "****"
    return f"****{plain[-4:]}"