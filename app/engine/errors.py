class EngineError(Exception):
    """A failure the user can act on. The message is shown to them as-is."""

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message
