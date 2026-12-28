"""Decode public registration images in a short-lived process, never open QR destinations."""

import io
import json
import sys

from PIL import Image
import zxingcpp


def decode(data):
    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG", "WEBP"]) as im:
        if im.width * im.height > 4000000:
            raise ValueError("报名图片过大")
        return [
            code.text
            for code in zxingcpp.read_barcodes(
                im.convert("L"), formats=zxingcpp.BarcodeFormat.QRCode
            )
        ]


if __name__ == "__main__":
    print(json.dumps(decode(sys.stdin.buffer.read(2000001))))
