"""Start LabelPrint Studio.

    python run.py              start the server and open the app window; closing the window stops the server
    python run.py --server     server only (development)
    python run.py --open FILE  open an editable copy of a DLabel .ddl file
    python run.py --register-ddl  register the Windows .ddl open handler
    python run.py --stop       stop every running part of the app (any installation), e.g. before deleting its folder
    python run.py --port 8804 --data D:\\labels    custom port and data folder
"""
import json
import base64
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import urllib.error
import webbrowser
from pathlib import Path
from urllib.parse import quote, urlencode

ROOT = Path(__file__).resolve().parent
START_DIR = Path.cwd()
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.chdir(ROOT)

from app import dlabel, meta, procs  # noqa: E402
from app.server import serve  # noqa: E402


def _arg(name: str, default: str) -> str:
    """'--port 8804' or '--data D:\\x' on the command line; else the LABEL_PORT / LABEL_DATA variable; else default."""
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return os.environ.get("LABEL_" + name.strip("-").upper(), default)


def data_dir() -> Path:
    """`data` next to the app (portable); %LOCALAPPDATA%\\LabelPrintStudio if that folder is read-only."""
    explicit = _arg("--data", "")
    if explicit:
        return Path(explicit)
    local = ROOT / "data"
    try:
        local.mkdir(exist_ok=True)
        probe = local / ".write-test"
        probe.write_text("ok", encoding="ascii")
        probe.unlink()
        return local
    except OSError:
        return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / meta.APP_ID


def health(port: int) -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return json.loads(r.read().decode())
    except Exception:
        return None


def profile_dir() -> Path:
    """The app window's own browser profile: it runs apart from the user's browser and fully exits when closed."""
    explicit = _arg("--profile", "")
    if explicit:
        return Path(explicit)
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / meta.APP_ID / "browser"


def open_window(url: str):
    """A separate app window (Edge or Chrome in --app mode), returned as its process; otherwise the default browser."""
    candidates = [
        os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
        shutil.which("msedge") or "",
        shutil.which("chrome") or "",
    ]
    profile = profile_dir()
    profile.mkdir(parents=True, exist_ok=True)
    for exe in candidates:
        if exe and os.path.isfile(exe):
            # Started outside the app folder, so the browser never holds that folder open
            return subprocess.Popen([exe, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                                     "--no-default-browser-check", "--disable-background-mode", "--hide-crash-restore-bubble",
                                     "--start-maximized"],
                                    cwd=str(profile))
    webbrowser.open(url)
    return None


def stop_all():
    """`run.py --stop`: end every running part of the app, of any installation or version."""
    print(f"Stopping {meta.APP_NAME}...")
    found = procs.find()
    labels = {"server": "server", "window": "app window", "old-window": "app window of an older version (Microsoft Edge or Chrome)"}
    for p in procs.stop(found):
        print(f"  stopped: {labels[p['kind']]} (process {p['pid']}){'  ' + p['install'] if p['install'] else ''}")
    if not found:
        print("Nothing of the app is running.")
    else:
        print("Done. The app folder can now be moved or deleted.")


def replace_other(port: int) -> bool:
    """Stop a server of another installation or version that holds this port; True when the port is free again."""
    pid = procs.listening_pid(port)
    if pid is None or pid not in {p["pid"] for p in procs.find() if p["kind"] == "server"}:
        return False
    procs.stop([{"pid": pid}])
    for _ in range(50):
        if health(port) is None:
            return True
        time.sleep(0.1)
    return False


def same_app(h: dict) -> bool:
    """A server of this very installation and version."""
    return (h.get("name") == meta.APP_NAME and h.get("version") == meta.VERSION
            and os.path.normcase(h.get("root") or "") == os.path.normcase(str(ROOT)))


def ddl_argument(args):
    if "--open" in args:
        index = args.index("--open") + 1
        return args[index] if index < len(args) else ""
    return args[0] if len(args) == 1 and args[0].lower().endswith(".ddl") else None


def ddl_url(url, path):
    path = Path(path)
    if path.suffix.lower() != ".ddl" or path.stat().st_size > dlabel.MAX_BYTES:
        raise ValueError("请选择可读取的 DLabel .ddl 文件。")
    payload = {"filename": path.name, "data": base64.b64encode(path.read_bytes()).decode("ascii"), "launch": True}
    req = urllib.request.Request(url + "api/dlabel/open", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as response:
        return url + "?open=ddl#" + urlencode({"ddl": json.load(response)["token"]})


def report_error(message):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(message), meta.APP_NAME, 0x10)
    else:
        print(message, file=sys.stderr)


def register_ddl():
    import winreg
    import ctypes

    exe = Path(sys.executable)
    windowed = exe.with_name("pythonw.exe")
    exe = windowed if windowed.exists() else exe
    command = f'"{exe}" "{ROOT / "run.py"}" --open "%1"'
    progid = "LabelPrintStudio.DLabel"
    capabilities = r"Software\LabelPrintStudio\Capabilities"

    def register(key, name, value, value_type=winreg.REG_SZ):
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as handle:
            winreg.SetValueEx(handle, name, 0, value_type, value)

    classes = "Software\\Classes\\" + progid
    register(classes, "", "DLabel label")
    register(classes, "FriendlyTypeName", "DLabel label")
    register(classes + r"\Application", "ApplicationName", meta.APP_NAME)
    register(classes + r"\DefaultIcon", "", f'"{ROOT / "app" / "icon.ico"}",0')
    register(classes + r"\shell\open\command", "", command)
    register(r"Software\Classes\.ddl\OpenWithProgids", progid, b"", winreg.REG_NONE)
    register(capabilities, "ApplicationName", meta.APP_NAME)
    register(capabilities, "ApplicationDescription", "Open, edit and print DLabel files.")
    register(capabilities + r"\FileAssociations", ".ddl", progid)
    register(r"Software\RegisteredApplications", meta.APP_NAME, capabilities)
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)


def main():
    if "--register-ddl" in sys.argv:
        if sys.platform == "win32":
            register_ddl()
            os.startfile("ms-settings:defaultapps?registeredAppUser=" + quote(meta.APP_NAME))
        return
    if "--stop" in sys.argv:
        stop_all()
        return
    server_only = "--server" in sys.argv
    dlabel_file = ddl_argument(sys.argv[1:])
    if dlabel_file is not None:
        if not dlabel_file:
            report_error("请选择一个 DLabel .ddl 文件。")
            return
        dlabel_file = START_DIR / dlabel_file

    def open_document(url):
        try:
            return open_window(ddl_url(url, dlabel_file) if dlabel_file is not None else url)
        except (OSError, ValueError, KeyError) as exc:
            message = str(exc)
            if isinstance(exc, urllib.error.HTTPError):
                try:
                    message = json.load(exc).get("error") or message
                except ValueError:
                    pass
            report_error(message)
            return None
    port = int(_arg("--port", "8803"))
    # Reuse a running copy of this app; replace one of another folder or version (such as an older copy still
    # running); skip ports taken by anything else
    for _ in range(10):
        h = health(port)
        if h is None:
            break
        if same_app(h) and (dlabel_file is None or h.get("dlabel")):
            if not server_only:
                open_document(f"http://127.0.0.1:{port}/")
            return
        if replace_other(port):
            break
        port += 1
    url = f"http://127.0.0.1:{port}/"
    data = data_dir()
    if server_only:
        print(f"{meta.APP_NAME} {meta.VERSION}: {url} (data: {data})")
        serve(data, port=port)
        return

    closed = threading.Event()

    def opener():
        # An app window still open from an earlier start has lost its server; it is closed so the new window gets
        # a browser of its own (one an older version started could keep that version's folder in use)
        procs.stop([p for p in procs.find() if p["kind"] == "window"])
        for _ in range(50):
            if health(port):
                break
            time.sleep(0.1)
        proc = open_document(url)
        if proc is None:
            return
        started = time.time()
        proc.wait()
        # A browser that hands the window to an instance already running exits at once; then the window's pings decide
        if time.time() - started > 5:
            closed.at = time.time()
            closed.set()
    threading.Thread(target=opener, daemon=True).start()
    serve(data, port=port, idle_exit=60, closed=closed)
    # Nothing of the app stays behind: an app window that no longer answers goes with the server
    procs.stop([p for p in procs.find() if p["kind"] == "window"])


if __name__ == "__main__":
    main()
