import struct
import unittest
import zlib

from n0ir import bootlogo
from n0ir.errors import N0irError


def png(w, h, rows, apple=False, colour=6):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + bytes(4)
    data = zlib.compress(b"".join(rows))
    return (b"\x89PNG\r\n\x1a\n" + (chunk(b"CgBI", bytes(4)) if apple else b"")
            + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, colour, 0, 0, 0))
            + chunk(b"IDAT", data[2:-4] if apple else data) + chunk(b"IEND", b""))


class TestBootLogo(unittest.TestCase):
    ROWS = [b"\x00" + bytes([200, 200, 200, 128, 10, 10, 10, 255]),
            b"\x02" + bytes([1, 1, 1, 0, 2, 2, 2, 0])]       # filter "up"

    def test_png_on_black(self):
        self.assertEqual(bootlogo.png_grey(png(2, 2, self.ROWS)), (2, 2, bytes([100, 10, 100, 12])))

    def test_apple_png_is_already_multiplied(self):
        self.assertEqual(bootlogo.png_grey(png(2, 2, self.ROWS, apple=True))[2], bytes([200, 10, 201, 12]))

    def test_other_pngs_are_refused(self):
        for bad in (b"GIF89a", png(2, 2, self.ROWS, colour=2)):
            with self.assertRaises(N0irError):
                bootlogo.png_grey(bad)

    def test_iboot_image_layout(self):
        img = bootlogo.iboot_image(2, 2, b"abcd", (1, -70))
        self.assertEqual(img[:8], b"iBootIm\0")
        self.assertEqual(struct.unpack("<I", img[8:12])[0], zlib.adler32(img[12:]))
        self.assertEqual(struct.unpack("<4s4sHHhhI", img[12:32]), (b"sszl", b"yerg", 2, 2, 1, -70, 9))
        self.assertEqual(img[64:], b"\xffa\0b\0c\0d\0")


if __name__ == "__main__":
    unittest.main()
