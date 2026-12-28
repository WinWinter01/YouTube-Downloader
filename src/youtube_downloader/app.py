"""
Download video or audio from YouTube.
"""

import json
from threading import Event
import os
import subprocess
import requests

import toga
import asyncio
import datetime

from toga import backend
from toga.platform import current_platform
from toga.style.pack import COLUMN, ROW
from pathlib import Path

from .theme import apply_default_theme, apply_download_colors, apply_windows_theme
from . import downloader

if current_platform == "android":
    from . import android

WIDGETS_MARGIN = 7
WINDOW_WIDTH = 500
WINDOW_HEIGHT = 600

BACKGROUND = "#101010"
SURFACE = "#25211E"
TEXT = "#FFF4E8"
ORANGE = "#FF942B"
ORANGE_TEXT = "#1C1005"

BROWSER_CHOICES = ["Off", "Firefox", "Chrome", "Chromium", "Edge", "Brave"]

class TransferStopped(Exception):
    pass

def download_to_folder(function, folder, *args, **kwargs):
    if current_platform == "android":
        return android.download(function, folder, *args, **kwargs)
    path = function(*args, output_dir=folder, **kwargs)
    return path, str(path)

class Storage:
    def __init__(self, data_dir):
        data_dir.mkdir(parents=True, exist_ok=True)
        self.settings_path = data_dir / "data.json"
        self.thumbnails_dir = data_dir / "thumbnails"

    def get_data(self):
        try:
            with open(self.settings_path, "r", encoding="utf-8") as file:
                data = json.load(file)
                return data
        except FileNotFoundError:
            settings = {
                "browser": "Off",
                "save_path": None,
                "finished_download": []
            }
            with open(self.settings_path, "w", encoding="utf-8") as file:
                json.dump(settings, file, indent=4)
            return settings

    def write_data(self, new_data):
        with open(self.settings_path, "w", encoding="utf-8") as file:
            json.dump(new_data, file, indent=4, ensure_ascii=False)

    def save_download_history(self, downloaded_file):
        new_data = self.get_data()
        new_data["finished_download"].append(downloaded_file)
        self.write_data(new_data)

    def save_browser_choice(self, widget):
        new_data = self.get_data()
        new_data["browser"] = widget.value
        self.write_data(new_data)
        
class YouTubeDownloader(toga.App):

    async def on_exit(self):
        if self.download_lock.locked():
            await self.main_window.dialog(
                toga.InfoDialog(
                    "Download in progress",
                    "Please wait until the download is finished."
                )
            )
            return False

        return True

    def selected_browser(self):
        if current_platform == "android" or self.browser_box not in self.main_box.children:
            return None
        choice = self.browser_choice.value
        return choice.lower() if choice != "Off" else None

    async def show_download_error(self, error):
        message = str(error)
        if current_platform == "android" and "HTTP Error 403" in message:
            message = "YouTube denied access to this stream (403). Try again later or choose another format."
        if current_platform in ("linux", "windows") and "confirm you" in message.lower() and "bot" in message.lower():
            if self.browser_box not in self.main_box.children:
                self.main_box.insert(2, self.browser_box)
            message = (
                "YouTube asks you to sign in. Open the video in your browser, "
                "complete any sign-in prompt, then select that browser under "
                "Use browser sign-in and press Download again."
            )
        await self.main_window.dialog(toga.ErrorDialog("Download failed", message))

    def show_progress(self, data, row=None):
        """We pass the function, and yt-dlp simply calls it with a dictionary."""

        if row is not None and (row.path or row.subtitle in ("Failed", "Cancelling…")):
            return
        if data.get("status") == "finished" and row is not None:
            row.subtitle = "Processing…"
            if current_platform == "android":
                self.percent.text = ""
            elif backend == "toga_winforms":
                self.percent.text = "…"
        if data.get("status") != "downloading":
            return

        downloaded = data.get("downloaded_bytes", 0)
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if total:
            percent = downloaded / total * 100
            if current_platform == "android":
                percent = min(100, max(0, percent))
                self.download_progress.value = percent
                self.percent.text = f"{percent:.0f}%"
                if row.subtitle != "Downloading…":
                    row.subtitle = "Downloading…"
                return
            if backend == "toga_winforms":
                percent = min(100, max(0, percent))
                self.percent.text = f"{percent:.0f}%"
            self.download_progress.value = percent
            if row is not None:
                row.subtitle = f"Downloading {percent:.1f}%"

    def quality_choose_widget(self, qualities):
        """Show the available video qualities."""
        self.selection_quality.items = [str(i) for i in qualities]
        self.selection_quality.value = self.selection_quality.items[-1].value
        if self.selection_quality not in self.pick_quality_box.children:
            if current_platform == "android":
                self.pick_quality_box.add(self.quality_label)
            self.pick_quality_box.add(self.selection_quality)

    def remove_quality_widget(self, widget):
        """Hide the quality widget and reset the download button when the link changes."""

        if self.selection_quality in self.pick_quality_box.children:
            self.pick_quality_box.remove(self.selection_quality)
            self.download_btn.on_press = self.get_downloader_obj_inf
            self.download_btn.text = "Download"

        if current_platform == "android" and hasattr(self, "download_btn"):
            if self.quality_label in self.pick_quality_box.children:
                self.pick_quality_box.remove(self.quality_label)
            if self.download_btn.enabled:
                self.download_btn.text = "Download"

    def downloading_thumbnail(self, url, media_filename):
        if not url:
            return None

        try:
            response = requests.get(url, timeout=10)
        except requests.exceptions.RequestException:
            return None

        extensions = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
        extension = extensions.get(response.headers.get("Content-Type"))
        if not response.ok or not extension:
            return

        thumbnails_dir = self.storage.thumbnails_dir
        thumbnails_dir.mkdir(exist_ok=True)
        if current_platform == "android":
            try:
                return android.save_thumbnail(response.content, thumbnails_dir / f"{media_filename}.png")
            except Exception as error:
                print(f"Could not save thumbnail: {error}")
                return None
        if backend == "toga_qt" and extension == ".webp":
            from PySide6.QtGui import QImage

            thumbnail = thumbnails_dir / f"{media_filename}.png"
            image = QImage.fromData(response.content)
            if image.isNull() or not image.save(str(thumbnail)):
                return None
            return str(thumbnail)
        else:
            thumbnail = thumbnails_dir / f"{media_filename}{extension}"
            thumbnail.write_bytes(response.content)
            return str(thumbnail)

    async def download(self, widget=None, *, download_video=True):
        output_dir = self.get_download_dir()
        if output_dir is None:
            return

        # Receives a loop that processes window events
        loop = asyncio.get_running_loop()

        next_update = 0

        def report_progress(data):
            nonlocal next_update
            if cancel.is_set():
                raise TransferStopped
            if current_platform == "android" and data.get("status") == "downloading":
                now = android.monotonic()
                if now < next_update:
                    return
                next_update = now + 0.25
            # It asks the window loop to call self.show_progress in the window's thread.
            loop.call_soon_threadsafe(self.show_progress, data.copy(), row)

        browser = self.selected_browser()
        if download_video:
            quality = self.selection_quality.value
        link = self.link_input.value

        cancel = Event()
        source = (link, self.video_info) if current_platform == "android" else link
        extension = ".mp4" if download_video else ".mp3"
        row = self.download_history.data.insert(0, {
            "cancel_event": cancel,
            "title": f"{self.video_info["title"]}{extension}",
            "subtitle": "Waiting...",
            "path": None,
            "icon": toga.Icon.DEFAULT_ICON,
        })
        thumbnail_url = self.video_info.get("thumbnail")

        async with self.download_lock:
            if row not in self.download_history.data:
                return
            row.subtitle = "Preparing…"
            self.download_progress.value = 0
            progress_widget = self.download_progress
            if current_platform == "android" or backend == "toga_winforms":
                self.percent.text = "" if current_platform == "android" else "…"
                progress_widget = self.transfer_bar
            self.progress_bar_box.add(progress_widget)

            """Runs a regular function in a separate thread. This thread downloads the video, 
            while the window thread remains free to respond to clicks and draw the progress bar."""
            try:
                if download_video:
                    saved_path, location = await asyncio.to_thread(
                        download_to_folder, downloader.download_video, output_dir,
                        source,
                        quality,
                        on_progress=report_progress,
                        browser=browser
                    )
                else:
                    saved_path, location = await asyncio.to_thread(
                        download_to_folder, downloader.download_audio, output_dir,
                        source,
                        on_progress=report_progress,
                        browser=browser
                    )

                row.subtitle = "Saving thumbnail…"
                thumbnail_path = await asyncio.to_thread(
                    self.downloading_thumbnail,
                    thumbnail_url,
                    saved_path.name
                )

                obj = {
                    "title": saved_path.stem,
                    "type": saved_path.suffix,
                    "path": location,
                    "date": datetime.datetime.now().strftime("%Y.%m.%d - %H:%M"),
                    "thumbnail": thumbnail_path,
                }
                if download_video:
                    obj["quality"] = quality


                row.title = f"{saved_path.stem}{saved_path.suffix}"
                if download_video:
                    row.subtitle = f"{quality}p · {obj["date"]}"
                else:
                    row.subtitle = obj["date"]
                row.path = location

                if thumbnail_path:
                    row.icon = self.download_icon(thumbnail_path)
                self.storage.save_download_history(obj)

            except TransferStopped:
                self.download_history.data.remove(row)
            except Exception as error:
                if current_platform == "android":
                    self.last_lookup = None
                row.subtitle = "Failed"
                await self.show_download_error(error)
            finally:
                self.progress_bar_box.remove(progress_widget)

    async def get_downloader_obj_inf(self, widget):
        """Fetch video details, then show quality options for MP4 or download the audio."""
        link = self.link_input.value
        try:
            output_dir = self.get_download_dir()
            if not output_dir and current_platform == "android":
                android.choose_folder(self)
                return
            if output_dir:
                browser = self.selected_browser()
                self.download_btn.enabled = False
                self.download_btn.text = "Loading video info…"
                try:
                    if current_platform == "android":
                        self.selection.enabled = False
                        video_info = await android.video_info(self, link)
                    else:
                        video_info = await asyncio.to_thread(downloader.get_video_info, link, browser=browser)
                finally:
                    self.selection.enabled = True
                    self.download_btn.text = "Download"
                    self.download_btn.enabled = True
                if link != self.link_input.value:
                    await self.main_window.dialog(
                        toga.ErrorDialog("Link changed", "Please press Download again.")
                    )
                    return
                self.video_info = video_info
                video_audio_choice = self.selection.value

                if video_audio_choice in ("VIDEO/mp4", "▶ .mp4"):
                    qualities_list = downloader.get_available_video_qualities(self.video_info)
                    if not qualities_list:
                        await self.main_window.dialog(toga.ErrorDialog(
                            "No MP4 formats available",
                            "This video has no available MP4 quality options."
                        ))
                        return
                    self.quality_choose_widget(qualities_list)
                    self.download_btn.on_press = self.download
                    if current_platform == "android":
                        self.download_btn.text = "Download video"
                elif video_audio_choice in ("AUDIO/mp3", "♫ .mp3"):
                    #await self.download_audio(link, output_dir)
                    await self.download(download_video=False)

        except Exception as error:
            await self.show_download_error(error)

    def update_download_path_status(self, status):
        """Show if the download folder is valid."""
        if status:
            self.download_path_status.text = "✔"
            self.download_path_status.color = "#008000"
        else:
            self.download_path_status.text = "" if current_platform == "android" else "✗"
            self.download_path_status.color = "#FF8277"

    def get_download_dir(self):
        """Return the saved folder if it still exists."""
        path = self.storage.get_data()["save_path"]
        if current_platform == "android":
            name = android.folder_name(path)
            self.update_download_path_status(bool(name))
            self.download_path_input.text = name or ""
            return path if name else None
        if path and Path(path).is_dir():
            self.update_download_path_status(True)
            return path
        self.update_download_path_status(False)
        return None

    async def choose_save_dir(self, widget, **kwargs):
        """Open the folder manager and show the selected path."""
        if current_platform == "android":
            android.choose_folder(self)
            return
        choose_folder_dialog = toga.SelectFolderDialog("Choose a download folder")
        folder = await self.main_window.dialog(choose_folder_dialog)
        if folder is not None:
            new_data = self.storage.get_data()
            new_data["save_path"] = str(folder)
            self.storage.write_data(new_data)
            self.download_path_input.text = str(folder)
            self.update_download_path_status(True)

    async def open_downloaded_file(self, widget, row):
        try:
            path = row.path
            if path is None:
                await self.main_window.dialog(
                    toga.InfoDialog("File unavailable", "There is no completed file to open.")
                )
                return
            if current_platform == "android":
                android.open_file(self._impl.native, path)
                return
            if Path(path).is_file():
                if current_platform == "windows":
                    os.startfile(path)
                elif current_platform == "linux":
                    subprocess.Popen(["xdg-open", path])
            else:
                await self.main_window.dialog(toga.InfoDialog(
                    "Can't open file",
                    "the file no longer exists or has been moved."))
                # deleting an entry if the file no longer exists
                # new_data = self.storage.get_data()
                # for i in new_data["finished_download"]:
                #     if i["path"] == path:
                #         new_data["finished_download"].remove(i)
                #         self.storage.write_data(new_data)
                #         widget.data.remove(row)
                #         break
        except Exception:
            await self.main_window.dialog(
                toga.ErrorDialog(
                    "Unable to open file",
                    "Please check that a compatible media player is installed."
                )
            )

    def download_icon(self, thumbnail_path):
        if not thumbnail_path:
            return toga.Icon.DEFAULT_ICON
        path = Path(thumbnail_path)
        if not path.is_file():
            return toga.Icon.DEFAULT_ICON
        if backend == "toga_winforms" and path.suffix.lower() not in {".png", ".bmp", ".ico"}:
            from PIL import Image

            png = path.with_suffix(".png")
            try:
                if not png.is_file() or png.stat().st_mtime < path.stat().st_mtime:
                    with Image.open(path) as image:
                        image.convert("RGBA").save(png)
            except (OSError, ValueError):
                return toga.Icon.DEFAULT_ICON
            path = png
        return toga.Icon(path)

    def fill_download_history(self):
        history = self.storage.get_data()["finished_download"]
        for i in reversed(history):
            thumbnail_path = i.get("thumbnail")
            note = {
                "title": f"{i["title"]}{i["type"]}",
                "subtitle": i["date"],
                "path": i["path"],
                "icon": self.download_icon(thumbnail_path),
            }
            if i["type"] == ".mp4":
                note["subtitle"] = f"{i["date"]} - {i["quality"]}"
            self.download_history.data.append(note)

    def update_windows_history_actions(self, widget):
        selected = widget.selection is not None
        self.open_history_btn.enabled = selected
        self.cancel_history_btn.enabled = selected

    async def run_windows_history_action(self, widget):
        history = self.download_history
        row = history.selection
        if row is not None:
            action = self.open_downloaded_file if widget is self.open_history_btn else self.cancel_download
            await action(history, row)

    async def cancel_download(self, widget, row):
        if row.subtitle == "Waiting...":
            widget.data.remove(row)
        elif current_platform == "android" and not row.path and row.subtitle.startswith(("Preparing", "Downloading")):
            row.cancel_event.set()
            row.subtitle = "Cancelling…"
        elif row.path is None and row.subtitle != "Failed":
            await self.main_window.dialog(toga.InfoDialog(
                "Download in progress",
                "You can only cancel downloads that are still waiting in the queue."
            ))
        else:
            await self.main_window.dialog(toga.InfoDialog(
                "Download has already finished",
                "You can only cancel downloads that are still waiting in the queue."
            ))

    async def delete_download_history(self, widget):
        has_waiting_files = False
        for row in self.download_history.data:
            if row.subtitle == "Waiting...":
                has_waiting_files = True
                break
        if self.download_lock.locked() or has_waiting_files:
            await self.main_window.dialog(toga.InfoDialog(
                "Downloads in progress",
                "Please wait until all downloads are finished before clearing history."
            ))
        else:
            new_data = self.storage.get_data()
            new_data["finished_download"] = []
            self.storage.write_data(new_data)
            self.download_history.data = []

    def startup(self):
        data_dir = self.paths.data if current_platform == "android" else Path(__file__).parent
        self.storage = Storage(self.paths.data)

        self.storage.get_data()
        apply_default_theme()
        icon_default = ""
        self.download_lock = asyncio.Lock()

        if current_platform == "android":
            android.build_window(self)
            return

        self.main_box = toga.Box(
            direction=COLUMN, align_items="center", background_color=BACKGROUND,
        )

        self.download_path_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN, align_items="center")
        choose_save_folder_btn = toga.Button(
            "Choose folder", on_press=self.choose_save_dir, margin_right=WIDGETS_MARGIN, height=48,
            background_color=SURFACE, color=ORANGE, font_weight="bold", flex=1,
        )
        self.download_path_status = toga.Label("-", font_size=16, flex=1)
        self.download_path_input = toga.Label(
            text="", flex=3, color=TEXT, text_align="center")
        folder = self.get_download_dir()
        if current_platform != "android":
            self.download_path_input.text = folder or ""

        self.download_path_box.add(choose_save_folder_btn, self.download_path_input, self.download_path_status, )


        download_info_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        selection_colors = {} if backend == "toga_winforms" else {"background_color": SURFACE, "color": TEXT}
        self.selection = toga.Selection(
            items=["▶ .mp4", "♫ .mp3"],
            height=48, margin_right=WIDGETS_MARGIN, on_change=self.remove_quality_widget,
            **selection_colors,
        )
        self.link_input = toga.TextInput(
            placeholder="insert a link", flex=2, height=48, on_change=self.remove_quality_widget,
            background_color=SURFACE, color=TEXT,
        )
        download_info_box.add(self.selection, self.link_input)


        self.browser_choice = toga.Selection(
            items=BROWSER_CHOICES, value=self.storage.get_data()["browser"],
            on_change=self.storage.save_browser_choice, **selection_colors,
        )
        self.browser_box = toga.Box(direction=ROW, align_items="center", margin=WIDGETS_MARGIN)
        self.browser_box.add(toga.Label("Use browser sign-in", color=TEXT, margin_right=WIDGETS_MARGIN),
                        self.browser_choice)

        self.pick_quality_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        self.selection_quality = toga.Selection(height=48, **selection_colors)

        self.progress_bar_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        self.download_progress = toga.ProgressBar(max=100, value=0, background_color=SURFACE, color=TEXT)
        if backend == "toga_winforms":
            self.percent = toga.Label(
                "", width=52, text_align="right", color=ORANGE, font_family="Segoe UI", font_weight="bold",
            )
            self.transfer_bar = toga.Box(
                children=[self.download_progress, self.percent], direction=ROW, align_items="center",
            )

        self.download_btn_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        self.download_btn = toga.Button(
            "Download",
            on_press=self.get_downloader_obj_inf,
            width=216,
            height=48,
            background_color=ORANGE,
            color=ORANGE_TEXT,
            font_size=14,
            font_weight="bold",
        )
        self.download_btn_box.add(toga.Box(flex=2), self.download_btn, toga.Box(flex=2))

        self.download_history_box = toga.Box(direction=COLUMN, margin=WIDGETS_MARGIN, flex=1, align_items="center")
        self.download_history = toga.DetailedList(data=[], flex=1, margin_bottom=WIDGETS_MARGIN,
                                                  primary_action="Open", on_primary_action=self.open_downloaded_file,
                                                  secondary_action="Cancel", on_secondary_action=self.cancel_download,)
        self.fill_download_history()
        self.delete_history_btn = toga.Button("🗑︎ Clear downloads", background_color=SURFACE, color=ORANGE,
                                              width=150, on_press=self.delete_download_history)
        self.download_history_box.add(self.download_history)
        windows_buttons = ()
        if backend == "toga_winforms":
            self.open_history_btn = toga.Button(
                "Open", on_press=self.run_windows_history_action, enabled=False,
                background_color=SURFACE, color=TEXT, margin_right=WIDGETS_MARGIN,
            )
            self.cancel_history_btn = toga.Button(
                "Cancel", on_press=self.run_windows_history_action, enabled=False,
                background_color=SURFACE, color=TEXT, margin_right=WIDGETS_MARGIN,
            )
            self.delete_history_btn.text = "Clear history"
            windows_buttons = (self.open_history_btn, self.cancel_history_btn)
            self.download_history.on_select = self.update_windows_history_actions
            self.download_history_box.add(toga.Box(
                children=[*windows_buttons, self.delete_history_btn],
                direction=ROW, align_items="center",
            ))
        else:
            self.download_history_box.add(self.delete_history_btn)

        self.main_box.add(
            self.download_path_box, download_info_box, self.pick_quality_box, self.progress_bar_box,
            self.download_btn_box, self.download_history_box,
        )

        if current_platform in ("linux", "windows") and self.browser_choice.value != "Off":
            self.main_box.insert(2, self.browser_box)

        if backend == "toga_winforms":
            self.icon = Path(__file__).with_name("resources") / "windows-icon.png"
        self.main_window = toga.MainWindow(title=self.formal_name, size=(WINDOW_WIDTH, WINDOW_HEIGHT))
        self.main_window.content = self.main_box

        if current_platform != "android":
            #settings = toga.Command(None, text="Settings", tooltip="Configure program")

            about = self.commands[toga.Command.ABOUT]
            about.text = "About"
            if backend == "toga_winforms":
                about.icon = self.icon

            self.main_window.toolbar.add(about)

            self.commands.clear()

        if backend == "toga_winforms":
            self.loop.call_soon(lambda: apply_windows_theme(
                self.main_window,
                buttons=(choose_save_folder_btn, self.download_btn, *windows_buttons, self.delete_history_btn),
                primary_button=self.download_btn,
                selections=(self.selection, self.browser_choice, self.selection_quality),
                link_input=self.link_input,
                surface=SURFACE,
                text=TEXT,
            ))

        self.main_window.show()
        apply_download_colors(
            self.download_progress, self.download_history,
            surface=SURFACE, text=TEXT, accent=ORANGE, accent_text=ORANGE_TEXT,
        )

def main():
    return YouTubeDownloader(home_page="https://github.com/WinWinter01/YouTube-Downloader")
