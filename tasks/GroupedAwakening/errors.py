"""Shared exception identities must survive reloading task implementations."""


class BattleRecoveryUnsafe(RuntimeError):
    """An uncertain round needs reconciliation, not another automatic retry."""
