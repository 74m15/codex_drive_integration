"""Mount multiple filesystems into an asynchronous virtual namespace."""
from .streams import TransferProgress
from .vfs import MountError, VFS

__all__ = ["MountError", "TransferProgress", "VFS"]
