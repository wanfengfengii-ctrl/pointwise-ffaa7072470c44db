import os

from service_support import is_text

RESERVE = 'reserve'
AT_RECEIPT = 'at_receipt'
MODES = (RESERVE, AT_RECEIPT)


def appeal_mode():
    """The single service-wide appeal mode.

    Defaults to ``reserve`` (registration holds the next segment's first start
    until the ruling and any supplement settle). ``at_receipt`` lets the next
    segment run while a ruling is pending. The deployment may override the mode
    through the ``QINGYU_APPEAL_MODE`` environment variable.
    """
    configured = os.environ.get('QINGYU_APPEAL_MODE', RESERVE)
    if not is_text(configured) or configured not in MODES:
        return RESERVE
    return configured
