class GuardianDailyExhausted(RuntimeError):
    """Guardian quota reached for either participant."""


class AssistQuotaExhausted(RuntimeError):
    """The apprentice's daily assist quota was reached."""
