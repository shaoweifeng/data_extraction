"""Bounded file inspection; never load a whole video into memory."""
import struct
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError


def validate_video(value):
    if Path(value.name).suffix.lower() != '.mp4':
        raise ValidationError('请上传 MP4 视频，推荐 H.264 视频编码与 AAC 音频编码。')
    limit = settings.TUTORIAL_MAX_UPLOAD_MB * 1024 * 1024
    if not 0 < value.size <= limit:
        raise ValidationError(f'视频不能为空，且不能超过 {settings.TUTORIAL_MAX_UPLOAD_MB} MB。')
    # Check the top-level ISO BMFF box structure, including large-size boxes.
    try:
        value.open('rb')
        value.seek(0)
        found = set()
        offset = 0
        boxes = 0
        while offset < value.size:
            if boxes > 10000 or offset + 8 > value.size:
                raise ValueError
            value.seek(offset)
            raw = value.read(8)
            size, kind = struct.unpack('>I4s', raw)
            header = 8
            if size == 1:
                size = struct.unpack('>Q', value.read(8))[0]
                header = 16
            if size == 0:
                size = value.size - offset
            if size < header or offset + size > value.size:
                raise ValueError
            boxes += 1
            found.add(kind)
            offset += size
        if not {b'ftyp', b'moov', b'mdat'} <= found:
            raise ValueError
    except (OSError, ValueError, struct.error):
        raise ValidationError('无法识别有效的 MP4 文件，请检查文件是否完整。') from None
    finally:
        value.seek(0)


def validate_cover(value):
    from PIL import Image
    if value.size > 5 * 1024 * 1024:
        raise ValidationError('封面不能超过 5 MB。')
    try:
        value.open('rb')
        image = Image.open(value)
        if image.format not in ('PNG', 'JPEG', 'WEBP'):
            raise ValueError
        image.verify()
    except Exception:
        raise ValidationError('请上传有效的 JPG、PNG 或 WebP 封面。') from None
    finally:
        value.seek(0)
