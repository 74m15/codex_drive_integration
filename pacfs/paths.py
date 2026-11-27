def segments(path):
    if not isinstance(path, str) or not path.startswith("/"):
        raise ValueError("An absolute path is required")
    parts = tuple(part for part in path.split("/") if part)
    if any(part in (".", "..") or "\x00" in part or "\\" in part for part in parts):
        raise ValueError("Invalid path component")
    return parts


def absolute(parts):
    return "/" + "/".join(parts)


def within(path, root):
    return path[:len(root)] == root
