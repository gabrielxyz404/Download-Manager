"""Entry point of the Windows program (Flow Downloads.exe)."""

import os
import sys
import time
import traceback


def _settings_folder() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "FlowDownloads")
    os.makedirs(folder, exist_ok=True)
    return folder


def _write(name: str, text: str, mode: str = "a") -> None:
    try:
        with open(os.path.join(_settings_folder(), name), mode, encoding="utf-8") as f:
            f.write(text)
    except OSError:
        pass


if os.environ.get("FLOWDL_DEBUG"):  # very first sign of life, before loading the app
    _write("debug.log", f"[launcher {os.getpid()} {time.strftime('%H:%M:%S')}] started {sys.argv} "
                        f"stderr={sys.stderr!r}\n")
    try:  # if it is still stuck after 20 s, write where every thread is
        import faulthandler
        _dump = open(os.path.join(_settings_folder(), "stacks.log"), "w", encoding="utf-8")
        faulthandler.dump_traceback_later(20, repeat=False, file=_dump)
    except OSError:
        pass


def main() -> int:
    if not getattr(sys, "frozen", False):  # run from the source folder (not the .exe)
        sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from flowdl import nativehost
    if nativehost.called_by_browser(sys.argv):  # the browser asks us to start (app was closed)
        return nativehost.serve()
    from flowdl.service import open_argument, run

    args = [a for a in sys.argv[1:] if a != "--background"]
    if args and args[0] == "--check-torrents":  # (build check: the torrent support loads in the .exe)
        return _check_torrents(args[1:])
    item = open_argument(sys.argv[1:])
    if item:  # a magnet link or a .torrent file opened in Windows
        run(open_item=item)
        return 0
    if args:  # command line use: "Flow Downloads.exe URL -o folder"
        from flowdl.cli import main as cli_main

        return cli_main(args)
    run(background="--background" in sys.argv[1:])
    return 0


def _check_torrents(args: list) -> int:
    """Install the torrent support into a test folder and start a session (the CI runs this
    on the built program: proves the module and the C++ runtime load inside the .exe)."""
    out = args[0] if args else "torrent-check.txt"
    try:
        from flowdl import torrent
        ok, msg = torrent.install()
        if ok:
            torrent.SESSION_OVERRIDES.update(enable_dht=False, enable_lsd=False, enable_upnp=False,
                                             enable_natpmp=False, listen_interfaces="127.0.0.1:0")
            torrent.session()
            msg += f" | sessão ok ({torrent.load().__version__})"
    except BaseException:
        ok, msg = False, traceback.format_exc()
    with open(out, "w", encoding="utf-8") as f:
        f.write(("OK " if ok else "FALHOU ") + msg)
    return 0 if ok else 1


try:
    code = main()
except SystemExit:
    raise
except BaseException:
    # Without a console an unhandled error would show a dialog and keep the program waiting
    # for a click forever, even when it was started in the background. Record it and stop.
    _write("crash.log", f"--- {time.strftime('%Y-%m-%d %H:%M:%S')}\n{traceback.format_exc()}\n")
    code = 1
sys.exit(code)
