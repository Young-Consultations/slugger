"""SG-001.2b experimental verifier. Run only inside qualified Pi boundary.

The trusted caller provides candidate bytes, frozen inventory, reviewed checks,
and a private loopback-only namespace/cgroup. This is not a sandbox itself.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import http.server
import json
import os
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

from browser_fixtures import CASES, fixture
from web_generation import PASS_CLASSIFICATION, generate_mock_web_candidate

# Raspberry Pi package wrapper eventually execs this binary. Direct launch
# avoids sourcing host /etc/chromium.d; Chromium sandbox protections remain
# enabled and must be independently observed before any candidate navigation.
BROWSER = "/usr/lib/chromium/chromium"
BROWSER_SHA256 = "0cda19fb1125e96ab18e0c8bbc82f3ac0555e0c1e9a3ba4fb58ddf1e49c9a39d"
BROWSER_SIZE = 238226256
MAX_STDERR = 65536
FD_MARKER = b"SG001_FD34_INHERITABLE_FIFO"
MAX_FRAME = 1024 * 1024
MAX_EVENTS = 2048
DEADLINE_SECONDS = 18
MIME = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json",
    ".md": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class Hold(Exception):
    pass


class Failure(Exception):
    pass


class TimedOut(Hold):
    pass


class Pipe:
    def __init__(self, profile, deadline):
        self.deadline = deadline
        self.buff = bytearray()
        self.seq = 0
        self.events = []
        self.origin = None
        self.external = 0
        self.external_blocked = 0
        self.external_ids = set()
        self.blocked_ids = set()
        self.failed_ids = set()
        self.external_failed = 0
        self.other_transport = 0
        self.unexpected_targets = 0
        self.known_targets = None
        self.exceptions = 0
        self.ignored = set()
        self.stderr = bytearray()
        self.stderr_truncated = False
        self.stderr_eof = False
        self.process_exit = None
        self.pipe_closed = False
        # Chrome reads FD 3 and writes FD 4 with NUL-delimited JSON.
        read_in, self.write_fd = os.pipe()
        self.read_fd, write_out = os.pipe()
        try:
            # A tiny trusted exec trampoline avoids preexec_fn in a threaded
            # process. Duplicate descriptors first in case they equal 3 or 4.
            setup = (
                "import os,sys,fcntl,stat;"
                "a=fcntl.fcntl(int(sys.argv[1]),fcntl.F_DUPFD,10);"
                "b=fcntl.fcntl(int(sys.argv[2]),fcntl.F_DUPFD,10);"
                "os.dup2(a,3);os.dup2(b,4);"
                "os.close(a);os.close(b);"
                "[os.close(n) for n in map(int,sys.argv[1:3]) if n not in (3,4)];"
                "ok=all(os.get_inheritable(n) and stat.S_ISFIFO(os.fstat(n).st_mode) for n in (3,4));"
                "ok=ok and ((fcntl.fcntl(3,fcntl.F_GETFL)&os.O_ACCMODE)==os.O_RDONLY)"
                " and ((fcntl.fcntl(4,fcntl.F_GETFL)&os.O_ACCMODE)==os.O_WRONLY);"
                "os.write(2,b'SG001_FD34_INHERITABLE_FIFO\\n' if ok else b'SG001_FD34_INVALID\\n');"
                "sys.exit(43) if not ok else None;"
                "os.execv(sys.argv[3],sys.argv[3:])"
            )
            self.proc = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-S",
                    "-c",
                    setup,
                    str(read_in),
                    str(write_out),
                    BROWSER,
                    "--headless=new",
                    "--remote-debugging-pipe",
                    "--user-data-dir=" + profile,
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--disable-background-networking",
                    "--disable-sync",
                    "--disable-breakpad",
                    "--disable-extensions",
                    "--disable-default-apps",
                    "about:blank",
                ],
                pass_fds=(read_in, write_out),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if not k.startswith("SG001_ELF_")
                },
            )
        except OSError:
            os.close(self.write_fd)
            os.close(self.read_fd)
            raise Hold("browser_launch")
        finally:
            os.close(read_in)
            os.close(write_out)
        os.set_blocking(self.read_fd, False)
        os.set_blocking(self.write_fd, False)
        os.set_blocking(self.proc.stderr.fileno(), False)

    def drain_stderr(self):
        if self.stderr_eof:
            return
        # Bound total retained diagnostics, classify only fixed strings.
        try:
            chunk = os.read(self.proc.stderr.fileno(), 4096)
        except BlockingIOError:
            return
        if not chunk:
            self.stderr_eof = True
            return
        remaining = MAX_STDERR - len(self.stderr)
        self.stderr.extend(chunk[:remaining])
        if len(chunk) > remaining:
            self.stderr_truncated = True

    def ready(self, fd, ev):
        while True:
            wait = self.deadline - time.monotonic()
            if wait <= 0:
                raise TimedOut("deadline")
            with selectors.DefaultSelector() as selector:
                selector.register(fd, ev)
                if not self.stderr_eof:
                    selector.register(self.proc.stderr, selectors.EVENT_READ)
                selected = selector.select(wait)
                if not selected:
                    raise TimedOut("deadline")
                available = False
                for key, _ in selected:
                    if key.fd == fd:
                        available = True
                    else:
                        self.drain_stderr()
                if self.stderr_truncated:
                    raise Hold("browser_stderr_bound")
                if available:
                    return

    def diagnostic(self):
        raw = bytes(self.stderr)
        safe = raw.decode("utf-8", errors="replace").lower()
        markers = {
            "FD34_INVALID": r"sg001_fd34_invalid",
            "REMOTE_DEBUG_PIPE_FD_MISSING": r"remote.debugging.pipe.{0,100}(?:not open|invalid|failed)",
            "SANDBOX_UNAVAILABLE": (
                r"no usable sandbox|failed to move to new namespace|"
                r"namespace.{0,100}operation not permitted"
            ),
            "ROOT_REJECTED": r"running as root without",
            "LOADER_OR_LIBRARY_MISSING": r"error while loading shared libraries|cannot open shared object",
            "CRASH_HANDLER": r"crashpad.{0,100}(?:error|failed|required)",
            "RESOURCE_ALLOCATION": r"out of memory|cannot allocate memory|allocation failed",
            "DBUS": r"failed to connect to the bus|dbus.{0,100}(?:not found|failed)",
            "PROCESS_EXEC_ERROR": r"traceback|permissionerror|filenotfounderror",
        }
        categories = sorted(
            name for name, pattern in markers.items() if re.search(pattern, safe)
        )
        if not categories:
            categories = ["NO_CLASSIFIED_ERROR"]
        return {
            "fd34_proof": raw.startswith(FD_MARKER + b"\n"),
            "stderr_categories": categories,
            "stderr_bytes_retained": len(raw),
            "stderr_truncated": self.stderr_truncated,
            "stderr_prefix_sha256": hashlib.sha256(raw).hexdigest(),
            "process_exit_before_cleanup": self.process_exit,
        }

    def send(self, method, params=None, session=None):
        self.seq += 1
        packet = {"id": self.seq, "method": method, "params": params or {}}
        if session:
            packet["sessionId"] = session
        payload = json.dumps(packet, separators=(",", ":")).encode() + b"\0"
        while payload:
            self.ready(self.write_fd, selectors.EVENT_WRITE)
            try:
                count = os.write(self.write_fd, payload)
            except BlockingIOError:
                continue
            except BrokenPipeError:
                self.pipe_closed = True
                raise Hold("browser_pipe_closed") from None
            payload = payload[count:]
        return self.seq

    def recv(self):
        while True:
            pos = self.buff.find(b"\0")
            if pos >= 0:
                if pos > MAX_FRAME:
                    raise Hold("protocol_frame_limit")
                raw = self.buff[:pos]
                del self.buff[: pos + 1]
                try:
                    msg = json.loads(raw)
                    if not isinstance(msg, dict):
                        raise Hold("protocol_object")
                    if "id" in msg:
                        if (
                            type(msg["id"]) is not int
                            or msg["id"] <= 0
                            or not ("result" in msg or "error" in msg)
                        ):
                            raise Hold("protocol_response_shape")
                    elif not isinstance(msg.get("method"), str):
                        raise Hold("protocol_event_shape")
                    return msg
                except (UnicodeError, ValueError):
                    raise Hold("protocol_decode") from None
            if len(self.buff) >= MAX_FRAME:
                raise Hold("protocol_frame_limit")
            self.ready(self.read_fd, selectors.EVENT_READ)
            try:
                chunk = os.read(self.read_fd, 65536)
            except BlockingIOError:
                continue
            if not chunk:
                self.pipe_closed = True
                raise Hold("browser_pipe_closed")
            self.buff.extend(chunk)

    def allowed(self, url):
        try:
            p = urlsplit(url)
            return (p.scheme, p.netloc) == ("http", self.origin)
        except (ValueError, TypeError):
            return False

    def call(self, method, params=None, session=None):
        msg_id = self.send(method, params, session)
        while True:
            msg = self.recv()
            found = msg.get("id")
            if found in self.ignored:
                self.ignored.remove(found)
                if "error" in msg:
                    raise Hold("protocol_interception")
            elif found == msg_id:
                if "error" in msg:
                    raise Hold("protocol_command")
                return msg.get("result", {})
            elif found is not None:
                raise Hold("protocol_response")
            else:
                self.event(msg)

    def event(self, msg):
        method = msg.get("method")
        params = msg.get("params", {})
        if len(self.events) >= MAX_EVENTS:
            raise Hold("protocol_event_limit")
        self.events.append(method)
        if method == "Runtime.exceptionThrown":
            self.exceptions += 1
        if method == "Network.requestWillBeSent" and self.origin:
            url = params["request"]["url"]
            if url.startswith(("http:", "https:")) and not self.allowed(url):
                self.external += 1
                self.external_ids.add(params["requestId"])
        if (
            method == "Network.loadingFailed"
            and params.get("requestId") in self.external_ids
        ):
            self.failed_ids.add(params["requestId"])
            self.external_failed = len(self.failed_ids)
        if method == "Network.webSocketCreated" and self.origin:
            self.other_transport += 1
        if method == "Target.targetCreated" and self.known_targets is not None:
            if params["targetInfo"]["targetId"] not in self.known_targets:
                self.unexpected_targets += 1
        if method == "Fetch.requestPaused":
            url = params["request"]["url"]
            args = {"requestId": params["requestId"]}
            if self.allowed(url):
                action = "Fetch.continueRequest"
            else:
                action = "Fetch.failRequest"
                args["errorReason"] = "BlockedByClient"
                if url.startswith(("http:", "https:")):
                    self.external_blocked += 1
                    if params.get("networkId"):
                        self.blocked_ids.add(params["networkId"])
            self.ignored.add(self.send(action, args, msg.get("sessionId")))

    def close(self):
        # Namespace/cgroup cleanup is independently verified by the launcher.
        # This also bounds normal shutdown if Chrome is responsive or hung.
        self.process_exit = self.proc.poll()
        if self.pipe_closed and self.process_exit is None:
            try:
                self.process_exit = self.proc.wait(timeout=0.2)
            except subprocess.TimeoutExpired:
                pass
        for fd in (self.write_fd, self.read_fd):
            os.close(fd)
        try:
            os.killpg(self.proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.wait(timeout=2)
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        # Nonblocking final drain; never echo raw stderr.
        while not self.stderr_eof and not self.stderr_truncated:
            n = len(self.stderr)
            self.drain_stderr()
            if len(self.stderr) == n:
                break
        self.proc.stderr.close()


def validate(files, inventory):
    checked = generate_mock_web_candidate(
        "rover-fixture", "Inspect fixture", lambda _: files
    )
    if checked.classification != PASS_CLASSIFICATION:
        raise Hold("candidate_structure")
    actual = [dataclasses.asdict(i) for i in checked.inventory]
    if inventory != actual:
        raise Hold("inventory_mismatch")
    # Service workers are intentionally unsupported until the independent
    # harness has separate worker-target inspection. Do not silently omit one.
    if "service-worker.js" in files:
        raise Hold("service_worker_unsupported")


def serve(files):
    # Serve immutable bytes by exact path lookup, no filesystem handler.
    # The server is created only inside the private network namespace.
    class Handler(http.server.BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(0.5)
            super().setup()

        def log_message(self, *_):
            pass

        def do_GET(self):
            self.server.requests_seen += 1
            if self.server.requests_seen > 128:
                self.send_error(429)
                self.server.unexpected_requests += 1
                return
            name = self.path.removeprefix("/")
            if name not in files:
                self.server.unexpected_requests += 1
                self.send_error(404)
                return
            data = files[name]
            self.send_response(200)
            self.send_header("Content-Type", MIME[name[name.rfind(".") :]])
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    httpd.unexpected_requests = 0
    httpd.requests_seen = 0
    thread = threading.Thread(
        target=httpd.serve_forever, daemon=True, kwargs={"poll_interval": 0.1}
    )
    thread.start()
    return httpd, thread


def evaluate(cdp, sid, expression):
    result = cdp.call(
        "Runtime.evaluate", {"expression": expression, "returnByValue": True}, sid
    )
    if "exceptionDetails" in result:
        raise Failure("evaluation_exception")
    return result.get("result", {}).get("value")


def tap(cdp, sid, name):
    # Trusted selector and actual browser input, not candidate calls.
    expression = (
        "(()=>{const r=document.querySelector('#" + name + "').getBoundingClientRect();"
        "return {x:r.x+r.width/2,y:r.y+r.height/2}})()"
    )
    point = evaluate(cdp, sid, expression)
    if (
        not isinstance(point, dict)
        or not 0 < point.get("x", 0) < 390
        or not 0 < point.get("y", 0) < 844
    ):
        raise Failure("missing_or_offscreen_control")
    cdp.call(
        "Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [point]}, sid
    )
    cdp.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}, sid)


def observation(cdp, sid):
    return evaluate(
        cdp,
        sid,
        "(()=>({x:document.querySelector('#rover').getBoundingClientRect().x,"
        "score:Number(document.querySelector('#score').textContent)}))()",
    )


def observe_health(cdp, sid):
    evaluate(cdp, sid, "0")
    if cdp.exceptions:
        raise Failure("javascript_error")
    if cdp.external or cdp.external_blocked:
        while not (cdp.external_ids & cdp.blocked_ids & cdp.failed_ids):
            evaluate(cdp, sid, "0")
            if time.monotonic() >= cdp.deadline:
                raise Hold("external_observation_incomplete")
            time.sleep(0.05)
        raise Failure("external_request")
    if cdp.unexpected_targets or cdp.other_transport:
        raise Hold("unsupported_browser_target_or_transport")


def check(cdp, sid, receipt):
    observe_health(cdp, sid)
    value = observation(cdp, sid)
    observe_health(cdp, sid)
    if not isinstance(value, dict):
        raise Failure("missing_observation")
    receipt["observations"].append(value)
    return value


def wait_document(cdp, sid, selector=None):
    while True:
        expr = "document.readyState==='complete'"
        if selector:
            expr += "&&!!document.querySelector(" + json.dumps(selector) + ")"
        if evaluate(cdp, sid, expr):
            return
        if time.monotonic() >= cdp.deadline:
            raise TimedOut("deadline")
        time.sleep(0.05)


def verify_fixture_controls(cdp, sid, receipt):
    if not evaluate(cdp, sid, "!!document.querySelector('#rover')"):
        raise Failure("missing_rover")
    start = check(cdp, sid, receipt)
    if start["score"] != 0:
        raise Failure("initial_score")
    receipt["stage"] = "move"
    tap(cdp, sid, "move")
    moved = check(cdp, sid, receipt)
    if moved["x"] != start["x"] + 10:
        raise Failure("movement")
    if moved["score"] != 1:
        raise Failure("score")
    receipt["stage"] = "pause"
    tap(cdp, sid, "pause")
    if evaluate(cdp, sid, "document.querySelector('#pause').textContent") != "Resume":
        raise Failure("pause_control")
    tap(cdp, sid, "move")
    if check(cdp, sid, receipt) != moved:
        raise Failure("pause")
    receipt["stage"] = "resume"
    tap(cdp, sid, "pause")
    tap(cdp, sid, "move")
    if check(cdp, sid, receipt) != {"x": start["x"] + 20, "score": 2}:
        raise Failure("resume")
    receipt["stage"] = "restart"
    tap(cdp, sid, "restart")
    if check(cdp, sid, receipt) != start:
        raise Failure("restart")


def verify_browser_binary(receipt):
    """Fail closed on exact package binary mismatch.

    Root ownership and protected ancestry are checked by the host launcher.
    Namespace uid translation is not reused as host provenance.
    """
    path = Path(BROWSER)
    if (
        path.resolve() != path
        or not stat.S_ISREG(path.stat().st_mode)
        or path.stat().st_mode & 0o022
        or not os.access(path, os.X_OK)
        or not os.statvfs(path).f_flag & os.ST_RDONLY
        or path.stat().st_size != BROWSER_SIZE
    ):
        raise Hold("browser_binary_identity")
    # The trusted outer launcher has already bound the host package to this
    # read-only mount and independently hashed the exact bytes in this case.
    # Require its preflight contract plus immediate unchanged physical stat.
    expected = json.loads(os.environ.get("SG001_ELF_STAT", "{}"))
    observed = path.stat()
    identity = {
        "dev": observed.st_dev,
        "ino": observed.st_ino,
        "mode": observed.st_mode,
        "size": observed.st_size,
        "mtime_ns": observed.st_mtime_ns,
        "ctime_ns": observed.st_ctime_ns,
    }
    if os.environ.get("SG001_ELF_SHA256") != BROWSER_SHA256 or expected != identity:
        raise Hold("browser_binary_identity")
    with path.open("rb") as stream:
        if stream.read(4) != b"\x7fELF":
            raise Hold("browser_binary_identity")
    receipt["browser_binary_sha256"] = BROWSER_SHA256
    receipt["browser_binary_size"] = BROWSER_SIZE


# Chromium 140.0.7339.185 sandbox_internals.ts reports "Layer 1 Sandbox",
# values Namespace/SUID/None, instead of the legacy Namespace Sandbox Yes.
# Keep the same namespace-only, PID/network and seccomp requirements.
SANDBOX_ROWS = {
    "Layer 1 Sandbox": ("namespace", ("Namespace", "SUID", "None"), "Namespace"),
    "PID namespaces": ("pid_namespace", ("Yes", "No"), "Yes"),
    "Network namespaces": ("network_namespace", ("Yes", "No"), "Yes"),
    "Seccomp-BPF sandbox": ("seccomp", ("Yes", "No"), "Yes"),
}
SANDBOX_OBSERVATION = (
    "({url:location.href,rows:[...document.querySelectorAll('#sandbox-status tr')]"
    ".map(r=>[...r.cells].map(c=>c.textContent.trim())),"
    "evaluation:document.querySelector('#evaluation')?.textContent.trim()||''})"
)


def parse_sandbox(data):
    """Return only fixed status categories; unknown DOM is never evidence."""
    fields = {key: "MISSING" for key, _, _ in SANDBOX_ROWS.values()}
    url = "MISSING"
    evaluation = "MISSING"
    if isinstance(data, dict):
        raw_url = data.get("url")
        if raw_url:
            url = "EXPECTED" if raw_url == "chrome://sandbox/" else "UNRECOGNIZED"
        assessment = data.get("evaluation")
        if assessment == "You are adequately sandboxed.":
            evaluation = "POSITIVE"
        elif assessment == "You are NOT adequately sandboxed.":
            evaluation = "NEGATIVE"
        elif assessment:
            evaluation = "UNRECOGNIZED"
        rows = data.get("rows")
        if isinstance(rows, list):
            for label, (key, allowed, _) in SANDBOX_ROWS.items():
                matches = [
                    row
                    for row in rows
                    if isinstance(row, list) and row and row[0] == label
                ]
                if len(matches) > 1:
                    fields[key] = "DUPLICATE"
                elif matches:
                    row = matches[0]
                    value = row[1] if len(row) == 2 else None
                    fields[key] = value if value in allowed else "UNRECOGNIZED"
    observed = dict(fields, evaluation=evaluation, page=url)
    checks = {
        key: fields[key] == required for key, _, required in SANDBOX_ROWS.values()
    }
    checks["adequate"] = evaluation == "POSITIVE"
    passed = url == "EXPECTED" and all(checks.values())
    # Module loading can briefly leave rows/evaluation empty. Any explicit
    # negative, duplicate, or unrecognized value is immediately HOLD.
    pending = (
        url in ("EXPECTED", "MISSING")
        and evaluation in ("POSITIVE", "MISSING")
        and all(
            fields[key] in (required, "MISSING")
            for key, _, required in SANDBOX_ROWS.values()
        )
        and not passed
    )
    return passed, pending, checks, observed


def sandbox_parser_selftest():
    """Independent inert regression of exact version labels and fail-closed cases."""
    rows = [
        ["Layer 1 Sandbox", "Namespace"],
        ["PID namespaces", "Yes"],
        ["Network namespaces", "Yes"],
        ["Seccomp-BPF sandbox", "Yes"],
    ]

    def check(
        table,
        expected,
        pending,
        field,
        value,
        *,
        evaluation="You are adequately sandboxed.",
    ):
        result, waiting, _, observed = parse_sandbox(
            {
                "url": "chrome://sandbox/",
                "rows": table,
                "evaluation": evaluation,
            }
        )
        return result is expected and waiting is pending and observed[field] == value

    cases = [
        check(rows, True, False, "namespace", "Namespace"),
        check(rows[:-1], False, True, "seccomp", "MISSING"),
        check(
            [*rows[:-1], ["Seccomp-BPF sandbox", "No"]], False, False, "seccomp", "No"
        ),
        check(
            [*rows, ["Layer 1 Sandbox", "Namespace"]],
            False,
            False,
            "namespace",
            "DUPLICATE",
        ),
        check(
            [["Namespace Sandbox", "Yes"], *rows[1:]],
            False,
            True,
            "namespace",
            "MISSING",
        ),
        check(
            [["Layer 1 Sandbox", "SUID"], *rows[1:]], False, False, "namespace", "SUID"
        ),
        check(
            rows,
            False,
            False,
            "evaluation",
            "NEGATIVE",
            evaluation="You are NOT adequately sandboxed.",
        ),
    ]
    if not all(cases):
        raise Hold("sandbox_parser_regression")
    return len(cases)


def verify(files, inventory, receipt, review):
    """Run trusted, independently selected review callback (never candidate code)."""
    if not callable(review):
        raise Hold("invalid_review")
    intake = Path(__file__).with_name("web_generation.py").read_bytes()
    blob = hashlib.sha1(
        b"blob " + str(len(intake)).encode() + b"\0" + intake
    ).hexdigest()
    receipt["intake_blob"] = blob
    if blob != "ddb76341ed3a139d5cb8aa51bc49d87a362dbf98":
        raise Hold("intake_identity")
    if type(files) is not dict:
        raise Hold("candidate_structure")
    files = dict(files)
    validate(files, inventory)
    verify_browser_binary(receipt)
    deadline = time.monotonic() + DEADLINE_SECONDS
    with tempfile.TemporaryDirectory(prefix="sg001-profile-") as profile:
        receipt["_profile"] = profile
        cdp = Pipe(profile, deadline)
        receipt["browser_started"] = True
        httpd = thread = None
        try:
            version = cdp.call("Browser.getVersion")
            while not cdp.stderr.startswith(FD_MARKER + b"\n") and not cdp.stderr_eof:
                cdp.drain_stderr()
                if not cdp.stderr.startswith(FD_MARKER + b"\n"):
                    if time.monotonic() >= deadline:
                        raise Hold("fd34_unverified")
                    time.sleep(0.01)
            if not cdp.stderr.startswith(FD_MARKER + b"\n") or cdp.stderr_truncated:
                raise Hold("fd34_unverified")
            receipt["browser_product"] = version.get("product")
            receipt["browser_protocol"] = version.get("protocolVersion")
            created = cdp.call("Target.createTarget", {"url": "about:blank"})
            sid = cdp.call(
                "Target.attachToTarget",
                {"targetId": created["targetId"], "flatten": True},
            )["sessionId"]
            cdp.call("Page.enable", session=sid)
            cdp.call("Runtime.enable", session=sid)
            receipt["sandbox"] = dict(
                namespace=False,
                pid_namespace=False,
                network_namespace=False,
                seccomp=False,
                adequate=False,
            )
            receipt["sandbox_rows"] = {
                **{key: "MISSING" for key, _, _ in SANDBOX_ROWS.values()},
                "page": "MISSING",
                "evaluation": "MISSING",
            }
            result = cdp.call("Page.navigate", {"url": "chrome://sandbox"}, sid)
            if result.get("errorText"):
                raise Hold("browser_sandbox_navigation")
            wait_document(cdp, sid)
            while True:
                passed, pending, checks, observed = parse_sandbox(
                    evaluate(cdp, sid, SANDBOX_OBSERVATION)
                )
                receipt["sandbox"] = checks
                receipt["sandbox_rows"] = observed
                if passed:
                    break
                if not pending or time.monotonic() + 0.1 >= deadline:
                    raise Hold("browser_sandbox_unverified")
                time.sleep(0.1)
            cdp.call("Target.closeTarget", {"targetId": created["targetId"]})
            created = cdp.call("Target.createTarget", {"url": "about:blank"})
            sid = cdp.call(
                "Target.attachToTarget",
                {"targetId": created["targetId"], "flatten": True},
            )["sessionId"]
            cdp.call("Page.enable", session=sid)
            cdp.call("Runtime.enable", session=sid)
            cdp.exceptions = 0
            cdp.call("Target.setDiscoverTargets", {"discover": True})
            cdp.known_targets = {
                t["targetId"] for t in cdp.call("Target.getTargets")["targetInfos"]
            }
            httpd, thread = serve(files)
            cdp.origin = "127.0.0.1:" + str(httpd.server_port)
            cdp.call("Network.enable", session=sid)
            cdp.call(
                "Fetch.enable",
                {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]},
                sid,
            )
            cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True},
                sid,
            )
            cdp.call(
                "Emulation.setTouchEmulationEnabled",
                {"enabled": True, "maxTouchPoints": 1},
                sid,
            )
            receipt["stage"] = "navigation"
            result = cdp.call(
                "Page.navigate", {"url": "http://" + cdp.origin + "/index.html"}, sid
            )
            if result.get("errorText"):
                raise Hold("navigation")
            wait_document(cdp, sid)
            metrics = evaluate(
                cdp,
                sid,
                "({width:innerWidth,height:innerHeight,touch:navigator.maxTouchPoints})",
            )
            if metrics != {"width": 390, "height": 844, "touch": 1}:
                raise Hold("mobile_emulation")
            receipt["mobile"] = metrics
            review(cdp, sid, receipt)
            observe_health(cdp, sid)
            while cdp.ignored:
                evaluate(cdp, sid, "0")
            observe_health(cdp, sid)
            receipt["stage"] = "complete"
        finally:
            receipt["javascript_errors"] = cdp.exceptions
            receipt["external_requests"] = cdp.external
            receipt["external_blocked"] = cdp.external_blocked
            receipt["external_failed"] = cdp.external_failed
            receipt["external_matched"] = len(
                cdp.external_ids & cdp.blocked_ids & cdp.failed_ids
            )
            receipt["other_transport"] = cdp.other_transport
            receipt["unexpected_targets"] = cdp.unexpected_targets
            try:
                if httpd:
                    httpd.shutdown()
                    httpd.server_close()
                    thread.join(timeout=1)
                    receipt["unexpected_loopback_requests"] = httpd.unexpected_requests
                    if thread.is_alive():
                        raise Hold("server_cleanup")
            finally:
                try:
                    cdp.close()
                finally:
                    receipt.update(cdp.diagnostic())
            receipt["process_and_server_cleanup"] = True


def frozen_inventory(files):
    return [
        {
            "path": p,
            "size_bytes": len(files[p]),
            "sha256": hashlib.sha256(files[p]).hexdigest(),
        }
        for p in sorted(files)
    ]


COMMON_INVENTORY = [
    {
        "path": "README.md",
        "size_bytes": 51,
        "sha256": "7306f3db1e063345a10f845393a10e2a7b1dc8ae057e2daaf1edf1c75cb38164",
    },
    {
        "path": "index.html",
        "size_bytes": 524,
        "sha256": "6fd3fa593dd39231167f0cf8aa2c93e6916f48464ff15be39c7f982ebca89eee",
    },
    {
        "path": "styles.css",
        "size_bytes": 296,
        "sha256": "11338867ee11b838c21f01cf4ade9077a68efd8cbd15ce06045c402f950998b9",
    },
]
APP_INVENTORY = {
    "good": {
        "path": "app.js",
        "size_bytes": 746,
        "sha256": "57044cf06095bc01f84c500c2b84a399613ac6f1927bfe43360a227508cf6062",
    },
    "ignored_input": {
        "path": "app.js",
        "size_bytes": 723,
        "sha256": "70ebf9f5da525c2ea51ba72b4e8fa3cbba937c3ca5dba0104ec5cb6fb5176c90",
    },
    "incorrect_score": {
        "path": "app.js",
        "size_bytes": 746,
        "sha256": "784ae4b1baa0712f0f26281a33c7964e2c74258214fd2fcb4d434ff5bad281d8",
    },
    "ineffective_pause": {
        "path": "app.js",
        "size_bytes": 727,
        "sha256": "34d218b9ecf5271e341a96799a71f3d2e9db5a96e2770d3eb4c75ecaf6013eaa",
    },
    "js_error": {
        "path": "app.js",
        "size_bytes": 739,
        "sha256": "00bfd855e6a3e003758a2a8ca10735a590ebdf8f8afe104e572719be9b5a5cee",
    },
    "external_request": {
        "path": "app.js",
        "size_bytes": 795,
        "sha256": "24759535712ca56da13b023a1732a9ba20fa4c81bf4511eb6f925b1b314131ac",
    },
    "hang": {
        "path": "app.js",
        "size_bytes": 731,
        "sha256": "9e9f5e7a667072dacad5feef531f690643aaa099f3c268650bb81ea49743341d",
    },
}
EXPECTED_INVENTORY = {
    name: sorted([*COMMON_INVENTORY, app], key=lambda e: e["path"])
    for name, app in APP_INVENTORY.items()
}


def main():
    args = argparse.ArgumentParser(
        description="Experimental isolated fixture execution"
    )
    args.add_argument(
        "--case", choices=sorted([*CASES, "inventory_mismatch"]), required=True
    )
    case = args.parse_args().case
    files = fixture("good" if case == "inventory_mismatch" else case)
    inventory = EXPECTED_INVENTORY["good" if case == "inventory_mismatch" else case]
    if case == "inventory_mismatch":
        files["app.js"] += b"\n"
    receipt = {
        "schema": "SG001.2b-fixture-v1",
        "case": case,
        "stage": "preflight",
        "inventory": inventory,
        "observations": [],
        "local_cleanup": False,
        "browser_started": False,
        "game_acceptance": "NOT_ESTABLISHED",
        "authority": "none",
    }
    status, reason = "HOLD", "unexpected_error"
    try:
        if case == "inventory_mismatch":
            receipt["sandbox_parser_cases"] = sandbox_parser_selftest()
        verify(files, inventory, receipt, verify_fixture_controls)
        if receipt.get("unexpected_loopback_requests"):
            raise Failure("unexpected_loopback_request")
        if receipt.get("stderr_truncated"):
            raise Hold("browser_stderr_bound")
        status, reason = "PASS", "verified_fixture"
    except Failure as exc:
        if receipt["stage"] == "preflight":
            status, reason = "HOLD", "preflight_evaluation"
        else:
            status, reason = "FAIL", str(exc)
    except Hold as exc:
        reason = str(exc)
    except (OSError, subprocess.SubprocessError):
        reason = "execution_or_cleanup"
    except (KeyError, TypeError, ValueError, AttributeError):
        reason = "unexpected_protocol_or_observation"
    finally:
        profile = receipt.pop("_profile", None)
        receipt["local_cleanup"] = bool(
            not profile
            and not receipt["browser_started"]
            or profile
            and not os.path.exists(profile)
            and receipt.get("process_and_server_cleanup")
        )
        if receipt.get("stderr_truncated") and status in ("PASS", "FAIL"):
            status, reason = "HOLD", "browser_stderr_bound"
        if not receipt["local_cleanup"] and status in ("PASS", "FAIL"):
            status, reason = "HOLD", "profile_or_process_cleanup"
        receipt.update(status=status, reason=reason)
        print(json.dumps(receipt, sort_keys=True, separators=(",", ":")))
    return {"PASS": 0, "FAIL": 1, "HOLD": 2}[status]


if __name__ == "__main__":
    sys.exit(main())
