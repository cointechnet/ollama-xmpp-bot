# botlib.py
import logging
import os
import re
import json
import urllib.request
import subprocess
from pathlib import Path

DEFAULT_SETTINGS = {
    "num_ctx": 4096,
    "num_batch": 128,
    "stats": False,
    "model": "qwen3:1.7b",
}

PARAM_RANGES = {
    "num_ctx": (512, 32768),
    "num_batch": (16, 2048),
}


def jid_key(jid):
    """Normalizes JID for use as a key."""
    return str(jid).split("/", 1)[0].casefold()


def safe_log_name(jid):
    """
    Converts bare JID to a readable, safe name.
    Example: user@example.org -> user_example.org.log
    """
    bare = jid_key(jid)
    name = bare.replace("@", "_")
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", name)
    name = name.strip("._")

    if not name or name in {".", ".."}:
        name = "unknown"

    # Prevent path traversal and keep names at reasonable length
    name = name.replace("..", "_")[:180]
    return f"{name}.log"


class CommandLibrary:
    def __init__(
        self,
        *,
        admin_jids,
        debug_dir="/var/cache/bot",
        git_repo=None,
        git_branch=None,
        service_name="ollama-xmpp-bot.service",
        help_file=None,
        ollama_base_url="http://127.0.0.1:11434",
        default_model="qwen3:1.7b",
    ):
        self.admin_jids = {jid_key(jid) for jid in admin_jids}
        self.debug_dir = Path(debug_dir).resolve()
        self.git_repo = Path(git_repo).resolve() if git_repo else None
        self.git_branch = git_branch
        self.service_name = service_name
        self.help_file = (
            Path(help_file).resolve()
            if help_file
            else Path(__file__).with_name("help.md").resolve()
        )
        self.ollama_base_url = ollama_base_url.rstrip("/")
        self.default_model = default_model


        # Files and directories are created with restricted permissions.
        self.debug_dir.mkdir(mode=0o750, parents=True, exist_ok=True)

        self.debug_modes = set()  # JIDs with turned on debug
        self.debug_all = False

    def _settings_for(self, jid, chat_settings):
        key = jid_key(jid)
        if key not in chat_settings:
            chat_settings[key] = {
                **DEFAULT_SETTINGS,
                "model": self.default_model,
            }
        return chat_settings[key]

    def _ollama_get(self, endpoint, detailed=False):
        request = urllib.request.Request(
            f"{self.ollama_base_url}{endpoint}",
            headers={"Accept": "application/json"},
            method="GET",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))

    def _show_models(self):
        try:
            result = self._ollama_get("/api/tags", detailed=True)
            models = result.get("models", [])
        except Exception:
            logging.exception("Failed to retrieve Ollama models")
            return "Failed to load the model list."

        if not models:
            return "No available models."

        lines = []
        for item in models:
            name = item.get("name", "unknown model")
            capabilities = item.get("capabilities", [])
            input_types = item.get("input_types", [])

            capabilities_str = ", ".join(capabilities) if capabilities else "No capabilities specified"
            input_types_str = ", ".join(input_types) if input_types else "No input data types specified"

            lines.append(f"{name}\n  Capabilities: {capabilities_str}\n  Input data types: {input_types_str}")

        return "Available models:\n" + "\n".join(lines)

    def _show_processes(self):
        try:
            result = self._ollama_get("/api/ps")
            models = result.get("models", [])
        except Exception:
            logging.exception("Failed to retrieve Ollama processes")
            return "Failed to load the process list."

        if not models:
            return "No running Ollama processes."

        lines = []
        for item in models:
            name = item.get("name", "unknown model")
            size = item.get("size")
            size_text = f", size: {size} bytes" if size is not None else ""
            lines.append(f"{name}{size_text}")

        return "Running processes:\n" + "\n".join(lines)


    def is_admin(self, jid):
        return jid_key(jid) in self.admin_jids

    def _log_path(self, jid):
        path = (self.debug_dir / safe_log_name(jid)).resolve()
        if path.parent != self.debug_dir:
            raise ValueError("Invalid debug log path ")
        return path

    def log_chat(self, jid, direction, text):
        """
        direction: '<', '>', '<<' or '>>'.
        Log only when debug is enabled.
        """
        key = jid_key(jid)
        if not self.debug_all and key not in self.debug_modes:
            return

        timestamp = logging.Formatter(
            "%(asctime)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        ).format(logging.LogRecord(
            name="chat-debug",
            level=logging.INFO,
            pathname="",
            lineno=0,
            msg="",
            args=(),
            exc_info=None,
        ))

        # One line per record to avoid mixing multi-line messages.
        one_line = str(text).replace("\r", "\\r").replace("\n", "\\n")
        line = f"{timestamp} {direction} {one_line}\n"

        path = self._log_path(key)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o640)
        try:
            with os.fdopen(fd, "a", encoding="utf-8") as file:
                file.write(line)
        except Exception:
            # dopen takes ownership of fd; we don't hide errors.
            raise

    def _git(self, *args):
        if not self.git_repo or not self.git_branch:
            return "Git is not configured."

        # Only the fixed repo and branch; no shell and no arguments from chat.
        command = ["git", "-C", str(self.git_repo), *args]
        try:
            result = subprocess.run(
                command,
                check=False,
                capture_output=True,
                text=True,
                timeout=180,
                env=os.environ.copy(),
            )
        except subprocess.TimeoutExpired:
           return "Git operation timed out."
        except OSError:
           return "Failed to start Git."

        # We don't return arbitrary output to XMPP.
        output = (result.stdout or result.stderr or "").strip()
        output = output[:2500]

        if result.returncode:
            return f"Git operation failed (code {result.returncode}).\n{output}"
        return output or "Git operation completed successfully."

    def _git_pull(self):
        return self._git(
            "pull", "--ff-only", "origin", self.git_branch
        )

    def _git_push(self):
        return self._git(
            "push", "origin", self.git_branch
        )

    def _reboot(self):
        try:
            result = subprocess.run(
                [
                    "sudo", "-n",
                    "/usr/bin/systemctl", "restart",
                    self.service_name,
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            return "Service restart failed."

        if result.returncode:
            return "Restart failed."
        return "Restart request sent."

    def handle(self, jid, text, chat_settings):
        """
        Returns (text_to_model, user_response).
        """
        lines = text.splitlines()
        if not lines:
            return text, None

        first = lines[0].strip()
        parts = first.split()
        command = parts[0].casefold()
        key = jid_key(jid)

        if command == "/help":
            try:
                help_text = self.help_file.read_text(encoding="utf-8").strip()
            except OSError:
                logging.exception("Failed to read help file")
                return "", "Help information is not available."
            return "", help_text or "Help file is empty."

        settings = self._settings_for(jid, chat_settings)

        if command == "/show":
            argument = " ".join(parts[1:]).casefold()

            if argument == "metrics":
                status = "enabled" if settings["stats"] else "disabled"
                return "", f"Metrics: {status}."

            if argument == "system values":
                return "", (
                    f"num_ctx: {settings['num_ctx']}\n"
                    f"num_batch: {settings['num_batch']}"
                )

            if argument == "models":
                return "", self._show_models()

            if argument == "processes":
                if not self.is_admin(jid):
                    return "", "You don't have permission for this command."
                return "", self._show_processes()

            return "", (
                "Available commands:\n"
                "/show metrics\n"
                "/show system values\n"
                "/show models\n"
                "/show processes"
            )

        if command == "/set":
            if len(parts) < 2 or "=" not in parts[1]:
                return "", (
                    "Format: /set stats=on|off, "
                    "/set num_ctx=2048, /set num_batch=128 "
                    "or /set model=qwen3:1.7b"
                )

            name, value = parts[1].split("=", 1)
            name = name.casefold()
            value = value.strip()

            if name == "stats":
                normalized = value.casefold()
                if normalized not in {"on", "off"}:
                    return "", "Use /set stats=on or /set stats=off."
                settings["stats"] = normalized == "on"
                return "", (
                    "Metrics are enabled."
                    if settings["stats"]
                    else "Metrics are disabled."
                )

            if name in PARAM_RANGES:
                try:
                    number = int(value)
                except ValueError:
                    return "", f"{name} must be an integer."

                minimum, maximum = PARAM_RANGES[name]
                if not minimum <= number <= maximum:
                    return "", f"For {name}, the allowed value range is from {minimum} to {maximum}."

                settings[name] = number
                return "", f"{name} is set to {number}."

            if name == "model":
                if not value:
                    return "", "Specify a model tag, for example /set model=qwen3:1.7b."
                settings["model"] = value
                return "", f"The model for this chat is set to {value}."

            return "", "Available settings: stats, num_ctx, num_batch, model."
            
        if first.startswith("/"):
            if not self.is_admin(jid):
                return "", "You don't have permission for this command.."

            if command == "/debug":
                if len(parts) != 2 or parts[1].casefold() not in {"user", "all", "off"}:
                    return "", "Format: /debug user, /debug all or /debug off"

                mode = parts[1].casefold()
                if mode == "user":
                    self.debug_modes.add(key)
                    return "", "Debug logging is enabled for this chat."
                if mode == "all":
                    self.debug_all = True
                    return "", "Debug logging is enabled for all chats."

                self.debug_all = False
                self.debug_modes.clear()
                return "", "Debug logging is disabled."

            if command == "/git":
                if len(parts) != 2:
                    return "", "Format: /git pull or /git push"
                action = parts[1].casefold()
                if action == "pull":
                    return "", self._git_pull()
                if action == "push":
                    return "", self._git_push()
                return "", "Only /git pull and /git push are supported."

            if command == "/reboot":
                return "", self._reboot()

        return text, None
