class TMSError(Exception):
    """Only fixed, sanitized error codes; never include URL, response or headers."""
    def __init__(self, code: str, *, ambiguous: bool = False, status: int | None = None):
        super().__init__(code)
        self.code = code
        self.ambiguous = ambiguous
        self.status = status


class DomainError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code
