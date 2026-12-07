"""Limpieza de temporizadores de Tk según el widget que registró el callback."""


def cancel_widget_callbacks(widget):
    """Cancela solo after/after_idle propios; conserva los de otros widgets."""
    commands = set(getattr(widget, '_tclCommands', None) or ())
    cancelled = set()
    if not commands:
        return cancelled
    for ident in widget.tk.splitlist(widget.tk.call('after', 'info')):
        script = widget.tk.call('after', 'info', ident)[0]
        parts = widget.tk.splitlist(script)
        if parts and parts[0] in commands:
            widget.after_cancel(ident)
            cancelled.add(parts[0])
    return cancelled
