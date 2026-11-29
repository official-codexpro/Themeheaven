import os
import re

from django.core.exceptions import ValidationError

from .svg_sanitizer import SvgValidationError, sanitize_svg

HEX_COLOR = re.compile(r'^#[0-9a-fA-F]{6}$')
PHONE_CHARS = re.compile(r'^[0-9+()\s.\-]+$')
SVG_CONTENT_TYPES = {'image/svg+xml', 'application/svg+xml', 'application/octet-stream', ''}
SVG_EXTENSIONS = {'.svg'}
SVG_MAX_BYTES = 256 * 1024


def validate_hex_color(value):
    if not HEX_COLOR.fullmatch(value or ''):
        raise ValidationError('Use a hex color in #RRGGBB format.')


def validate_gif_upload(upload):
    if os.path.splitext(upload.name.lower())[1] != '.gif':
        raise ValidationError('Upload an animated GIF file with a .gif extension.')

    try:
        from PIL import Image

        position = upload.tell()
        with Image.open(upload) as image:
            if image.format != 'GIF':
                raise ValidationError('Upload a valid GIF image.')
            image.verify()
        upload.seek(position)
    except (OSError, ValueError):
        raise ValidationError('The uploaded file is not a valid GIF image.')


def validate_admin_logo(upload):
    allowed = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
    if os.path.splitext(upload.name.lower())[1] not in allowed:
        raise ValidationError('Upload a PNG, JPG, WebP, or GIF image. SVG logos are not allowed.')
    if upload.size > 512 * 1024:
        raise ValidationError('Admin logos must be 512 KB or smaller.')

    try:
        from PIL import Image

        position = upload.tell()
        with Image.open(upload) as image:
            if (image.format or '').lower() not in {'png', 'jpeg', 'webp', 'gif'}:
                raise ValidationError('Upload a valid PNG, JPG, WebP, or GIF image.')
            image.verify()
        upload.seek(position)
    except (OSError, ValueError):
        raise ValidationError('The uploaded logo is not a valid image.')


AVATAR_FORMATS = {
    '.png': 'PNG',
    '.jpg': 'JPEG',
    '.jpeg': 'JPEG',
    '.webp': 'WEBP',
    '.gif': 'GIF',
    '.heic': 'HEIF',
    '.heif': 'HEIF',
    '.avif': 'AVIF',
    '.bmp': 'BMP',
}


def validate_avatar_upload(upload):
    extension = os.path.splitext(upload.name.lower())[1]
    expected = AVATAR_FORMATS.get(extension)
    if expected is None:
        raise ValidationError('Upload a PNG, JPG, WebP, GIF, HEIC, AVIF, or BMP profile photo.')
    if upload.size > 10 * 1024 * 1024:
        raise ValidationError('Profile photos must be 10 MB or smaller.')

    position = upload.tell()
    try:
        from PIL import Image

        with Image.open(upload) as image:
            detected = image.format
            if detected and detected != expected:
                raise ValidationError('The profile photo extension does not match the image format.')
            image.verify()
    except ValidationError:
        raise
    except Exception:
        raise ValidationError('The uploaded file is not a valid image.')
    finally:
        try:
            upload.seek(position)
        except (AttributeError, OSError, ValueError):
            pass


def normalize_avatar_upload(upload):
    if not upload:
        return upload

    validate_avatar_upload(upload)

    from io import BytesIO

    from PIL import Image, ImageOps
    from django.core.files.base import ContentFile

    try:
        upload.seek(0)
    except (AttributeError, OSError, ValueError):
        pass

    output = BytesIO()
    with Image.open(upload) as image:
        image = ImageOps.exif_transpose(image)
        if 'A' in image.getbands() or image.mode == 'P':
            image = image.convert('RGBA')
            image.save(output, format='PNG', optimize=True)
            filename = 'avatar.png'
        else:
            image = image.convert('RGB')
            image.save(output, format='JPEG', quality=88, optimize=True)
            filename = 'avatar.jpg'

    return ContentFile(output.getvalue(), name=filename)


def validate_whatsapp_phone(value):
    if not value:
        return
    value = value.strip()
    if not PHONE_CHARS.fullmatch(value):
        raise ValidationError('Use digits with an optional country code (for example +1 555 123 4567).')
    digits = re.sub(r'\D', '', value)
    if not 7 <= len(digits) <= 15:
        raise ValidationError('Enter a phone number with 7 to 15 digits, including the country code.')


def _reset(upload):
    try:
        upload.seek(0)
    except (AttributeError, OSError, ValueError):
        pass


def validate_svg_upload(upload):
    if upload.size > SVG_MAX_BYTES:
        raise ValidationError('SVG files must be 256 KB or smaller.')

    extension = os.path.splitext(upload.name.lower())[1]
    if extension not in SVG_EXTENSIONS:
        raise ValidationError('Upload a file with a .svg extension.')

    content_type = (getattr(upload, 'content_type', '') or '').lower()
    if content_type not in SVG_CONTENT_TYPES:
        raise ValidationError('The uploaded file has an unsupported content type.')

    _reset(upload)
    content = upload.read()
    _reset(upload)
    try:
        sanitize_svg(content)
    except SvgValidationError as error:
        raise ValidationError(str(error))
    finally:
        _reset(upload)
