"""Error type shared by every HealthScope module."""


class HealthScopeError(Exception):
    """An expected, user-correctable problem.

    Each error carries a stable code (for example ``E203``) so that messages
    shown in the UI can be matched to the table in the README.
    """

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
