"""LOX Lab simulation package."""

import os as _os


def source_mtime():
    """Newest modification time of this package's .py files."""
    folder = _os.path.dirname(_os.path.abspath(__file__))
    return max(_os.path.getmtime(_os.path.join(folder, f))
               for f in _os.listdir(folder) if f.endswith(".py"))


# Recorded at import. app.py compares it with the files on disk to tell when
# the code changed after it was imported (Streamlit keeps imported modules in
# memory between reruns, even after a redeploy).
SOURCE_MTIME = source_mtime()
