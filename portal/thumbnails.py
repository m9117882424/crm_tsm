import os
import tempfile
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import or_, select, tuple_

from portal.store import Attachment, Message, file_path

IMAGE_SUFFIXES = frozenset({".jpg", ".jpeg", ".png", ".webp"})
FORMATS = ("JPEG", "PNG", "WEBP")
THUMBNAIL_SIZE = (224, 224)
MAX_PIXELS = 30_000_000


def is_photo(filename):
    return Path(filename).suffix.lower() in IMAGE_SUFFIXES


def album_key(record):
    return (record.channel, record.album) if record.album else record.id


def message_previews(db, source_ids):
    if not source_ids:
        return {}
    columns = (Message.id, Message.channel, Message.album)
    sources = db.execute(select(*columns).where(Message.id.in_(source_ids))).all()
    source_keys = {source.id: album_key(source) for source in sources}
    albums = {key for key in source_keys.values() if isinstance(key, tuple)}
    conditions = [Message.id.in_(source_ids)]
    if albums:
        conditions.append(tuple_(Message.channel, Message.album).in_(albums))
    photos = {}
    results = db.execute(select(*columns, Attachment).join(Attachment, Attachment.message_id == Message.id)
                         .where(or_(*conditions)).order_by(Message.id, Attachment.id)).all()
    for row in results:
        attachment = row[-1]
        if is_photo(attachment.filename):
            photos.setdefault(album_key(row), {}).setdefault(attachment.digest, attachment)
    return {source_id: list(photos.get(key, {}).values()) for source_id, key in source_keys.items()}


def thumbnail(settings, attachment):
    if not is_photo(attachment.filename):
        return None
    original = file_path(settings, attachment.digest)
    if not original.is_file():
        return None
    target = settings.data / "thumbnails" / attachment.digest[:2] / f"{attachment.digest}-224.jpg"
    if target.is_file():
        return target
    try:
        with Image.open(original, formats=FORMATS) as source:
            if source.width * source.height > MAX_PIXELS:
                return None
            source.thumbnail(THUMBNAIL_SIZE, Image.Resampling.LANCZOS)
            oriented = ImageOps.exif_transpose(source)
            if "A" in oriented.getbands() or "transparency" in oriented.info:
                rgba = oriented.convert("RGBA")
                photo = Image.new("RGB", oriented.size, "white")
                photo.paste(rgba, mask=rgba.getchannel("A"))
            else:
                photo = oriented.convert("RGB")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError):
        return None

    target.parent.parent.mkdir(exist_ok=True, mode=0o700)
    target.parent.mkdir(exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        temporary = Path(handle.name)
        try:
            # Re-encoding the small image leaves original metadata behind.
            photo.save(handle, "JPEG", quality=83, optimize=True)
            handle.flush()
            os.replace(temporary, target)
        finally:
            temporary.unlink(missing_ok=True)
    return target
