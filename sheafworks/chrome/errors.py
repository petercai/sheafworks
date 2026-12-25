"""Errors shared by the profile modules (kept apart so they can import each other's callers)."""


class ProfileActionError(Exception):
    """User-facing failure of a profile create/rename/delete/move."""
