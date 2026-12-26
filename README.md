<p align="center">
	<img src="https://i.postimg.cc/B6701s9K/Archivist-Tools.png" />

## How to Install
```
pip install pillow piexif mutagen

git clone https://github.com/Michael-Sebero/Archivist-Tools

python3 /home/$USER/Archivist-Tools/archivist-tools.py
```

## Capitalize Filenames
This capitalizes the first letter of file and folder names.

## Change File Hashes
This changes the hash of files in a given directory.

## Clean Media Filenames
This mass renames a whole directory which contains media with long names recursively in a given directory.

Before: `Historical_Footage (480p_30fps_H264-128kbit_AAC).mp4` 

After: `Historical_Footage.mp4`

## Compare Folders
This compares two directories and exports the results to a file on the desktop.

## Create Checksum List
This records the SHA-256 checksum of every file in a given directory and its subfolders in `checksums.sha256`. The list uses the `sha256sum` format, so `sha256sum -c checksums.sha256` can read it too.

## Delete Duplicate Files
This looks for duplicate file hashes in a given directory then deletes them while keeping one original.

## Delete Empty Folders
This deletes empty folders in a given directory.

## Delete Files by Keyword
This lists the files with a specific keyword in a given directory, then deletes them once you confirm.

## Find Files by Date
This will find files stored during a month and year span.

## Flatten Folder
This moves every file from the subfolders of a given directory into the directory itself and deletes the emptied subfolders.

## Randomize Filenames
This randomizes filenames in a given directory.

## Rename Folders by Keyword
This finds folders containing a specific keyword in a given directory and renames them by replacing that keyword with a new string.

Before: `Project_Draft_v1`, `Project_Draft_v2`

After: `Project_Final_v1`, `Project_Final_v2`

## Sort by Category
This sorts files into `Images`, `Videos`, `Audio`, `Documents` and `Archives` folders.

## Sort by Extension
This sorts files into one folder per file extension (`jpg`, `pdf`, `mp3`).

## Sort by Title
This sorts files by their common title into separate folders.

## Sort by Year
This sorts files in a given directory based off the year created / modified into separate year directories.

## Verify Checksum List
This compares a directory with its checksum list and reports files that are missing, unreadable, changed, moved or added. A file whose content changed while its modification date did not is reported as possibly corrupted. The list can then be updated to match the directory.
