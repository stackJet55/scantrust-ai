"""Write synthetic QR images for a manual demo:  python -m scripts.make_demo_qr [folder]"""

import sys
from pathlib import Path

import cv2
import numpy as np

IMAGES = {
    "mixed-payment-and-web.png": ["upi://pay?pa=demo@example&am=1", "https://bit.ly/qr-demo"],
    "single-web.png": ["https://www.example.com/"],
}


def main() -> None:
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "demo-qr")
    folder.mkdir(parents=True, exist_ok=True)
    encoder = cv2.QRCodeEncoder.create()
    for name, payloads in IMAGES.items():
        tiles = [
            cv2.resize(
                cv2.copyMakeBorder(encoder.encode(p), 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255),
                (320, 320),
                interpolation=cv2.INTER_NEAREST,
            )
            for p in payloads
        ]
        cv2.imwrite(str(folder / name), np.hstack(tiles))
        print(folder / name)


if __name__ == "__main__":
    main()
