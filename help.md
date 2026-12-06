# Ollama XMPP Bot - help section

# Basic usage

Send a message to the bot with your prompt. The bot forwards it to Ollama and sends back the answer.

Long answers are split into multiple XMPP messages. Each message contains up to 3,500 characters. The bot keeps a limited conversation history for each chat.

Bot commands are handled by the bot, not by the AI model. Send a command on the first line of a message. For best results, send commands by themselves.

# Commands

## Help

*    /help — displays this help file.

## Show information

* /show — displays the available /show commands.
* /show metrics — shows whether answer metrics are enabled.
* /show system values — shows the current num_ctx and num_batch values.
* /show models — lists model tags available from Ollama.
* /show processes — lists currently running Ollama processes. Administrators only.

## Change settings

Settings are kept in memory and apply until the bot restarts.

* /set stats=on — include generation metrics with answers.
* /set stats=off — stop including metrics.
* /set num_ctx=2048 — set the context size. Allowed range: 512–32768.
* /set num_batch=128 — set the batch size. Allowed range: 16–2048.
* /set model=qwen3:1.7b — select a model for your chat. Use a tag listed by /show models.

Higher context or batch values may require more system resources.


# Administrator commands

These commands are restricted to administrators:

* /debug user — enable chat logging for this chat.
* /debug all — enable chat logging for all chats.
* /debug off — disable debug logging.
* /git pull — pull the configured Git branch.
* /git push — push to the configured Git branch.
* /reboot — request a bot service restart.


