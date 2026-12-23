import os
import re
import json
import time
import queue
import inspect
import shutil
import zipfile
import threading
import subprocess
import urllib.request
import urllib.error
import urllib.parse
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

import chardet
import soundfile as sf
import tkinter as tk
from tkinter import filedialog, messagebox

try:
    import yaml
except ImportError:
    yaml = None

try:
    import customtkinter as ctk
except ImportError:
    raise SystemExit("Please install CustomTkinter: pip install customtkinter")

try:
    import resampy
    import numpy as np
except ImportError:
    raise SystemExit("Please install dependencies: pip install soundfile resampy numpy chardet customtkinter pyyaml")


# Config
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
DEFAULT_TRANSLATIONS_GITHUB_URL = "https://github.com/Cadlaxa/Batch-OpenUTAU-Plugins/tree/main/[py%20script]%20Wav2Flac%20Converter/translations"


def _find_translations_dir() -> str:
    """Support either 'translations' or 'translation' folder next to the script."""
    for name in ("translations", "translation"):
        candidate = os.path.join(BASE_DIR, name)
        if os.path.isdir(candidate):
            return candidate
    return os.path.join(BASE_DIR, "translations")


# Check backend capabilities
SUPPORTS_SF_COMPRESSION = "compression_level" in inspect.signature(sf.write).parameters
HAS_FFMPEG = shutil.which("ffmpeg") is not None
CPU_MAX_THREADS = max(1, os.cpu_count() or 1)
CPU_DEFAULT_THREADS = max(1, CPU_MAX_THREADS // 2)

# Theme palette (Dark + warm orange accent)
COLORS = {
    "bg": "#111318",
    "panel": "#181B22",
    "card": "#1F232C",
    "card_border": "#2C3240",
    "terminal_bg": "#0D0F13",
    "accent": "#F07C3A",
    "accent_hover": "#D96624",
    "accent_muted": "#3A261B",
    "danger": "#D94A4A",
    "danger_hover": "#B83838",
    "neutral_btn": "#282D38",
    "neutral_hover": "#343B49",
    "text": "#ECEFF4",
    "text_muted": "#9AA3B2",
    "ok": "#5FD38D",
    "warn": "#F5B841",
    "error": "#F26B6B",
    "info": "#69B4FF",
    "head": "#F07C3A",
    "dim": "#6B7382",
    "tooltip_bg": "#232732",
    "tooltip_border": "#3E4657",
}


# Built-in English fallback so the app works even if translations/en.yaml is missing
FALLBACK_EN = {
    "meta": {
        "language_name": "English",
    },
    "app": {
        "title": "WAV → FLAC Converter  •  Voicebank Tool",
        "heading": "WAV → FLAC",
        "subtitle": "Batch 44.1 kHz / 16-bit  •  oto.ini & feature safe",
        "settings_btn": "⚙ Settings",
    },
    "sections": {
        "folder": "VOICEBANK FOLDER",
        "performance": "ENCODING & PERFORMANCE",
        "options": "OPTIONS",
        "terminal": "TERMINAL",
    },
    "controls": {
        "folder_placeholder": "Select a voicebank folder...",
        "browse": "Browse",
        "comp_level": "FLAC Compression Level",
        "level_label": "Level {level}{note}",
        "level_fastest": " (Fastest)",
        "level_smallest": " (Smallest)",
        "worker_threads": "Worker Threads",
        "threads_label": "{count} / {max} threads",
        "threads_half": "Half ({count})",
        "threads_max": "Max ({count})",
        "backup_zip": "Backup voicebank as .zip copy",
        "mono": "Downmix stereo to mono",
        "recompress": "Re-compress existing FLACs",
        "overwrite": "Overwrite existing FLAC / features",
        "delete_wav": "Delete original WAVs after convert",
        "start": "Start Conversion",
        "backup_only": "Backup Only (.zip)",
        "cancel": "Cancel",
        "autoscroll": "Auto-scroll",
        "copy": "Copy",
        "clear": "Clear",
    },
    "status": {
        "ready": "Ready",
        "copied": "Copied!",
        "running": "Running",
        "working": "Working...",
        "backing_up": "Backing up...",
        "converting": "Converting ({threads} threads)...",
        "renaming": "Renaming features...",
        "updating_oto": "Updating oto.ini...",
        "stopping": "Stopping...",
        "cancelled": "Cancelled",
        "done": "Done",
        "idle_progress": "Idle  •  Select a voicebank folder to begin",
        "label_backing_up": "Backing up",
        "label_converting": "Converting",
        "progress_text": "{label}: {current} / {total}{extra} • {time}",
        "progress_saved": " • Saved {mb:.2f} MB",
    },
    "tooltips": {
        "settings_btn": "Open preferences to change language, update from GitHub, or toggle tooltips.",
        "folder_entry": "Path to the UTAU / OpenUtau voicebank folder to process.",
        "browse": "Choose the voicebank folder from your computer.",
        "comp_slider": "FLAC lossless compression from 0 (fastest) to 8 (smallest file size).",
        "thread_slider": "Number of parallel worker threads used for conversion (default is half your CPU threads).",
        "thread_1": "Use a single worker thread (lowest CPU usage).",
        "thread_half": "Reset worker threads to half of your CPU's logical threads.",
        "thread_max": "Use all logical CPU threads for maximum speed.",
        "backup_zip": "Creates a .zip backup copy beside the voicebank folder before modifying any files.",
        "mono": "Averages stereo channels into mono to roughly halve file size.",
        "recompress": "Re-encodes existing .flac files in place and keeps them only if smaller (or if Overwrite is on).",
        "overwrite": "Overwrite existing .flac files, renamed feature files, and keep re-compressed FLACs even if larger.",
        "delete_wav": "Removes original .wav files after successful conversion to .flac.",
        "start": "Start backup (if enabled), audio conversion, feature renaming, and oto.ini updates.",
        "backup_only": "Create a .zip backup copy of the selected voicebank without converting any audio.",
        "cancel": "Request cancellation after currently active files finish processing.",
        "autoscroll": "Automatically scroll the terminal to the latest log line.",
        "copy": "Copy all terminal output to the clipboard.",
        "clear": "Clear all lines from the terminal view.",
    },
    "settings": {
        "title": "Settings",
        "heading": "Settings",
        "language": "Language",
        "language_hint": "Loaded from: {path}",
        "show_tooltips": "Show hover tooltips",
        "reload": "Reload Local",
        "close": "Close",
        "yaml_missing": "Install PyYAML ('pip install pyyaml') to load .yaml translation files.",
        "github_section": "GitHub Translation Auto-Update",
        "github_placeholder": "https://github.com/OWNER/REPO/tree/main/translations",
        "github_auto": "Auto-update translations on startup",
        "github_update_btn": "Update from GitHub",
        "github_updating": "Updating...",
        "github_empty_url": "Enter a GitHub folder URL first.",
        "github_result": "Added: {added} • Updated: {updated} • Unchanged: {unchanged}",
    },
    "dialogs": {
        "select_folder_title": "Select Voicebank Folder",
        "invalid_folder_title": "Invalid Folder",
        "invalid_folder_msg": "Please select a valid voicebank folder first.",
        "backup_complete_title": "Backup Complete",
        "backup_complete_msg": "Saved backup copy:\n{path}\n({mb:.2f} MB)",
        "backup_stopped_title": "Backup Stopped",
        "backup_stopped_msg": "Backup was cancelled or failed.",
        "cancelled_title": "Cancelled",
        "cancelled_backup_msg": "Cancelled during backup.",
        "cancelled_convert_msg": "Batch conversion was cancelled.",
        "backup_failed_title": "Backup Failed",
        "backup_failed_msg": "Backup failed; conversion aborted.",
        "no_files_title": "No Files",
        "no_files_msg": "No WAV/FLAC files or related files found.",
        "done_title": "Done",
        "done_msg": (
            "Elapsed: {time}\n"
            "Audio files processed: {total}\n"
            "Converted: {converted}\n"
            "Re-compressed: {recompressed}\n"
            "Skipped: {skipped}\n"
            "Errors: {errors}\n"
            "Space saved: {mb:.2f} MB\n"
            "Renamed feature files: {renamed}\n"
            "Updated oto.ini files: {inis}"
        ),
        "done_backup_suffix": "\n\nBackup ZIP:\n{path}",
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursively merge override dictionary onto base dictionary."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _deep_merge(result[key], value)
        else:
            result[key] = value
    return result


# ------------------------------------------------------------------
# GitHub Translation Sync Helpers
# ------------------------------------------------------------------
def _parse_github_url(url: str):
    url = url.strip().rstrip("/")
    if not url:
        return None

    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.lower()
    path_parts = [p for p in parsed.path.split("/") if p]

    if host == "raw.githubusercontent.com" and len(path_parts) >= 4:
        return ("file", url)

    if host == "api.github.com" and len(path_parts) >= 4 and path_parts[0] == "repos" and path_parts[3] == "contents":
        return ("dir", url)

    if host in ("github.com", "www.github.com") and len(path_parts) >= 2:
        owner, repo = path_parts[0], path_parts[1]
        if repo.endswith(".git"):
            repo = repo[:-4]
        if len(path_parts) >= 4 and path_parts[2] == "tree":
            branch = urllib.parse.unquote(path_parts[3])
            subpath = "/".join(urllib.parse.quote(urllib.parse.unquote(p), safe="") for p in path_parts[4:])
            api = f"https://api.github.com/repos/{owner}/{repo}/contents/{subpath}" if subpath else f"https://api.github.com/repos/{owner}/{repo}/contents"
            api = f"{api}?ref={urllib.parse.quote(branch, safe='')}"
            return ("dir", api)
        if len(path_parts) >= 4 and path_parts[2] == "blob":
            branch = urllib.parse.quote(urllib.parse.unquote(path_parts[3]), safe="")
            subpath = "/".join(urllib.parse.quote(urllib.parse.unquote(p), safe="") for p in path_parts[4:])
            raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{subpath}"
            return ("file", raw)
        # Repo root: try translations/ folder
        api = f"https://api.github.com/repos/{owner}/{repo}/contents/translations"
        return ("dir", api)

    return None


def _http_get_bytes(url: str, timeout: int = 12) -> bytes:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "wav2flac-translation-updater/1.0",
            "Accept": "application/vnd.github.v3+json",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def sync_translations_from_github(github_url: str, target_dir: str, timeout: int = 12) -> dict:
    """Download/update YAML translation files from a GitHub folder or file URL.

    Returns dict with keys: ok, added, updated, unchanged, errors, message
    """
    summary = {"ok": False, "added": 0, "updated": 0, "unchanged": 0, "errors": 0, "message": ""}

    parsed = _parse_github_url(github_url)
    if parsed is None:
        summary["message"] = "Invalid GitHub URL. Use a repo or /tree/branch/translations folder link."
        return summary

    mode, api_url = parsed
    os.makedirs(target_dir, exist_ok=True)

    file_entries = []
    if mode == "file":
        filename = os.path.basename(urllib.parse.urlparse(api_url).path)
        if not filename.lower().endswith((".yaml", ".yml")):
            summary["message"] = "Direct file URL must point to a .yaml or .yml file."
            return summary
        file_entries.append((filename, api_url))
    else:
        try:
            payload = json.loads(_http_get_bytes(api_url, timeout=timeout).decode("utf-8"))
        except urllib.error.HTTPError as e:
            # Fallback to singular 'translation' if repo root URL had no 'translations' folder
            if e.code == 404 and api_url.endswith("/contents/translations"):
                try:
                    alt_url = api_url[:-1]  # strip trailing 's'
                    payload = json.loads(_http_get_bytes(alt_url, timeout=timeout).decode("utf-8"))
                except Exception as inner_e:
                    summary["message"] = f"GitHub API error ({e.code}): {inner_e}"
                    return summary
            else:
                summary["message"] = f"GitHub API error ({e.code}): {e.reason}"
                return summary
        except Exception as e:
            summary["message"] = f"Network error: {e}"
            return summary

        if not isinstance(payload, list):
            summary["message"] = "GitHub URL did not return a folder listing."
            return summary

        for item in payload:
            if not isinstance(item, dict) or item.get("type") != "file":
                continue
            name = item.get("name", "")
            dl_url = item.get("download_url")
            if dl_url and name.lower().endswith((".yaml", ".yml")):
                file_entries.append((name, dl_url))

    if not file_entries:
        summary["message"] = "No .yaml/.yml files found at that GitHub link."
        return summary

    for name, dl_url in file_entries:
        try:
            raw_bytes = _http_get_bytes(dl_url, timeout=timeout)
            text = raw_bytes.decode("utf-8")

            # Validate YAML before replacing local files
            if yaml is not None:
                parsed_yaml = yaml.safe_load(text)
                if not isinstance(parsed_yaml, dict):
                    raise ValueError("YAML root is not a mapping")

            dest_path = os.path.join(target_dir, name)
            if os.path.isfile(dest_path):
                with open(dest_path, "rb") as existing:
                    if existing.read() == raw_bytes:
                        summary["unchanged"] += 1
                        continue
                with open(dest_path, "wb") as out:
                    out.write(raw_bytes)
                summary["updated"] += 1
            else:
                with open(dest_path, "wb") as out:
                    out.write(raw_bytes)
                summary["added"] += 1
        except Exception:
            summary["errors"] += 1

    summary["ok"] = (summary["added"] + summary["updated"] + summary["unchanged"]) > 0
    return summary


# ------------------------------------------------------------------
# Translations & Config
# ------------------------------------------------------------------
class TranslationManager:
    """Loads YAML translation files from a 'translations' (or 'translation') folder next to the script."""

    def __init__(self, initial_lang: str = "en"):
        self.translations_dir = _find_translations_dir()
        self.languages = {}  # code -> display name
        self.current_lang = initial_lang
        self.data = dict(FALLBACK_EN)
        self.scan_languages()
        self.load(initial_lang)

    def scan_languages(self):
        self.translations_dir = _find_translations_dir()
        self.languages = {"en": "English"}
        if yaml is None or not os.path.isdir(self.translations_dir):
            return

        for entry in sorted(os.listdir(self.translations_dir)):
            if not entry.lower().endswith((".yaml", ".yml")):
                continue
            code = os.path.splitext(entry)[0]
            full_path = os.path.join(self.translations_dir, entry)
            display_name = code.upper()
            try:
                with open(full_path, "r", encoding="utf-8") as f:
                    parsed = yaml.safe_load(f) or {}
                if isinstance(parsed, dict):
                    meta_name = parsed.get("meta", {}).get("language_name")
                    if isinstance(meta_name, str) and meta_name.strip():
                        display_name = meta_name.strip()
            except Exception:
                pass
            self.languages[code] = display_name

    def load(self, lang_code: str) -> bool:
        self.scan_languages()
        merged = dict(FALLBACK_EN)

        en_data = self._read_yaml("en")
        if en_data:
            merged = _deep_merge(merged, en_data)

        if lang_code != "en":
            target_data = self._read_yaml(lang_code)
            if target_data:
                merged = _deep_merge(merged, target_data)
                self.current_lang = lang_code
            else:
                self.current_lang = "en"
                self.data = merged
                return False
        else:
            self.current_lang = "en"

        self.data = merged
        return True

    def _read_yaml(self, code: str):
        if yaml is None or not os.path.isdir(self.translations_dir):
            return None
        for ext in (".yaml", ".yml"):
            path = os.path.join(self.translations_dir, f"{code}{ext}")
            if os.path.isfile(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        parsed = yaml.safe_load(f)
                    if isinstance(parsed, dict):
                        return parsed
                except Exception:
                    return None
        return None

    def t(self, key_path: str, **kwargs) -> str:
        node = self.data
        for part in key_path.split("."):
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                node = None
                break

        if not isinstance(node, str):
            node = FALLBACK_EN
            for part in key_path.split("."):
                if isinstance(node, dict) and part in node:
                    node = node[part]
                else:
                    return key_path
            if not isinstance(node, str):
                return key_path

        if kwargs:
            try:
                return node.format(**kwargs)
            except (KeyError, ValueError):
                return node
        return node


def load_config() -> dict:
    defaults = {
        "language": "en",
        "show_tooltips": True,
        "translations_github_url": DEFAULT_TRANSLATIONS_GITHUB_URL,
        "auto_update_translations": bool(DEFAULT_TRANSLATIONS_GITHUB_URL),
    }
    if os.path.isfile(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                defaults.update(data)
        except Exception:
            pass
    return defaults


def save_config(cfg: dict):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2, ensure_ascii=False)
    except Exception:
        pass


class CTkTooltip:
    """Modern dark hover tooltip with delay, edge clamping, and dynamic text callback."""

    def __init__(self, widget, text_fn, enabled_fn, delay_ms: int = 420):
        self.widget = widget
        self.text_fn = text_fn
        self.enabled_fn = enabled_fn
        self.delay_ms = delay_ms
        self._after_id = None
        self._tip_window = None

        widget.bind("<Enter>", self._schedule, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _schedule(self, _event=None):
        self._cancel()
        if not self.enabled_fn():
            return
        self._after_id = self.widget.after(self.delay_ms, self._show)

    def _cancel(self):
        if self._after_id is not None:
            try:
                self.widget.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None

    def _show(self):
        if self._tip_window is not None or not self.enabled_fn():
            return
        text = self.text_fn()
        if not text:
            return

        tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.attributes("-topmost", True)
        tw.configure(bg=COLORS["tooltip_border"])

        inner = tk.Label(
            tw,
            text=text,
            justify="left",
            wraplength=260,
            bg=COLORS["tooltip_bg"],
            fg=COLORS["text"],
            font=("Segoe UI", 9) if os.name == "nt" else ("Helvetica", 11),
            padx=10,
            pady=6,
        )
        inner.pack(padx=1, pady=1)

        tw.update_idletasks()
        tip_w = tw.winfo_reqwidth()
        tip_h = tw.winfo_reqheight()
        screen_w = self.widget.winfo_screenwidth()
        screen_h = self.widget.winfo_screenheight()

        x = self.widget.winfo_rootx() + 12
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6

        if x + tip_w > screen_w - 8:
            x = screen_w - tip_w - 8
        if y + tip_h > screen_h - 8:
            y = self.widget.winfo_rooty() - tip_h - 6

        tw.wm_geometry(f"+{max(4, x)}+{max(4, y)}")
        self._tip_window = tw

    def _hide(self, _event=None):
        self._cancel()
        if self._tip_window is not None:
            try:
                self._tip_window.destroy()
            except Exception:
                pass
            self._tip_window = None


# ------------------------------------------------------------------
# Core Audio / Voicebank Functions
# ------------------------------------------------------------------
def encode_flac(
    input_file: str,
    output_file: str,
    overwrite: bool = False,
    delete_wav: bool = False,
    compression_level: float = 1.0,
    force_mono: bool = False,
    log_fn=print,
):
    """Convert WAV or re-compress FLAC to 44.1kHz, 16-bit FLAC with configurable lossless compression."""
    is_recompress = os.path.abspath(input_file) == os.path.abspath(output_file)
    temp_out = f"{output_file}.recomp.flac" if is_recompress else output_file

    try:
        if not is_recompress and os.path.exists(output_file) and not overwrite:
            log_fn("SKIP", f"Exists: {os.path.basename(output_file)}")
            return "skipped", 0

        data, samplerate = sf.read(input_file)

        if force_mono and data.ndim > 1:
            data = np.mean(data, axis=1)

        if samplerate != 44100:
            data = resampy.resample(data, samplerate, 44100)
            samplerate = 44100

        flac_level = int(round(compression_level * 8))

        if SUPPORTS_SF_COMPRESSION:
            sf.write(
                temp_out,
                data,
                samplerate,
                format="FLAC",
                subtype="PCM_16",
                compression_level=compression_level,
            )
        elif HAS_FFMPEG:
            temp_wav = f"{temp_out}.tmp.wav"
            sf.write(temp_wav, data, samplerate, format="WAV", subtype="PCM_16")
            try:
                subprocess.run(
                    ["ffmpeg", "-y", "-i", temp_wav, "-compression_level", str(flac_level), temp_out],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True,
                )
            finally:
                if os.path.exists(temp_wav):
                    os.remove(temp_wav)
        else:
            sf.write(temp_out, data, samplerate, format="FLAC", subtype="PCM_16")

        if is_recompress:
            old_size = os.path.getsize(input_file)
            new_size = os.path.getsize(temp_out)
            if new_size < old_size or overwrite:
                os.replace(temp_out, output_file)
                saved = max(0, old_size - new_size)
                log_fn(
                    "OK",
                    f"Re-compressed (L{flac_level}, saved {saved / 1024:.1f} KB): {os.path.basename(output_file)}",
                )
                return "recompressed", saved
            os.remove(temp_out)
            log_fn("SKIP", f"Already optimal: {os.path.basename(output_file)}")
            return "skipped", 0

        old_size = os.path.getsize(input_file)
        new_size = os.path.getsize(output_file)
        saved = max(0, old_size - new_size)
        log_fn(
            "OK",
            f"Converted (L{flac_level}, saved {saved / 1024:.1f} KB): "
            f"{os.path.basename(input_file)} -> {os.path.basename(output_file)}",
        )
        if delete_wav and os.path.exists(output_file):
            os.remove(input_file)
            log_fn("DIM", f"Deleted WAV: {os.path.basename(input_file)}")
        return "converted", saved

    except Exception as e:
        if is_recompress and os.path.exists(temp_out):
            try:
                os.remove(temp_out)
            except OSError:
                pass
        log_fn("ERROR", f"{os.path.basename(input_file)}: {e}")
        return "error", 0


def process_oto_ini(ini_path: str, log_fn=print) -> bool:
    """Detect encoding, replace .wav with .flac in oto.ini, preserve encoding."""
    try:
        with open(ini_path, "rb") as f:
            raw = f.read()
        result = chardet.detect(raw[:65536])
        encoding = result.get("encoding") or "utf-8"

        with open(ini_path, "r", encoding=encoding, errors="ignore") as f:
            lines = f.readlines()

        changed = 0
        new_lines = []
        for line in lines:
            if "=" in line:
                parts = line.split("=", 1)
                if parts[0].lower().endswith(".wav"):
                    parts[0] = parts[0][:-4] + ".flac"
                    changed += 1
                new_lines.append("=".join(parts))
            else:
                new_lines.append(line)

        with open(ini_path, "w", encoding=encoding, errors="ignore") as f:
            f.writelines(new_lines)

        log_fn("INFO", f"Updated oto.ini ({changed} refs, {encoding}): {ini_path}")
        return True
    except Exception as e:
        log_fn("ERROR", f"oto.ini error ({ini_path}): {e}")
        return False


def rename_wav_in_filenames(folder: str, overwrite: bool = False, log_fn=print) -> int:
    """Rename feature files like *_wav.frq or *.wav.llsm to *_flac.frq / *.flac.llsm."""
    renamed_count = 0
    pattern = re.compile(r"([_.])wav(?=\.)", re.IGNORECASE)

    for root_dir, _, files in os.walk(folder):
        for file in files:
            if file.lower().endswith(".wav"):
                continue

            new_file, subs = pattern.subn(r"\1flac", file)
            if subs > 0 and new_file != file:
                old_path = os.path.join(root_dir, file)
                new_path = os.path.join(root_dir, new_file)

                if os.path.exists(new_path) and not overwrite:
                    log_fn("SKIP", f"Rename exists: {new_file}")
                    continue

                os.replace(old_path, new_path)
                log_fn("INFO", f"Renamed: {file} -> {new_file}")
                renamed_count += 1

    return renamed_count


def create_vb_backup_zip(folder: str, log_fn, progress_fn, stop_event: threading.Event):
    """Create a ZIP backup copy of the voicebank folder next to it."""
    folder = os.path.abspath(folder)
    parent_dir = os.path.dirname(folder)
    vb_name = os.path.basename(folder.rstrip(os.sep)) or "voicebank"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = os.path.join(parent_dir, f"{vb_name}_backup_{timestamp}.zip")

    all_files = []
    for root_dir, _, files in os.walk(folder):
        for file in files:
            full_path = os.path.join(root_dir, file)
            if os.path.abspath(full_path) == os.path.abspath(zip_path):
                continue
            all_files.append(full_path)

    total = len(all_files)
    log_fn("HEAD", f"Creating voicebank backup ({total} files)...")
    log_fn("DIM", f"Destination: {zip_path}")

    if total == 0:
        log_fn("WARN", "No files found to back up.")
        return None

    try:
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for idx, file_path in enumerate(all_files, 1):
                if stop_event.is_set():
                    log_fn("WARN", "Backup cancelled by user. Removing incomplete zip.")
                    break
                arcname = os.path.relpath(file_path, parent_dir)
                zf.write(file_path, arcname=arcname)
                if idx == total or idx % 25 == 0:
                    progress_fn(idx, total, "label_backing_up")

        if stop_event.is_set():
            if os.path.exists(zip_path):
                os.remove(zip_path)
            return None

        zip_mb = os.path.getsize(zip_path) / (1024 * 1024)
        log_fn("OK", f"Backup complete ({zip_mb:.2f} MB): {os.path.basename(zip_path)}")
        return zip_path
    except Exception as e:
        if os.path.exists(zip_path):
            try:
                os.remove(zip_path)
            except OSError:
                pass
        log_fn("ERROR", f"Backup failed: {e}")
        return None


def scan_voicebank(folder: str, recompress_flac: bool):
    """Collect deduplicated audio targets and oto.ini paths."""
    wav_targets = {}
    flac_targets = {}
    oto_inis = []

    for root_dir, _, files in os.walk(folder):
        for file in files:
            lower = file.lower()
            full_path = os.path.join(root_dir, file)
            if lower.endswith(".wav"):
                flac_path = os.path.splitext(full_path)[0] + ".flac"
                wav_targets[os.path.abspath(flac_path)] = (full_path, flac_path)
            elif recompress_flac and lower.endswith(".flac"):
                flac_targets[os.path.abspath(full_path)] = (full_path, full_path)
            elif lower == "oto.ini":
                oto_inis.append(full_path)

    targets = list(wav_targets.values())
    for abs_flac, pair in flac_targets.items():
        if abs_flac not in wav_targets:
            targets.append(pair)

    return targets, oto_inis


# ------------------------------------------------------------------
# Settings Modal (Language + GitHub Sync + Tooltips)
# ------------------------------------------------------------------
class SettingsModal(ctk.CTkToplevel):
    """Modal dialog for changing language, syncing translations from GitHub, and toggling tooltips."""

    def __init__(self, app: "Wav2FlacApp"):
        super().__init__(app)
        self.app = app
        self.i18n = app.i18n

        self.title(self.i18n.t("settings.title"))
        self.geometry("460x450")
        self.resizable(False, False)
        self.configure(fg_color=COLORS["panel"])
        self.transient(app)
        self.grab_set()

        # Center over parent window
        self.update_idletasks()
        px = app.winfo_rootx() + (app.winfo_width() - 460) // 2
        py = app.winfo_rooty() + (app.winfo_height() - 450) // 2
        self.geometry(f"+{max(0, px)}+{max(0, py)}")

        self._lang_map = {}  # display -> code
        self.github_url_var = ctk.StringVar(value=self.app.config_data.get("translations_github_url", ""))
        self.auto_update_var = ctk.BooleanVar(value=bool(self.app.config_data.get("auto_update_translations", False)))
        self._build()

    def _build(self):
        container = ctk.CTkFrame(self, fg_color="transparent")
        container.pack(fill="both", expand=True, padx=22, pady=20)

        self.heading_lbl = ctk.CTkLabel(
            container,
            text=self.i18n.t("settings.heading"),
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=COLORS["text"],
        )
        self.heading_lbl.pack(anchor="w", pady=(0, 12))

        # Language card
        card = ctk.CTkFrame(
            container,
            fg_color=COLORS["card"],
            border_color=COLORS["card_border"],
            border_width=1,
            corner_radius=12,
        )
        card.pack(fill="x", pady=(0, 12))

        self.lang_lbl = ctk.CTkLabel(
            card,
            text=self.i18n.t("settings.language"),
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["text"],
        )
        self.lang_lbl.pack(anchor="w", padx=14, pady=(12, 4))

        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=14, pady=(0, 6))
        row.grid_columnconfigure(0, weight=1)

        self.lang_menu = ctk.CTkOptionMenu(
            row,
            values=["English"],
            fg_color=COLORS["bg"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            dropdown_fg_color=COLORS["card"],
            dropdown_hover_color=COLORS["neutral_hover"],
            text_color=COLORS["text"],
            command=self._on_select_lang,
        )
        self.lang_menu.grid(row=0, column=0, sticky="ew", padx=(0, 8))

        self.reload_btn = ctk.CTkButton(
            row,
            text=self.i18n.t("settings.reload"),
            width=116,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            text_color=COLORS["text"],
            command=self._reload_languages,
        )
        self.reload_btn.grid(row=0, column=1)

        self.hint_lbl = ctk.CTkLabel(
            card,
            text=self.i18n.t("settings.language_hint", path=self.i18n.translations_dir),
            font=ctk.CTkFont(size=10),
            text_color=COLORS["text_muted"],
            wraplength=380,
            justify="left",
        )
        self.hint_lbl.pack(anchor="w", padx=14, pady=(2, 12))

        if yaml is None:
            ctk.CTkLabel(
                card,
                text=self.i18n.t("settings.yaml_missing"),
                font=ctk.CTkFont(size=11),
                text_color=COLORS["warn"],
                wraplength=380,
                justify="left",
            ).pack(anchor="w", padx=14, pady=(0, 10))

        # GitHub auto-update card
        gh_card = ctk.CTkFrame(
            container,
            fg_color=COLORS["card"],
            border_color=COLORS["card_border"],
            border_width=1,
            corner_radius=12,
        )
        gh_card.pack(fill="x", pady=(0, 12))

        self.gh_lbl = ctk.CTkLabel(
            gh_card,
            text=self.i18n.t("settings.github_section"),
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["text"],
        )
        self.gh_lbl.pack(anchor="w", padx=14, pady=(12, 4))

        self.gh_entry = ctk.CTkEntry(
            gh_card,
            textvariable=self.github_url_var,
            placeholder_text=self.i18n.t("settings.github_placeholder"),
            fg_color=COLORS["bg"],
            border_color=COLORS["card_border"],
            text_color=COLORS["text"],
            height=32,
        )
        self.gh_entry.pack(fill="x", padx=14, pady=(0, 8))

        self.gh_auto_chk = ctk.CTkCheckBox(
            gh_card,
            text=self.i18n.t("settings.github_auto"),
            variable=self.auto_update_var,
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_color=COLORS["card_border"],
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=5,
            command=self._save_github_prefs,
        )
        self.gh_auto_chk.pack(anchor="w", padx=14, pady=(0, 8))

        gh_btn_row = ctk.CTkFrame(gh_card, fg_color="transparent")
        gh_btn_row.pack(fill="x", padx=14, pady=(0, 12))
        gh_btn_row.grid_columnconfigure(0, weight=1)

        self.gh_status_lbl = ctk.CTkLabel(
            gh_btn_row,
            text="",
            font=ctk.CTkFont(size=11),
            text_color=COLORS["text_muted"],
            anchor="w",
        )
        self.gh_status_lbl.grid(row=0, column=0, sticky="w", padx=(0, 8))

        self.gh_update_btn = ctk.CTkButton(
            gh_btn_row,
            text=self.i18n.t("settings.github_update_btn"),
            width=145,
            height=30,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            text_color=COLORS["text"],
            command=self._trigger_github_update,
        )
        self.gh_update_btn.grid(row=0, column=1, sticky="e")

        # Tooltip toggle
        self.tooltips_chk = ctk.CTkCheckBox(
            container,
            text=self.i18n.t("settings.show_tooltips"),
            variable=self.app.show_tooltips_var,
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            border_color=COLORS["card_border"],
            checkbox_width=18,
            checkbox_height=18,
            corner_radius=5,
            command=self.app._on_toggle_tooltips,
        )
        self.tooltips_chk.pack(anchor="w", pady=(0, 14))

        # Close button
        self.close_btn = ctk.CTkButton(
            container,
            text=self.i18n.t("settings.close"),
            height=34,
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color="#FFFFFF",
            command=self._on_close,
        )
        self.close_btn.pack(anchor="e")

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._refresh_lang_options()

    def _save_github_prefs(self):
        self.app.config_data["translations_github_url"] = self.github_url_var.get().strip()
        self.app.config_data["auto_update_translations"] = bool(self.auto_update_var.get())
        save_config(self.app.config_data)

    def _on_close(self):
        self._save_github_prefs()
        self.destroy()

    def _refresh_lang_options(self):
        self._lang_map = {f"{name} ({code})": code for code, name in self.i18n.languages.items()}
        values = list(self._lang_map.keys())
        self.lang_menu.configure(values=values)
        current_display = next(
            (disp for disp, code in self._lang_map.items() if code == self.i18n.current_lang),
            values[0],
        )
        self.lang_menu.set(current_display)

    def _on_select_lang(self, display_value: str):
        code = self._lang_map.get(display_value, "en")
        self.app.set_language(code)
        self._apply_local_texts()

    def _reload_languages(self):
        self.i18n.load(self.i18n.current_lang)
        self._refresh_lang_options()
        self.app.apply_translations()
        self._apply_local_texts()
        self.app._append_log("INFO", f"Reloaded translations from: {self.i18n.translations_dir}")

    def _trigger_github_update(self):
        self._save_github_prefs()
        url = self.github_url_var.get().strip()
        if not url:
            self.gh_status_lbl.configure(text=self.i18n.t("settings.github_empty_url"), text_color=COLORS["warn"])
            return
        self.gh_update_btn.configure(state="disabled", text=self.i18n.t("settings.github_updating"))
        self.gh_status_lbl.configure(text=self.i18n.t("settings.github_updating"), text_color=COLORS["info"])
        self.app.start_github_translation_update(url, silent=False, on_done=self._on_github_update_done)

    def _on_github_update_done(self, result: dict):
        if not self.winfo_exists():
            return
        self.gh_update_btn.configure(state="normal", text=self.i18n.t("settings.github_update_btn"))
        if result["ok"]:
            msg = self.i18n.t(
                "settings.github_result",
                added=result["added"],
                updated=result["updated"],
                unchanged=result["unchanged"],
            )
            self.gh_status_lbl.configure(text=msg, text_color=COLORS["ok"])
            self._refresh_lang_options()
            self._apply_local_texts()
        else:
            self.gh_status_lbl.configure(text=result["message"] or "Update failed", text_color=COLORS["error"])

    def _apply_local_texts(self):
        self.title(self.i18n.t("settings.title"))
        self.heading_lbl.configure(text=self.i18n.t("settings.heading"))
        self.lang_lbl.configure(text=self.i18n.t("settings.language"))
        self.reload_btn.configure(text=self.i18n.t("settings.reload"))
        self.hint_lbl.configure(text=self.i18n.t("settings.language_hint", path=self.i18n.translations_dir))
        self.gh_lbl.configure(text=self.i18n.t("settings.github_section"))
        self.gh_entry.configure(placeholder_text=self.i18n.t("settings.github_placeholder"))
        self.gh_auto_chk.configure(text=self.i18n.t("settings.github_auto"))
        if self.gh_update_btn.cget("state") == "normal":
            self.gh_update_btn.configure(text=self.i18n.t("settings.github_update_btn"))
        self.tooltips_chk.configure(text=self.i18n.t("settings.show_tooltips"))
        self.close_btn.configure(text=self.i18n.t("settings.close"))


# ------------------------------------------------------------------
# Main Application
# ------------------------------------------------------------------
class Wav2FlacApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("dark-blue")

        # Config & translations
        self.config_data = load_config()
        self.i18n = TranslationManager(self.config_data.get("language", "en"))

        self.title(self.i18n.t("app.title"))
        self.geometry("1060x660")
        self.minsize(880, 560)
        self.configure(fg_color=COLORS["bg"])

        # State
        self.ui_queue = queue.Queue()
        self.stop_event = threading.Event()
        self.worker_thread = None
        self.is_running = False
        self.start_time = None
        self._status_key = "ready"
        self._status_color = COLORS["ok"]
        self._status_kwargs = {}
        self._tooltips = []
        self._settings_modal = None

        # Variables
        self.folder_var = ctk.StringVar(value="")
        self.comp_level_var = ctk.IntVar(value=8)
        self.threads_var = ctk.IntVar(value=CPU_DEFAULT_THREADS)
        self.backup_zip_var = ctk.BooleanVar(value=True)
        self.mono_var = ctk.BooleanVar(value=True)
        self.recompress_var = ctk.BooleanVar(value=False)
        self.overwrite_var = ctk.BooleanVar(value=False)
        self.delete_wav_var = ctk.BooleanVar(value=True)
        self.autoscroll_var = ctk.BooleanVar(value=True)
        self.show_tooltips_var = ctk.BooleanVar(value=bool(self.config_data.get("show_tooltips", True)))

        self._build_layout()
        self.apply_translations()
        self._log_startup_info()
        self.after(50, self._drain_queue)

        # Optional silent GitHub translation auto-update on startup
        gh_url = (self.config_data.get("translations_github_url") or "").strip()
        if self.config_data.get("auto_update_translations") and gh_url:
            self.after(400, lambda: self.start_github_translation_update(gh_url, silent=True))

    # ------------------------------------------------------------------
    # Helper: tooltips, i18n & GitHub sync
    # ------------------------------------------------------------------
    def _add_tooltip(self, widget, key: str):
        tip = CTkTooltip(
            widget,
            text_fn=lambda k=key: self.i18n.t(k),
            enabled_fn=lambda: bool(self.show_tooltips_var.get()),
        )
        self._tooltips.append(tip)

    def set_language(self, lang_code: str):
        self.i18n.load(lang_code)
        self.config_data["language"] = self.i18n.current_lang
        save_config(self.config_data)
        self.apply_translations()

    def start_github_translation_update(self, github_url: str, silent: bool = False, on_done=None):
        def worker():
            result = sync_translations_from_github(github_url, self.i18n.translations_dir)
            self.ui_queue.put(("gh_translations_done", result, silent, on_done))

        threading.Thread(target=worker, daemon=True).start()

    def _on_toggle_tooltips(self):
        self.config_data["show_tooltips"] = bool(self.show_tooltips_var.get())
        save_config(self.config_data)

    def _open_settings(self):
        if self._settings_modal is not None and self._settings_modal.winfo_exists():
            self._settings_modal.focus()
            return
        self._settings_modal = SettingsModal(self)

    def apply_translations(self):
        t = self.i18n.t
        self.title(t("app.title"))
        self.heading_lbl.configure(text=t("app.heading"))
        self.subtitle_lbl.configure(text=t("app.subtitle"))
        self.settings_btn.configure(text=t("app.settings_btn"))

        self.folder_card_title.configure(text=t("sections.folder"))
        self.perf_card_title.configure(text=t("sections.performance"))
        self.opt_card_title.configure(text=t("sections.options"))
        self.terminal_title_lbl.configure(text=t("sections.terminal"))

        self.folder_entry.configure(placeholder_text=t("controls.folder_placeholder"))
        self.browse_btn.configure(text=t("controls.browse"))

        self.comp_title_lbl.configure(text=t("controls.comp_level"))
        self._update_comp_label()

        self.threads_title_lbl.configure(text=t("controls.worker_threads"))
        self._update_thread_label()
        self.half_btn.configure(text=t("controls.threads_half", count=CPU_DEFAULT_THREADS))
        self.max_btn.configure(text=t("controls.threads_max", count=CPU_MAX_THREADS))

        self.chk_backup_zip.configure(text=t("controls.backup_zip"))
        self.chk_mono.configure(text=t("controls.mono"))
        self.chk_recompress.configure(text=t("controls.recompress"))
        self.chk_overwrite.configure(text=t("controls.overwrite"))
        self.chk_delete_wav.configure(text=t("controls.delete_wav"))

        self.start_btn.configure(text=t("controls.start"))
        self.backup_only_btn.configure(text=t("controls.backup_only"))
        self.stop_btn.configure(text=t("controls.cancel"))

        self.autoscroll_chk.configure(text=t("controls.autoscroll"))
        self.copy_btn.configure(text=t("controls.copy"))
        self.clear_btn.configure(text=t("controls.clear"))

        self._set_status(self._status_key, self._status_color, **self._status_kwargs)
        if not self.is_running and self.progress_bar.get() == 0:
            self.progress_lbl.configure(text=t("status.idle_progress"))

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_layout(self):
        self.grid_columnconfigure(0, weight=0, minsize=355)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        # LEFT SIDEBAR: Controls & buttons
        sidebar = ctk.CTkFrame(self, fg_color=COLORS["panel"], corner_radius=0, width=355)
        sidebar.grid(row=0, column=0, sticky="nsew")
        sidebar.grid_propagate(False)
        sidebar.grid_columnconfigure(0, weight=1)
        sidebar.grid_rowconfigure(1, weight=1)

        # Header + Settings button
        header = ctk.CTkFrame(sidebar, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=20, pady=(20, 10))
        header.grid_columnconfigure(0, weight=1)

        self.heading_lbl = ctk.CTkLabel(
            header,
            text="WAV → FLAC",
            font=ctk.CTkFont(size=22, weight="bold"),
            text_color=COLORS["text"],
        )
        self.heading_lbl.grid(row=0, column=0, sticky="w")

        self.settings_btn = ctk.CTkButton(
            header,
            text="⚙ Settings",
            width=90,
            height=28,
            font=ctk.CTkFont(size=11),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            text_color=COLORS["text"],
            command=self._open_settings,
        )
        self.settings_btn.grid(row=0, column=1, sticky="e")
        self._add_tooltip(self.settings_btn, "tooltips.settings_btn")

        self.subtitle_lbl = ctk.CTkLabel(
            header,
            text="Batch 44.1 kHz / 16-bit  •  oto.ini & feature safe",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text_muted"],
        )
        self.subtitle_lbl.grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 0))

        # Scrollable controls body
        body = ctk.CTkScrollableFrame(sidebar, fg_color="transparent", corner_radius=0)
        body.grid(row=1, column=0, sticky="nsew", padx=12, pady=4)
        body.grid_columnconfigure(0, weight=1)

        # Card 1: Voicebank Folder
        folder_card, self.folder_card_title = self._make_card(body, "VOICEBANK FOLDER")
        folder_row = ctk.CTkFrame(folder_card, fg_color="transparent")
        folder_row.pack(fill="x", padx=12, pady=(0, 12))
        folder_row.grid_columnconfigure(0, weight=1)

        self.folder_entry = ctk.CTkEntry(
            folder_row,
            textvariable=self.folder_var,
            placeholder_text="Select a voicebank folder...",
            fg_color=COLORS["bg"],
            border_color=COLORS["card_border"],
            text_color=COLORS["text"],
            height=34,
        )
        self.folder_entry.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self._add_tooltip(self.folder_entry, "tooltips.folder_entry")

        self.browse_btn = ctk.CTkButton(
            folder_row,
            text="Browse",
            width=74,
            height=34,
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            text_color=COLORS["text"],
            command=self._browse_folder,
        )
        self.browse_btn.grid(row=0, column=1)
        self._add_tooltip(self.browse_btn, "tooltips.browse")

        # Card 2: Performance & Encoding
        perf_card, self.perf_card_title = self._make_card(body, "ENCODING & PERFORMANCE")

        comp_hdr = ctk.CTkFrame(perf_card, fg_color="transparent")
        comp_hdr.pack(fill="x", padx=12, pady=(0, 2))
        self.comp_title_lbl = ctk.CTkLabel(
            comp_hdr,
            text="FLAC Compression Level",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text"],
        )
        self.comp_title_lbl.pack(side="left")
        self.comp_value_lbl = ctk.CTkLabel(
            comp_hdr,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["accent"],
        )
        self.comp_value_lbl.pack(side="right")

        self.comp_slider = ctk.CTkSlider(
            perf_card,
            from_=0,
            to=8,
            number_of_steps=8,
            variable=self.comp_level_var,
            progress_color=COLORS["accent"],
            button_color=COLORS["accent"],
            button_hover_color=COLORS["accent_hover"],
            command=self._on_comp_change,
        )
        self.comp_slider.pack(fill="x", padx=12, pady=(4, 12))
        self._add_tooltip(self.comp_slider, "tooltips.comp_slider")

        thr_hdr = ctk.CTkFrame(perf_card, fg_color="transparent")
        thr_hdr.pack(fill="x", padx=12, pady=(0, 2))
        self.threads_title_lbl = ctk.CTkLabel(
            thr_hdr,
            text="Worker Threads",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text"],
        )
        self.threads_title_lbl.pack(side="left")
        self.thread_value_lbl = ctk.CTkLabel(
            thr_hdr,
            text="",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["accent"],
        )
        self.thread_value_lbl.pack(side="right")

        if CPU_MAX_THREADS > 1:
            self.thread_slider = ctk.CTkSlider(
                perf_card,
                from_=1,
                to=CPU_MAX_THREADS,
                number_of_steps=CPU_MAX_THREADS - 1,
                variable=self.threads_var,
                progress_color=COLORS["accent"],
                button_color=COLORS["accent"],
                button_hover_color=COLORS["accent_hover"],
                command=self._on_thread_change,
            )
            self.thread_slider.pack(fill="x", padx=12, pady=(4, 6))
            self._add_tooltip(self.thread_slider, "tooltips.thread_slider")
        else:
            self.thread_slider = None

        quick_row = ctk.CTkFrame(perf_card, fg_color="transparent")
        quick_row.pack(fill="x", padx=12, pady=(0, 12))

        self.one_btn = ctk.CTkButton(
            quick_row,
            text="1",
            width=46,
            height=24,
            font=ctk.CTkFont(size=11),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            command=lambda: self._set_threads(1),
        )
        self.one_btn.pack(side="left", padx=(0, 6))
        self._add_tooltip(self.one_btn, "tooltips.thread_1")

        self.half_btn = ctk.CTkButton(
            quick_row,
            text=f"Half ({CPU_DEFAULT_THREADS})",
            height=24,
            font=ctk.CTkFont(size=11),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            command=lambda: self._set_threads(CPU_DEFAULT_THREADS),
        )
        self.half_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self._add_tooltip(self.half_btn, "tooltips.thread_half")

        self.max_btn = ctk.CTkButton(
            quick_row,
            text=f"Max ({CPU_MAX_THREADS})",
            height=24,
            font=ctk.CTkFont(size=11),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            command=lambda: self._set_threads(CPU_MAX_THREADS),
        )
        self.max_btn.pack(side="left", expand=True, fill="x")
        self._add_tooltip(self.max_btn, "tooltips.thread_max")

        # Card 3: Options
        opt_card, self.opt_card_title = self._make_card(body, "OPTIONS")

        def make_chk(var, tooltip_key):
            chk = ctk.CTkCheckBox(
                opt_card,
                text="",
                variable=var,
                font=ctk.CTkFont(size=12),
                text_color=COLORS["text"],
                fg_color=COLORS["accent"],
                hover_color=COLORS["accent_hover"],
                border_color=COLORS["card_border"],
                checkbox_width=18,
                checkbox_height=18,
                corner_radius=5,
            )
            chk.pack(anchor="w", padx=12, pady=5)
            self._add_tooltip(chk, tooltip_key)
            return chk

        self.chk_backup_zip = make_chk(self.backup_zip_var, "tooltips.backup_zip")
        self.chk_mono = make_chk(self.mono_var, "tooltips.mono")
        self.chk_recompress = make_chk(self.recompress_var, "tooltips.recompress")
        self.chk_overwrite = make_chk(self.overwrite_var, "tooltips.overwrite")
        self.chk_delete_wav = make_chk(self.delete_wav_var, "tooltips.delete_wav")
        ctk.CTkFrame(opt_card, fg_color="transparent", height=6).pack()

        # Footer action buttons
        actions = ctk.CTkFrame(sidebar, fg_color="transparent")
        actions.grid(row=2, column=0, sticky="ew", padx=20, pady=(8, 20))
        actions.grid_columnconfigure(0, weight=1)

        self.start_btn = ctk.CTkButton(
            actions,
            text="Start Conversion",
            height=40,
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            text_color="#FFFFFF",
            command=self._start_conversion,
        )
        self.start_btn.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self._add_tooltip(self.start_btn, "tooltips.start")

        sub_actions = ctk.CTkFrame(actions, fg_color="transparent")
        sub_actions.grid(row=1, column=0, sticky="ew")
        sub_actions.grid_columnconfigure((0, 1), weight=1)

        self.backup_only_btn = ctk.CTkButton(
            sub_actions,
            text="Backup Only (.zip)",
            height=34,
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            text_color=COLORS["text"],
            command=self._start_backup_only,
        )
        self.backup_only_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self._add_tooltip(self.backup_only_btn, "tooltips.backup_only")

        self.stop_btn = ctk.CTkButton(
            sub_actions,
            text="Cancel",
            height=34,
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["danger_hover"],
            text_color=COLORS["text_muted"],
            state="disabled",
            command=self._cancel_job,
        )
        self.stop_btn.grid(row=0, column=1, sticky="ew")
        self._add_tooltip(self.stop_btn, "tooltips.cancel")

        # RIGHT PANEL: Terminal + Progress
        right = ctk.CTkFrame(self, fg_color=COLORS["bg"], corner_radius=0)
        right.grid(row=0, column=1, sticky="nsew", padx=18, pady=18)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        term_bar = ctk.CTkFrame(right, fg_color="transparent")
        term_bar.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        term_bar.grid_columnconfigure(1, weight=1)

        self.terminal_title_lbl = ctk.CTkLabel(
            term_bar,
            text="TERMINAL",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["text_muted"],
        )
        self.terminal_title_lbl.grid(row=0, column=0, sticky="w")

        self.status_badge = ctk.CTkLabel(
            term_bar,
            text="  Ready  ",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=COLORS["ok"],
            fg_color=COLORS["card"],
            corner_radius=8,
            height=24,
        )
        self.status_badge.grid(row=0, column=1, sticky="w", padx=(10, 0))

        self.autoscroll_chk = ctk.CTkCheckBox(
            term_bar,
            text="Auto-scroll",
            variable=self.autoscroll_var,
            font=ctk.CTkFont(size=11),
            text_color=COLORS["text_muted"],
            fg_color=COLORS["accent"],
            hover_color=COLORS["accent_hover"],
            checkbox_width=16,
            checkbox_height=16,
            width=105,
        )
        self.autoscroll_chk.grid(row=0, column=2, padx=(0, 8))
        self._add_tooltip(self.autoscroll_chk, "tooltips.autoscroll")

        self.copy_btn = ctk.CTkButton(
            term_bar,
            text="Copy",
            width=68,
            height=28,
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            command=self._copy_terminal,
        )
        self.copy_btn.grid(row=0, column=3, padx=(0, 6))
        self._add_tooltip(self.copy_btn, "tooltips.copy")

        self.clear_btn = ctk.CTkButton(
            term_bar,
            text="Clear",
            width=68,
            height=28,
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["neutral_btn"],
            hover_color=COLORS["neutral_hover"],
            command=self._clear_terminal,
        )
        self.clear_btn.grid(row=0, column=4)
        self._add_tooltip(self.clear_btn, "tooltips.clear")

        term_frame = ctk.CTkFrame(
            right,
            fg_color=COLORS["terminal_bg"],
            border_color=COLORS["card_border"],
            border_width=1,
            corner_radius=12,
        )
        term_frame.grid(row=1, column=0, sticky="nsew")
        term_frame.grid_rowconfigure(0, weight=1)
        term_frame.grid_columnconfigure(0, weight=1)

        mono_font = ("Consolas", 12) if os.name == "nt" else ("Menlo", 12)
        self.terminal = ctk.CTkTextbox(
            term_frame,
            fg_color=COLORS["terminal_bg"],
            text_color=COLORS["text"],
            font=ctk.CTkFont(family=mono_font[0], size=mono_font[1]),
            wrap="word",
            corner_radius=10,
            activate_scrollbars=True,
        )
        self.terminal.grid(row=0, column=0, sticky="nsew", padx=8, pady=8)
        self.terminal.configure(state="disabled")

        tb = self.terminal._textbox
        tb.tag_config("TIME", foreground=COLORS["dim"])
        tb.tag_config("OK", foreground=COLORS["ok"])
        tb.tag_config("INFO", foreground=COLORS["info"])
        tb.tag_config("SKIP", foreground=COLORS["text_muted"])
        tb.tag_config("WARN", foreground=COLORS["warn"])
        tb.tag_config("ERROR", foreground=COLORS["error"])
        tb.tag_config("HEAD", foreground=COLORS["head"])
        tb.tag_config("DIM", foreground=COLORS["dim"])

        prog_card = ctk.CTkFrame(
            right,
            fg_color=COLORS["card"],
            border_color=COLORS["card_border"],
            border_width=1,
            corner_radius=12,
        )
        prog_card.grid(row=2, column=0, sticky="ew", pady=(12, 0))
        prog_card.grid_columnconfigure(0, weight=1)

        prog_top = ctk.CTkFrame(prog_card, fg_color="transparent")
        prog_top.grid(row=0, column=0, sticky="ew", padx=14, pady=(10, 6))
        self.progress_lbl = ctk.CTkLabel(
            prog_top,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text_muted"],
        )
        self.progress_lbl.pack(side="left")

        self.percent_lbl = ctk.CTkLabel(
            prog_top,
            text="0%",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["accent"],
        )
        self.percent_lbl.pack(side="right")

        self.progress_bar = ctk.CTkProgressBar(
            prog_card,
            height=10,
            corner_radius=5,
            fg_color=COLORS["bg"],
            progress_color=COLORS["accent"],
        )
        self.progress_bar.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 12))
        self.progress_bar.set(0)

    def _make_card(self, parent, title: str):
        card = ctk.CTkFrame(
            parent,
            fg_color=COLORS["card"],
            border_color=COLORS["card_border"],
            border_width=1,
            corner_radius=12,
        )
        card.pack(fill="x", padx=6, pady=6)
        title_lbl = ctk.CTkLabel(
            card,
            text=title,
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color=COLORS["text_muted"],
        )
        title_lbl.pack(anchor="w", padx=12, pady=(10, 6))
        return card, title_lbl

    # ------------------------------------------------------------------
    # Control Callbacks
    # ------------------------------------------------------------------
    def _log_startup_info(self):
        backend = (
            "Native soundfile (Level 0–8)"
            if SUPPORTS_SF_COMPRESSION
            else ("FFmpeg fallback (Level 0–8)" if HAS_FFMPEG else "Standard soundfile (upgrade for Level 8)")
        )
        self._append_log("HEAD", "WAV -> FLAC Converter ready")
        self._append_log("DIM", f"Backend      : {backend}")
        self._append_log("DIM", f"CPU          : {CPU_MAX_THREADS} logical threads (default workers: {CPU_DEFAULT_THREADS})")
        self._append_log("DIM", f"Language     : {self.i18n.current_lang} ({self.i18n.translations_dir})")
        self._append_log("DIM", "------------------------------------------------------------")

    def _update_comp_label(self):
        lvl = int(self.comp_level_var.get())
        note = self.i18n.t("controls.level_fastest") if lvl == 0 else (
            self.i18n.t("controls.level_smallest") if lvl == 8 else ""
        )
        self.comp_value_lbl.configure(text=self.i18n.t("controls.level_label", level=lvl, note=note))

    def _update_thread_label(self):
        count = int(self.threads_var.get())
        self.thread_value_lbl.configure(
            text=self.i18n.t("controls.threads_label", count=count, max=CPU_MAX_THREADS)
        )

    def _on_comp_change(self, val):
        lvl = int(round(float(val)))
        self.comp_level_var.set(lvl)
        self._update_comp_label()

    def _on_thread_change(self, val):
        count = max(1, min(CPU_MAX_THREADS, int(round(float(val)))))
        self.threads_var.set(count)
        self._update_thread_label()

    def _set_threads(self, count: int):
        count = max(1, min(CPU_MAX_THREADS, count))
        self.threads_var.set(count)
        if self.thread_slider is not None:
            self.thread_slider.set(count)
        self._update_thread_label()

    def _browse_folder(self):
        folder = filedialog.askdirectory(title=self.i18n.t("dialogs.select_folder_title"))
        if folder:
            self.folder_var.set(folder)
            self._append_log("INFO", f"Selected folder: {folder}")

    def _copy_terminal(self):
        content = self.terminal.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(content)
        prev_key, prev_color, prev_kwargs = self._status_key, self._status_color, dict(self._status_kwargs)
        self._set_status("copied", COLORS["info"])
        self.after(
            1500,
            lambda: self._set_status(
                "ready" if not self.is_running else prev_key,
                COLORS["ok"] if not self.is_running else prev_color,
                **({} if not self.is_running else prev_kwargs),
            ),
        )

    def _clear_terminal(self):
        self.terminal.configure(state="normal")
        self.terminal.delete("1.0", "end")
        self.terminal.configure(state="disabled")

    def _set_status(self, key: str, color: str, **kwargs):
        self._status_key = key
        self._status_color = color
        self._status_kwargs = kwargs
        text = self.i18n.t(f"status.{key}", **kwargs)
        self.status_badge.configure(text=f"  {text}  ", text_color=color)

    def _set_running_ui(self, running: bool):
        self.is_running = running
        state_idle = "disabled" if running else "normal"

        controls = [
            self.start_btn,
            self.backup_only_btn,
            self.browse_btn,
            self.folder_entry,
            self.comp_slider,
            self.one_btn,
            self.half_btn,
            self.max_btn,
            self.chk_backup_zip,
            self.chk_mono,
            self.chk_recompress,
            self.chk_overwrite,
            self.chk_delete_wav,
        ]
        if self.thread_slider is not None:
            controls.append(self.thread_slider)

        for widget in controls:
            widget.configure(state=state_idle)

        if running:
            self.stop_btn.configure(state="normal", fg_color=COLORS["danger"], text_color="#FFFFFF")
        else:
            self.stop_btn.configure(state="disabled", fg_color=COLORS["neutral_btn"], text_color=COLORS["text_muted"])

    # ------------------------------------------------------------------
    # Thread-safe Queue & Logging
    # ------------------------------------------------------------------
    def _thread_log(self, level: str, message: str):
        self.ui_queue.put(("log", level, message))

    def _thread_progress(self, current: int, total: int, label_key: str, saved_bytes: int = 0):
        self.ui_queue.put(("progress", current, total, label_key, saved_bytes))

    def _append_log(self, level: str, message: str):
        self._append_logs_batch([(level, message)])

    def _append_logs_batch(self, entries):
        if not entries:
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        valid_tags = ("OK", "INFO", "SKIP", "WARN", "ERROR", "HEAD", "DIM")
        self.terminal.configure(state="normal")
        for level, message in entries:
            self.terminal.insert("end", f"[{timestamp}] ", "TIME")
            tag = level if level in valid_tags else "INFO"
            self.terminal.insert("end", f"{message}\n", tag)
        self.terminal.configure(state="disabled")
        if self.autoscroll_var.get():
            self.terminal.see("end")

    def _drain_queue(self):
        log_batch = []
        latest_progress = None
        processed = 0
        max_per_tick = 200
        has_more = False

        try:
            while processed < max_per_tick:
                item = self.ui_queue.get_nowait()
                processed += 1
                kind = item[0]
                if kind == "log":
                    _, level, message = item
                    log_batch.append((level, message))
                elif kind == "progress":
                    latest_progress = item
                elif kind == "status":
                    if log_batch:
                        self._append_logs_batch(log_batch)
                        log_batch.clear()
                    _, key, color, kwargs = item
                    self._set_status(key, color, **kwargs)
                elif kind == "gh_translations_done":
                    if log_batch:
                        self._append_logs_batch(log_batch)
                        log_batch.clear()
                    _, result, silent, on_done = item
                    if result["ok"]:
                        self.i18n.load(self.i18n.current_lang)
                        self.apply_translations()
                        if (result["added"] + result["updated"]) > 0 or not silent:
                            self._append_log(
                                "INFO",
                                f"Translations synced from GitHub — Added: {result['added']}, "
                                f"Updated: {result['updated']}, Unchanged: {result['unchanged']}, "
                                f"Errors: {result['errors']}",
                            )
                    elif not silent:
                        self._append_log("WARN", f"Translation update failed: {result['message']}")
                    if callable(on_done):
                        on_done(result)
                elif kind == "done":
                    if log_batch:
                        self._append_logs_batch(log_batch)
                        log_batch.clear()
                    _, title, summary, cancelled = item
                    self._set_running_ui(False)
                    self._set_status("cancelled" if cancelled else "done", COLORS["warn"] if cancelled else COLORS["ok"])
                    if not cancelled:
                        messagebox.showinfo(title, summary)
            has_more = not self.ui_queue.empty()
        except queue.Empty:
            pass
        finally:
            if log_batch:
                self._append_logs_batch(log_batch)
            if latest_progress is not None:
                _, current, total, label_key, saved_bytes = latest_progress
                frac = (current / total) if total > 0 else 0
                self.progress_bar.set(frac)
                self.percent_lbl.configure(text=f"{int(frac * 100)}%")
                elapsed = time.time() - self.start_time if self.start_time else 0
                mins, secs = divmod(int(elapsed), 60)
                extra = (
                    self.i18n.t("status.progress_saved", mb=saved_bytes / (1024 * 1024))
                    if saved_bytes > 0
                    else ""
                )
                label = self.i18n.t(f"status.{label_key}")
                self.progress_lbl.configure(
                    text=self.i18n.t(
                        "status.progress_text",
                        label=label,
                        current=current,
                        total=total,
                        extra=extra,
                        time=f"{mins:02d}:{secs:02d}",
                    )
                )
            self.after(20 if has_more else 50, self._drain_queue)

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------
    def _validate_folder(self):
        folder = self.folder_var.get().strip()
        if not folder or not os.path.isdir(folder):
            messagebox.showwarning(
                self.i18n.t("dialogs.invalid_folder_title"),
                self.i18n.t("dialogs.invalid_folder_msg"),
            )
            return None
        return folder

    def _cancel_job(self):
        if self.is_running:
            self.stop_event.set()
            self._append_log("WARN", "Cancellation requested... finishing active tasks.")
            self._set_status("stopping", COLORS["warn"])

    def _start_backup_only(self):
        folder = self._validate_folder()
        if not folder or self.is_running:
            return
        self.stop_event.clear()
        self.start_time = time.time()
        self.progress_bar.set(0)
        self.percent_lbl.configure(text="0%")
        self._set_running_ui(True)
        self._set_status("backing_up", COLORS["accent"])
        self.worker_thread = threading.Thread(target=self._run_backup_only, args=(folder,), daemon=True)
        self.worker_thread.start()

    def _run_backup_only(self, folder: str):
        zip_path = create_vb_backup_zip(
            folder,
            self._thread_log,
            lambda c, t, lbl: self._thread_progress(c, t, lbl),
            self.stop_event,
        )
        cancelled = self.stop_event.is_set()
        if zip_path and not cancelled:
            size_mb = os.path.getsize(zip_path) / (1024 * 1024)
            self.ui_queue.put((
                "done",
                self.i18n.t("dialogs.backup_complete_title"),
                self.i18n.t("dialogs.backup_complete_msg", path=zip_path, mb=size_mb),
                False,
            ))
        else:
            self.ui_queue.put((
                "done",
                self.i18n.t("dialogs.backup_stopped_title"),
                self.i18n.t("dialogs.backup_stopped_msg"),
                True,
            ))

    def _start_conversion(self):
        folder = self._validate_folder()
        if not folder or self.is_running:
            return

        opts = {
            "folder": folder,
            "compression_level": self.comp_level_var.get() / 8.0,
            "threads": max(1, min(CPU_MAX_THREADS, self.threads_var.get())),
            "backup_zip": self.backup_zip_var.get(),
            "force_mono": self.mono_var.get(),
            "recompress_flac": self.recompress_var.get(),
            "overwrite": self.overwrite_var.get(),
            "delete_wav": self.delete_wav_var.get(),
        }

        self.stop_event.clear()
        self.start_time = time.time()
        self.progress_bar.set(0)
        self.percent_lbl.configure(text="0%")
        self._set_running_ui(True)
        self._set_status("working", COLORS["accent"])
        self.worker_thread = threading.Thread(target=self._run_batch_convert, args=(opts,), daemon=True)
        self.worker_thread.start()

    def _run_batch_convert(self, opts: dict):
        folder = opts["folder"]
        threads = opts["threads"]
        self._thread_log("HEAD", f"Starting batch job on: {folder}")
        self._thread_log(
            "DIM",
            f"Level: {int(round(opts['compression_level'] * 8))} | Threads: {threads}/{CPU_MAX_THREADS} | "
            f"Mono: {opts['force_mono']} | Backup ZIP: {opts['backup_zip']} | "
            f"Delete WAV: {opts['delete_wav']}",
        )

        # Optional ZIP backup
        backup_path = None
        if opts["backup_zip"]:
            self.ui_queue.put(("status", "backing_up", COLORS["accent"], {}))
            backup_path = create_vb_backup_zip(
                folder,
                self._thread_log,
                lambda c, t, lbl: self._thread_progress(c, t, lbl),
                self.stop_event,
            )
            if self.stop_event.is_set():
                self.ui_queue.put((
                    "done",
                    self.i18n.t("dialogs.cancelled_title"),
                    self.i18n.t("dialogs.cancelled_backup_msg"),
                    True,
                ))
                return
            if backup_path is None:
                self._thread_log("WARN", "Backup did not complete — stopping conversion to keep files safe.")
                self.ui_queue.put((
                    "done",
                    self.i18n.t("dialogs.backup_failed_title"),
                    self.i18n.t("dialogs.backup_failed_msg"),
                    True,
                ))
                return

        # Scan files
        target_files, oto_inis = scan_voicebank(folder, opts["recompress_flac"])
        total = len(target_files)
        converted = 0
        recompressed = 0
        skipped = 0
        errors = 0
        total_saved_bytes = 0

        if total > 0:
            self.ui_queue.put(("status", "converting", COLORS["accent"], {"threads": threads}))
            self._thread_log("HEAD", f"Processing {total} audio file(s) with {threads} thread(s)...")
            completed = 0

            with ThreadPoolExecutor(max_workers=threads) as executor:
                future_to_src = {}
                for src, dst in target_files:
                    if self.stop_event.is_set():
                        break
                    fut = executor.submit(
                        encode_flac,
                        src,
                        dst,
                        opts["overwrite"],
                        opts["delete_wav"],
                        opts["compression_level"],
                        opts["force_mono"],
                        self._thread_log,
                    )
                    future_to_src[fut] = src

                for fut in as_completed(future_to_src):
                    completed += 1
                    status, saved = fut.result()
                    total_saved_bytes += saved
                    if status == "converted":
                        converted += 1
                    elif status == "recompressed":
                        recompressed += 1
                    elif status == "skipped":
                        skipped += 1
                    else:
                        errors += 1

                    self._thread_progress(completed, total, "label_converting", total_saved_bytes)

                    if self.stop_event.is_set():
                        for pending in future_to_src:
                            pending.cancel()
                        break

        if self.stop_event.is_set():
            self._thread_log("WARN", "Conversion cancelled by user.")
            self.ui_queue.put((
                "done",
                self.i18n.t("dialogs.cancelled_title"),
                self.i18n.t("dialogs.cancelled_convert_msg"),
                True,
            ))
            return

        # Rename feature files
        self.ui_queue.put(("status", "renaming", COLORS["accent"], {}))
        renamed_count = rename_wav_in_filenames(folder, opts["overwrite"], self._thread_log)

        if total == 0 and renamed_count == 0 and not oto_inis:
            self._thread_log("WARN", "No WAV/FLAC files or related voicebank files found.")
            self.ui_queue.put((
                "done",
                self.i18n.t("dialogs.no_files_title"),
                self.i18n.t("dialogs.no_files_msg"),
                False,
            ))
            return

        # Update oto.ini files
        updated_inis = 0
        if oto_inis:
            self.ui_queue.put(("status", "updating_oto", COLORS["accent"], {}))
            for idx, ini in enumerate(oto_inis, 1):
                if process_oto_ini(ini, self._thread_log):
                    updated_inis += 1
                self._thread_progress(idx, len(oto_inis), "updating_oto", total_saved_bytes)

        elapsed = time.time() - self.start_time if self.start_time else 0
        mins, secs = divmod(int(elapsed), 60)
        saved_mb = total_saved_bytes / (1024 * 1024)

        self._thread_log("DIM", "------------------------------------------------------------")
        self._thread_log(
            "OK",
            f"Finished in {mins:02d}:{secs:02d} — Converted: {converted}, Re-compressed: {recompressed}, "
            f"Skipped: {skipped}, Errors: {errors}, Saved: {saved_mb:.2f} MB",
        )
        self._thread_log("INFO", f"Feature files renamed: {renamed_count} | oto.ini updated: {updated_inis}")
        if backup_path:
            self._thread_log("INFO", f"Backup saved: {backup_path}")

        summary = self.i18n.t(
            "dialogs.done_msg",
            time=f"{mins:02d}:{secs:02d}",
            total=total,
            converted=converted,
            recompressed=recompressed,
            skipped=skipped,
            errors=errors,
            mb=saved_mb,
            renamed=renamed_count,
            inis=updated_inis,
        )
        if backup_path:
            summary += self.i18n.t("dialogs.done_backup_suffix", path=backup_path)

        self.ui_queue.put(("done", self.i18n.t("dialogs.done_title"), summary, False))


def main():
    app = Wav2FlacApp()
    app.mainloop()


if __name__ == "__main__":
    main()