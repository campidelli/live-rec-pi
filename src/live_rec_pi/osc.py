"""The small slice of OSC (Open Sound Control) the X Air mixers speak over UDP.

A message is a padded address string, a padded type-tag string (",ssss"), then the arguments.
Only string arguments are handled: they are all the discovery and channel name replies carry.
"""


def _pad(data):
    return data + b"\0" * (4 - len(data) % 4)  # always at least one terminating NUL


def encode(address, *args):
    """An OSC message with string arguments; no arguments makes a request for the current value."""
    tags = "," + "s" * len(args)
    return _pad(address.encode()) + _pad(tags.encode()) + b"".join(_pad(a.encode()) for a in args)


def _decode_string(data, offset):
    end = data.find(b"\0", offset)
    if end < 0:
        raise ValueError("OSC string without a terminator")
    return data[offset:end].decode("utf-8"), (end + 4) & ~3


def decode(data):
    """(address, [string arguments]) of an OSC message. Raises ValueError for anything else."""
    try:
        address, offset = _decode_string(data, 0)
        tags, offset = _decode_string(data, offset)
        if not address.startswith("/") or not tags.startswith(","):
            raise ValueError("not an OSC message")
        args = []
        for tag in tags[1:]:
            if tag != "s":
                raise ValueError(f"unsupported OSC type tag {tag!r}")
            value, offset = _decode_string(data, offset)
            args.append(value)
    except UnicodeDecodeError as e:
        raise ValueError(str(e)) from None
    return address, args
