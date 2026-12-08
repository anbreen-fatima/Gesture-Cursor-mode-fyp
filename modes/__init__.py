"""Naya mode add karna ho to bas yahan register karo."""
from .cursor_mode import CursorMode
from .media_mode import MediaMode
from .presentation_mode import PresentationMode

MODE_CLASSES = {
    "cursor": CursorMode,
    "media": MediaMode,
    "presentation": PresentationMode,
}
