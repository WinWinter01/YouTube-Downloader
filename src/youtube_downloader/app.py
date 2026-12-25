"""
Download video or audio from YouTube.
"""

import json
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

from .theme import apply_default_theme, apply_download_colors
from . import downloader

WIDGETS_MARGIN = 7
SETTINGS_PATH = Path(__file__).with_name("data.json")
THUMBNAILS_DIR = Path(__file__).with_name("thumbnails")

WINDOW_WIDTH = 500
WINDOW_HEIGHT = 600

BACKGROUND = "#101010"
SURFACE = "#25211E"
TEXT = "#FFF4E8"
ORANGE = "#FF942B"
ORANGE_TEXT = "#1C1005"

BROWSER_CHOICES = ["Off", "Firefox", "Chrome", "Chromium", "Edge", "Brave"]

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

    def get_data(self):
        try:
            with open(SETTINGS_PATH, "r", encoding="utf-8") as file:
                data = json.load(file)
                return data
        except FileNotFoundError:
            settings = {
                "browser": "Off",
                "save_path": None,
                "finished_download": []
            }
            with open(SETTINGS_PATH, "w", encoding="utf-8") as file:
                json.dump(settings, file, indent=4)
            return settings

    def write_data(self, new_data):
        with open(SETTINGS_PATH, "w", encoding="utf-8") as file:
            json.dump(new_data, file, indent=4, ensure_ascii=False)

    def save_download_history(self, downloaded_file):
        new_data = self.get_data()
        new_data["finished_download"].append(downloaded_file)
        self.write_data(new_data)

    def save_browser_choice(self, widget):
        new_data = self.get_data()
        new_data["browser"] = widget.value
        self.write_data(new_data)

    def selected_browser(self):
        if self.browser_box not in self.main_box.children:
            return None
        choice = self.browser_choice.value
        return choice.lower() if choice != "Off" else None

    async def show_download_error(self, error):
        message = str(error)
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

        if data.get("status") != "downloading":
            return

        downloaded = data.get("downloaded_bytes", 0)
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        if total:
            percent = downloaded / total * 100
            self.download_progress.value = percent
            if row is not None:
                row.subtitle = f"Downloading {percent:.1f}%"

    def quality_choose_widget(self, qualities):
        """Show the available video qualities."""
        self.selection_quality.items = [str(i) for i in qualities]
        self.selection_quality.value = self.selection_quality.items[-1].value
        self.pick_quality_box.add(self.selection_quality)

    def remove_quality_widget(self, widget):
        """Hide the quality widget and reset the download button when the link changes."""

        if self.selection_quality in self.pick_quality_box.children:
            self.pick_quality_box.remove(self.selection_quality)
            self.download_btn.on_press = self.get_downloader_obj_inf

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

        THUMBNAILS_DIR.mkdir(exist_ok=True)
        if backend == "toga_qt" and extension == ".webp":
            from PySide6.QtGui import QImage

            thumbnail = THUMBNAILS_DIR / f"{media_filename}.png"
            image = QImage.fromData(response.content)
            if image.isNull() or not image.save(str(thumbnail)):
                return None
            return str(thumbnail)
        else:
            thumbnail = THUMBNAILS_DIR / f"{media_filename}{extension}"
            thumbnail.write_bytes(response.content)
            return str(thumbnail)

    async def download_audio(self, link, output_dir):
        # Receives a loop that processes window events
        loop = asyncio.get_running_loop()

        def report_progress(data):
            # It asks the window loop to call self.show_progress in the window's thread.
            loop.call_soon_threadsafe(self.show_progress, data.copy(), row)

        browser = self.selected_browser()

        row = self.download_history.data.insert(0, {
            "title": f"{self.video_info["title"]}.mp3",
            "subtitle": "Waiting...",
            "path": None,
            "icon": toga.Icon.DEFAULT_ICON,
        })
        thumbnail_url = self.video_info.get("thumbnail")

        async with self.download_lock:
            if row not in self.download_history.data:
                return
            row.subtitle = "MP3 - Downloading 0%"
            self.download_progress.value = 0
            self.progress_bar_box.add(self.download_progress)
            try:
                    saved_path = await asyncio.to_thread(
                        downloader.download_audio,
                        link,
                        output_dir,
                        on_progress=report_progress,
                        browser=browser,
                    )
                    thumbnail_path = await asyncio.to_thread(
                        self.downloading_thumbnail,
                        thumbnail_url,
                        saved_path.name,
                    )

                    obj = {
                        "title": saved_path.stem,
                        "type": saved_path.suffix,
                        "path": str(saved_path),
                        "date": datetime.datetime.now().strftime("%Y.%m.%d - %H:%M"),
                        "thumbnail": thumbnail_path
                    }

                    row.title = f"{saved_path.stem}{saved_path.suffix}"
                    row.subtitle = obj["date"]
                    row.path = str(saved_path)
                    if thumbnail_path:
                        row.icon = toga.Icon(thumbnail_path)
                    self.save_download_history(obj)

            except Exception as error:
                row.subtitle = "Failed"
                await self.show_download_error(error)
            finally:
                self.progress_bar_box.remove(self.download_progress)

    async def download_video(self, widget):
        """Download the video at the selected quality."""

        output_dir = self.get_download_dir()
        if output_dir is None:
            return

        # Receives a loop that processes window events
        loop = asyncio.get_running_loop()

        def report_progress(data):
            # It asks the window loop to call self.show_progress in the window's thread.
            loop.call_soon_threadsafe(self.show_progress, data.copy(), row)

        link = self.link_input.value
        quality = self.selection_quality.value
        browser = self.selected_browser()

        row = self.download_history.data.insert(0, {
            "title": f"{self.video_info["title"]}.mp4",
            "subtitle": "Waiting...",
            "path": None,
            "icon": toga.Icon.DEFAULT_ICON,
        })
        thumbnail_url = self.video_info.get("thumbnail")
        async with self.download_lock:
            if row not in self.download_history.data:
                return
            row.subtitle = "MP4 - Downloading 0%"
            self.download_progress.value = 0
            self.progress_bar_box.add(self.download_progress)

            """Runs a regular function in a separate thread. This thread downloads the video, 
            while the window thread remains free to respond to clicks and draw the progress bar."""
            try:
                saved_path = await asyncio.to_thread(
                    downloader.download_video,
                    link,
                    quality,
                    output_dir,
                    on_progress=report_progress,
                    browser=browser,
                )
                thumbnail_path = await asyncio.to_thread(
                    self.downloading_thumbnail,
                    thumbnail_url,
                    saved_path.name,
                )

                obj = {
                    "title": saved_path.stem,
                    "type": saved_path.suffix,
                    "path": str(saved_path),
                    "date": datetime.datetime.now().strftime("%Y.%m.%d - %H:%M"),
                    "quality": quality,
                    "thumbnail": thumbnail_path
                }
                row.title = f"{saved_path.stem}{saved_path.suffix}"
                row.subtitle = f"{quality}p · {obj["date"]}"
                row.path = str(saved_path)
                if thumbnail_path:
                    row.icon = toga.Icon(thumbnail_path)
                self.save_download_history(obj)
            except Exception as error:
                row.subtitle = "Failed"
                await self.show_download_error(error)
            finally:
                self.progress_bar_box.remove(self.download_progress)

    async def get_downloader_obj_inf(self, widget):
        """Fetch video details, then show quality options for MP4 or download the audio."""
        link = self.link_input.value
        try:
            output_dir = self.get_download_dir()
            if output_dir:
                browser = self.selected_browser()
                video_info = await asyncio.to_thread(downloader.get_video_info, link, browser=browser)
                if link != self.link_input.value:
                    await self.main_window.dialog(
                        toga.ErrorDialog("Link changed", "Please press Download again.")
                    )
                    return
                self.video_info = video_info
                #self.thumbnail_path = self.downloading_thumbnail(video_info.get("thumbnail"), video_info.get("id"))
                video_audio_choice = self.selection.value

                if video_audio_choice == "VIDEO/mp4":
                    qualities_list = downloader.get_available_video_qualities(self.video_info)
                    if not qualities_list:
                        await self.main_window.dialog(toga.ErrorDialog(
                            "No MP4 formats available",
                            "This video has no available MP4 quality options."
                        ))
                        return
                    self.quality_choose_widget(qualities_list)
                    self.download_btn.on_press = self.download_video
                if video_audio_choice == "AUDIO/mp3":
                    await self.download_audio(link, output_dir)

        except Exception as error:
            await self.show_download_error(error)

    def update_download_path_status(self, status):
        """Show if the download folder is valid."""
        if status:
            self.download_path_status.text = "✔"
            self.download_path_status.color = "#008000"
        else:
            self.download_path_status.text = "✗"
            self.download_path_status.color = "#FF8277"

    def get_download_dir(self):
        """Return the saved folder if it still exists."""
        path = self.get_data()["save_path"]
        if path and Path(path).is_dir():
            self.update_download_path_status(True)
            return path
        self.update_download_path_status(False)
        return None

    async def choose_save_dir(self, widget, **kwargs):
        """Open the folder manager and show the selected path."""
        choose_folder_dialog = toga.SelectFolderDialog("Choose a download folder")
        folder = await self.main_window.dialog(choose_folder_dialog)
        if folder is not None:
            new_data = self.get_data()
            new_data["save_path"] = str(folder)
            self.write_data(new_data)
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
                # new_data = self.get_data()
                # for i in new_data["finished_download"]:
                #     if i["path"] == path:
                #         new_data["finished_download"].remove(i)
                #         self.write_data(new_data)
                #         widget.data.remove(row)
                #         break
        except Exception:
            await self.main_window.dialog(
                toga.ErrorDialog(
                    "Unable to open file",
                    "Please check that a compatible media player is installed."
                )
            )

    def fill_download_history(self):
        history = self.get_data()["finished_download"]
        for i in reversed(history):
            thumbnail_path = i.get("thumbnail")
            note = {
                "title": f"{i["title"]}{i["type"]}",
                "subtitle": i["date"],
                "path": i["path"],
                "icon": toga.Icon(thumbnail_path) if thumbnail_path else toga.Icon.DEFAULT_ICON,
            }
            if i["type"] == ".mp4":
                note["subtitle"] = f"{i["date"]} - {i["quality"]}"
            self.download_history.data.append(note)

    async def cancel_download(self, widget, row):
        if row.subtitle == "Waiting...":
            widget.data.remove(row)
        elif "Downloading" in row.subtitle:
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
            new_data = self.get_data()
            new_data["finished_download"] = []
            self.write_data(new_data)
            self.download_history.data = []

    def startup(self):
        self.get_data()
        apply_default_theme()
        icon_default = ""
        self.download_lock = asyncio.Lock()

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
            text=self.get_download_dir(), flex=3, color=TEXT, text_align="center")

        self.download_path_box.add(choose_save_folder_btn, self.download_path_input, self.download_path_status, )


        download_info_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        self.selection = toga.Selection(
            items=["VIDEO/mp4", "AUDIO/mp3"],
            height=48, background_color=SURFACE, color=TEXT,
            margin_right=WIDGETS_MARGIN, on_change=self.remove_quality_widget

        )
        self.link_input = toga.TextInput(
            placeholder="Video link", flex=2, height=48, on_change=self.remove_quality_widget,
            value="https://youtu.be/fXlRjbuXFSg?si=HBeFeMXUy7CvXAOU",
            background_color=SURFACE, color=TEXT,
        )
        download_info_box.add(self.selection, self.link_input)


        self.browser_choice = toga.Selection(
            items=BROWSER_CHOICES, value=self.get_data()["browser"],
            background_color=SURFACE, color=TEXT, on_change = self.save_browser_choice
        )
        self.browser_box = toga.Box(direction=ROW, align_items="center", margin=WIDGETS_MARGIN)
        self.browser_box.add(toga.Label("Use browser sign-in", color=TEXT, margin_right=WIDGETS_MARGIN),
                        self.browser_choice)

        self.pick_quality_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        self.selection_quality = toga.Selection(height=48, background_color=SURFACE, color=TEXT)

        self.progress_bar_box = toga.Box(direction=ROW, margin=WIDGETS_MARGIN)
        self.download_progress = toga.ProgressBar(max=100, value=0, background_color=SURFACE, color=TEXT)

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

        self.download_history_box = toga.Box(direction=COLUMN, margin=WIDGETS_MARGIN, flex=1)
        self.download_history = toga.DetailedList(data=[], flex=1, margin_bottom=WIDGETS_MARGIN,
                                                  primary_action="Open", on_primary_action=self.open_downloaded_file,
                                                  secondary_action="Cancel", on_secondary_action=self.cancel_download,)
        self.fill_download_history()
        self.delete_history_btn = toga.Button("🗑︎ Clear downloads", background_color=SURFACE, color=ORANGE,
                                              width=150, on_press=self.delete_download_history)
        self.download_history_box.add(self.download_history, self.delete_history_btn)

        self.main_box.add(
            self.download_path_box, download_info_box, self.pick_quality_box, self.progress_bar_box,
            self.download_btn_box, self.download_history_box,
        )

        if current_platform in ("linux", "windows") and self.browser_choice.value != "Off":
            self.main_box.insert(2, self.browser_box)

        self.main_window = toga.MainWindow(title=self.formal_name, size=(WINDOW_WIDTH, WINDOW_HEIGHT))
        self.main_window.content = self.main_box

        cmd1 = toga.Command(None, text="Settings", tooltip="Configure program", icon=icon_default)
        cmd2 = toga.Command(None, text="About", tooltip="Show info about program", icon=icon_default)
        self.commands.add(cmd1, cmd2)
        self.main_window.toolbar.add(cmd1, cmd2)

        self.commands.clear()
        self.main_window.show()
        apply_download_colors(
            self.download_progress, self.download_history,
            surface=SURFACE, text=TEXT, accent=ORANGE, accent_text=ORANGE_TEXT,
        )

def main():
    return YouTubeDownloader()
