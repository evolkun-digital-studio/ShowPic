"""Image fingerprints for dataset dedup: SHA-256 of the stored bytes (exact duplicates) and a 64-bit DCT perceptual hash
(near duplicates: re-encodes, resizes, small edits).

phash64 follows imagehash.phash (hash_size=8, highfreq_factor=4) bit for bit, without its scipy dependency: greyscale,
LANCZOS resize to 32x32, unnormalised 2-D DCT-II, keep the top-left 8x8 block, one bit per coefficient above the
block's median, bits packed row-major with the first coefficient as the most significant bit. Postgres has no
unsigned 64-bit integer, so the hash is stored as the two's-complement signed int64 of those bits; XOR and popcount
(Hamming distance) are unchanged by that.
"""

import hashlib
import io

import numpy as np
from PIL import Image

_N = 32  # resize side (hash_size * highfreq_factor)
_K = 8  # hash side: 8 x 8 = 64 bits


def _dct_matrix(n: int) -> np.ndarray:
    # scipy.fftpack.dct type II, norm=None: y[k] = 2 * sum_n x[n] * cos(pi * k * (2n + 1) / (2N))
    k = np.arange(n)[:, None]
    i = np.arange(n)[None, :]
    return 2.0 * np.cos(np.pi * k * (2 * i + 1) / (2 * n))


_D = _dct_matrix(_N)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def phash64(img: Image.Image) -> int:
    """Signed int64 perceptual hash of an image."""
    pixels = np.asarray(img.convert("L").resize((_N, _N), Image.Resampling.LANCZOS), dtype=np.float64)
    coeffs = (_D @ pixels @ _D.T)[:_K, :_K]  # DCT along axis 0, then axis 1
    bits = (coeffs > np.median(coeffs)).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value - (1 << 64) if value >= 1 << 63 else value


def hamming(a: int, b: int) -> int:
    return ((a ^ b) & 0xFFFFFFFFFFFFFFFF).bit_count()


def fingerprint(data: bytes) -> tuple[str, int]:
    """(sha256 hex, phash64) of encoded image bytes. Decodes the image once."""
    with Image.open(io.BytesIO(data)) as img:
        img.load()
        return sha256_hex(data), phash64(img)
