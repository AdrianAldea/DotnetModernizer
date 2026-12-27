"""What a person writes to the model after an upgrade has ended, and what the model answers.

Messages and answers are entries of the history, between the attempts: {"event": "asked", "message"} and
{"event": "answered", "explanation"}. So the order of everything that happened is kept in one place.
"""

from itertools import takewhile

ATTEMPTS = 3  # for each message


def asked(attempt: int, message: str, only_answer: bool = False) -> dict:
    """The change of the state that lets the graph go on with a message."""
    entry = {"attempt": attempt, "event": "asked", "message": message, "only_answer": only_answer}
    # The packages were restored for the last run, which can be weeks ago.
    return {"history": [entry], "limit": attempt + ATTEMPTS, "restore": True}


def has_message(history: list[dict]) -> bool:
    return any(entry["event"] == "asked" for entry in history)


def before_messages(history: list[dict]) -> list[dict]:
    return list(takewhile(lambda entry: entry["event"] != "asked", history))


def for_model(history: list[dict]) -> dict:
    """The newest message, and what was said before it. Empty if nobody has written anything."""
    said, only_answer = [], False
    for entry in history:
        if entry["event"] == "asked":
            said.append({"from": "person", "after_attempt": entry["attempt"], "text": entry["message"]})
            only_answer = entry.get("only_answer", False)
        elif entry["event"] == "answered":
            said.append({"from": "you", "after_attempt": entry["attempt"], "text": entry["explanation"]})
    last = max((index for index, item in enumerate(said) if item["from"] == "person"), default=None)
    if last is None:
        return {}
    return {"message": said[last]["text"], "earlier_conversation": said[:last][-10:], "only_answer": only_answer}


def result_number(history: list[dict]) -> int:
    """How many messages came before the last change that was kept. Each such result gets a folder of its own."""
    messages = number = 0
    for entry in history:
        messages += entry["event"] == "asked"
        if entry["event"] == "kept":
            number = messages
    return number
