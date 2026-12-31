"""Write a small Google Takeout zip: python tests/raidcloud/make_takeout.py <zip>"""

import io
import json
import sys
import zipfile
from pathlib import Path

from PIL import Image

target = Path(sys.argv[1])
target.parent.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(target, "w") as z:
    for i in range(5):
        photo = io.BytesIO()
        Image.effect_noise((640, 480), 40 + i * 20).convert("RGB").save(photo, "JPEG")
        # An umlaut, because file names outside English must survive as well.
        name = f"Müller {i}.jpg"
        path = f"Takeout/Google Photos/Photos from 2023/{name}"
        z.writestr(path, photo.getvalue())
        taken = {"timestamp": str(1682935200 + i * 86400)}
        z.writestr(path + ".json", json.dumps({"title": name, "photoTakenTime": taken}))
