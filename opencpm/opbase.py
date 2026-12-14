"""What every operation module shares: the refusal, and finding an object the operation names."""


class OpError(ValueError):
    """The operation is refused; the document is as it was."""


def _activity(doc, uid):
    a = next((a for a in doc.activities if a.id == uid), None)
    if a is None:
        raise OpError(f"no such activity: {uid}")
    return a


def _next_key(objs) -> str:
    keys = [int(o.source.key) for o in objs if o.source.key.isdigit()]
    return str(max(keys, default=0) + 1)
