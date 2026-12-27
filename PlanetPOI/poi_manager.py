"""
POI Manager module for EDMC-PlanetPOI
Handles loading, saving, and manipulation of POI data structures
"""

import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import time


BACKUP_LIMIT = 5
BACKUP_NAME = re.compile(r"poi-[0-9]{20}\.json")
_UNLOADED = object()
_saved_content = _UNLOADED
_legacy_file = None


class PoiStorageError(Exception):
    """POI data cannot safely be read or written."""


def user_poi_file():
    """Return the user data file, outside the replaceable plugin tree."""
    if sys.platform == "win32":
        root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return root / "EDMarketConnector" / "PlanetPOI" / "poi.json"


POI_FILE = user_poi_file()


def set_poi_file(file_path, legacy_file=None):
    global POI_FILE, _legacy_file, _saved_content
    POI_FILE = Path(file_path)
    _legacy_file = Path(legacy_file) if legacy_file is not None else None
    _saved_content = _UNLOADED


def backup_directory():
    return POI_FILE.parent / "backups"


def _backup_files():
    try:
        return sorted(
            (path for path in backup_directory().iterdir() if BACKUP_NAME.fullmatch(path.name)),
            reverse=True,
        )
    except FileNotFoundError:
        return []


def _read_optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _validate_items(items):
    if not isinstance(items, list):
        raise ValueError("Expected a list of POIs or folders")
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Expected a POI or folder object")
        item_type = item.get("type", "poi")
        if item_type == "folder":
            _validate_items(item.get("children", []))
        elif item_type != "poi" or any(
            field in item and not isinstance(item[field], str) for field in ("system", "body")
        ):
            raise ValueError("Invalid POI object")


def _encode(items, canonical=False):
    _validate_items(items)
    return json.dumps(
        items, indent=None if canonical else 2, sort_keys=canonical,
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")


def _decode(content, path):
    try:
        items = json.loads(content.decode("utf-8-sig"))
        _encode(items)
        return items
    except (ValueError, RecursionError) as error:
        raise PoiStorageError(f"{path}: {error}") from error


def _normalize(items):
    # Preserve the on-disk legacy format until the next successful save.
    for item in items:
        if item.get("type") == "folder":
            _normalize(item.setdefault("children", []))
        else:
            item.setdefault("type", "poi")
            if "body" in item and "system" not in item:
                item["system"], item["body"] = split_system_and_body(item["body"])
    return items


def read_poi_file(path):
    """Read and validate a JSON file before it can replace or extend user data."""
    path = Path(path)
    try:
        return _normalize(_decode(path.read_bytes(), path))
    except OSError as error:
        raise PoiStorageError(str(error)) from error


def _write_atomic(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".poi-", delete=False)
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def load_pois():
    """Load user POIs, copying the legacy file only when no user data exists."""
    global _saved_content
    prior_content = _saved_content
    _saved_content = _UNLOADED
    try:
        content = _read_optional(POI_FILE)
        if content is not None:
            items = _decode(content, POI_FILE)
        elif isinstance(prior_content, bytes) or _backup_files():
            raise PoiStorageError(f"Missing POI file: {POI_FILE}")
        else:
            content = _read_optional(_legacy_file) if _legacy_file is not None else None
            items = [] if content is None else _decode(content, _legacy_file)
            if content is not None:
                _write_atomic(POI_FILE, content)
    except OSError as error:
        raise PoiStorageError(str(error)) from error
    _saved_content = content
    return _normalize(items)


def _backup(content, items):
    matching = []
    key = _encode(items, canonical=True)
    backups = _backup_files()
    for path in backups:
        try:
            if _encode(_decode(path.read_bytes(), path), canonical=True) == key:
                matching.append(path)
        except PoiStorageError as error:
            logging.getLogger(__name__).warning("Skipping invalid POI backup: %s", error)
    # Refresh recency if this state occurred before, without keeping duplicates.
    stamp = time.time_ns()
    if backups:
        stamp = max(stamp, int(backups[0].stem[4:]) + 1)
    path = backup_directory() / f"poi-{stamp:020d}.json"
    _write_atomic(path, content)
    try:
        for old in matching:
            if old != path:
                old.unlink()
        for old in _backup_files()[BACKUP_LIMIT:]:
            old.unlink()
    except OSError as error:
        logging.getLogger(__name__).warning("Could not prune POI backups: %s", error)


def _save(items, restoring=False):
    global _saved_content
    try:
        encoded = _encode(items)
        current = _read_optional(POI_FILE)
        if not restoring and (_saved_content is _UNLOADED or current != _saved_content):
            raise PoiStorageError(
                f"{POI_FILE} could not be loaded or has changed since it was loaded."
            )
        if current is not None:
            try:
                previous = _decode(current, POI_FILE)
            except PoiStorageError:
                if not restoring:
                    raise
                damaged = POI_FILE.with_name(f"poi-damaged-{time.time_ns()}.json")
                _write_atomic(damaged, current)
            else:
                if _encode(previous, canonical=True) == _encode(items, canonical=True):
                    _saved_content = current
                    return
                _backup(current, previous)
        _write_atomic(POI_FILE, encoded)
        _saved_content = encoded
    except (OSError, ValueError, RecursionError) as error:
        raise PoiStorageError(str(error)) from error


def save_pois(all_pois):
    """Save POIs without replacing an unreadable or externally modified file."""
    _save(all_pois)


def restore_pois(path):
    """Explicitly replace user data with a validated file, preserving the old file."""
    items = read_poi_file(path)
    _save(items, restoring=True)
    return items


def export_pois(path, items):
    """Export without bypassing protection for managed files."""
    try:
        path = Path(path).resolve()
        if (
            path == POI_FILE.resolve()
            or (_legacy_file is not None and path == _legacy_file.resolve())
            or backup_directory().resolve() in path.parents
            or (path.parent == POI_FILE.parent.resolve() and path.name.startswith("poi-damaged-"))
        ):
            raise PoiStorageError(f"Choose a different export location: {path}")
        _write_atomic(path, _encode(items))
    except (OSError, ValueError, RecursionError) as error:
        raise PoiStorageError(str(error)) from error


def split_system_and_body(full_body_name):
    """
    Split full body name into system and body parts.
    Example: "HIP 36601 C 3 a b" -> ("HIP 36601", "C 3 a b")
    """
    if not full_body_name:
        return "", ""
    
    parts = full_body_name.split()
    if len(parts) < 3:
        return full_body_name, ""
    
    # Find where body designation starts (first part that's a single char or number)
    for i, part in enumerate(parts):
        if len(part) == 1 or (len(part) == 2 and part[1].isdigit()):
            system_name = " ".join(parts[:i])
            body_name = " ".join(parts[i:])
            return system_name, body_name
    
    # If no clear body designation, treat first 2 parts as system
    if len(parts) >= 2:
        return " ".join(parts[:2]), " ".join(parts[2:])
    
    return full_body_name, ""


def get_full_body_name(poi):
    """Get full body name from POI (combines system + body)."""
    system = poi.get("system", "")
    body = poi.get("body", "")
    if body:
        return f"{system} {body}"
    return system


def get_all_pois_flat(items):
    """Get flat list of all POIs (not folders) from tree structure."""
    pois = []
    def traverse(children):
        for item in children:
            if item.get("type") == "poi":
                pois.append(item)
            elif item.get("type") == "folder":
                traverse(item.get("children", []))
    traverse(items)
    return pois


def find_poi_by_id(items, poi_id):
    """Find POI by ID in tree structure."""
    def search(children, path=None, parents=None):
        if path is None:
            path = []
        if parents is None:
            parents = []
        for item in children:
            if item.get("id") == poi_id:
                return item, path, parents
            if item.get("type") == "folder":
                result = search(item.get("children", []), path + [item.get("name")], parents + [item])
                if result:
                    return result
        return None
    return search(items)


def create_folder(all_pois, parent_children, folder_name):
    """Create new folder."""
    new_folder = {
        "type": "folder",
        "name": folder_name,
        "children": []
    }
    parent_children.append(new_folder)
    save_pois(all_pois)
    return new_folder


def delete_item(all_pois, items, target_item):
    """Delete item (POI or folder) from tree."""
    def remove_from(children):
        for idx, item in enumerate(children):
            if item is target_item:
                children.pop(idx)
                return True
            if item.get("type") == "folder":
                if remove_from(item.get("children", [])):
                    return True
        return False
    if remove_from(items):
        save_pois(all_pois)
        return True
    return False


def move_item(all_pois, items, target_item, new_parent_children):
    """Move item to new parent folder."""
    # First remove from current location
    if delete_item(all_pois, items, target_item):
        # Then add to new location
        new_parent_children.append(target_item)
        save_pois(all_pois)
        return True
    return False


def count_folder_contents(folder):
    """Count total subfolders and POIs in a folder recursively."""
    subfolder_count = 0
    poi_count = 0
    
    def count_recursive(children):
        nonlocal subfolder_count, poi_count
        for item in children:
            if item.get("type") == "folder":
                subfolder_count += 1
                count_recursive(item.get("children", []))
            elif item.get("type") == "poi":
                poi_count += 1
    
    count_recursive(folder.get("children", []))
    return subfolder_count, poi_count


def get_item_location_path(items, target_item, path=""):
    """Get the folder path where an item is located."""
    for item in items:
        if item is target_item:
            return path if path else "(Root level)"
        if item.get("type") == "folder":
            folder_name = item.get("name", "Unnamed")
            new_path = f"{path} > {folder_name}" if path else folder_name
            children = item.get("children", [])
            result = get_item_location_path(children, target_item, new_path)
            if result:
                return result
    return None
