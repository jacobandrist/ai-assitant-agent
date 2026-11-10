from io import BytesIO
import warnings
from PIL import Image, ImageOps, UnidentifiedImageError
from fastapi import HTTPException, UploadFile

MAX_UPLOAD = 8 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 20_000_000
FORMATS = {'image/jpeg': 'JPEG', 'image/png': 'PNG', 'image/webp': 'WEBP'}


async def read_image(file: UploadFile):
    if file.content_type not in FORMATS:
        raise HTTPException(415, 'Use a JPEG, PNG, or WebP image. Export HEIC photos as JPEG first.')
    raw = await file.read(MAX_UPLOAD + 1)
    if len(raw) > MAX_UPLOAD:
        raise HTTPException(413, 'Photo must be 8 MB or smaller.')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as picture:
                if picture.format != FORMATS[file.content_type]:
                    raise ValueError('Type mismatch')
                picture.verify()
            with Image.open(BytesIO(raw)) as picture:
                picture = ImageOps.exif_transpose(picture).convert('RGB')
                picture.thumbnail((1600, 1600))
                output = BytesIO()
                picture.save(output, 'JPEG', quality=85)  # Re-encode; strips GPS/EXIF and embedded content.
                return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(422, 'The image is invalid, damaged, or too large in pixel dimensions.') from None
