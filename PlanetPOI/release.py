"""
Module for managing EDMC-PlanetPOI releases and auto-updates

Prepare updates in a directory EDMC ignores, then replace the existing
installation under the same name. Keep the previous installation disabled.
Python: 3.7+
"""

try:
    import tkinter as tk
    from tkinter import Frame, messagebox
    from io import BytesIO
except Exception:
    import Tkinter as tk
    from Tkinter import Frame
    import tkMessageBox as messagebox
    from io import BytesIO

import datetime
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time
import zipfile

import myNotebook as nb
import plug
import requests
from config import config
from ttkHyperlinkLabel import HyperlinkLabel

# Name based on current folder
plugin_name = os.path.basename(os.path.dirname(__file__))


# Use print-based logging to avoid EDMC logger format incompatibilities
def safe_log(level, message):
    """Safe logging wrapper that avoids EDMC format incompatibilities."""
    import sys
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] PlanetPOI {level.upper()}: {message}", file=sys.stderr)


class ClientVersion:
    """Version information for the plugin."""
    ver = "1.9.1"  # Update this with each release
    client_version = f"EDMC-PlanetPOI.{ver}"

    @classmethod
    def version(cls):
        return cls.ver

    @classmethod
    def client(cls):
        return cls.client_version


RELEASE_CYCLE = 60 * 1000 * 60  # 1 Hour
DEFAULT_URL = "https://github.com/bbbkada/EDMC-PlanetPOI/releases"
WRAP_LENGTH = 200


class ReleaseLink(HyperlinkLabel):
    """Hyperlink label for displaying release information."""

    def __init__(self, parent):
        HyperlinkLabel.__init__(
            self,
            parent,
            text="Checking for updates...",
            url=DEFAULT_URL,
            wraplength=50,
            anchor=tk.NW,
        )
        self.resized = False
        self.lasttime = datetime.datetime.now()
        self.bind("<Configure>", self.__configure_event)

    def __configure_event(self, event):
        """Handle resizing."""
        difference = datetime.datetime.now() - self.lasttime

        if difference.total_seconds() > 0.5:
            self.resized = False

        if not self.resized:
            safe_log("debug", "Release widget resize")
            self.resized = True
            self.configure(wraplength=max(10, event.width - 2))


class ReleaseThread(threading.Thread):
    """Background thread for checking releases."""

    def __init__(self, release):
        threading.Thread.__init__(self, name="planetpoi-ReleaseThread")
        self.release = release

    def run(self):
        safe_log("debug", "Release: UpdateThread")
        self.release.release_pull()


def _acquire_update_lock(plugins_parent_dir, stale_seconds=600):
    """
    Prevent multiple plugin instances from running installer simultaneously.
    Uses an atomic lockfile in the plugins parent directory.
    """
    lock_path = os.path.join(plugins_parent_dir, ".planetpoi_update.lock")

    try:
        if os.path.exists(lock_path):
            try:
                age = time.time() - os.path.getmtime(lock_path)
                if age > stale_seconds:
                    os.remove(lock_path)
            except Exception:
                pass

        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, str(os.getpid()).encode("ascii", "ignore"))
        finally:
            os.close(fd)
        return lock_path
    except FileExistsError:
        return None
    except Exception as e:
        safe_log("warning", f"Could not create update lock: {e}")
        return None


def _release_update_lock(lock_path):
    if not lock_path:
        return
    try:
        os.remove(lock_path)
    except Exception:
        pass


def _copy_merge_tree(src_dir, dst_dir, skip_files=None, skip_dirs=None):
    """
    Copy/overwrite files from src_dir into dst_dir (recursive).
    Python 3.7 compatible. Overwrites existing files.
    """
    if skip_files is None:
        skip_files = set()
    else:
        skip_files = set(skip_files)

    if skip_dirs is None:
        skip_dirs = {"__pycache__", ".git"}
    else:
        skip_dirs = set(skip_dirs)

    def raise_walk_error(error):
        raise error

    for root, dirs, files in os.walk(src_dir, onerror=raise_walk_error):
        # prune directories
        dirs[:] = [d for d in dirs if d not in skip_dirs]

        rel = os.path.relpath(root, src_dir)
        dst_root = dst_dir if rel == "." else os.path.join(dst_dir, rel)

        if not os.path.isdir(dst_root):
            os.makedirs(dst_root)

        for fn in files:
            if fn.casefold() in skip_files:
                continue
            src_path = os.path.join(root, fn)
            dst_path = os.path.join(dst_root, fn)

            # Ensure parent exists
            dst_parent = os.path.dirname(dst_path)
            if not os.path.isdir(dst_parent):
                os.makedirs(dst_parent)

            # copy2 preserves mtime which can be useful for debugging
            shutil.copy2(src_path, dst_path)


def _find_duplicate_plugins(active):
    return sorted(
        entry.name for entry in active.parent.iterdir()
        if entry != active and entry.is_dir()
        and not entry.name.startswith((".", "_"))
        and not entry.name.endswith(".disabled")
        and (entry / "load.py").is_file()
        and (entry / "PlanetPOI" / "release.py").is_file()
    )


def _check_for_duplicate_plugins(active):
    duplicates = _find_duplicate_plugins(active)
    if duplicates:
        names = ", ".join(duplicates)
        raise ValueError(
            f"Multiple PlanetPOI installations found: {active.name}, {names}. "
            "Close EDMC and move extra copies out of the plugins directory "
            "or rename them to end in .disabled. Keep any legacy poi.json files."
        )


def _stage_update(archive_bytes, staging, active):
    extracted = staging / "archive"
    extracted.mkdir()
    try:
        with zipfile.ZipFile(BytesIO(archive_bytes)) as archive:
            archive.extractall(extracted)
    except (RuntimeError, NotImplementedError) as error:
        raise ValueError(f"Could not extract the release ZIP: {error}") from error

    roots = list(extracted.iterdir())
    if len(roots) != 1 or not roots[0].is_dir():
        raise ValueError("Expected one plugin folder in the release ZIP.")
    source = roots[0]
    entry = source / "load.py"
    package = source / "PlanetPOI"
    if not entry.is_file() or not (package / "release.py").is_file():
        raise ValueError("The release ZIP is missing PlanetPOI plugin files.")
    for file in [entry, *package.rglob("*.py")]:
        compile(file.read_bytes(), str(file.relative_to(source)), "exec")

    replacement = staging / "replacement"
    shutil.copytree(active, replacement, ignore=shutil.ignore_patterns("__pycache__"))
    _copy_merge_tree(source, replacement, skip_files={"poi.json"})
    return replacement


def _publish_update(replacement, active, backup):
    if os.path.lexists(backup):
        raise FileExistsError(f"Rollback destination already exists: {backup}")
    os.rename(active, backup)
    try:
        os.rename(replacement, active)
    except (OSError, KeyboardInterrupt) as install_error:
        try:
            os.rename(backup, active)
        except OSError as restore_error:
            raise OSError(
                f"Could not activate update ({install_error}) or restore the original "
                f"({restore_error}). The original remains at {backup}. Close EDMC "
                f"and rename it back to {active.name} if that name is free."
            ) from restore_error
        raise OSError(f"Could not activate update; the original was restored: {install_error}") from install_error


class Release(Frame):
    """Main release management class."""

    plugin_dir = None
    installed = False  # Class variable to prevent duplicate installs
    latest_release = {}  # Store latest release data across instances
    install_error = ""

    def __init__(self, parent, release, gridrow):
        padx, pady = 10, 5
        sticky = tk.EW + tk.N
        anchor = tk.NW

        Frame.__init__(self, parent)

        self.columnconfigure(1, weight=1)
        self.grid(row=gridrow, column=0, sticky="NSEW", columnspan=2)
        self.grid_remove()  # Hide by default

        self.label = tk.Label(self, text="Release:")
        self.label.grid(row=0, column=0, sticky=sticky)

        self.hyperlink = ReleaseLink(self)
        self.hyperlink.grid(row=0, column=1, sticky="NSEW")

        self.button = tk.Button(
            self, text="Click here to upgrade", command=self.click_installer
        )
        self.button.grid(row=1, column=0, columnspan=2, sticky="NSEW")
        self.button.grid_remove()

        self.release = release
        self.latest = {}

        self.bind("<<ReleaseUpdate>>", self.release_update)

        # Delay version check by 2 seconds to avoid blocking EDMC startup
        self.after(2000, lambda: self.update(None))

    def update(self, event):
        self.release_thread()

    def start_update_check(self):
        self.after(2000, lambda: self.update(None))

    def version2number(self, version):
        try:
            major, minor, patch = version.lstrip("v").split(".")
            return (int(major) * 1000000) + (int(minor) * 1000) + int(patch)
        except Exception:
            safe_log("error", f"Failed to parse version: {version}")
            return 0

    def release_thread(self):
        ReleaseThread(self).start()

    def release_pull(self):
        try:
            headers = {"X-GitHub-Api-Version": "2022-11-28"}
            self.latest = {}
            Release.latest_release = {}

            r = requests.get(
                "https://api.github.com/repos/bbbkada/EDMC-PlanetPOI/releases/latest",
                headers=headers,
                timeout=10,
            )

            if r.status_code != requests.codes.ok:
                safe_log("error", "Error fetching release from GitHub")
                safe_log("error", f"Status code: {r.status_code}")
                safe_log("error", r.text)
                return

            self.latest = r.json()
            Release.latest_release = self.latest
            safe_log("debug", "Latest release downloaded")

            if not config.shutting_down:
                def safe_event_generate():
                    try:
                        self.event_generate("<<ReleaseUpdate>>", when="tail")
                    except tk.TclError:
                        safe_log("debug", "Widget destroyed, skipping event generation")

                self.after_idle(safe_event_generate)

        except Exception as e:
            safe_log("error", f"Failed to check for updates: {str(e)}")

    def release_update(self, event):
        if Release.installed:
            safe_log("debug", "Already installed, skipping")
            return

        if not self.latest:
            safe_log("debug", "Latest release is empty")
            return

        safe_log("debug", "Processing latest release")
        safe_log("debug", f"Current version string: {self.release}")
        safe_log("debug", f"Latest tag_name: {self.latest.get('tag_name')}")

        current = self.version2number(self.release)
        release = self.version2number(self.latest.get("tag_name", "0.0.0"))

        safe_log("debug", f"Current version number: {current}")
        safe_log("debug", f"Latest version number: {release}")

        self.hyperlink["url"] = self.latest.get("html_url", DEFAULT_URL)
        self.hyperlink["text"] = f"EDMC-PlanetPOI: {self.latest.get('tag_name')}"

        if current >= release:
            safe_log("debug", "No update needed, hiding widget")
            self.grid_remove()
            return

        safe_log("info", f"New version available: {self.latest.get('tag_name')}")
        auto_update_str = config.get_str("planetpoi_auto_update")
        if auto_update_str == "1":
            safe_log("info", "Auto-update enabled, starting installation")
            self.installer()

        self.grid_remove()

    def plugin_prefs(
        self, parent, cmdr, is_beta, gridrow, auto_update_var, auto_remove_backups_var
    ):
        parent.columnconfigure(0, weight=1)

        frame = nb.Frame(parent)
        frame.columnconfigure(2, weight=1)
        frame.grid(row=gridrow, column=0, sticky="NSEW")

        nb.Checkbutton(
            frame, text="Auto Update This Plugin", variable=auto_update_var
        ).grid(row=0, column=0, sticky="NW")

        nb.Checkbutton(
            frame, text="Auto Remove Old Backups", variable=auto_remove_backups_var
        ).grid(row=0, column=1, sticky="NW", padx=(10, 0))

        version_link = HyperlinkLabel(
            frame,
            text=f"v{ClientVersion.version()}",
            url="https://github.com/bbbkada/EDMC-PlanetPOI",
            anchor=tk.E,
        )
        version_link.grid(row=0, column=2, sticky="NE", padx=(10, 5))

        latest_data = self.latest if self.latest else Release.latest_release
        auto_update_enabled = auto_update_var.get() == 1

        if latest_data and not auto_update_enabled:
            current = self.version2number(self.release)
            release = self.version2number(latest_data.get("tag_name", "0.0.0"))

            if current < release:
                update_btn = nb.Button(
                    frame,
                    text=f"Update to {latest_data.get('tag_name')}",
                    command=self.click_installer,
                    width=18,
                )
                update_btn.grid(row=0, column=3, sticky="NE", padx=(0, 5))

        return frame

    def click_installer(self):
        success = self.installer(manual_update=True)
        if success:
            messagebox.showinfo(
                "Update Complete",
                "The plugin has been updated successfully.\n\n"
                "Please restart EDMC for the changes to take effect.",
            )
        else:
            messagebox.showerror(
                "Update Failed",
                f"Failed to install the update.\n\n{self.install_error}\n\n"
                "Check the EDMC log for details.",
            )

    def installer(self, manual_update=False):
        """Download and prepare the update before changing the active installation."""
        self.install_error = ""
        if Release.installed:
            self.install_error = "An update is already installed. Restart EDMC."
            safe_log("info", self.install_error)
            return False

        tag_name = (self.latest or Release.latest_release).get("tag_name")
        if not tag_name:
            self.install_error = "No version is available to install."
            safe_log("error", self.install_error)
            return False

        if not Release.plugin_dir or not os.path.isdir(Release.plugin_dir):
            self.install_error = f"Invalid plugin directory: {Release.plugin_dir}"
            safe_log("error", self.install_error)
            return False

        active = Path(Release.plugin_dir).absolute()

        lock_path = _acquire_update_lock(active.parent)
        if lock_path is None:
            self.install_error = "Could not acquire the update lock. Another update may be running."
            safe_log("warning", self.install_error)
            return False

        staging_root = None
        try:
            _check_for_duplicate_plugins(active)
            safe_log("info", f"Installing {tag_name}")
            download_url = (
                f"https://github.com/bbbkada/EDMC-PlanetPOI/archive/refs/tags/{tag_name}.zip"
            )

            download = requests.get(download_url, stream=True, timeout=30)
            if download.status_code != requests.codes.ok:
                raise ValueError(f"Download failed with HTTP status {download.status_code}.")

            # The dot prefix hides staging from EDMC; the same filesystem allows folder renames.
            staging_root = Path(tempfile.mkdtemp(prefix=".planetpoi-update-", dir=active.parent))
            replacement = _stage_update(download.content, staging_root, active)
            _check_for_duplicate_plugins(active)
            old_version = ClientVersion.version()
            backup_dir = active.with_name(
                f"EDMC-PlanetPOI.{old_version}.{datetime.datetime.now():%Y%m%d-%H%M%S-%f}.disabled"
            )
            auto_remove = config.get_str("planetpoi_auto_remove_backups") == "1"
            safe_log("info", f"Replacing {active}; rollback location: {backup_dir}")
            _publish_update(replacement, active, backup_dir)
            Release.installed = True
            safe_log("info", f"Upgrade to {tag_name} complete - please restart EDMC")

            if auto_remove:
                self.remove_old_backups(keep=backup_dir)
            return True

        except (OSError, ValueError, SyntaxError, zipfile.BadZipFile) as error:
            self.install_error = str(error)
            safe_log("error", f"Failed to install update: {error}")
            return False

        finally:
            if staging_root is not None:
                try:
                    shutil.rmtree(staging_root)
                except OSError as error:
                    safe_log("warning", f"Could not remove update staging: {error}")
            _release_update_lock(lock_path)

    def remove_old_backups(self, keep=None):
        """Remove old .disabled backup directories created by this updater."""
        try:
            active = Path(Release.plugin_dir).absolute()
            plugins_dir = active.parent
            kept_poi = keep / "poi.json" if keep is not None else None
            safe_log("debug", f"Looking for old backups in {plugins_dir}")

            for item in os.listdir(plugins_dir):
                # Match: EDMC-PlanetPOI.X.Y.Z.YYYYMMDD-HHMMSS.disabled (or older format)
                if item.startswith("EDMC-PlanetPOI.") and item.endswith(".disabled"):
                    backup_path = plugins_dir / item
                    if backup_path == keep:
                        continue
                    try:
                        # Keep older POIs unless the retained rollback has an identical copy.
                        old_poi = backup_path / "poi.json"
                        if os.path.lexists(old_poi) and (
                            kept_poi is None or not kept_poi.is_file()
                            or kept_poi.read_bytes() != old_poi.read_bytes()
                        ):
                            safe_log("info", f"Keeping legacy backup with POI data: {backup_path}")
                            continue
                        safe_log("info", f"Removing old backup: {backup_path}")
                        shutil.rmtree(backup_path)
                        safe_log("info", f"Successfully removed {item}")
                    except OSError as e:
                        safe_log("error", f"Failed to remove backup {item}: {e}")
        except OSError as e:
            safe_log("error", f"Failed to scan for old backups: {e}")

    @classmethod
    def get_auto(cls):
        auto_update_str = config.get_str("planetpoi_auto_update")
        return 1 if auto_update_str == "1" else 0

    @classmethod
    def plugin_start(cls, plugin_dir):
        """Initialize plugin directory."""
        cls.plugin_dir = plugin_dir