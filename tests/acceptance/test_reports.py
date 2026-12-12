import sys
import tempfile
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
from compare import compare
from report import write_reports


def record(*statuses):
    return dict(suite='smoke', run_id='sample', environment={'abi': 'arm64-v8a'}, results=[
        dict(id=f'case.{i}', status=s, reused=s == 'PASS', reason='A|B\n<error>\x1b',
             metrics={'cpu_ms': 100}, duration_s=1.25, fingerprint='abc', log='output.log')
        for i, s in enumerate(statuses)])


class ReportTests(unittest.TestCase):
    def test_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            write_reports(root, record('PASS', 'FAIL', 'INTERRUPTED', 'BLOCKED', 'SKIP'))
            xml = ET.parse(root / 'junit.xml').getroot()
            self.assertEqual(xml.attrib, dict(name='smoke', tests='5', failures='1', errors='2',
                                              skipped='1', time='6.250'))
            self.assertEqual([error.get('type') for error in xml.findall('testcase/error')],
                             ['INTERRUPTED', 'BLOCKED'])
            self.assertIn('reused=yes', xml.findtext('testcase/system-out'))
            md = (root / 'report.md').read_text()
            self.assertIn('A&#124;B<br>&lt;error&gt;', md)
            self.assertIn('case.0 | PASS | yes', md)

    def test_playback_sections(self):
        data = record('PASS')
        row = data['results'][0]
        row['id'] = 'device.playback-trace'
        row['drop_events'] = [dict(at_ms=200, inputs=1, decoder=2, post_ms=30, lock_ms=None,
                                   gap_ms=3, output_wait_ms=2, work_gap_max_ms=1, work_gap_total_ms=2)]
        row['metrics'] = dict(window_ms=30001, workGap_max_ms=50, send_count=800, send_p50_ms=.01,
                              send_p95_ms=.03, waitForBuffer_count=0,
                              waitForBuffer_p50_ms=None, waitForBuffer_p95_ms=None)
        with tempfile.TemporaryDirectory() as tmp:
            write_reports(Path(tmp), data)
            md = (Path(tmp) / 'report.md').read_text()
            self.assertIn('| send | 800 | 0.0100 | 0.0300 |', md)
            self.assertIn('| waitForBuffer | 0 | — | — |', md)
            self.assertIn('Longest gap between playback work calls: 50.0000 ms', md)
            self.assertIn('| 200.0000 | 1 | 2 | 30.0000 | — | 3.0000 | 2.0000 | 1.0000 | 2.0000 |', md)

    def test_compare(self):
        old, new = record('PASS', 'PASS', 'FAIL'), record('PASS', 'BLOCKED')
        new['results'][0]['metrics'] = {'cpu_ms': 75, 'new': 2}
        new['results'].reverse()
        delta = compare(old, new)
        self.assertIn('PASS -> BLOCKED', delta)
        self.assertIn('FAIL -> MISSING', delta)
        self.assertIn('new  MISSING -> 2', delta)
        self.assertIn('-25.00%', delta)
        new['environment']['abi'] = 'x86'
        self.assertIn('not comparable', compare(old, new))
        self.assertNotIn('%', compare(old, new))

    def test_mixed_drop_count_methods(self):
        old, new = record('PASS'), record('PASS')
        old['results'][0]['metrics'] = {'media3_dropped_frames': 50}
        new['results'][0]['metrics'] = {'media3_dropped_frames': 7, 'media3_rendered_frames': 895}
        for a, b in [(old, new), (new, old)]:
            self.assertIn('batched notifications', compare(a, b))
            self.assertNotIn('%', compare(a, b))
        old['results'][0]['metrics']['media3_rendered_frames'] = 850
        self.assertIn('-86.00%', compare(old, new))

    def test_zero_baseline_and_boolean(self):
        a, b = record('PASS'), record('PASS')
        a['results'][0]['metrics'] = {'ms': 0, 'ok': True}
        b['results'][0]['metrics'] = {'ms': 1, 'ok': False}
        self.assertNotIn('%', compare(a, b))


if __name__ == '__main__':
    unittest.main()
