<p align="center">
  <img src="assets/logo.png" alt="YouTube Downloader logo" width="100">
</p>

<h1 align="center">YouTube Downloader</h1>

<p align="center">
  A simple GUI app for downloading MP4 videos from YouTube or saving audio as MP3.
</p>

## Screenshots

| Arch Linux | Android | Windows |
| :---: | :---: | :---: |
| <img src="assets/archlinux.png" alt="YouTube Downloader on Arch Linux" height="400"> | <img src="assets/android.jpg" alt="YouTube Downloader on Android" height="400"> | <img src="assets/windows.jpg" alt="YouTube Downloader on Windows" height="400"> |

## Downloads

Choose the file for your platform from [GitHub Releases](https://github.com/WinWinter01/YouTube-Downloader/releases).

- **Arch Linux x86-64** — `.pkg.tar.zst`
- **Ubuntu 24.04 x64** — `.deb` (installation and startup tested in Docker)
- **Linux x86-64** — `.AppImage`
- **Android** — `.apk`
- **Windows x64** — `.msi`

> [!IMPORTANT]
> I originally built this app for personal use. Some features may behave differently depending on your system. There is no fixed update schedule.

## Built with

- [BeeWare](https://beeware.org/) — app interface and packaging.
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) — media downloads.
- [FFmpeg](https://ffmpeg.org/) — merging video and audio tracks and converting audio to MP3.

## Source layout

```text
src/youtube_downloader/
├── app.py         # Desktop interface and download flow
├── downloader.py  # Media downloads with yt-dlp
├── android.py     # Android interface and file saving
└── theme.py       # Desktop colors and widget styling
```

## License

[MIT License](LICENSE)
