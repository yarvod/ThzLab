"""A Telegram bot for the window's tests: as the window's child it says what the real
one says, without Telegram. Its command: python fake_bot.py MODE, then what the window
adds (--journal, --child)."""

import sys
import time

from thzlab_core.application.bot import Read, Reading, Ready, encode_event

mode = sys.argv[1]
if mode == "refused":
    print("INFO thzlab_bot: starting", file=sys.stderr, flush=True)
    print(
        "thzlab-bot: Telegram refused the token: copy it from @BotFather again",
        file=sys.stderr,
    )
    sys.exit(1)
told = sys.stdout.buffer
print(
    f"INFO thzlab_bot: arguments {' '.join(sys.argv[2:])}", file=sys.stderr, flush=True
)
told.write(encode_event(Ready("thzlab_test_bot")))
told.flush()
if mode == "reads":
    told.write(encode_event(Reading("alice_lab", 2)))
    told.write(encode_event(Read("alice_lab", ["2026-12-08-abcdef"])))
    told.flush()
if mode == "stubborn":  # does not stop when asked
    while True:
        time.sleep(1)
sys.stdin.buffer.read()  # until the window closes stdin
print("INFO thzlab_bot: asked to stop", file=sys.stderr, flush=True)
