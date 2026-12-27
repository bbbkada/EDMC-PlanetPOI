# EDMC Planet POI Plugin

Plugin for [EDMC](https://github.com/EDCD/EDMarketConnector) that allows you to save and navigate to longitude/latitude positions (POIs) on planetary surfaces in Elite Dangerous.

Easily store important locations such as crystal shard sites or crashed Anaconda wrecks that lack in-game markers, and navigate to them with minimal effort.

New installations start with an empty POI list. To add example locations for raw materials and data, use **Import POIs** in settings and select [poi.example.json](./poi.example.json).

PlanetPOI is ment to be a fire-and-forget in the background, always ready to save POI's or help you navigate. It automatically activates when you enter a system containing saved POIs and begins guiding you as soon as you approach a planetary body with stored locations.

Ideal for explorers who want to save interesting sites, organize their discoveries, and share precise coordinates with other commanders.

## Installation

1. Download the [latest release](https://github.com/bbbkada/EDMC-PlanetPOI/releases) zip file
2. Extract to your EDMC plugins folder:
   - Windows: `%LOCALAPPDATA%\EDMarketConnector\plugins\`
3. Restart EDMC
4. **(Optional but recommended)** Install [EDMCOverlay](https://github.com/inorton/EDMCOverlay) for in-game overlay functionality

## Updating and recovering POIs

For a manual update, close EDMC and replace the existing plugin **under the same folder name**. Do not leave a second extracted copy next to it. If EDMC shows PlanetPOI twice, close it and move the extra copy out of `plugins` or rename it to end in `.disabled`. Keep any old `poi.json` before removing a copy.

The built-in updater refuses to run when it finds two active PlanetPOI installations. It prepares and syntax-checks the release before swapping folders. If the swap fails, it tries to restore the original immediately. Even with **Auto Remove Old Backups** enabled, the most recent rollback folder is retained. If EDMC or the computer stops between the two folder renames, the original is still in an `EDMC-PlanetPOI.*.disabled` folder. With EDMC closed, check the log for the rollback path and rename that backup to the original folder name if the original name is free.

**Before a manual update from an older version, close EDMC and copy its `poi.json` somewhere safe before replacing the plugin folder or updating with Git.** On first start after an in-place upgrade, PlanetPOI copies the old file from the plugin folder if no user data file or backups exist. It leaves the old file untouched. If you already removed the old folder, use **Restore POIs** in PlanetPOI settings and select your saved copy.

The active file is stored outside `plugins`; on Windows it is `%LOCALAPPDATA%\EDMarketConnector\PlanetPOI\poi.json`. On macOS the data root is `~/Library/Application Support`; on Linux it is `$XDG_DATA_HOME` (default `~/.local/share`), followed by `EDMarketConnector/PlanetPOI/poi.json`.

PlanetPOI keeps up to five distinct previous versions in the `backups` subfolder. Saving unchanged data and updating the plugin do not create a new POI snapshot. **Auto Remove Old Backups** only affects plugin-folder backups, not these snapshots. An older plugin backup with a legacy `poi.json` is kept unless the retained rollback contains an identical copy.

If the current file cannot be read, PlanetPOI blocks normal saves. Use **Restore POIs** to select a snapshot or a previously exported JSON file. Restore keeps a readable previous version in the backup rotation, or copies an invalid current file to `poi-damaged-*.json` before replacing it. If data was lost before this upgrade, check any old `EDMC-PlanetPOI.*.disabled` folders for a `poi.json`.

## Requirements

- [Elite Dangerous Market Connector (EDMC)](https://github.com/EDCD/EDMarketConnector)
- [EDMCOverlay](https://github.com/inorton/EDMCOverlay) (optional, for in-game overlay)
- Elite Dangerous (Horizons/Odyssey for planetary landings)
- In-game overlay only works in windowed and borderless graphics mode, due to EDMCOverlay limitations

## Screenshots

### Configuration Settings
Adjust overlay position to center on your screen, maximum visible POIs, altitude calculation options and option the show directions in EDMC gui. Distances for graphical ingame guidance.
All POI's are here shown flat and sortable by system or description, export/import all POI's for backup/restore, sharing etc.

![Settings](images/EDMC_Settings.png)

### Add/Edit POI Dialog
Add new POIs with system name autocomplete. Auto-fills current system, and position if in planetary orbit. Paste shared links with Ctrl+V or button.

![Add POI](images/Add_poi.png)

### System View
When entering a system, all POIs for current system is displayed with bodyname. Right-click for options.

![System View](images/EDMC_system.png)

### Body View
On a planetary surface, see all POIs for current body. Use right-click to show/hide directions overlay (and or GUI) visibility, Added optional guidance direct into EDMC if you don't want in-game overlay:

![Body View](images/EDMC_gui.png)

### POI Menu
Access POI management options via the menu button (☰). Edit, move, delete, share POIs or create folders.
System POI's is represented by a Star and planetary POI's by a Globe. Folder are folders:

![POI Menu](images/dropmenu.png)

### In-Game Overlay
Real-time overlay showing bearing, distance, and description for active POIs (requires EDMCOverlay):

![Overlay](images/overlay.png)

## Features list

### 📍 Save & Navigate POIs
- Save planetary coordinates with descriptions and notes
- Automatically captures your current position when on a surface
- Real-time in-game overlay showing bearing and distance to active POIs
- System name validation through Spansh API
- Proper Elite Dangerous body name formatting (e.g., "C 3 a b")

### 📁 Folder Organization
- Organize POIs into folders for better management
- Create nested folder structures
- Move POIs and folders between locations
- Collapsible folder view in the main UI

### 🔗 Share POIs
- Generate shareable Urls for any POI, Url points to a info page at github.io, if pasted in a browser
- Paste shared url in the add dialog to autofill it's values.
- Share individual POIs or entire collection via JSON export/import

### ⚙️ Customizable Settings
- Adjust maximum number of overlay rows displayed
- Configure overlay horizontal position
- Toggle altitude-based distance calculation
- Enable/disable individual POI overlays with checkboxes

### 📥 Import/Export
- Export all POIs to JSON file
- Import POIs from JSON file (merge or replace)
- Backup and share your entire POI collection

