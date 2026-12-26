from __future__ import annotations
from enum import Enum

class SessionState(str, Enum):
    IDLE = "IDLE"; MESSAGE_RECEIVED = "MESSAGE_RECEIVED"; WAITING_CONTEXT = "WAITING_CONTEXT"
    GENERATING = "GENERATING"; GENERATION_FAILED = "GENERATION_FAILED"
    GENERATION_COMPLETED = "GENERATION_COMPLETED"; EDITING = "EDITING"
    EDIT_SAVED = "EDIT_SAVED"; COPIED = "COPIED"

class EditGuard:
    """Editing protection: while user edits, incoming results queue instead of overwriting."""
    def __init__(self):
        self.editing = False
        self.editing_text = ""
        self.queued_result = None
        self.pending_new_messages = 0
    def begin_edit(self, text: str):
        self.editing = True; self.editing_text = text
    def update_text(self, text: str):
        if self.editing: self.editing_text = text
    def apply_result(self, result) -> str:
        """Returns 'applied' or 'queued'."""
        if self.editing:
            self.queued_result = result
            return "queued"
        return "applied"
    def note_new_message(self):
        if self.editing: self.pending_new_messages += 1
    def end_edit(self):
        """Returns queued result (or None) and resets."""
        self.editing = False
        r, self.queued_result = self.queued_result, None
        self.pending_new_messages = 0
        return r
