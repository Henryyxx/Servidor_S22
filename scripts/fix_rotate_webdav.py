import getpass
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

prefix = Path("/data/data/com.termux/files/usr")
run_file = prefix / "etc/sv/rclone-webdav/run"
cert = Path("/data/data/com.termux/files/home/.config/rclone/tls-webdav/server.crt")
key = Path("/data/data/com.termux/files/home/.config/rclone/tls-webdav/server.key")
sv = prefix / "bin/sv"
env = os.environ.copy()
env["PREFIX"] = str(prefix)
env["SVDIR"] = str(prefix / "var/service")

def service_status():
    result = subprocess.run(
        [str(sv), "status", "rclone-webdav"],
        env=env, capture_output=True, text=True, timeout=5
    )
    return (result.stdout + result.stderr).strip()

def write_atomic(data, mode):
    fd, temp_name = tempfile.mkstemp(prefix=".run-", dir=str(run_file.parent))
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(data)
        os.chmod(temp_name, mode)
        os.replace(temp_name, run_file)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)

if not run_file.is_file() or not cert.is_file() or not key.is_file():
    print("WEBDAV_CONFIG_OR_CERT_MISSING; no changes made")
    sys.exit(1)

original = run_file.read_bytes()
text = original.decode("utf-8")
lines = text.splitlines(keepends=True)
exec_lines = [i for i, line in enumerate(lines) if line.lstrip().startswith("exec ")]
if len(exec_lines) != 1:
    print("WEBDAV_EXEC_LINE_NOT_UNIQUE; no changes made")
    sys.exit(1)

index = exec_lines[0]
line = lines[index]
if "rclone serve webdav" not in line or str(cert) not in line:
    print("WEBDAV_COMMAND_NOT_RECOGNIZED; no changes made")
    sys.exit(1)
if not re.search(r"(?<!\S)--key(?:=|\s)", line):
    print("WEBDAV_KEY_FLAG_MISSING; no changes made")
    sys.exit(1)

cert_flag = re.compile(r"(?<!\S)--cert(?:=|\s)")
if not cert_flag.search(line):
    if line.count(str(cert)) != 1:
        print("WEBDAV_CERT_PATH_NOT_UNIQUE; no changes made")
        sys.exit(1)
    line = line.replace(str(cert), "--cert " + str(cert), 1)

pass_flag = re.compile(
    r"(?<!\S)--pass(?:=|\s+)(?:'[^']*'|\"(?:\\.|[^\"\\])*\"|[^\s#]+)"
)
matches = list(pass_flag.finditer(line))
if len(matches) != 1:
    print("WEBDAV_PASSWORD_OPTION_NOT_UNIQUE; no changes made")
    sys.exit(1)

new_password = getpass.getpass("Nueva contraseña WebDAV (entrada oculta): ")
confirmation = getpass.getpass("Repítela para confirmar: ")
if new_password != confirmation:
    print("PASSWORDS_DO_NOT_MATCH; no changes made")
    sys.exit(1)
if not re.fullmatch(r"[A-Za-z0-9._-]{12,128}", new_password):
    print("Use 12-128 characters: letters, digits, dot, underscore, hyphen.")
    sys.exit(1)

line = pass_flag.sub(
    lambda match: re.match(r"(?<!\S)--pass(?:=|\s+)", match.group(0)).group(0)
                  + new_password,
    line, count=1
)
lines[index] = line
updated = "".join(lines).encode("utf-8")

backup = run_file.with_name("run.before-password-change-" + time.strftime("%Y%m%d-%H%M%S"))
fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, "wb") as saved:
    saved.write(original)

mode = stat.S_IMODE(run_file.stat().st_mode)
was_running = service_status().startswith("run: rclone-webdav:")
write_atomic(updated, mode)
action = "restart" if was_running else "up"
try:
    subprocess.run([str(sv), action, "rclone-webdav"],
                   env=env, capture_output=True, text=True, timeout=15)
except Exception:
    pass

for _ in range(20):
    if service_status().startswith("run: rclone-webdav:"):
        print("WEBDAV_PASSWORD_UPDATED; service active")
        sys.exit(0)
    time.sleep(0.5)

write_atomic(original, mode)
try:
    subprocess.run([str(sv), "up", "rclone-webdav"],
                   env=env, capture_output=True, text=True, timeout=15)
except Exception:
    pass
print("WEBDAV_START_FAILED; original config restored")
sys.exit(1)