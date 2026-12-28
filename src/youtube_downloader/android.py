"""Android storage access framework and packaged media tools."""
import os
import asyncio
from time import monotonic
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory

from android.app import Activity
from android.content import Intent
from android.net import Uri
from android.provider import DocumentsContract
from com.chaquo.python import Python

ACCESS = Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION


def context():
    return Python.getPlatform().getApplication()


def tool_options():
    application = context()
    from com.yausername.ffmpeg import FFmpeg

    from com.yausername.youtubedl_android import YoutubeDL

    YoutubeDL.getInstance().init(application)
    FFmpeg.getInstance().init(application)
    libraries = Path(application.getApplicationInfo().nativeLibraryDir)
    packages = Path(application.getNoBackupFilesDir().getAbsolutePath()) / "youtubedl-android/packages"
    # FFmpeg also links to libraries distributed with the Android Python runtime.
    paths = [str(packages / tool / "usr/lib") for tool in ("ffmpeg", "python")]
    paths.append(str(libraries))
    existing_path = os.environ.get("LD_LIBRARY_PATH", "")
    paths.extend(path for path in existing_path.split(os.pathsep) if path and path not in paths)
    os.environ["LD_LIBRARY_PATH"] = os.pathsep.join(paths)
    return {
        "noprogress": True,
        "ffmpeg_location": str(libraries / "libffmpeg.so"),
        "js_runtimes": {"quickjs": {"path": str(libraries / "libqjs.so")}},
    }


class LookupLogger:
    def __init__(self, update):
        self.update = update

    def debug(self, message):
        print(message)
        if "Solving JS challenges" in message:
            self.update("Processing player…")
        elif "Downloading m3u8" in message:
            self.update("Reading video formats…")
        elif "Downloading webpage" in message:
            self.update("Loading video info…")

    warning = error = print


def warm_up():
    """Initialize local tools before the first link is submitted."""
    from .downloader import YoutubeDL, youtube_options

    try:
        with YoutubeDL(youtube_options()) as ydl:
            ydl.get_info_extractor("Youtube")
    except Exception as error:
        print(f"Background initialization skipped: {error}")


def lookup(link, update):
    from .downloader import YoutubeDL, youtube_options
    from yt_dlp.version import __version__

    cache = Path(str(context().getCacheDir().getAbsolutePath())) / "yt-dlp" / __version__
    # The bundled yt-dlp disables this cache because it has no eviction policy.
    try:
        from yt_dlp.extractor.youtube.jsc._builtin.quickjs import QuickJSJCP
        QuickJSJCP._ENABLE_PREPROCESSED_PLAYER_CACHE = True
        files = (cache / "challenge-solver").glob("player*.json")
        for old in sorted(files, key=lambda path: path.stat().st_mtime, reverse=True)[3:]:
            old.unlink()
    except (ImportError, OSError) as error:
        print(f"Player cache: {error}")

    options = youtube_options()
    options.update(cachedir=str(cache), logger=LookupLogger(update), quiet=True)
    with YoutubeDL(options) as ydl:
        return ydl.extract_info(link, download=False)


async def video_info(app, link):
    field = app.link_input._impl.native
    keyboard = field.getContext().getSystemService("input_method")
    keyboard.hideSoftInputFromWindow(field.getWindowToken(), 0)
    cached = getattr(app, "last_lookup", None)
    if cached and cached[0] == link and monotonic() - cached[1] < 120:
        return cached[2]

    loop = asyncio.get_running_loop()
    bar = app.lookup_progress
    app.progress_bar_box.add(bar)
    bar.start()
    app.download_btn.text = "Connecting to YouTube…"
    started = monotonic()

    def update(message):
        loop.call_soon_threadsafe(setattr, app.download_btn, "text", message)

    try:
        await app.tools_ready
        info = await asyncio.to_thread(lookup, link, update)
        print(f"Video lookup took {monotonic() - started:.2f}s")
        if not info.get("is_live") and info.get("formats"):
            app.last_lookup = (link, monotonic(), info)
        return info
    finally:
        bar.stop()
        app.progress_bar_box.remove(bar)


def document_name(uri):
    resolver = context().getContentResolver()
    cursor = resolver.query(uri, ["_display_name"], None, None, None)
    if cursor is None:
        raise OSError("Storage is unavailable.")
    try:
        if not cursor.moveToFirst():
            raise OSError("File or folder no longer exists.")
        return str(cursor.getString(0))
    finally:
        cursor.close()


def root_uri(address):
    tree = Uri.parse(address)
    return DocumentsContract.buildDocumentUriUsingTree(tree, DocumentsContract.getTreeDocumentId(tree))


def folder_name(address):
    if address:
        try:
            return document_name(root_uri(address))
        except Exception as error:
            print(f"Folder unavailable: {error}")
    return None


def choose_folder(app):
    def selected(result_code, data):
        if result_code != Activity.RESULT_OK or data is None:
            return
        try:
            uri = data.getData()
            resolver = context().getContentResolver()
            resolver.takePersistableUriPermission(uri, ACCESS)
            address = str(uri.toString())
            name = document_name(root_uri(address))
            settings = app.storage.get_data()
            settings["save_path"] = address
            app.storage.write_data(settings)
            app.download_path_input.text = name
            app.update_download_path_status(True)
        except Exception as error:
            print(f"Folder selection failed: {error}")
            app.download_path_input.text = "Choose a writable folder"
            app.update_download_path_status(False)

    intent = Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
    intent.addFlags(ACCESS | Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION)
    app._impl.start_activity(intent, on_complete=selected)


def export_file(address, path):
    resolver = context().getContentResolver()
    mime = "audio/mpeg" if path.suffix == ".mp3" else "video/mp4"
    uri = DocumentsContract.createDocument(resolver, root_uri(address), mime, path.name)
    if uri is None:
        raise OSError("Choose a writable folder.")
    try:
        name = document_name(uri)
        descriptor = resolver.openFileDescriptor(uri, "w")
        if descriptor is None:
            raise OSError("Cannot write to the selected folder.")
        with os.fdopen(descriptor.detachFd(), "wb") as target, path.open("rb") as source:
            copyfileobj(source, target)
        return Path(name), str(uri.toString())
    except Exception:
        try:
            DocumentsContract.deleteDocument(resolver, uri)
        except Exception as error:
            print(f"Could not remove incomplete document: {error}")
        raise


def download(function, address, *args, **kwargs):
    cache = str(context().getCacheDir().getAbsolutePath())
    with TemporaryDirectory(dir=cache) as directory:
        path = function(*args, output_dir=directory, **kwargs)
        return export_file(address, path)


def open_file(activity, address):
    uri = Uri.parse(address)
    from android.os import Build
    from android.provider import MediaStore

    resolver = context().getContentResolver()
    mime = resolver.getType(uri)
    if address.lower().endswith(".mp3"):
        mime = "audio/mpeg"
        if Build.VERSION.SDK_INT >= 29:
            try:
                media = MediaStore.getMediaUri(activity, uri)
                if media is not None:
                    # Only use a media URI we can actually grant to the player.
                    descriptor = resolver.openFileDescriptor(media, "r")
                    if descriptor is not None:
                        descriptor.close()
                        uri = media
            except Exception as error:
                print(f"MediaStore unavailable: {error}")
    intent = Intent(Intent.ACTION_VIEW)
    intent.setDataAndType(uri, mime)
    intent.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    activity.startActivity(intent)


def save_thumbnail(content, path):
    from android.graphics import Bitmap, BitmapFactory
    from java.io import FileOutputStream

    image = BitmapFactory.decodeByteArray(content, 0, len(content))
    if image is None:
        return None
    width = min(192, image.getWidth())
    height = max(1, width * image.getHeight() // image.getWidth())
    icon = Bitmap.createScaledBitmap(image, width, height, True)
    stream = FileOutputStream(str(path))
    try:
        if icon.compress(Bitmap.CompressFormat.PNG, 100, stream):
            return str(path)
    finally:
        stream.close()
    return None


from android.view import View
from java import dynamic_proxy


class RowAction(dynamic_proxy(View.OnClickListener)):
    def __init__(self, history, row):
        super().__init__()
        self.history = history
        self.row = row

    def onClick(self, view):
        action = self.history.on_primary_action if self.row.path else self.history.on_secondary_action
        action(row=self.row)


def style_history(history):
    """Style each native row after Toga creates or refreshes it."""
    from android import R
    import toga
    from android.text import TextUtils
    from android.graphics import Color

    from android.widget import Button, RelativeLayout

    impl = history._impl
    make_row = impl._make_row

    def render(container, index, row):
        make_row(container, index, row)
        view = container.getChildAt(container.getChildCount() - 1)
        if row.icon is toga.Icon.DEFAULT_ICON:
            icon = view.getChildAt(0)
            icon.setImageResource(R.drawable.ic_media_play)
            icon.setColorFilter(Color.parseColor("#FF983F"))
        labels = view.getChildAt(1)
        for i, size, color in [(0, 15, "#FFF6EE"), (1, 12, "#BAAFA6")]:
            label = labels.getChildAt(i)
            label.setSingleLine(True)
            label.setEllipsize(TextUtils.TruncateAt.END)
            label.setTextSize(float(size))
            label.setTextColor(Color.parseColor(color))

        if row.subtitle in ("Failed", "Processing…", "Saving thumbnail…", "Cancelling…"):
            return
        width = impl.scale_in(82)
        margins = labels.getLayoutParams()
        margins.rightMargin = width
        labels.setLayoutParams(margins)
        button = Button(impl._native_activity)
        button.setAllCaps(False)
        button.setText("Open" if row.path else "Cancel")
        button.setTextColor(Color.parseColor("#FF983F"))
        button.setPadding(0, 0, 0, 0)
        button.setOnClickListener(RowAction(history, row))
        params = RelativeLayout.LayoutParams(width, impl.scale_in(48))
        params.addRule(RelativeLayout.ALIGN_PARENT_RIGHT)
        params.addRule(RelativeLayout.CENTER_VERTICAL)
        view.addView(button, params)

    impl._make_row = render


def browse(app, url):
    app._impl.native.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))


async def check_update(app):
    import toga
    from . import releases

    try:
        tag = await asyncio.to_thread(releases.newer_release, app.version)
    except (releases.requests.RequestException, ValueError, AttributeError) as error:
        print(f"Update check skipped: {error}")
        return
    if tag and await app.main_window.dialog(toga.ConfirmDialog(
        "Update available", f"Version {tag} is available. Open GitHub Releases?"
    )):
        browse(app, releases.PAGE)


def build_window(app):
    import toga
    from toga.style.pack import COLUMN, ROW
    from android.graphics import Color
    from android.graphics.drawable import GradientDrawable

    orange = "#FF983F"
    surface = "#272524"
    text = "#FFF6EE"
    background = "#000000"
    density = context().getResources().getDisplayMetrics().density

    def rounded(widget, color):
        native = widget._impl.native
        shape = GradientDrawable()
        shape.setColor(Color.parseColor(color))
        shape.setCornerRadius(12 * density)
        native.setBackground(shape)
        if isinstance(widget, toga.Button):
            native.setAllCaps(False)
            native.setElevation(0.0)

    app.main_box = toga.Box(direction=COLUMN, background_color=background, margin=16, flex=1)
    heading = toga.Label("YouTube Downloader", font_size=20, font_weight="bold",
                         color=text, margin_bottom=18)
    app.pick_quality_box = toga.Box(direction=ROW, align_items="center")
    app.selection_quality = toga.Selection(height=48, flex=1, margin_left=12,
                                           background_color="#513016", color=text, margin_bottom=12)
    app.quality_label = toga.Label("Video quality", color=orange, font_weight="bold", margin_bottom=12)
    app.selection = toga.Selection(items=["VIDEO/mp4", "AUDIO/mp3"], height=48, margin_bottom=12,
                                   background_color=surface, color=text,
                                   on_change=app.remove_quality_widget)
    for selector in (app.selection, app.selection_quality):
        from android.graphics.drawable import LayerDrawable
        native = selector._impl.native
        arrow = native.getBackground()
        rounded(selector, surface if selector is app.selection else "#513016")
        native.setBackground(LayerDrawable([native.getBackground(), arrow]))
    app.link_input = toga.TextInput(placeholder="Paste YouTube link", height=52,
                                    margin_bottom=12, color=text, on_change=app.remove_quality_widget)
    rounded(app.link_input, surface)
    inset = round(14 * density)
    app.link_input._impl.native.setPadding(inset, 0, inset, 0)

    folder = toga.Box(direction=ROW, align_items="center", margin_bottom=14)
    choose = toga.Button("Choose folder", on_press=app.choose_save_dir, height=48, width=146,
                         font_weight="bold", color=orange)
    rounded(choose, surface)
    app.download_path_input = toga.Label("", flex=1, color=text, margin_left=12)
    app.download_path_status = toga.Label("", width=24, font_size=14)
    folder.add(choose, app.download_path_input, app.download_path_status)
    app.get_download_dir()

    app.download_btn = toga.Button("Download", height=52, color="#241307",
                                   font_size=15, font_weight="bold", on_press=app.get_downloader_obj_inf)
    rounded(app.download_btn, orange)
    app.progress_bar_box = toga.Box(direction=COLUMN, margin_top=8)
    app.lookup_progress = toga.ProgressBar(max=None, height=12)
    app.download_progress = toga.ProgressBar(max=100, value=0, height=12, flex=1)
    app.percent = toga.Label("", width=54, text_align="right", color=orange)
    app.transfer_bar = toga.Box(children=[app.download_progress, app.percent],
                                direction=ROW, align_items="center")
    app.download_history = toga.DetailedList(data=[], flex=1,
        primary_action="Open", on_primary_action=app.open_downloaded_file,
        secondary_action="Cancel", on_secondary_action=app.cancel_download)
    style_history(app.download_history)
    app.fill_download_history()
    async def about(widget):
        if await app.main_window.dialog(toga.ConfirmDialog(
            app.formal_name, f"Version {app.version}\n© WinWinter01\n\nOpen project on GitHub?"
        )):
            browse(app, app.home_page)

    clear = toga.Button("Clear history", on_press=app.delete_download_history,
                        color=orange, height=48, font_size=12, flex=1)
    info = toga.Button("About", on_press=about, color=orange, height=48, font_size=12, flex=1)
    rounded(clear, surface)
    rounded(info, surface)
    footer = toga.Box(children=[clear, info], direction=ROW, gap=12, margin_top=12)
    app.main_box.add(heading, app.link_input, app.selection, folder, app.pick_quality_box,
                     app.download_btn, app.progress_bar_box, app.download_history, footer)
    app.main_window = toga.MainWindow(title=app.formal_name)
    app.main_window.content = toga.Box(children=[app.main_box], direction=COLUMN, background_color=background)
    app.main_window.show()
    app._impl.native.getSupportActionBar().hide()
    app.update_task = app.loop.create_task(check_update(app))
    app.tools_ready = app.loop.run_in_executor(None, warm_up)
