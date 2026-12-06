import asyncio
import json
import logging
import os
import urllib.request

from slixmpp import ClientXMPP
from botlib import CommandLibrary

OLLAMA_URL = os.getenv(
    "OLLAMA_URL",
    "http://127.0.0.1:11434/api/chat",
)
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:1.7b")
OLLAMA_BASE_URL = OLLAMA_URL.removesuffix("/api/chat")

commands = CommandLibrary(
    admin_jids=os.getenv("ADMIN_JIDS", "").split(","),
    debug_dir="/var/cache/bot",
    git_repo=os.getenv("GIT_REPO"),
    git_branch=os.getenv("GIT_BRANCH"),
    ollama_base_url=OLLAMA_BASE_URL,
    default_model=OLLAMA_MODEL,
)

# XMPP_JID must be a full JID with a unique resource for each machine.
XMPP_JID = os.environ["XMPP_JID"]
XMPP_PASSWORD = os.environ["XMPP_PASSWORD"]


# Allowed bare JIDs, separated by commas.
ALLOWED_JIDS = {
    value.strip().casefold()
    for value in os.getenv("ALLOWED_JIDS", "").split(",")
    if value.strip()
}

# Allowed are domain names, separated by commas.
ALLOWED_DOMAINS = {
    value.strip().casefold()
    for value in os.getenv("ALLOWED_DOMAINS", "").split(",")
    if value.strip()
}

MAX_HISTORY_MESSAGES = 12
MAX_REPLY_CHARS = 3500
SYSTEM_PROMPT = (
    "The chat interface provides user help via the /help command. "
    "That help contains user settings and usage instructions outside "
    "the prompt context. Do not claim to know its full contents; direct "
    "users to /help when they ask about interface features or settings."
)

# Settings and history are stored separately for each full JID.
histories = {}
chat_settings = {}

DEFAULT_SETTINGS = {
    "num_ctx": 4096,
    "num_batch": 128,
    "stats": False,
}

# Allowed ranges for the /set commands.
PARAM_RANGES = {
    "num_ctx": (512, 32768),
    "num_batch": (16, 2048),
}


def ask_ollama(messages, options, model):
    """Sends a request to Ollama and returns the response and full result."""
    payload = {
        "model": model,
        "messages": messages,
        "options": options,
        "think": False,
        "stream": False,
    }

    request = urllib.request.Request(
        OLLAMA_URL,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(request, timeout=600) as response:
        result = json.loads(response.read().decode("utf-8"))

    answer = result["message"]["content"].strip()
    return answer, result


def format_metrics(result):
    """Format the metrics from the completed request"""
    parts = []

    eval_count = result.get("eval_count")
    eval_duration = result.get("eval_duration")

    if eval_count is not None and eval_duration:
        tokens_per_second = eval_count / (eval_duration / 1_000_000_000)
        parts.append(f"generation: {tokens_per_second:.1f} tokens/sec")
        parts.append(f"output: {eval_count} tokens")

    prompt_count = result.get("prompt_eval_count")
    if prompt_count is not None:
        parts.append(f"input: {prompt_count} tokens")

    total_duration = result.get("total_duration")
    if total_duration is not None:
        parts.append(f"total: {total_duration / 1_000_000_000:.2f} sec")

    load_duration = result.get("load_duration")
    if load_duration is not None:
        parts.append(f"loading: {load_duration / 1_000_000_000:.2f} sec")

    if not parts:
        return "Metrics not available."

    return "Metrics — " + "; ".join(parts)


class OllamaXMPPBot(ClientXMPP):
    def __init__(self, jid, password):
        super().__init__(jid, password)
        self.auto_authorize = None
        self.add_event_handler("presence_subscribe", self.on_subscribe)

        self.add_event_handler("disconnected", self.on_disconnected)

        self.register_plugin("xep_0030")
        self.register_plugin("xep_0199")
        self["xep_0199"].enable_keepalive(interval=60, timeout=30)

        self.reconnect_task = None


        # One model request at a time in this process.
        self.ollama_lock = asyncio.Lock()

        self.add_event_handler("session_start", self.on_start)
        self.add_event_handler("message", self.on_message)
        self.add_event_handler("failed_auth", self.on_failed_auth)

    def on_subscribe(self, presence):
        sender = presence["from"]
        sender_bare = str(sender.bare).casefold()
        sender_domain = str(sender.domain).casefold()

        authorized = (
            sender_bare in ALLOWED_JIDS
            or sender_domain in ALLOWED_DOMAINS
        )

        if not authorized:
            print(
                f"Rejected add request from {sender}",
                flush=True,
            )
            return

        self.send_presence_subscription(
            pto=sender_bare,
            ptype="subscribed",
        )   
        print(
            f"Accepted add request from {sender_bare}",
            flush=True,
        )

    async def on_disconnected(self, event):
        if self.reconnect_task is None or self.reconnect_task.done():
            self.reconnect_task = asyncio.create_task(self.retry_connect())

    async def retry_connect(self):
        delay = 5

        while True:
            await asyncio.sleep(delay)
            try:
                logging.info("Attempting to reconnect to XMPP...")
                self.connect()
                return
            except Exception:
                logging.exception("Error during reconnection")
                delay = min(delay * 2, 300)


    async def on_start(self, event):
        self.send_presence(pshow="online", pstatus="Online")
        print(f"XMPP bot is connected as {self.boundjid}", flush=True)

    def on_failed_auth(self, event):
        print("authentication failed", flush=True)

    async def on_resent(self, event):
        self.send_presence(pshow="online", pstatus="Online")
    
    def send_long_message(self, recipient, text):
        """Splits long responses into smaller XMPP messages."""
        remaining = text.strip()

        while remaining:
            if len(remaining) <= MAX_REPLY_CHARS:
                part = remaining
                remaining = ""
            else:
                split_at = max(
                    remaining.rfind("\n", 0, MAX_REPLY_CHARS),
                    remaining.rfind(" ", 0, MAX_REPLY_CHARS),
                )

                if split_at < 1:
                    split_at = MAX_REPLY_CHARS

                part = remaining[:split_at].strip()
                remaining = remaining[split_at:].strip()

            if part:
                self.send_message(
                    mto=recipient,
                    mbody=part,
                    mtype="chat",
                )

    async def on_message(self, msg):
        if msg["type"] not in ("chat", "normal"):
            return

        text = (msg["body"] or "").strip()
        if not text:
            return

        sender_jid = msg["from"]
        sender_bare = str(sender_jid.bare).casefold()
        sender_domain = str(sender_jid.domain).casefold()
        sender_full = str(sender_jid)

        if (
            sender_bare not in ALLOWED_JIDS
            and sender_domain not in ALLOWED_DOMAINS
        ):
            print(
                f"Message rejected from {sender_full}",
                flush=True,
            )
            return
        commands.log_chat(sender_full, "<", text)

        # The command is processed by the bot and not sent to the model.
        text, command_reply = commands.handle(sender_full, text, chat_settings)

        if command_reply:
            self.send_long_message(sender_full, command_reply)


        # If the message contained only a command, we end here.
        if not text:
            return

        print(
            f"Query from {sender_full}: {len(text)} characters",
            flush=True,
        )

        async with self.ollama_lock:
            conversation = histories.setdefault(sender_full, [])

            conversation.append({
                "role": "user",
                "content": text,
            })
            conversation[:] = conversation[-MAX_HISTORY_MESSAGES:]

            settings = chat_settings.setdefault(
                sender_bare,
                {
                    **DEFAULT_SETTINGS,
                    "model": OLLAMA_MODEL,
                },
            )


            options = {
                "num_ctx": settings["num_ctx"],
                "num_batch": settings["num_batch"],
            }
            
            commands.log_chat(sender_full, "<<", text)


            ollama_messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                *conversation,
            ]

            try:
                answer, result = await asyncio.to_thread(
                    ask_ollama,
                    ollama_messages,
                    options,
                    settings["model"],
                )
            except Exception:
                logging.exception(
                    "Error when requesting Ollama for %s",
                    sender_full,
                )
                self.send_message(
                    mto=sender_full,
                    mbody="An error occurred while generating a response.",
                    mtype="chat",
                )
                return
                
            commands.log_chat(sender_full, ">>", answer)
            
            if not answer:
                answer = "The model returned an empty response."

            # Only the model's text is recorded in the history,
            # without the added metrics.
            conversation.append({
                "role": "assistant",
                "content": answer,
            })
            conversation[:] = conversation[-MAX_HISTORY_MESSAGES:]

            reply = answer

            if settings["stats"]:
                reply += "\n\n[" + format_metrics(result) + "]"

            print(
                f"Sending response to {sender_full}: "
                f"{len(reply)} characters",
                flush=True,
            )
            commands.log_chat(sender_full, ">", reply)
            self.send_long_message(sender_full, reply)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)

    bot = OllamaXMPPBot(XMPP_JID, XMPP_PASSWORD)
    bot.connect()
    asyncio.get_event_loop().run_forever()

