import threading
import webbrowser

import uvicorn


def open_browser() -> None:
    webbrowser.open("http://127.0.0.1:8000")


def main() -> None:
    threading.Timer(1.5, open_browser).start()
    uvicorn.run("candordb.main:app", host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
