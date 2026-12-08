class IllegalAction(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # machine-readable: "not_your_turn", "bad_bet", ...
