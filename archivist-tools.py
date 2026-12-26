#!/usr/bin/env python3

import os
import sys
import hashlib
import shutil
import random
import string
import re
from pathlib import Path
from typing import List, Dict, Set, Optional, Tuple
from collections import defaultdict
from datetime import datetime
import subprocess

# Optional imports with graceful fallbacks (auto-installs missing deps)
def _is_installed(module_name: str) -> bool:
    """Check whether a module is importable without actually importing it into this namespace."""
    try:
        __import__(module_name)
        return True
    except ImportError:
        return False


def _pip_install(package: str) -> bool:
    """Install a package with this interpreter's pip, using --break-system-packages. Returns True on success."""
    print(f"Missing dependency '{package}' — installing...")
    try:
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--break-system-packages", package],
            check=True,
            capture_output=True,
            text=True,
        )
        return True
    except subprocess.CalledProcessError as e:
        print(f"  Failed to install '{package}': {e.stderr.strip() if e.stderr else e}")
        return False
    except OSError as e:
        print(f"  Could not run pip: {e}")
        return False


# Imaging support: PIL/Pillow + piexif (each checked, then installed only if missing)
_imaging_ok = True
for _module, _package in (("PIL", "Pillow"), ("piexif", "piexif")):
    if not _is_installed(_module):
        if not _pip_install(_package):
            _imaging_ok = False

if _imaging_ok:
    try:
        from PIL import Image
        import piexif
        IMAGING_AVAILABLE = True
    except ImportError:
        IMAGING_AVAILABLE = False
else:
    IMAGING_AVAILABLE = False

if not IMAGING_AVAILABLE:
    print("Warning: imaging dependencies unavailable; EXIF date features disabled")

# Audio tag support: mutagen (checked, then installed only if missing)
if not _is_installed("mutagen") and not _pip_install("mutagen"):
    MUTAGEN_AVAILABLE = False
else:
    try:
        import mutagen
        MUTAGEN_AVAILABLE = True
    except ImportError:
        MUTAGEN_AVAILABLE = False

if not MUTAGEN_AVAILABLE:
    print("Warning: mutagen unavailable; audio tag date features disabled")


# ============================================================================
# TERMINAL UI UTILITIES
# ============================================================================

def get_key():
    """Get single keypress from terminal"""
    import termios
    import tty
    
    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        # One read returns a whole escape sequence, so a lone Esc does not block
        data = os.read(fd, 8)
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    
    if data in (b'\x1b[A', b'\x1bOA'):
        return 'UP'
    if data in (b'\x1b[B', b'\x1bOB'):
        return 'DOWN'
    if data[:1] in (b'\r', b'\n'):
        return 'ENTER'
    if data[:1] in (b'\x03', b''):  # Ctrl+C or closed terminal
        return 'CTRL_C'
    return data.decode(errors='replace')


def clear():
    """Clear terminal screen"""
    os.system('clear' if os.name != 'nt' else 'cls')


# ============================================================================
# CORE UTILITIES
# ============================================================================

class Config:
    """Central configuration"""
    CHUNK_SIZE = 1 << 20
    LOG_DIR = Path.home() / "Desktop"
    
    # File type definitions
    IMAGE_EXTS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.svg', '.ico', '.heic', '.heif', '.webp', '.tif', '.tiff'}
    VIDEO_EXTS = {'.webm', '.mp4', '.mov', '.flv', '.avi', '.mkv', '.wmv', '.rmvb', '.3gp', '.m4v'}
    AUDIO_EXTS = {'.m4a', '.mp3', '.ogg', '.opus', '.flac', '.alac', '.wav', '.amr', '.aac', '.m4b', '.m4p'}
    DOCUMENT_EXTS = {'.txt', '.doc', '.docx', '.pdf', '.ppt', '.pptx', '.xls', '.xlsx', '.odt'}
    ARCHIVE_EXTS = {'.zip', '.tar', '.tgz', '.gz', '.bz2', '.xz', '.zst', '.rar', '.7z'}
    MEDIA_EXTS = IMAGE_EXTS | VIDEO_EXTS


class FileHash:
    """File hashing utilities"""
    
    @staticmethod
    def calculate(filepath: Path, algorithm: str = 'md5') -> str:
        """Calculate file hash using specified algorithm"""
        hash_obj = hashlib.new(algorithm)
        try:
            with open(filepath, 'rb') as f:
                while chunk := f.read(Config.CHUNK_SIZE):
                    hash_obj.update(chunk)
            return hash_obj.hexdigest()
        except OSError as e:
            raise IOError(f"Failed to hash {filepath}: {e}")
    
    @staticmethod
    def modify(filepath: Path) -> Tuple[str, str]:
        """Modify file to change its hash (appends null byte)"""
        old_hash = FileHash.calculate(filepath)
        with open(filepath, 'ab') as f:
            f.write(b'\0')
        new_hash = FileHash.calculate(filepath)
        return old_hash, new_hash


class PathUtils:
    """Path and filename utilities"""
    
    @staticmethod
    def get_valid_path(prompt: str = "Enter path: ", must_exist: bool = True) -> Optional[Path]:
        """Get and validate a path from user input"""
        while True:
            path_str = input(prompt).strip().strip("'\"")
            if not path_str:
                print("Error: Path cannot be empty")
                continue
            
            path = Path(os.path.expanduser(path_str)).resolve()
            
            if must_exist and not path.exists():
                print(f"Error: Path does not exist: {path}")
                continue
            
            return path
    
    @staticmethod
    def get_directory(prompt: str = "Directory path: ") -> Path:
        """Get an existing directory from user input"""
        while True:
            path = PathUtils.get_valid_path(prompt)
            if path.is_dir():
                return path
            print(f"Error: Not a directory: {path}")
    
    @staticmethod
    def sanitize_filename(name: str, replacement: str = '_') -> str:
        """Remove invalid characters from filename"""
        name = re.sub(r'[<>:"/\\|?*]', replacement, name).strip()
        return replacement if name in {'.', '..'} else name
    
    @staticmethod
    def ensure_unique(filepath: Path) -> Path:
        """Ensure filepath is unique by adding counter if needed"""
        if not os.path.lexists(filepath):
            return filepath
        
        stem = filepath.stem
        suffix = filepath.suffix
        parent = filepath.parent
        counter = 1
        
        while True:
            new_path = parent / f"{stem}_{counter}{suffix}"
            if not os.path.lexists(new_path):
                return new_path
            counter += 1
    
    @staticmethod
    def rename(source: Path, new_name: str) -> Path:
        """Rename within the same folder without ever replacing another file"""
        target = source.with_name(new_name)
        if os.path.lexists(target) and not (source.exists() and target.exists() and source.samefile(target)):
            target = PathUtils.ensure_unique(target)
        source.rename(target)
        return target
    
    @staticmethod
    def move_into(source: Path, target_dir: Path) -> Path:
        """Move a file into a folder without ever replacing another file"""
        target_dir.mkdir(parents=True, exist_ok=True)
        target = PathUtils.ensure_unique(target_dir / source.name)
        shutil.move(str(source), str(target))
        return target


class UserInput:
    """User interaction utilities"""
    
    @staticmethod
    def yes_no(prompt: str, default: bool = False) -> bool:
        """Get yes/no response from user"""
        suffix = " [Y/n]: " if default else " [y/N]: "
        response = input(prompt + suffix).strip().lower()
        
        if not response:
            return default
        return response in {'y', 'yes'}


class FileScanner:
    """File system scanning utilities"""
    
    @staticmethod
    def scan(directory: Path, extensions: Optional[Set[str]] = None, recursive: bool = False,
             symlinks: bool = False) -> List[Path]:
        """Scan directory for regular files (and symlinks, if asked) with specified extensions"""
        files = []
        
        def wanted(path: Path) -> bool:
            if path.is_symlink():
                return symlinks
            return path.is_file()
        
        if recursive:
            for root, _, filenames in os.walk(directory):
                for filename in filenames:
                    filepath = Path(root) / filename
                    if (extensions is None or filepath.suffix.lower() in extensions) and wanted(filepath):
                        files.append(filepath)
        else:
            for item in directory.iterdir():
                if (extensions is None or item.suffix.lower() in extensions) and wanted(item):
                    files.append(item)
        
        return sorted(files)


# ============================================================================
# FILE OPERATIONS
# ============================================================================

class HashOperations:
    """Hash-based file operations"""
    
    @staticmethod
    def change_hashes(directory: Path, recursive: bool = False):
        """Change file hashes by appending null bytes"""
        files = FileScanner.scan(directory, recursive=recursive)
        
        if not files:
            print("No files found")
            return
        
        print(f"Modifying {len(files)} files...\n")
        
        for filepath in files:
            try:
                old_hash, new_hash = FileHash.modify(filepath)
                print(f"{filepath.name}")
                print(f"  Old: {old_hash}")
                print(f"  New: {new_hash}\n")
            except Exception as e:
                print(f"Error: {filepath.name}: {e}\n")
        
        print("Complete!")
    
    @staticmethod
    def find_duplicates(directory: Path, recursive: bool = False) -> Dict[str, List[Path]]:
        """Find duplicate files by hash"""
        files = FileScanner.scan(directory, recursive=recursive)
        
        if not files:
            return {}
        
        print(f"Scanning {len(files)} files for duplicates...")
        by_size = defaultdict(list)
        for filepath in files:
            try:
                by_size[filepath.stat().st_size].append(filepath)
            except OSError as e:
                print(f"Error: {e}")
        
        # Only files of equal size can be duplicates
        candidates = sorted(path for group in by_size.values() if len(group) > 1 for path in group)
        hash_map = defaultdict(list)
        
        for i, filepath in enumerate(candidates, 1):
            try:
                file_hash = FileHash.calculate(filepath, 'sha256')
                hash_map[file_hash].append(filepath)
                print(f"\rProgress: {i}/{len(candidates)}", end='', flush=True)
            except IOError as e:
                print(f"\nError: {e}")
        
        print("\n")
        
        # Return only duplicates
        duplicates = {h: paths for h, paths in hash_map.items() if len(paths) > 1}
        return duplicates
    
    @staticmethod
    def remove_duplicates(directory: Path, recursive: bool = False):
        """Remove duplicate files, keeping first occurrence"""
        duplicates = HashOperations.find_duplicates(directory, recursive)
        
        if not duplicates:
            print("No duplicate files found")
            return
        
        total_dupes = sum(len(paths) - 1 for paths in duplicates.values())
        print(f"Found {len(duplicates)} sets of duplicates ({total_dupes} files to remove)\n")
        
        if not UserInput.yes_no("Proceed with deletion?"):
            print("Cancelled")
            return
        
        deleted = 0
        for paths in duplicates.values():
            # Keep first, delete rest
            for filepath in paths[1:]:
                try:
                    filepath.unlink()
                    print(f"Deleted: {filepath}")
                    deleted += 1
                except Exception as e:
                    print(f"Error deleting {filepath}: {e}")
        
        print(f"\nDeleted {deleted} duplicate files")


class ChecksumOperations:
    """Checksum lists in the format of sha256sum, so "sha256sum -c" can read them too"""
    LIST_NAME = "checksums.sha256"
    
    @staticmethod
    def create(directory: Path):
        """Record the SHA-256 of every file below a directory"""
        list_path = directory / ChecksumOperations.LIST_NAME
        if list_path.exists() and not UserInput.yes_no(f"{list_path.name} already exists here. Replace it?"):
            print("Cancelled")
            return
        
        started = datetime.now().astimezone()
        hashes, errors = ChecksumOperations._hash_all(directory, list_path)
        if not hashes:
            print("No readable files found")
            return
        
        ChecksumOperations._write(list_path, hashes, started)
        print(f"Recorded {len(hashes)} files in {list_path}")
        ChecksumOperations._section("Could not be read, not recorded", errors)
    
    @staticmethod
    def verify(target: Path):
        """Report files that changed, disappeared, moved or were added since the list was made"""
        list_path = target / ChecksumOperations.LIST_NAME if target.is_dir() else target
        if not list_path.is_file():
            print(f"Error: No {ChecksumOperations.LIST_NAME} in {target}. Create one first.")
            return
        
        directory = list_path.parent
        recorded, created, invalid = ChecksumOperations._read(list_path)
        if not recorded:
            print(f"Error: No SHA-256 checksums found in {list_path}")
            return
        
        started = datetime.now().astimezone()
        current, errors = ChecksumOperations._hash_all(directory, list_path, recorded)
        unread = {name for name, _ in errors}
        missing = [n for n in recorded if n not in current and n not in unread]
        added = [n for n in current if n not in recorded]
        
        # A new file with the content of a missing one was moved or renamed
        by_hash = defaultdict(list)
        for name in added:
            by_hash[current[name]].append(name)
        by_hash.pop(hashlib.sha256().hexdigest(), None)
        moved = {old: by_hash[recorded[old]].pop(0) for old in missing if by_hash.get(recorded[old])}
        missing = [n for n in missing if n not in moved]
        added = [n for n in added if n not in moved.values()]
        
        edited, silent = [], []
        for name in recorded:
            if name in current and current[name] != recorded[name]:
                modified = os.stat(directory / name).st_mtime
                (edited if modified >= created.timestamp() else silent).append(name)
        
        intact = sum(current.get(n) == h for n, h in recorded.items())
        print(f"List from {created:%Y-%m-%d %H:%M}: {len(recorded)} files, {intact} unchanged")
        section = ChecksumOperations._section
        section("POSSIBLY CORRUPTED: content changed, modification date did not", silent)
        section("Missing", missing)
        section("Could not be read", errors)
        section("Changed", edited)
        section("Moved or renamed", list(moved.items()), " -> ")
        section("Added", added)
        if invalid:
            print(f"\n{invalid} lines of the list are not SHA-256 checksums and were ignored")
        
        if not (silent or missing or errors or edited or moved or added):
            print("\nPASS: every file matches")
            return
        failed = len(silent) + len(missing) + len(errors)
        print(f"\n{'FAIL' if failed else 'PASS'}: {failed} damaged, missing or unreadable, "
              f"{len(edited)} changed, {len(moved)} moved, {len(added)} added")
        
        if silent:
            print("Restore the corrupted files from a backup before updating the list.")
        if UserInput.yes_no("\nUpdate the list to match the folder as it is now?"):
            # Unreadable files keep their old checksum
            kept = {n: recorded[n] for n in unread if n in recorded}
            ChecksumOperations._write(list_path, {**kept, **current}, started)
            print(f"Updated {list_path}")
    
    @staticmethod
    def _section(title: str, items: list, separator: str = ": "):
        if items:
            print(f"\n{title} ({len(items)}):")
            for item in items:
                line = item if isinstance(item, str) else separator.join(item)
                print("  " + line.encode(errors='replace').decode())
    
    @staticmethod
    def _hash_all(directory: Path, list_path: Path, listed=()) -> Tuple[Dict[str, str], List[Tuple[str, str]]]:
        """Hash the files below a directory, plus listed ones the scan skips (symlinks, other folders)"""
        names = {str(f.relative_to(directory)) for f in FileScanner.scan(directory, recursive=True)}
        names |= {n for n in listed if (directory / n).is_file()}
        names -= {str(list_path.relative_to(directory))}
        hashes, errors = {}, []
        for i, name in enumerate(sorted(names), 1):
            try:
                hashes[name] = FileHash.calculate(directory / name, 'sha256')
            except IOError as e:
                errors.append((name, str(e.__context__ and e.__context__.strerror or e)))
            print(f"\rHashing: {i}/{len(names)}", end='', flush=True)
        print("\n" if names else "")
        return hashes, errors
    
    @staticmethod
    def _write(list_path: Path, hashes: Dict[str, str], created: datetime):
        temp = list_path.with_name(list_path.name + ".tmp")
        try:
            with open(temp, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
                f.write(f"# Created {created.isoformat(timespec='microseconds')}\n")
                for name in sorted(hashes):
                    escaped = name.replace('\\', '\\\\').replace('\n', '\\n').replace('\r', '\\r')
                    prefix = '\\' if escaped != name else ''
                    f.write(f"{prefix}{hashes[name]}  {escaped}\n")
            os.replace(temp, list_path)
        finally:
            temp.unlink(missing_ok=True)
    
    @staticmethod
    def _read(list_path: Path) -> Tuple[Dict[str, str], datetime, int]:
        recorded, invalid = {}, 0
        created = datetime.fromtimestamp(list_path.stat().st_mtime)
        with open(list_path, encoding='utf-8', errors='surrogateescape', newline='\n') as f:
            for line in f:
                line = line.rstrip('\r\n')
                if line.startswith('#') or not line:
                    try:
                        created = datetime.fromisoformat(line[len("# Created "):])
                    except ValueError:
                        pass
                    continue
                match = re.fullmatch(r'(\\?)([0-9a-fA-F]{64}) [ *](.+)', line, re.DOTALL)
                if not match:
                    invalid += 1
                    continue
                escaped, digest, name = match.groups()
                if escaped:
                    name = re.sub(r'\\([\\nr])', lambda m: {'n': '\n', 'r': '\r'}.get(m[1], '\\'), name)
                recorded[os.path.normpath(name)] = digest.lower()
        return recorded, created, invalid


class DirectoryOperations:
    """Directory manipulation operations"""
    
    @staticmethod
    def delete_empty_dirs(directory: Path):
        """Recursively delete empty directories below the given one"""
        deleted = 0
        
        for root, dirs, files in os.walk(directory, topdown=False):
            root_path = Path(root)
            
            if root_path == directory:
                continue
            
            try:
                if not any(root_path.iterdir()):
                    root_path.rmdir()
                    print(f"Deleted: {root_path}")
                    deleted += 1
            except Exception as e:
                print(f"Error deleting {root_path}: {e}")
        
        print(f"\nDeleted {deleted} empty directories")
    
    @staticmethod
    def flatten_directory(directory: Path):
        """Move all files from subdirectories to main directory"""
        if not UserInput.yes_no("This will move all files to the main directory. Continue?"):
            return
        
        moved = 0
        
        for root, dirs, files in os.walk(directory, topdown=False):
            root_path = Path(root)
            
            if root_path == directory:
                continue
            
            for filename in files:
                src = root_path / filename
                
                try:
                    PathUtils.move_into(src, directory)
                    print(f"Moved: {filename}")
                    moved += 1
                except Exception as e:
                    print(f"Error moving {src}: {e}")
        
        print(f"\nMoved {moved} files")
        
        # Clean up empty directories
        DirectoryOperations.delete_empty_dirs(directory)
    
    @staticmethod
    def compare_directories():
        """Compare two directories and generate report"""
        dir1 = PathUtils.get_directory("First directory: ")
        dir2 = PathUtils.get_directory("Second directory: ")
        
        print("\nScanning directories...")
        
        items1 = DirectoryOperations._scan_items(dir1)
        items2 = DirectoryOperations._scan_items(dir2)
        
        all_items = set(items1.keys()) | set(items2.keys())
        
        differences = []
        unique_to_dir1 = []
        unique_to_dir2 = []
        identical = []
        unreadable = []
        
        for item in sorted(all_items):
            if item in items1 and item in items2:
                try:
                    if DirectoryOperations._same(dir1, dir2, item, items1[item], items2[item]):
                        identical.append(item)
                    else:
                        differences.append(item)
                except OSError:
                    unreadable.append(item)
            elif item in items1:
                unique_to_dir1.append(item)
            else:
                unique_to_dir2.append(item)
        
        # Generate report
        log_dir = Config.LOG_DIR if Config.LOG_DIR.is_dir() else Path.home()
        log_path = log_dir / "comparison_log.txt"
        
        with open(log_path, 'w', encoding='utf-8', errors='surrogateescape') as f:
            f.write("=" * 70 + "\n")
            f.write("DIRECTORY COMPARISON REPORT\n")
            f.write("=" * 70 + "\n\n")
            f.write(f"Directory 1: {dir1}\n")
            f.write(f"Directory 2: {dir2}\n")
            f.write(f"\nGenerated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n")
            
            def write_section(title: str, items: List[str]):
                f.write("=" * 70 + "\n")
                f.write(f"{title}:\n")
                f.write("=" * 70 + "\n\n")
                
                if items:
                    prev_dir = None
                    for item in sorted(items):
                        curr_dir = str(Path(item).parent)
                        if prev_dir and curr_dir != prev_dir:
                            f.write("\n")
                        f.write(f"{item}\n")
                        prev_dir = curr_dir
                else:
                    f.write("(none)\n")
                f.write("\n")
            
            write_section("Differences between directories", differences)
            write_section("Items only in directory 1", unique_to_dir1)
            write_section("Items only in directory 2", unique_to_dir2)
            write_section("Identical items in both directories", identical)
            if unreadable:
                write_section("Items that could not be read", unreadable)
        
        print(f"\nComparison complete!")
        print(f"Log saved to: {log_path}")
    
    @staticmethod
    def _scan_items(directory: Path) -> Dict[str, object]:
        """Map relative paths to "DIR", a link target or a file size"""
        items = {}
        
        for root, dirs, files in os.walk(directory):
            for name in dirs + files:
                path = Path(root) / name
                rel_path = str(path.relative_to(directory))
                
                try:
                    if path.is_symlink():
                        items[rel_path] = f"LINK {os.readlink(path)}"
                    elif path.is_dir():
                        items[rel_path] = "DIR"
                    elif path.is_file():
                        items[rel_path] = path.stat().st_size
                    else:
                        items[rel_path] = "SPECIAL"
                except OSError:
                    items[rel_path] = "ERROR"
        
        return items
    
    @staticmethod
    def _same(dir1: Path, dir2: Path, item: str, kind1: object, kind2: object) -> bool:
        """Compare one item; contents are only hashed when both files have the same size"""
        if "ERROR" in (kind1, kind2):
            raise OSError(f"unreadable: {item}")
        if kind1 != kind2:
            return False
        if isinstance(kind1, str):
            return True
        return FileHash.calculate(dir1 / item, 'sha256') == FileHash.calculate(dir2 / item, 'sha256')


class FileNaming:
    """File renaming operations"""
    
    @staticmethod
    def delete_by_keyword(directory: Path, keyword: str, recursive: bool = False):
        """Delete files whose name contains the keyword, after listing them"""
        matches = [
            path for path in FileScanner.scan(directory, recursive=recursive, symlinks=True)
            if keyword and keyword.lower() in path.name.lower()
        ]
        
        if not matches:
            print("No matching files found")
            return
        
        print(f"\nFound {len(matches)} files:")
        for filepath in matches:
            print(f"  {filepath.relative_to(directory)}")
        
        if not UserInput.yes_no("\nDelete these files?"):
            print("Cancelled")
            return
        
        deleted = 0
        for filepath in matches:
            try:
                filepath.unlink()
                deleted += 1
            except Exception as e:
                print(f"Error deleting {filepath.name}: {e}")
        
        print(f"\nDeleted {deleted} files")
    
    @staticmethod
    def random_names(directory: Path, recursive: bool = False):
        """Rename files with random strings"""
        files = FileScanner.scan(directory, recursive=recursive)
        
        if not files:
            print("No files found")
            return
        
        length = 8
        renamed = 0
        
        for filepath in files:
            try:
                chars = string.ascii_letters + string.digits
                new_name = ''.join(random.choice(chars) for _ in range(length))
                new_path = filepath.parent / f"{new_name}{filepath.suffix}"
                new_path = PathUtils.ensure_unique(new_path)
                
                filepath.rename(new_path)
                print(f"{filepath.name} → {new_path.name}")
                renamed += 1
            except Exception as e:
                print(f"Error: {filepath.name}: {e}")
        
        print(f"\nRenamed {renamed} files")
    
    @staticmethod
    def capitalize_names(directory: Path, recursive: bool = False):
        """Capitalize first letter of file/directory names, leaving the rest as it is"""
        files = FileScanner.scan(directory, recursive=recursive)
        renamed = 0
        
        for filepath in files:
            try:
                new_name = filepath.name[:1].upper() + filepath.name[1:]
                if new_name != filepath.name:
                    new_path = PathUtils.rename(filepath, new_name)
                    print(f"{filepath.name} → {new_path.name}")
                    renamed += 1
            except Exception as e:
                print(f"Error: {filepath.name}: {e}")
        
        # Handle directories if recursive
        if recursive:
            for root, dirs, _ in os.walk(directory, topdown=False):
                for dirname in dirs:
                    dir_path = Path(root) / dirname
                    new_name = dirname[:1].upper() + dirname[1:]
                    if new_name != dirname:
                        try:
                            new_path = PathUtils.rename(dir_path, new_name)
                            print(f"{dirname}/ → {new_path.name}/")
                            renamed += 1
                        except Exception as e:
                            print(f"Error: {dirname}: {e}")
        
        print(f"\nRenamed {renamed} items")
    
    @staticmethod
    def remove_keywords(directory: Path, recursive: bool = False):
        """Remove specified keywords from filenames"""
        print("\nEnter keywords to remove (one per line, empty line to finish):")
        keywords = []
        while True:
            keyword = input("  Keyword: ").strip()
            if not keyword:
                break
            keywords.append(keyword)
        
        if not keywords:
            print("No keywords provided")
            return
        
        files = FileScanner.scan(directory, recursive=recursive)
        renamed = 0
        
        for filepath in files:
            try:
                new_name = filepath.name
                modified = False
                
                for keyword in keywords:
                    if keyword in new_name:
                        new_name = new_name.replace(keyword, '')
                        modified = True
                
                if modified:
                    # Clean up multiple spaces
                    new_name = re.sub(r'\s+', ' ', new_name).strip()
                    new_path = PathUtils.rename(filepath, new_name)
                    print(f"{filepath.name} → {new_path.name}")
                    renamed += 1
            except Exception as e:
                print(f"Error: {filepath.name}: {e}")
        
        print(f"\nRenamed {renamed} files")
    
    # " (1080p_30fps_H264-128kbit_AAC)", " (152kbit_Opus)", " (720p_aac)", " [1080]", "[720p]"
    MEDIA_DETAIL = re.compile(
        r'\s*(?:'
        r'\((?:\d{3,4}p_\d+fps_[\w. ]+-)?\d+kbit_\w+\)'
        r'|\(\d{3,4}p_aac\)'
        r'|\[(?:144|240|360|480|720|1080|1440|2160)p?\]'
        r')',
        re.IGNORECASE
    )
    
    @staticmethod
    def rename_detailed_files(directory: Path, recursive: bool = False):
        """Remove trailing spaces and download quality details from media filenames"""
        media_exts = {'.mp4', '.m4a', '.ogg', '.webm', '.avi', '.mkv', '.wmv', '.mp3', '.opus'}
        files = FileScanner.scan(directory, media_exts, recursive)
        
        if not files:
            print("No media files found")
            return
        
        renamed = 0
        
        for filepath in files:
            try:
                stem = FileNaming.MEDIA_DETAIL.sub('', filepath.stem).rstrip()
                
                if stem and stem != filepath.stem:
                    new_path = PathUtils.rename(filepath, stem + filepath.suffix)
                    print(f"{filepath.name} → {new_path.name}")
                    renamed += 1
            except Exception as e:
                print(f"Error: {filepath.name}: {e}")
        
        print(f"\nRenamed {renamed} files")


class FolderNaming:
    """Folder renaming operations"""

    @staticmethod
    def bulk_rename_by_keyword(directory: Path):
        """Find folders matching a keyword and rename them in bulk"""
        keyword = input("Keyword to search for: ").strip()

        if not keyword:
            print("Error: Keyword cannot be empty")
            return

        matches = [
            item for item in directory.iterdir()
            if item.is_dir() and keyword in item.name
        ]

        if not matches:
            print(f"\nNo folders containing '{keyword}' found in '{directory}'")
            return

        print(f"\nFound {len(matches)} folder(s) containing '{keyword}':")
        for folder in sorted(matches):
            print(f"  {folder.name}")

        replacement = input(f"\nReplace '{keyword}' with: ").strip()

        print("\nProposed renames:")
        rename_pairs = []
        for folder in sorted(matches):
            new_name = folder.name.replace(keyword, replacement)
            print(f"  '{folder.name}'  →  '{new_name}'")
            rename_pairs.append((folder, new_name))

        if not UserInput.yes_no("\nProceed with renaming?"):
            print("Aborted. No folders were renamed.")
            return

        success, failed = 0, 0
        for old_path, new_name in rename_pairs:
            new_path = old_path.parent / new_name
            try:
                if new_path.exists():
                    print(f"  Skipped: '{new_name}' already exists")
                    failed += 1
                else:
                    old_path.rename(new_path)
                    print(f"  Renamed: '{old_path.name}'  →  '{new_name}'")
                    success += 1
            except Exception as e:
                print(f"  Error renaming '{old_path.name}': {e}")
                failed += 1

        print(f"\nDone. {success} renamed, {failed} skipped/failed.")


class FileOrganization:
    """File organization operations"""
    
    @staticmethod
    def by_extension(directory: Path):
        """Organize files into folders by extension"""
        files = FileScanner.scan(directory)
        
        if not files:
            print("No files found")
            return
        
        moved = 0
        
        for filepath in files:
            ext = filepath.suffix.lower().lstrip('.')
            
            if not ext:
                ext = "no_extension"
            
            try:
                PathUtils.move_into(filepath, directory / ext)
                moved += 1
            except Exception as e:
                print(f"Error moving {filepath.name}: {e}")
        
        print(f"Moved {moved} files")
    
    @staticmethod
    def by_type(directory: Path, recursive: bool = False):
        """Organize files into Image/Video/Audio/Document/Archive folders"""
        type_mapping = {
            'Images': Config.IMAGE_EXTS,
            'Videos': Config.VIDEO_EXTS,
            'Audio': Config.AUDIO_EXTS,
            'Documents': Config.DOCUMENT_EXTS,
            'Archives': Config.ARCHIVE_EXTS
        }
        
        files = FileScanner.scan(directory, recursive=recursive)
        counts = defaultdict(int)
        
        for filepath in files:
            ext = filepath.suffix.lower()
            
            # Find matching category
            category = None
            for cat, exts in type_mapping.items():
                if ext in exts:
                    category = cat
                    break
            
            if not category:
                continue
            
            # Skip if already in category folder
            if filepath.parent.name == category:
                continue
            
            try:
                PathUtils.move_into(filepath, directory / category)
                counts[category] += 1
            except Exception as e:
                print(f"Error moving {filepath.name}: {e}")
        
        print("\nOrganization complete:")
        for category, count in counts.items():
            if count > 0:
                print(f"  {category}: {count} files")
    
    @staticmethod
    def by_title(directory: Path):
        """Group files by title (filename before year/details)"""
        files = FileScanner.scan(directory, Config.MEDIA_EXTS)
        
        if not files:
            print("No media files found")
            return
        
        # Extract titles and group files
        title_map = defaultdict(list)
        
        for filepath in files:
            # Extract title (everything before year in parentheses or first dash)
            name = filepath.stem
            
            # Try to find year pattern
            match = re.match(r'^(.*?)\s*\(', name)
            if match:
                title = match.group(1).strip()
            else:
                # Fallback to first part before dash
                title = name.split('-')[0].strip()
            
            # Clean title
            title = PathUtils.sanitize_filename(title)
            
            if title:
                title_map[title].append(filepath)
        
        # Organize files
        misc_dir = directory / "Misc"
        moved = 0
        created = 0
        misc = 0
        
        for title, files_list in title_map.items():
            # Titles with a single file go to Misc
            grouped = len(files_list) > 1
            target_dir = directory / title if grouped else misc_dir
            created += grouped and not target_dir.exists()
            
            for filepath in files_list:
                try:
                    PathUtils.move_into(filepath, target_dir)
                    if grouped:
                        moved += 1
                    else:
                        misc += 1
                except Exception as e:
                    print(f"Error moving {filepath.name}: {e}")
        
        print(f"Created {created} title folders")
        print(f"Moved {moved} grouped files")
        print(f"Moved {misc} single files to Misc")


class ImageOperations:
    """Image-specific operations"""
    
    @staticmethod
    def organize_by_year(directory: Path, recursive: bool = False):
        """Organize all files by date into Year/Month/Category folders.

        Date source priority:
          1. Embedded metadata (EXIF for images, ID3/Vorbis for audio, exiftool for any type)
          2. File modification time (fallback)
        """
        if not IMAGING_AVAILABLE:
            print("Warning: PIL not available, EXIF dates unavailable for images")
        if not MUTAGEN_AVAILABLE:
            print("Warning: mutagen not available, tag dates unavailable for audio")

        files = FileScanner.scan(directory, recursive=recursive)

        if not files:
            print("No files found")
            return

        moved = 0

        for filepath in files:
            try:
                date = ImageOperations._get_file_date(filepath)

                year = date.strftime("%Y")
                month = date.strftime("%B")

                # Determine category from extension
                ext = filepath.suffix.lower()
                if ext in Config.IMAGE_EXTS:
                    category = "Images"
                elif ext in Config.VIDEO_EXTS:
                    category = "Videos"
                elif ext in Config.AUDIO_EXTS:
                    category = "Audio"
                elif ext in Config.DOCUMENT_EXTS:
                    category = "Documents"
                elif ext in Config.ARCHIVE_EXTS:
                    category = "Archives"
                else:
                    category = "Other"

                target_dir = directory / year / month / category
                if filepath.parent == target_dir:
                    continue

                PathUtils.move_into(filepath, target_dir)
                print(f"{filepath.name} → {year}/{month}/{category}/")
                moved += 1

            except Exception as e:
                print(f"Error processing {filepath.name}: {e}")

        print(f"\nMoved {moved} files")
    
    @staticmethod
    def _get_file_date(filepath: Path) -> datetime:
        """Extract date from file metadata, with fallback to modification time.

        Extraction order:
          1. EXIF (images, via PIL/piexif)
          2. Audio tags (via mutagen: ID3 TDRC/TYER, Vorbis DATE, MP4 ©day)
          3. exiftool (any file type, if installed)
          4. File modification time
        """
        ext = filepath.suffix.lower()

        # 1. EXIF for images
        if IMAGING_AVAILABLE and ext in Config.IMAGE_EXTS:
            try:
                with Image.open(filepath) as img:
                    exif_raw = img.info.get('exif')
                if exif_raw:
                    exif_data = piexif.load(exif_raw)

                    # Try DateTimeOriginal first, then DateTime
                    if piexif.ExifIFD.DateTimeOriginal in exif_data.get('Exif', {}):
                        date_str = exif_data['Exif'][piexif.ExifIFD.DateTimeOriginal].decode('utf-8')
                        return datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")

                    if piexif.ImageIFD.DateTime in exif_data.get('0th', {}):
                        date_str = exif_data['0th'][piexif.ImageIFD.DateTime].decode('utf-8')
                        return datetime.strptime(date_str, "%Y:%m:%d %H:%M:%S")
            except Exception:
                pass

        # 2. Audio tags via mutagen
        if MUTAGEN_AVAILABLE and ext in Config.AUDIO_EXTS:
            try:
                audio = mutagen.File(filepath)
                if audio is not None:
                    # ID3 (MP3): TDRC (recording date, preferred) or TYER (year)
                    # Vorbis/FLAC: DATE
                    # MP4/AAC: ©day
                    for tag in ('TDRC', 'TYER', 'DATE', 'date', '©day'):
                        if tag in audio:
                            val = audio[tag]
                            # Vorbis and MP4 tags are lists
                            val = str(val[0]) if isinstance(val, list) and val else str(val)
                            # Full ISO date (YYYY-MM-DD) or bare year
                            try:
                                return datetime.strptime(val[:10], "%Y-%m-%d")
                            except ValueError:
                                pass
                            match = re.search(r'(\d{4})', val)
                            if match:
                                return datetime(int(match.group(1)), 1, 1)
            except Exception:
                pass

        # 3. exiftool fallback — handles PDFs, Office docs, and many other formats
        try:
            result = subprocess.run(
                [
                    'exiftool',
                    '-DateTimeOriginal', '-CreateDate', '-ModifyDate',
                    '-s3',   # bare values, one per line
                    str(filepath),
                ],
                capture_output=True, text=True, errors='replace', timeout=15
            )
            if result.returncode == 0 and result.stdout.strip():
                # Use the first non-empty date returned
                for line in result.stdout.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        return datetime.strptime(line[:19], "%Y:%m:%d %H:%M:%S")
                    except ValueError:
                        pass
        except (OSError, subprocess.SubprocessError):
            pass

        # 4. File modification time
        return datetime.fromtimestamp(filepath.stat().st_mtime)


class DateFinder:
    """Find files by creation/modification date"""
    
    @staticmethod
    def _birth_times(files: List[Path]) -> Dict[Path, float]:
        """Creation times; empty where the platform or filesystem does not record them"""
        births = {}
        if files and hasattr(files[0].stat(), 'st_birthtime'):
            for path in files:
                births[path] = path.stat().st_birthtime
            return births
        
        # GNU stat reads the birth time that Python's os.stat leaves out on Linux
        for start in range(0, len(files), 500):
            batch = files[start:start + 500]
            try:
                result = subprocess.run(['stat', '-c', '%W', '--', *map(str, batch)],
                                        capture_output=True, text=True)
            except OSError:
                break
            values = result.stdout.split()
            if len(values) == len(batch):
                births.update((path, int(v)) for path, v in zip(batch, values) if v.isdigit() and int(v) > 0)
        return births
    
    @staticmethod
    def find_by_date(directory: Path):
        """Find files created in a specific month/year"""
        # Get month and year
        month = input("Enter month (MM): ").strip()
        year = input("Enter year (YYYY): ").strip()
        
        # Validate input
        if not (re.match(r'^(0[1-9]|1[0-2])$', month) and re.match(r'^\d{4}$', year)):
            print("Invalid month/year format")
            return
        
        # Create date range
        start_date = datetime.strptime(f"{year}-{month}-01", "%Y-%m-%d")
        
        # Calculate end date (first day of next month)
        if month == '12':
            end_date = datetime.strptime(f"{int(year)+1}-01-01", "%Y-%m-%d")
        else:
            next_month = f"{int(month)+1:02d}"
            end_date = datetime.strptime(f"{year}-{next_month}-01", "%Y-%m-%d")
        
        print(f"\nSearching for files created between {start_date.date()} and {end_date.date()}...")
        
        found = []
        files = FileScanner.scan(directory, recursive=True)
        births = DateFinder._birth_times(files)
        
        for filepath in files:
            try:
                if filepath in births:
                    label, stamp = "created", births[filepath]
                else:
                    label, stamp = "modified", filepath.stat().st_mtime
                
                date = datetime.fromtimestamp(stamp)
                if start_date <= date < end_date:
                    found.append((filepath, label, date))
            except (OSError, ValueError, OverflowError) as e:
                print(f"Error: {filepath}: {e}")
        
        if found:
            print(f"\nFound {len(found)} files:\n")
            for filepath, label, date in found:
                print(f"{filepath} ({label}: {date.strftime('%Y-%m-%d')})")
        else:
            print("\nNo files found in that date range")


# ============================================================================
# MENU SYSTEM
# ============================================================================

def show_menu(commands: List[str], selected: int):
    """Display menu with highlighted selection"""
    clear()
    print("\033[1m  Archivist Tools\033[0m")
    print("  ---------------\n")
    
    # Leave out the blank lines when the menu would not fit the terminal
    end = "\n\n" if shutil.get_terminal_size().lines > 2 * len(commands) + 3 else "\n"
    for i, cmd in enumerate(commands):
        print(f"\033[1m➤ {cmd}\033[0m" if i == selected else f"  {cmd}", end=end)


def run_command(cmd: str):
    """Execute the selected command"""
    clear()
    
    try:
        if cmd == "Change File Hashes":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            HashOperations.change_hashes(directory, recursive)
        
        elif cmd == "Compare Folders":
            DirectoryOperations.compare_directories()
        
        elif cmd == "Create Checksum List":
            ChecksumOperations.create(PathUtils.get_directory())
        
        elif cmd == "Verify Checksum List":
            ChecksumOperations.verify(PathUtils.get_valid_path("Directory or checksum file: "))
        
        elif cmd == "Delete Duplicate Files":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            HashOperations.remove_duplicates(directory, recursive)
        
        elif cmd == "Delete Empty Folders":
            directory = PathUtils.get_directory()
            DirectoryOperations.delete_empty_dirs(directory)
        
        elif cmd == "Delete Files by Keyword":
            directory = PathUtils.get_directory()
            keyword = input("Enter keyword to delete files containing it: ").strip()
            if not keyword:
                print("Error: Keyword cannot be empty")
            else:
                recursive = UserInput.yes_no("Apply recursively?")
                FileNaming.delete_by_keyword(directory, keyword, recursive)
        
        elif cmd == "Empty Directory Contents":
            directory = PathUtils.get_directory()
            DirectoryOperations.flatten_directory(directory)
        
        elif cmd == "Find Files by Date":
            directory = PathUtils.get_directory("Directory to search: ")
            DateFinder.find_by_date(directory)
        
        elif cmd == "Randomize Filenames":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            FileNaming.random_names(directory, recursive)
        
        elif cmd == "Capitalize Filenames":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            FileNaming.capitalize_names(directory, recursive)
        
        elif cmd == "Clean Media Filenames":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            FileNaming.rename_detailed_files(directory, recursive)
        
        elif cmd == "Rename Folders by Keyword":
            directory = PathUtils.get_directory()
            FolderNaming.bulk_rename_by_keyword(directory)
        
        elif cmd == "Sort by Extension":
            directory = PathUtils.get_directory()
            FileOrganization.by_extension(directory)
        
        elif cmd == "Sort by Category":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            FileOrganization.by_type(directory, recursive)
        
        elif cmd == "Sort by Title":
            directory = PathUtils.get_directory()
            FileOrganization.by_title(directory)
        
        elif cmd == "Sort by Year":
            directory = PathUtils.get_directory()
            recursive = UserInput.yes_no("Apply recursively?")
            ImageOperations.organize_by_year(directory, recursive)
        
        elif cmd == "Quit":
            clear()
            print("\n\033[1mExiting Archivist Tools\033[0m\n")
            sys.exit(0)
        
    except KeyboardInterrupt:
        print("\n\nOperation cancelled")
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
    
    input("\nPress Enter to return to menu...")


def main():
    """Main program loop"""
    if not sys.stdin.isatty():
        sys.exit("Error: Archivist Tools needs an interactive terminal")

    commands = [
        "Capitalize Filenames",
        "Change File Hashes",
        "Clean Media Filenames",
        "Compare Folders",
        "Create Checksum List",
        "Delete Duplicate Files",
        "Delete Empty Folders",
        "Delete Files by Keyword",
        "Find Files by Date",
        "Empty Directory Contents",
        "Randomize Filenames",
        "Rename Folders by Keyword",
        "Sort by Category",
        "Sort by Extension",
        "Sort by Title",
        "Sort by Year",
        "Verify Checksum List",
        "Quit"
    ]
    
    selected = 0
    
    while True:
        show_menu(commands, selected)
        
        key = get_key()
        
        if key == 'UP':
            selected = (selected - 1) % len(commands)
        elif key == 'DOWN':
            selected = (selected + 1) % len(commands)
        elif key == 'ENTER':
            run_command(commands[selected])
        elif key == 'CTRL_C':
            clear()
            print("\n\033[1mExiting Archivist Tools\033[0m\n")
            break


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        clear()
        print("\n\033[1mExiting Archivist Tools\033[0m\n")
