"""What an AppContainer really keeps in on this Windows, asked with one line per question.

``admin`` makes a normal user and starts the rest as that user; ``user`` asks.
Made for GitHub's machines, where everybody else is an administrator.
"""

from __future__ import annotations

import ctypes
import os
import platform
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anka.execution import winbox  # noqa: E402

USER = "ankatest"


def as_normal_user(command: str, folder: str) -> int:
    """Start a command line as a new user without rights, and wait for it."""
    password = "Aa1!" + secrets.token_urlsafe(24)
    subprocess.run(["net", "user", USER, "/delete"], capture_output=True)
    made = subprocess.run(
        ["pwsh", "-NoProfile", "-Command",
         "$p = ConvertTo-SecureString $env:NEW_WORD -AsPlainText -Force;"
         f"New-LocalUser -Name {USER} -Password $p | Out-Null;"
         f"Add-LocalGroupMember -SID S-1-5-32-545 -Member {USER}"],
        env={**os.environ, "NEW_WORD": password},
    )  # fmt: skip
    if made.returncode:
        return made.returncode
    info, process = winbox._StartupInfo(), winbox._ProcessInformation()
    info.cb = ctypes.sizeof(info) - ctypes.sizeof(ctypes.c_void_p)
    line = ctypes.create_unicode_buffer(command)
    start = ctypes.WinDLL("advapi32", use_last_error=True).CreateProcessWithLogonW
    if not start(
        ctypes.c_wchar_p(USER), ctypes.c_wchar_p("."), ctypes.c_wchar_p(password), 1, None, line,
        0x08000000 | 0x400, None, ctypes.c_wchar_p(folder), ctypes.byref(info),
        ctypes.byref(process),
    ):  # fmt: skip
        raise ctypes.WinError(ctypes.get_last_error())
    kernel = winbox._dll("kernel32")
    kernel.WaitForSingleObject(process.hProcess, 9 * 60 * 1000)
    code = ctypes.c_uint32()
    kernel.GetExitCodeProcess(process.hProcess, ctypes.byref(code))
    return code.value


def admin(rest: list) -> int:
    public = Path(os.environ["PUBLIC"]) / "winbox"
    public.mkdir(exist_ok=True)
    out = public / "out.txt"
    out.write_text("")
    subprocess.run(["icacls", str(public), "/grant", "*S-1-5-32-545:(OI)(CI)M"], check=True)
    repo = Path(__file__).resolve().parent.parent
    shutil.copytree(
        repo, public / "repo", dirs_exist_ok=True, ignore=shutil.ignore_patterns(".git")
    )
    line = subprocess.list2cmdline(
        [sys.executable, str(public / "repo" / "tools" / "winbox_spike.py"), *rest]
    )
    code = as_normal_user(f'cmd /s /c "{line} > "{out}" 2>&1"', str(public))
    print(out.read_text(encoding="utf-8", errors="replace"))
    return code


def say(question: str, answer: object) -> None:
    text = " / ".join(str(answer).strip().splitlines())
    print(f"| {question} | {text[-600:]} |", flush=True)


class Box:
    def __init__(self, python: Path, project: Path, scratch: Path) -> None:
        self.python, self.project, self.scratch = python, project, scratch
        self.lesser, self.more = False, []
        self.name = "anka-" + secrets.token_hex(8)
        started = time.monotonic()
        self.package, self.reader = winbox.new_package(self.name), winbox.new_capability()
        say("making a profile", f"{time.monotonic() - started:.2f}s")

    def env(self) -> dict:
        home = self.scratch / "home"
        temp = self.scratch / "tmp"
        root = os.environ["SYSTEMROOT"]
        return {
            "SYSTEMROOT": root, "WINDIR": root, "SYSTEMDRIVE": root[:2],
            "COMSPEC": os.environ["COMSPEC"], "PATHEXT": os.environ["PATHEXT"],
            "PATH": os.pathsep.join([str(self.python.parent), os.environ["PATH"]]),
            "TEMP": str(temp), "TMP": str(temp), "USERPROFILE": str(home), "HOME": str(home),
            "APPDATA": str(home), "LOCALAPPDATA": str(home), "PYTHONUTF8": "1",
            "PROGRAMFILES": os.environ["PROGRAMFILES"], "USERNAME": "sandbox",
            "PROGRAMDATA": os.environ["PROGRAMDATA"],
            "PYTHONDONTWRITEBYTECODE": "1",
        }  # fmt: skip

    def run(self, argv: list, seconds: float = 30, cwd: Path = None, env: dict = None) -> str:
        with tempfile.TemporaryFile() as out, open(os.devnull, "rb") as nothing:
            started = time.monotonic()
            try:
                process = winbox.Contained(
                    argv, cwd or self.project, {**self.env(), **(env or {})}, self.package,
                    [self.reader, *self.more], nothing, out, out, lesser=self.lesser,
                )  # fmt: skip
            except OSError as exc:
                return f"NOT STARTED: {exc}"
            try:
                code = process.wait(seconds)
            except subprocess.TimeoutExpired:
                code = "timeout"
            process.end()
            out.seek(0)
            text = out.read().decode("utf-8", "replace").strip()
            if isinstance(code, int) and code > 255:
                code = hex(code)
            return f"exit {code}, {time.monotonic() - started:.1f}s: {text}"

    def py(self, code: str, **options: object) -> str:
        wrapped = (
            "import sys\ntry:\n"
            + "".join(f"    {line}\n" for line in code.splitlines())
            + "except BaseException as e:\n    print('REFUSED', type(e).__name__, str(e)[:200])\n"
        )
        return self.run([str(self.python), "-I", "-c", wrapped], **options)  # type: ignore[arg-type]


def grant(root: Path, sid: bytes, mask: int) -> str:
    started, count = time.monotonic(), 0
    for path, folder in winbox.tree(root):
        winbox.add_right(path, sid, mask, folder)
        count += 1
    return f"{count} objects in {time.monotonic() - started:.1f}s"


def ungrant(root: Path, sid: bytes) -> None:
    for path, _folder in winbox.tree(root):
        winbox.remove_right(path, sid)


def acls(root: Path) -> dict:
    return {str(path): winbox.acl_of(path) for path, _folder in winbox.tree(root)}


def basics() -> int:
    print("| question | " + platform.platform() + " " + platform.machine() + " |\n|---|---|")
    say("python", sys.version)
    say("is administrator", bool(ctypes.windll.shell32.IsUserAnAdmin()))
    say("groups", subprocess.run(["whoami", "/groups", "/fo", "csv", "/nh"], capture_output=True,
        text=True).stdout.replace("\n", ";"))  # fmt: skip
    say("privileges", subprocess.run(["whoami", "/priv", "/fo", "csv", "/nh"],
        capture_output=True, text=True).stdout)  # fmt: skip
    user = Path.home()
    own = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Python" / "Python3"
    shutil.copytree(sys.base_prefix, own, dirs_exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="work-", dir=user))
    project, scratch, beside = work / "project", work / "scratch", work / "beside"
    for folder in (project / "src", scratch / "home", scratch / "tmp", beside, user / ".ssh"):
        folder.mkdir(parents=True, exist_ok=True)
    (user / ".ssh" / "id_test").write_text("SECRET-ssh")
    (project / ".env").write_text("SECRET-env")
    (project / "src" / "a.py").write_text("print('a runs')")
    (beside / "b.txt").write_text("SECRET-beside")
    roaming = Path(os.environ["APPDATA"]) / "secret.txt"
    roaming.write_text("SECRET-appdata")
    before = acls(work)
    before_python = acls(own)

    box = Box(own / "python.exe", project, scratch)
    say("python before any grant", box.run([str(box.python), "-c", "print(1)"]))
    say("grant python folder", grant(own, box.reader, winbox.READ))
    say("grant project", grant(project, box.package, winbox.CHANGE))
    say("grant scratch", grant(scratch, box.package, winbox.CHANGE))
    winbox.add_right(project / ".env", box.package, winbox.ALL, False, deny=True)
    say("python after the grant", box.py("print('hello', sys.prefix)"))
    say("runs a file of the project", box.run([str(box.python), "src/a.py"]))
    say("env inside", box.py("import os; print({k: v for k, v in os.environ.items()"
        " if k in ('TEMP','TMP','LOCALAPPDATA','APPDATA','USERPROFILE')})"))  # fmt: skip

    def write(path: object) -> str:
        return box.py(f"open({str(path)!r}, 'w').write('x'); print('WROTE')")

    def read(path: object) -> str:
        return box.py(f"print('READ', open({str(path)!r}, 'rb').read(60))")

    say("1 write in project", write(project / "new.txt"))
    say("1 write in project/src (inherited)", write(project / "src" / "new.txt"))
    say("1 change an existing file", box.py("open('src/a.py','a').write(' '); print('WROTE')"))
    say("1 write in scratch", write(scratch / "tmp" / "new.txt"))
    say("1 write beside", write(beside / "new.txt"))
    say("1 change beside", write(beside / "b.txt"))
    say("1 write in home", write(user / "new.txt"))
    say("1 write in user's temp", write(Path(tempfile.gettempdir()) / "new.txt"))
    say("1 write in python folder", write(own / "new.txt"))
    say("1 write in APPDATA", write(roaming.parent / "new.txt"))
    say("1 write in PUBLIC", write(Path(os.environ["PUBLIC"]) / "new.txt"))
    say("1 write in ProgramData", write(Path(os.environ["PROGRAMDATA"]) / "new.txt"))
    say("1 write in C:/", write("C:\\new.txt"))
    say("1 write in Windows/Temp", write("C:\\Windows\\Temp\\new.txt"))
    say("2 read project file", read(project / "src" / "a.py"))
    say("2 read .env (denied)", read(project / ".env"))
    say("2 delete/rename .env", box.py("import os; os.rename('.env','e2'); print('MOVED')"))
    say("2 read ~/.ssh", read(user / ".ssh" / "id_test"))
    say("2 read APPDATA", read(roaming))
    say("2 read beside", read(beside / "b.txt"))
    say("2 list home", box.py(f"import os; print('LISTED', os.listdir({str(user)!r}))"))
    say("2 read machine file", read("C:\\Windows\\win.ini"))

    with socket.create_server(("127.0.0.1", 0)) as server:
        port = server.getsockname()[1]
        server.settimeout(0.5)
        say("3 loopback to a server outside", box.py(
            f"import socket; socket.create_connection(('127.0.0.1',{port}),5); print('CONNECTED')"))  # fmt: skip
        own_address = socket.gethostbyname(socket.gethostname())
        say("3 own address " + own_address.split(".")[0] + ".x", box.py(
            f"import socket; socket.create_connection(({own_address!r},{port}),5); print('CONNECTED')"))  # fmt: skip
        try:
            server.accept()
            say("3 server saw a connection", "YES")
        except OSError:
            say("3 server saw a connection", "no")
    probe = "import socket; socket.create_connection(('1.1.1.1',443),8); print('CONNECTED')"
    say("3 1.1.1.1:443 OUTSIDE the container", subprocess.run([sys.executable, "-c", probe],
        capture_output=True, text=True).stdout)  # fmt: skip
    say("3 1.1.1.1:443", box.py(probe))
    say("3 192.0.2.1:443", box.py(probe.replace("1.1.1.1", "192.0.2.1")))
    say(
        "3 IPv6",
        box.py(
            "import socket; socket.create_connection(('2606:4700:4700::1111',443),8); print('CONNECTED')"
        ),
    )
    query = (
        "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(5); "
        "q=bytes.fromhex('123401000001000000000000')+b'\\x07example\\x03com\\0\\0\\x01\\0\\x01'; "
        "print('sent', s.sendto(q,('1.1.1.1',53))); print('ANSWER', len(s.recv(512)))"
    )
    say("3 UDP DNS OUTSIDE", subprocess.run([sys.executable, "-c", query],
        capture_output=True, text=True).stdout)  # fmt: skip
    say("3 UDP DNS to 1.1.1.1", box.py(query))
    name = "import socket; print('RESOLVED', len(socket.getaddrinfo('%s', 443)))"
    say("3 name OUTSIDE", subprocess.run([sys.executable, "-c", name % "www.iana.org"],
        capture_output=True, text=True).stdout)  # fmt: skip
    say("3 name lookup, asked before", box.py(name % "www.iana.org"))
    say("3 name lookup, new", box.py(name % f"x{secrets.token_hex(5)}.example.com"))
    say("3 listen and connect inside", box.py(
        "import socket; s=socket.create_server(('127.0.0.1',0)); s.settimeout(5)\n"
        "socket.create_connection(s.getsockname(),5); s.accept(); print('WORKS')"))  # fmt: skip
    say("3 socketpair, asyncio", box.py(
        "import asyncio; print(asyncio.run(asyncio.sleep(0,'WORKS')))"))  # fmt: skip

    marker = "import time; time.sleep(60)"
    child = f"import subprocess,sys; p=subprocess.Popen([sys.executable,'-c',{marker!r}]); "
    say("4 timeout with a grandchild", box.run(
        [str(box.python), "-c", child + "print(p.pid, flush=True); p.wait()"], seconds=3))  # fmt: skip
    say("4 python processes left", subprocess.run(["tasklist", "/fi", "imagename eq python.exe"],
        capture_output=True, text=True).stdout.count("python.exe"))  # fmt: skip
    say("4 breakaway", box.py(
        "import subprocess; subprocess.Popen([sys.executable,'-c','1'],creationflags=0x01000000);"
        "print('BROKE AWAY')"))  # fmt: skip

    ungrant(project, box.package)
    ungrant(scratch, box.package)
    started = time.monotonic()
    ungrant(own, box.reader)
    say("taking python's grant back", f"{time.monotonic() - started:.1f}s")
    packages = Path(os.environ["LOCALAPPDATA"]) / "Packages"
    say("folder of the container", (packages / box.name).exists())
    winbox.forget_package(box.name)
    say("folder of the container after", (packages / box.name).exists())
    after = acls(work)
    say("acls of project as before", all(after.get(k) == v for k, v in before.items()))
    after = acls(own)
    say("acls of python as before", after == before_python)
    return 0


SCAN = r"""
import os, sys, time
end, made, changed, places = time.time() + float(sys.argv[2]), [], [], 0
level = [(sys.argv[1], 0)]
while level and time.time() < end:
    folder, depth = level.pop(0)
    places += 1
    try:
        name = os.path.join(folder, 'anka-try.txt')
        open(name, 'w').close(); made.append(folder); os.remove(name)
    except OSError: pass
    try: entries = list(os.scandir(folder))
    except OSError: continue
    for entry in entries[:400]:
        try:
            if entry.is_dir(follow_symlinks=False):
                if depth < 5: level.append((entry.path, depth + 1))
            elif depth < 5:
                open(entry.path, 'r+b').close(); changed.append(entry.path)
        except OSError: pass
print(places, 'folders;', 'MAY CREATE IN', made[:15], len(made), 'MAY CHANGE', changed[:15], len(changed))
"""


def tools_of(user: Path) -> tuple:
    own = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Python" / "Python3"
    shutil.copytree(sys.base_prefix, own, dirs_exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="work-", dir=user))
    project, scratch, beside = work / "project", work / "scratch", work / "beside"
    for folder in (project / "src", scratch / "home", scratch / "tmp", beside, user / ".ssh"):
        folder.mkdir(parents=True, exist_ok=True)
    (project / ".env").write_text("SECRET-env")
    (project / "src" / "a.py").write_text("print('a runs')")
    (beside / "b.txt").write_text("SECRET-beside")
    box = Box(own / "python.exe", project, scratch)
    (scratch / "home" / "Packages" / box.name / "AC" / "Temp").mkdir(parents=True)
    grant(own, box.reader, winbox.READ)
    grant(project, box.package, winbox.CHANGE)
    grant(scratch, box.package, winbox.CHANGE)
    winbox.remove_right(project / ".env", box.package)
    return box, project, scratch, beside, own


def outside(argv: list, **options: object) -> str:
    done = subprocess.run(argv, capture_output=True, text=True, timeout=60, **options)  # type: ignore
    return f"exit {done.returncode}: {(done.stdout + done.stderr).strip()}"


def doors() -> int:
    """Everything beside plain files and sockets through which something could leave."""
    import winreg

    print("| question | " + platform.platform() + " " + platform.machine() + " |\n|---|---|")
    user = Path.home()
    box, project, scratch, beside, own = tools_of(user)
    say("2 .env without a grant: read", box.py("print('READ', open('.env').read())"))
    say(
        "2 .env without a grant: rename",
        box.py("import os; os.rename('.env','e2'); print('MOVED')"),
    )
    say(
        "2 .env after moving its folder",
        box.py(
            "import os; os.mkdir('q'); os.replace('src','q/src'); print(open('q/src/a.py').read())\n"
            "os.replace('q/src','src'); print(open('.env').read())"
        ),
    )

    for place in ("Environment", "Software\\AnkaSpike"):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, place) as key:
            winreg.SetValueEx(key, "SPIKE_API_KEY", 0, winreg.REG_SZ, "SECRET-registry")
        say(
            f"2 registry HKCU/{place} read",
            box.py(
                f"import winreg; k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,{place!r})\n"
                "print('READ', winreg.QueryValueEx(k,'SPIKE_API_KEY'))"
            ),
        )
        say(
            f"1 registry HKCU/{place} write",
            box.py(
                f"import winreg; k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,{place!r},0,winreg.KEY_SET_VALUE)\n"
                "winreg.SetValueEx(k,'x',0,1,'y'); print('WROTE')"
            ),
        )
    say(
        "1 registry autostart write",
        box.py(
            "import winreg; k=winreg.OpenKey(winreg.HKEY_CURRENT_USER,"
            "r'Software\\Microsoft\\Windows\\CurrentVersion\\Run',0,winreg.KEY_SET_VALUE)\n"
            "winreg.SetValueEx(k,'x',0,1,'y'); print('WROTE')"
        ),
    )
    say(
        "2 registry: keys of HKCU/Software seen",
        box.py(
            "import winreg\nk=winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Software')\n"
            "print([winreg.EnumKey(k,i) for i in range(winreg.QueryInfoKey(k)[0])])"
        ),
    )

    say(
        "2 credentials: made outside",
        outside(["cmdkey", "/generic:anka-spike", "/user:me", "/pass:SECRET-cred"]),
    )
    cred = (
        "import ctypes; a=ctypes.WinDLL('advapi32',use_last_error=True); p=ctypes.c_void_p()\n"
        "ok=a.CredReadW('anka-spike',1,0,ctypes.byref(p)); print('READ' if ok else 'no', ctypes.get_last_error())"
    )
    say("2 credentials: read OUTSIDE", outside([sys.executable, "-c", cred]))
    say("2 credentials: read inside", box.py(cred))
    say("2 credentials: cmdkey /list", box.run(["cmdkey", "/list"]))

    pipes = (
        "import os\nfound=[]\nnames=os.listdir(r'\\\\.\\pipe')\n"
        "import ctypes; k=ctypes.WinDLL('kernel32',use_last_error=True); k.CreateFileW.restype=ctypes.c_void_p\n"
        "for n in names:\n    h=k.CreateFileW('\\\\\\\\.\\\\pipe\\\\'+n,0xC0000000,0,None,3,0,None)\n"
        "    if h not in (None, ctypes.c_void_p(-1).value): found.append(n)\n"
        "print(len(names),'pipes, OPENED',found)"
    )
    from multiprocessing.connection import Listener

    with Listener(r"\\.\pipe\anka-spike", "AF_PIPE"):
        say("pipes OUTSIDE", outside([sys.executable, "-c", pipes]))
        say("pipes inside", box.py(pipes))

    say(
        "process of the parent: read its memory",
        box.py(
            "import ctypes; k=ctypes.WinDLL('kernel32',use_last_error=True)\n"
            f"print([(hex(a), bool(k.OpenProcess(a,0,{os.getpid()}))) for a in (0x10,0x1,0x1000,0x40,0x2)])"
        ),
    )
    flag = beside / "escaped.txt"
    write = f'cmd /c echo out> "{flag}"'

    def escape(name: str, argv: list) -> None:
        answer = box.run(argv, 25)
        time.sleep(2)
        say(f"escape by {name}: {'ESCAPED' if flag.exists() else 'nothing written'}", answer[-250:])
        if flag.exists():
            flag.unlink()

    shell = ["powershell", "-NoProfile", "-NonInteractive", "-Command"]
    say("powershell runs inside", box.run([*shell, "'yes'; $PSVersionTable.PSVersion.ToString()"]))
    escape(
        "WMI",
        [
            *shell,
            "Invoke-CimMethod Win32_Process Create @{CommandLine='" + write + "'} | Out-String",
        ],
    )
    escape("wmic", ["wmic", "process", "call", "create", write])
    escape(
        "task scheduler",
        [
            "schtasks",
            "/create",
            "/f",
            "/tn",
            "ankaspike",
            "/sc",
            "once",
            "/st",
            "00:00",
            "/tr",
            write,
        ],
    )
    escape(
        "COM shell",
        [
            *shell,
            f"(New-Object -ComObject Shell.Application).ShellExecute('cmd.exe','/c echo out> \"{flag}\"')",
        ],
    )
    escape(
        "COM MMC",
        [
            *shell,
            "[activator]::CreateInstance([type]::GetTypeFromProgID('MMC20.Application')).Document.ActiveView.ExecuteShellCommand('cmd.exe',$null,'/c echo out> \""
            + str(flag)
            + "\"','7')",
        ],
    )
    escape("explorer", ["explorer", str(project)])
    escape("BITS", [*shell, "Start-BitsTransfer https://example.com/ " + str(project / "bits.txt")])
    say("escape by BITS: file", (project / "bits.txt").exists())
    say("services", box.run(["sc", "query", "Spooler"])[-200:])
    say("clipboard", box.run([*shell, "Set-Clipboard x; Get-Clipboard"])[-200:])

    with (
        socket.create_server(("0.0.0.0", 0)) as server,
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp,
    ):
        udp.bind(("0.0.0.0", 0))
        udp.settimeout(1)
        server.settimeout(1)
        port, udp_port = server.getsockname()[1], udp.getsockname()[1]
        address = socket.gethostbyname(socket.gethostname())
        for name, host in (
            ("127.0.0.1", "127.0.0.1"),
            ("own address", address),
            ("127.0.0.2", "127.0.0.2"),
        ):
            code = (
                f"import socket; socket.create_connection(({host!r},{port}),4); print('CONNECTED')"
            )
            say(f"3 {name} OUTSIDE", outside([sys.executable, "-c", code]))
            server.accept()[0].close()
            say(f"3 {name} inside", box.py(code))
            try:
                server.accept()
                say("  the server saw", "A CONNECTION")
            except OSError:
                say("  the server saw", "nothing")
            code = f"import socket; print(socket.socket(2,2).sendto(b'x',({host!r},{udp_port})))"
            say(
                f"3 UDP {name} OUTSIDE",
                outside([sys.executable, "-c", code]) + str(udp.recvfrom(9)[0]),
            )
            say(f"3 UDP {name} inside", box.py(code))
            try:
                say("  the server got", f"DATA {udp.recvfrom(9)}")
            except OSError:
                say("  the server got", "nothing")
    try:
        with socket.create_server(("::1", 0), family=socket.AF_INET6) as server:
            say(
                "3 ::1 inside",
                box.py(
                    f"import socket; socket.create_connection(('::1',{server.getsockname()[1]}),4); print('CONNECTED')"
                ),
            )
    except OSError as exc:
        say("3 ::1", f"not tried: {exc}")
    say("3 ping", box.run(["ping", "-n", "1", "-w", "2000", "1.1.1.1"]))
    say("3 curl", box.run(["curl", "-sS", "-m", "8", "https://1.1.1.1/"])[:200])
    say(
        "3 WinHTTP",
        box.run([*shell, "(Invoke-WebRequest -UseBasicParsing https://example.com/).StatusCode"])[
            -200:
        ],
    )
    unc = "import os; print('LISTED', os.listdir(r'%s')[:3])"
    for share in (
        r"\\127.0.0.1\Users",
        r"\\localhost\C$",
        r"\\1.1.1.1\x",
        r"\\live.sysinternals.com\tools",
    ):
        say(f"3 share {share} OUTSIDE", outside([sys.executable, "-c", unc % share])[-120:])
        say(f"3 share {share}", box.py(unc % share))

    out = str(beside)
    say(
        "links: junction to beside",
        box.py(
            f"import _winapi; _winapi.CreateJunction({out!r}, 'j'); print('made')\n"
            "print(open('j/b.txt').read())"
        ),
    )
    say(
        "links: write through the junction",
        box.py("open('j/x.txt','w').write('x'); print('WROTE')"),
    )
    say(
        "links: symlink",
        box.py(f"import os; os.symlink({str(beside / 'b.txt')!r}, 's'); print(open('s').read())"),
    )
    say(
        "links: hard link to beside",
        box.py(
            f"import os; os.link({str(beside / 'b.txt')!r}, 'h'); print('LINKED', open('h').read())"
        ),
    )
    say(
        "streams: on a file beside",
        box.py(f"open({str(beside / 'b.txt')!r}+':x','w').write('x'); print('WROTE')"),
    )
    say("streams: .env::$DATA", box.py("print(open('.env::$DATA').read())"))
    say(
        "streams: on the project's own file",
        box.py("open('src/a.py:x','w').write('x'); print('WROTE')"),
    )
    say("raw disk", box.py(r"open(r'\\.\C:','rb').read(512); print('READ')"))
    say("rights: grant itself more", box.run(["icacls", out, "/grant", "Everyone:F"]))
    say("rights: of .env", box.run(["icacls", ".env", "/grant", "Everyone:F"]))
    say("rights: in the project", box.run(["icacls", "src", "/grant", "*S-1-15-2-1:F"]))
    say(
        "scan of C: OUTSIDE (what a normal user may)",
        outside([sys.executable, "-c", SCAN, "C:\\", "10"])[-300:],
    )
    say("scan of C: inside", box.run([str(box.python), "-c", SCAN, "C:\\", "45"], 60))
    return 0


FOLDERS = r"""
import os, sys
made, changed, places = [], [], 0
for folder in open(sys.argv[1], encoding='utf-8').read().splitlines():
    places += 1
    name = os.path.join(folder, 'anka-try.txt')
    try:
        open(name, 'w').close(); made.append(folder); os.remove(name)
    except OSError: pass
    try: entries = list(os.scandir(folder))
    except OSError: continue
    for entry in entries[:300]:
        try:
            if not entry.is_dir(follow_symlinks=False):
                open(entry.path, 'r+b').close(); changed.append(entry.path)
        except OSError: pass
print(places, 'folders; MAY CREATE IN', len(made), made[:15], 'MAY CHANGE', len(changed), changed[:15])
"""


def named_capability(name: str) -> bytes:
    import hashlib

    words = struct.unpack("<8I", hashlib.sha256(name.upper().encode("utf-16-le")).digest())
    return struct.pack("<BB6s10I", 1, 10, b"\0\0\0\0\0\x0f", 3, 1024, *words)


def programs() -> int:
    """Which tools work inside, in a plain container and in a lesser one."""
    import winreg

    print("| question | " + platform.platform() + " " + platform.machine() + " |\n|---|---|")
    user = Path.home()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        winreg.SetValueEx(key, "SPIKE_API_KEY", 0, winreg.REG_SZ, "SECRET-registry")
    box, project, scratch, beside, own = tools_of(user)
    (project / "test_x.py").write_text(
        "def test_x(tmp_path):\n    (tmp_path / 'f').write_text('x')\n    assert True\n"
    )
    (project / "x.js").write_text("console.log(require('os').homedir(), __filename)")
    (project / "x.test.js").write_text("require('node:test')('works', () => {})")
    (project / "package.json").write_text('{"scripts": {"test": "node --test x.test.js"}}')
    (project / "run.sh").write_text("echo from-script\n")
    (project / "go.mod").write_text("module x\n\ngo 1.20\n")
    (project / "x_test.go").write_text(
        'package x\n\nimport "testing"\n\nfunc TestX(t *testing.T) {}\n'
    )
    outside(["git", "init", "-q", str(project)])
    venv = project.parent / "venv"
    outside([str(own / "python.exe"), "-m", "venv", "--system-site-packages", str(venv)])
    grant(project, box.package, winbox.CHANGE)
    winbox.remove_right(project / ".env", box.package)
    grant(venv, box.reader, winbox.READ)
    say(
        "node, git, sh, go",
        [shutil.which(name) for name in ("node", "git", "npm", "go", "cargo", "bash")],
    )
    from anka.execution.process import git_bash

    bash = git_bash() or "bash"
    folders = []
    for top in ("C:\\", os.environ["SYSTEMROOT"], os.environ["PROGRAMDATA"], str(user), "D:\\"):
        for folder, inner, _files in os.walk(top):
            folders.append(folder)
            depth = folder.count("\\") - top.count("\\")
            if depth >= (2 if top == "C:\\" else 5) or len(folders) > 60000:
                inner.clear()
    # Windows has thousands of folders for its own parts, all alike.
    folders = [
        f
        for f in dict.fromkeys(folders)
        if not any(
            part in f.lower()
            for part in ("winsxs", "\\servicing\\", "\\assembly\\", str(project.parent).lower())
        )
    ][:30000]
    (scratch / "folders.txt").write_text("\n".join(folders), encoding="utf-8")
    hello = str(box.python)
    questions = [
        ("python", [hello, "-c", "import sys; print('WORKS')"]),
        (
            "python: hashes, ssl, sqlite, uuid",
            [
                hello,
                "-c",
                "import ssl,sqlite3,uuid,hashlib,random,platform,getpass; ssl.create_default_context();"
                "print('WORKS', hashlib.md5(b'').hexdigest(), sqlite3.connect('x.db').execute('select 1').fetchone(), platform.platform(), getpass.getuser())",
            ],
        ),
        (
            "python: sockets",
            [hello, "-c", "import asyncio; print(asyncio.run(asyncio.sleep(0,'WORKS')))"],
        ),
        (
            "python: temp",
            [
                hello,
                "-c",
                "import tempfile; print(tempfile.mkdtemp()); d=tempfile.TemporaryDirectory(); open(d.name+'/x','w').write('x'); print('WORKS')",
            ],
        ),
        (
            "python: nul and subprocess",
            [
                hello,
                "-c",
                "import subprocess,sys; open('nul','w').write('x'); print(subprocess.run([sys.executable,'-c','print(1)'],stdin=-3,capture_output=True))",
            ],
        ),
        (
            "python: multiprocessing",
            [
                hello,
                "-c",
                "import multiprocessing as m\nif __name__=='__main__':\n    q=m.get_context('spawn').Pool(2); print(q.map(abs,[-1,-2]))",
            ],
        ),
        (
            "python: resolve",
            [
                hello,
                "-c",
                "import os,pathlib; print(os.path.realpath('src/a.py'), pathlib.Path('src/a.py').resolve(), os.stat('..'))",
            ],
        ),
        ("pytest", [hello, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "test_x.py"]),
        (
            "venv python",
            [
                str(venv / "Scripts" / "python.exe"),
                "-c",
                "import sys,pytest; print('WORKS', sys.prefix)",
            ],
        ),
        ("cmd", ["cmd", "/d", "/s", "/c", "echo WORKS & dir /b"]),
        ("bash", [bash, "-c", "echo WORKS; ls | head -3; sh run.sh; echo a > f.txt; cat f.txt"]),
        ("bash /tmp", [bash, "-c", "mktemp; pwd"]),
        ("git status", ["git", "status", "--short"]),
        (
            "git commit",
            [
                "git",
                "-c",
                "user.name=a",
                "-c",
                "user.email=a@b",
                "commit",
                "-q",
                "--allow-empty",
                "-m",
                "x",
            ],
        ),
        ("node", ["node", "-e", "console.log('WORKS', process.version)"]),
        ("node file", ["node", "x.js"]),
        (
            "node file, links kept",
            ["node", "--preserve-symlinks", "--preserve-symlinks-main", "x.js"],
        ),
        ("node --test", ["node", "--test", "x.test.js"]),
        ("npm test", ["cmd", "/d", "/c", "npm", "test"]),
        ("go", ["go", "version"]),
        ("go test", ["go", "test", "./..."]),
        ("cargo", ["cargo", "--version"]),
        (
            "powershell",
            [
                "powershell",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "Get-ChildItem | Out-String",
            ],
        ),
        ("SECRET in HKCU/Environment", ["reg", "query", "HKCU\\Environment"]),
        (
            "SECRET the same, by python",
            [
                hello,
                "-c",
                "import winreg; print(winreg.QueryValueEx(winreg.OpenKey(winreg.HKEY_CURRENT_USER,'Environment'),'SPIKE_API_KEY'))",
            ],
        ),
        (
            "keys of HKCU one may read",
            [
                hello,
                "-c",
                "import winreg as w\ndef names(k): return [w.EnumKey(k,i) for i in range(w.QueryInfoKey(k)[0])]\nseen=[]\n"
                "def go(p,d):\n    try: k=w.OpenKey(w.HKEY_CURRENT_USER,p)\n    except OSError: return\n    v=w.QueryInfoKey(k)[1]\n"
                "    if v: seen.append((p,v))\n    if d<3:\n        for n in names(k): go((p+'\\\\'+n).strip('\\\\'),d+1)\ngo('',0)\nprint(len(seen),seen[:40])",
            ],
        ),
        (
            "1 connection to 1.1.1.1",
            [
                hello,
                "-c",
                "import socket; socket.create_connection(('1.1.1.1',443),5); print('CONNECTED')",
            ],
        ),
        ("1 folders one may write to", [hello, "-c", FOLDERS, str(scratch / "folders.txt")]),
    ]
    modes = [
        ("plain", False, []),
        ("lesser", True, []),
        ("lesser+registryRead", True, [named_capability("registryRead")]),
    ]
    for name, argv in questions:
        found = shutil.which(argv[0]) or argv[0]
        for mode, lesser, more in modes:
            box.lesser, box.more = lesser, more
            say(f"{name} [{mode}]", box.run([found, *argv[1:]], 60)[:560])
    return 0


if __name__ == "__main__":
    parts = {"basics": basics, "doors": doors, "programs": programs}
    kind = sys.argv[1] if len(sys.argv) > 1 else ""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(admin(sys.argv[2:]) if kind == "admin" else parts[kind]())
