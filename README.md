# Ollama XMPP Bot

An XMPP chatbot that forwards messages to an Ollama server and returns the model's replies over XMPP.

## Features

- Sends chat messages to Ollama's `/api/chat` endpoint.
- Keeps separate conversation histories for each full XMPP JID.
- Supports per-chat `/set` commands for `num_ctx`, `num_batch`, and metrics.
- Restricts access using an allowlist of JIDs and/or domains.
- Splits long replies into smaller XMPP messages.

## Requirements

- Natural intelligence - turn ON your brain
- Python 3
- An XMPP account for the bot
- Ollama installed and running
- A model available in Ollama
- Linux with `systemd` for the service and deployment examples

## Installation

Clone the repository and create a virtual environment:

```bash
git clone https://github.com/cointechnet/ollama-xmpp-bot.git 
cd ollama-xmpp-bot

python3 -m venv .venv
.venv/bin/pip install slixmpp
```

Create a `.env` file in the project directory:

```dotenv
XMPP_JID=bot@example.org/resource
XMPP_PASSWORD=replace-with-your-xmpp-password
ALLOWED_JIDS=user@example.org
ALLOWED_DOMAINS=
ADMIN_JIDS=
GIT_REPO=/srv/bot/project
GIT_BRANCH=main
OLLAMA_URL=http://127.0.0.1:11434/api/chat
OLLAMA_MODEL=qwen3:1.7b
```

Set `ALLOWED_JIDS`, `ALLOWED_DOMAINS`, or both. Do not commit `.env` or put real credentials in the repository.

Restrict access to the file:

```bash
chmod 600 .env
```

To start the bot manually:

```bash
set -a
. ./.env
set +a
.venv/bin/python bot.py
```

## Chat commands

Commands must be on the first line of a message:

```text
/set num_ctx=2048
/set num_batch=128
/set stats=on
/set stats=off
```

A command can be followed by a prompt in the same message:

```text
/set num_ctx=2048
Summarize this text.
```

Settings are kept in memory for each full JID and reset when the bot restarts. When metrics are enabled, the bot appends metrics from the completed Ollama response.

## Run as a systemd service

Create `/etc/systemd/system/ollama-xmpp-bot.service`. Replace `<LINUX_USER>` with the Linux account that will run the bot, and adjust the project path if needed:

```ini
[Unit]
Description=Ollama XMPP bot
After=network-online.target ollama.service
Wants=network-online.target

[Service]
Type=simple
User=<LINUX_USER>
WorkingDirectory=/home/<LINUX_USER>/ollama-xmpp-bot
EnvironmentFile=/home/<LINUX_USER>/ollama-xmpp-bot/.env
ExecStart=/home/<LINUX_USER>/ollama-xmpp-bot/.venv/bin/python /home/<LINUX_USER>/ollama-xmpp-bot/bot.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable and start the service:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ollama-xmpp-bot
```

Check its status and logs:

```bash
systemctl status ollama-xmpp-bot
journalctl -u ollama-xmpp-bot -f
```

## Automatic deployment

A GitHub Actions self-hosted runner can update the repository and restart the bot after a push to the deployment branch.

Install the runner on the machine that runs the bot, and install it as a service. Configure a workflow to update the checkout and restart `ollama-xmpp-bot` after pushes to the chosen branch.

The runner executes workflow commands on the machine where it is installed. Use it only with trusted workflows, and do not allow untrusted pull requests to run deployment jobs.

## License

This project is licensed under the GNU Affero General Public License v3.0 or later. See `LICENSE`.

Copyright (C) 2026 Rossen Karpuzov

