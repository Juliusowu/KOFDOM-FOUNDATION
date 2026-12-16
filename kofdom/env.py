"""Minimal ``.env`` loader for local development.

Only ``app.py`` calls this; the application factory itself still reads plain
environment variables so tests and WSGI servers behave predictably. Existing
environment variables are never overwritten.
"""

import os


def load_dotenv(path):
    """Load KEY=VALUE lines from ``path`` into ``os.environ``.

    Returns the dictionary of values that were actually applied (empty when
    the file is missing). Blank lines, ``#`` comments, an optional leading
    ``export`` and matching single/double quotes around values are supported.
    """
    loaded = {}
    if not path or not os.path.isfile(path):
        return loaded

    with open(path, encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            if not key or key in os.environ:
                continue
            os.environ[key] = value
            loaded[key] = value
    return loaded
