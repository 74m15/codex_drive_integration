"""Copy My Drive into the signed-in OneDrive user's Google folder."""

import asyncio
import os
import re
import sys
from io import BytesIO

from drive_integration import DriveError, FOLDER_MIME_TYPE, GoogleDrive, OneDrive

_NATIVE_PREFIX = "application/vnd.google-apps."
_EXPORTS = {
    "document": (".docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "spreadsheet": (".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "presentation": (".pptx", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "drawing": (".png", "image/png"),
    "script": (".json", "application/vnd.google-apps.script+json"),
}


def onedrive_name(name):
    name = re.sub(r'["*:<>?/\\|\x00-\x1f\x7f]', "_", name).strip(" .")
    stem = name.split(".", 1)[0].upper()
    name = re.sub("_vti_", "_vti-", name, flags=re.IGNORECASE)
    if (stem in {"CON", "PRN", "AUX", "NUL", "CLOCK$"}
            or re.fullmatch(r"(COM|LPT)[0-9]", stem)
            or name.startswith("~$") or name.casefold() == "desktop.ini"):
        name = "_" + name
    return name or "_"


async def _target_folder(onedrive):
    async for item in onedrive.list_children():
        if item["name"].casefold() == "google":
            if "folder" not in item:
                raise ValueError("OneDrive contiene già un file chiamato Google")
            return item["id"]
    return (await onedrive.create_folder("Google"))["id"]


async def transfer(google: GoogleDrive, onedrive: OneDrive, *, report=print) -> int:
    """Copy the tree and return the number of items or subtrees that failed."""
    target_id = await _target_folder(onedrive)
    pending = [("root", target_id, "My Drive")]
    failures = 0
    while pending:
        source_id, destination_id, path = pending.pop()
        try:
            async for item in google.list_children(source_id):
                item_path = f"{path}/{item['name']}"
                name = onedrive_name(item["name"])
                mime_type = item["mimeType"]
                try:
                    if mime_type == FOLDER_MIME_TYPE:
                        folder = await onedrive.create_folder(
                            name, destination_id, conflict_behavior="rename",
                        )
                        pending.append((item["id"], folder["id"], item_path))
                        continue

                    export_type = None
                    if mime_type.startswith(_NATIVE_PREFIX):
                        export = _EXPORTS.get(mime_type[len(_NATIVE_PREFIX):])
                        if export is None:
                            raise ValueError(f"tipo Google senza esportazione configurata ({mime_type})")
                        extension, export_type = export
                        if not name.casefold().endswith(extension):
                            name += extension
                    with BytesIO() as stream:
                        await google.read_file(item["id"], stream, export_mime_type=export_type)
                        stream.seek(0)
                        uploaded = await onedrive.create_file(
                            name, stream, destination_id, content_type=export_type or mime_type,
                            conflict_behavior="rename",
                        )
                    report(f"Copiato {item_path} → {uploaded['name']}")
                except (DriveError, OSError, ValueError) as error:
                    failures += 1
                    report(f"Errore in {item_path} ({error})")
        except (DriveError, OSError, ValueError) as error:
            failures += 1
            report(f"Impossibile elencare {path} ({error})")
    return failures


async def main():
    token_variables = {"google": "GOOGLE_DRIVE_ACCESS_TOKEN", "microsoft": "ONEDRIVE_ACCESS_TOKEN"}

    def get_token(provider):
        return os.getenv(token_variables[provider])

    if not all(get_token(provider) for provider in token_variables):
        print("Imposta GOOGLE_DRIVE_ACCESS_TOKEN e ONEDRIVE_ACCESS_TOKEN.", file=sys.stderr)
        return 2
    try:
        failures = await transfer(GoogleDrive(get_token), OneDrive(get_token))
    except (DriveError, OSError, ValueError) as error:
        print(f"Trasferimento non avviato ({error})", file=sys.stderr)
        return 1
    print(f"Trasferimento terminato. Errori o elementi non copiati: {failures}.")
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
