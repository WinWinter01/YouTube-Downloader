from copy import deepcopy
from yt_dlp.utils import DownloadError
import platform
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from yt_dlp import YoutubeDL

OUTPUT_TEMPLATE = "%(title)s.%(ext)s"

def bundled_tool_options():
    if hasattr(sys, "getandroidapilevel"):
        from .android import tool_options
        return tool_options()

    machine = platform.machine().lower()
    if sys.platform == "linux" and machine == "x86_64":
        folder = "linux-x86_64"
        suffix = ""
    elif sys.platform == "win32" and machine in {"amd64", "x86_64"}:
        folder = "windows-x86_64"
        suffix = ".exe"
    else:
        return {}

    tools_dir = Path(__file__).resolve().with_name("native_tools") / folder
    ffmpeg = tools_dir / f"ffmpeg{suffix}"
    ffprobe = tools_dir / f"ffprobe{suffix}"
    deno = tools_dir / f"deno{suffix}"

    options = {}
    if ffmpeg.is_file() and ffprobe.is_file():
        options["ffmpeg_location"] = str(tools_dir)
    if deno.is_file():
        options["js_runtimes"] = {"deno": {"path": str(deno)}}

    return options

def youtube_options(browser=None):
    options = {"noplaylist": True, **bundled_tool_options()}
    if browser:
        options["cookiesfrombrowser"] = (browser,)
    return options

def get_video_info(url, browser=None):
    with YoutubeDL(youtube_options(browser)) as ydl:
        return ydl.extract_info(url, download=False)

def get_available_video_qualities(video_info):
    """Return the available MP4 heights."""
    qualities = set()

    for fmt in video_info["formats"]:
        height = fmt.get("height")
        has_video = fmt.get("vcodec") not in (None, "none")
        if height is not None and fmt.get("ext") == "mp4" and has_video:
            qualities.add(height)

    return sorted(qualities)

def _save_numbered_file(filename, output_dir):
    source = Path(filename)
    target = output_dir / source.name
    number = 1
    while True:
        try:
            # Claim the name without overwriting an existing file.
            with target.open("xb"):
                pass
        except OSError as error:
            if not isinstance(error, FileExistsError) and not target.is_dir():
                raise
            target = output_dir / f"{source.stem} ({number}){source.suffix}"
            number += 1
        else:
            break

    try:
        source.replace(target)
    except OSError:
        target.unlink(missing_ok=True)
        raise
    print(f"Saved to: {target}")
    return target


def _download_with_numbered_names(url, output_dir, options):
    if isinstance(url, tuple):
        link, info = url
        try:
            return _save_download(info, output_dir, options.copy())
        except DownloadError as error:
            if "HTTP Error 403" not in str(error):
                raise
            if options["format"] == "ba":
                options["format"] = "ba[ext=m4a]/ba"
            return _save_download(link, output_dir, options)
    return _save_download(url, output_dir, options)


def _save_download(source, output_dir, options):
    output_dir = Path(output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    saved_files = []
    with TemporaryDirectory(prefix=".wwdownload-", dir=output_dir) as work_dir:
        options["paths"] = {"home": work_dir}
        options["post_hooks"] = [
            lambda filename: saved_files.append(_save_numbered_file(filename, output_dir))
        ]
        with YoutubeDL(options) as ydl:
            if isinstance(source, dict):
                info = deepcopy(source)
                for key in ("requested_formats", "requested_downloads", "url"):
                    info.pop(key, None)
                ydl.process_ie_result(info, download=True)
            else:
                ydl.download([source])
    if not saved_files:
        raise RuntimeError("No file was saved.")
    return saved_files[-1]


def download_video(URL, quality, output_dir, on_progress=None, *, browser=None):
    format_selector = (
        f"b[height={quality}][ext=mp4]"
        f"/bv[height={quality}][ext=mp4]+ba[ext=m4a]"
    )

    options = {
        **youtube_options(browser),
        "format": format_selector,
        "merge_output_format": "mp4",
        "outtmpl": {"default": OUTPUT_TEMPLATE},
        "overwrites": False,
    }
    if on_progress is not None:
        options["progress_hooks"] = [on_progress]
    return _download_with_numbered_names(URL, output_dir, options)

def download_audio(URL, output_dir, on_progress=None, *, browser=None):
    options = {
        **youtube_options(browser),
        "format": "ba",
        "outtmpl": {"default": OUTPUT_TEMPLATE},
        "overwrites": False,
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3"},
        ],
    }
    if on_progress is not None:
        options["progress_hooks"] = [on_progress]
    return _download_with_numbered_names(URL, output_dir, options)

def main():
    active = True
    OUTPUT_DIR = None
    while active:
        if OUTPUT_DIR is None:
            OUTPUT_DIR = input("Enter the download folder: ").strip()
            print(OUTPUT_DIR)
        URL = input("Enter the link or q: ")
        if URL == "q":
            break
        try:
            video_info = get_video_info(URL)

            choice = input("VIDEO/AUDIO: ")
            if choice.lower() == "video":
                qualities_list = get_available_video_qualities(video_info)
                for p in range(len(qualities_list)):
                    print(f"{p+1} - {qualities_list[p]}p")

                chosen_quality = int(input("Select resolution by number: ")) - 1
                download_video(URL, qualities_list[chosen_quality], OUTPUT_DIR)
            elif choice.lower() == "audio":
                download_audio(URL, OUTPUT_DIR)
            else:
                print("Error")

        except Exception as error:
            print(error)

if __name__ == "__main__":
    main()
