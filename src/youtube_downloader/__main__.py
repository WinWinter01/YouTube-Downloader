from toga.platform import get_backend

from youtube_downloader.app import main

if __name__ == "__main__":
    app = main()
    app.main_loop()
    if get_backend() == "toga_qt":
        app.loop.close()
