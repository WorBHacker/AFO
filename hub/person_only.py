"""What only the person does, never an agent (D41) - one place for the desktop's control (hub/computer.py) and the
agent's browser (hub/browser_rules.py, 78.2): passwords, card or bank details, payments, purchases, transfers and
accepting terms - refused; what goes out in the person's name (a form sent, a message posted) - asked every time."""

from __future__ import annotations

import re

# what the agent never does itself (D41): the person does
FORBIDDEN = re.compile(
    r"парол|password|passcode|pin-?код|cvv|cvc|card\s*number|номер\s*карт|срок\s*действ|expir|iban|swift|бик\b"
    r"|оплат|оплатить|pay\b|payment|checkout|купить|buy\b|purchase|заказать|place\s*order|перевест|перевод\s*сред"
    r"|transfer|принимаю|принять\s*услов|accept\s*(the\s*)?terms|i\s*agree|согласен\s*с\s*услов",  # i18n: keep
    re.IGNORECASE,
)
# what sends from the person's name: asked every time (D41)
SENDS = re.compile(
    r"отправ|send\b|submit|опублик|publish|\bpost\b|ответить|reply|переслать|forward",  # i18n: keep
    re.IGNORECASE,
)
REFUSED = ("not done: passwords, card or bank details, payments, purchases and accepting terms are the user's to do "
           "(D41) - ask the user")  # fmt: skip
