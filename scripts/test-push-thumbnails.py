import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from PIL import Image


class PushThumbnailsTest(unittest.TestCase):
    def test_both_uploaders_publish_webp_only_for_successful_png(self):
        bash = shutil.which("bash") if os.name != "nt" else r"C:\Program Files\Git\bin\bash.exe"
        for filename in ("push-people.ps1", "push-people.sh"):
            with self.subTest(filename=filename), tempfile.TemporaryDirectory(dir=Path.cwd()) as tmp:
                source = Path(__file__).with_name(filename).read_text(encoding="utf-8")
                self.assertIn("# BEGIN thumbnail publish\n", source)
                script = source.split("# BEGIN thumbnail publish\n")[1].split("# END thumbnail publish")[0]
                root = Path(tmp)
                png = root / "林文麗 test.png"
                Image.new("RGBA", (640, 960), (1, 2, 3, 0)).save(png)
                (root / "failed.png").write_bytes(png.read_bytes())
                (root / "video.mp4").touch()
                # thumbnails are made on the uploading PC; oke-node has no ffmpeg
                self.assertNotIn("ffmpeg -", script)
                for source_png in (png, root / "failed.png"):
                    with Image.open(source_png) as image:
                        image.resize((320, 480)).save(source_png.with_suffix(".webp"))
                (root / "failed.txt").write_text("failed.png\n")
                shell = r'''
set -eu
POD=test
kubectl() {
  local command=${7/\/images\/people\/thumbs/.\/thumbs}
  sh -c "$command" sh "$9"
}
thumb_failed=0
for f in ./*.png ./*.mp4; do
  name=${f##*/}
  ok=1
  if grep -Fxq "$name" failed.txt; then ok=0; fi
''' + script + "\ndone\n"
                subprocess.run([bash, "-s"], input=(shell + 'exit "$thumb_failed"\n').encode(), cwd=root, check=True)
                thumbs = root / "thumbs"
                self.assertEqual([p.name for p in thumbs.iterdir()], ["林文麗 test.webp"])
                with Image.open(thumbs / "林文麗 test.webp") as thumbnail:
                    self.assertEqual((thumbnail.format, thumbnail.size), ("WEBP", (320, 480)))
                    self.assertEqual(thumbnail.getpixel((0, 0))[-1], 0)


if __name__ == "__main__":
    unittest.main()
