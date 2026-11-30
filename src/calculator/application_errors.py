class ApplicationError(ValueError):
    error_code: str | None = None

    def __init__(self, message: str, **context: object) -> None:
        super().__init__(message)
        self.context = context

    def public_payload(self) -> dict[str, object]:
        payload: dict[str, object] = {"error": str(self)}
        if self.error_code is not None:
            payload["error_code"] = self.error_code
        payload.update(self.context)
        return payload


class NoCompleteEventOrder(ApplicationError):
    error_code = "no_complete_event_order"
