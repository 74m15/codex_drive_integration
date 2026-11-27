"""List mounted Google Drive and OneDrive subtrees."""
import asyncio
import os

from pacfs import VFS
from pacfs.backends.drive import DriveBackend
from pacfs.drive import GoogleDrive, OneDrive


def token(provider):
    variable = {"google": "GOOGLE_DRIVE_ACCESS_TOKEN", "microsoft": "ONEDRIVE_ACCESS_TOKEN"}
    return os.environ[variable[provider]]


async def main():
    forest = VFS()
    forest.mount("/google", DriveBackend(GoogleDrive(token), os.getenv("GOOGLE_FOLDER_ID", "root")))
    forest.mount("/onedrive", DriveBackend(OneDrive(token), os.getenv("ONEDRIVE_FOLDER_ID", "root")))
    for mount in ("/google", "/onedrive"):
        for entry in await forest.list(mount):
            print(mount, entry["kind"], entry["name"])


if __name__ == "__main__":
    asyncio.run(main())
