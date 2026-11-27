def valid_label(label, *, allow_underscore=False):
    if not 1 <= len(label) <= 63 or not label.isascii():
        return False
    if not allow_underscore and not (label[0].isalnum() and label[-1].isalnum()):
        return False
    separators = "-_" if allow_underscore else "-"
    return all(character.isalnum() or character in separators for character in label)


def normalize_hostname(hostname):
    normalized = hostname.rstrip(".").lower()
    labels = normalized.split(".")
    if len(normalized) <= 253 and len(labels) >= 2 and all(map(valid_label, labels)):
        return normalized
    return ""
