"""Identify work held only by the current widget instance."""


def has_draft(name, body):
    # The removed item is the only copy available to the widget's Undo action.
    if name in ('Notes', 'Calendar', 'Tasks') and body.removed is not None:
        return True
    if name == 'Today':
        # The draft's due date lives in the selected day.
        return bool(body.input.text())
    if name == 'Tasks':
        return bool(body.quick.text())
    if name == 'Notes':
        return bool(body.query.text())
    if name in ('Files', 'Downloads', 'GitHub', 'Packages', 'Terminal'):
        return bool(body.search.text())
    if name == 'J.A.R.V.I.S':
        # A fresh chat contains just the greeting. Failed turns also stay in the log.
        return (body.waiting or not body.entry.document().isEmpty()
                or body.log.document().blockCount() > 1)
    if name == 'Spotify':
        return getattr(body.panel, 'dirty', False)
    return False
