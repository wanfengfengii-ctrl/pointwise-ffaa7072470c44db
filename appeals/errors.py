from service_support import PendingResult


class AppealError(ValueError):
    """Base class for appeal business failures."""


class AppealConflict(AppealError):
    """The request conflicts with appeal timing, eligibility or case wiring (409)."""


class AppealNotFound(LookupError):
    """The request references an unknown case or original artifact (404)."""


class PendingDelivery(PendingResult):
    """A protected next-segment operation cannot finish until the appeal settles (202)."""

    def __init__(self, message, detail):
        super().__init__(detail)
        self.message = message
