import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

from portal.store import store_file
from portal.thumbnails import THUMBNAIL_SIZE, thumbnail


class ThumbnailTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = SimpleNamespace(data=Path(temporary.name))

    def test_creates_small_reusable_jpeg_without_original_metadata(self):
        input_file = io.BytesIO()
        with Image.new("RGB", (1000, 600), "blue") as image:
            exif = image.getexif()
            exif[274] = 6
            exif[315] = "Original author"
            image.save(input_file, "JPEG", exif=exif)
        input_file.seek(0)
        attachment = store_file(self.settings, input_file, "PHOTO.JPG")
        result = thumbnail(self.settings, attachment)
        self.assertEqual(result, thumbnail(self.settings, attachment))
        with Image.open(result) as preview:
            self.assertEqual(preview.format, "JPEG")
            self.assertLessEqual(max(preview.size), max(THUMBNAIL_SIZE))
            self.assertLess(preview.width, preview.height)
            self.assertNotIn(315, preview.getexif())

    def test_skips_non_images_and_invalid_bytes(self):
        for name in ("file.pdf", "broken.png"):
            attachment = store_file(self.settings, io.BytesIO(b"not a raster image"), name)
            self.assertIsNone(thumbnail(self.settings, attachment))
