class ExportError(Exception):
    """The document cannot be written in this format. The message is shown to the user."""


class PrintPage(ExportError):
    """No browser on this computer can make the PDF. The web app lets the user's own browser print this page instead."""

    def __init__(self, message: str, html: str):
        super().__init__(message)
        self.html = html
