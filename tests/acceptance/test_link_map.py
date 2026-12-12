"""Exercise lld section accounting without a native toolchain."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
from link_map import summarize

HEADER = "     VMA      LMA     Size Align Out     In      Symbol\n"


class LinkMapTests(unittest.TestCase):
    def parse(self, body):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'ffmpeg.map'
            path.write_text(body)
            return summarize(path)

    def test_totals_exclude_symbols_debug_and_zero_fill(self):
        sections = [(0, 64, '.text'), (1, 16, '/build path/f.a(a.o):(.text)'), (2, 16, 'foo'),
                    (1, 32, 'g.a(a.o):(.text)'), (2, 26, 'C::bar(int, int)'), (2, 0, '$x.1'),
                    (1, 4, '/standalone/main.o:(.text)'), (0, 24, '.rodata'),
                    (1, 8, 'f.a(a.o):(.rodata)'), (1, 16, '<internal>:(.rodata.str1.1)'),
                    (0, 48, '.bss'), (1, 48, 'f.a(a.o):(.bss)'), (2, 48, 'zeroed'),
                    (0, 64, '.debug_info'), (1, 64, 'g.a(a.o):(.debug_info)')]
        s = self.parse(HEADER + ''.join(f'0 0 {n:X} 4 {" " * (i * 8)}{v}\n' for i, n, v in sections))
        self.assertEqual(s['archive_bytes'], {'f.a': 24, 'g.a': 32})
        self.assertEqual(s['non_archive_bytes'], 20)
        self.assertEqual(s['top_objects'], [dict(name='g.a(a.o)', bytes=32),
                         dict(name='f.a(a.o)', bytes=24), dict(name='main.o', bytes=4)])
        self.assertEqual(s['top_symbols'], [dict(name='C::bar(int, int)', object='g.a(a.o)', bytes=26),
                         dict(name='foo', object='f.a(a.o)', bytes=16)])

    def test_invalid(self):
        for body in ('', HEADER, 'GNU ld map\n', HEADER + '0 0 10 4         lib.a(a.o):(.text)\n',
                     HEADER + '0 0 10 4 .text\n0 0 10 4         missing-section\n',
                     HEADER + '0 0 10 4 .text\n0 0 10 4         foo.o:(.text)\ninvalid\n'):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.parse(body)
