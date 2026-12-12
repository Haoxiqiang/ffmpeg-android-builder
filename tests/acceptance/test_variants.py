"""No Android SDK, hardware or network access required."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tools/verify'))
import variants as v


class VariantTests(unittest.TestCase):
    def test_protocol(self):
        plan = v.protocol('cloak-remux-min', 26, 3)
        self.assertEqual(len(plan['builds']), 6)
        self.assertEqual(len({tuple(cmd) for cmd in plan['builds'].values()}), 6)
        self.assertIn('-PffmpegPrebuilt=true', plan['gradle'])
        self.assertEqual(len({tuple(row) for row in plan['order']}), 3)
        for row in plan['order']:
            self.assertCountEqual(row, v.FLAGS)

    def test_physical_only(self):
        for emulator, abi in [(True, v.ABI), (False, 'x86_64')]:
            with patch.object(v.cases, 'device', return_value=dict(emulator=emulator, abi=abi)):
                with self.assertRaises(v.cases.Blocked):
                    v.physical('default', 26)

    def test_unsupported_telemetry(self):
        with patch.object(v.cases, 'probe', side_effect=['', 'temperature: 281\nlevel: 90',
                                                         v.cases.Blocked('no permission')]):
            metrics = v.conditions()
        self.assertEqual(metrics['temperature_deci_c'], 281)
        self.assertEqual(metrics['thermal_status'], 'unsupported')
        self.assertEqual(metrics['battery_energy_uwh'], 'unsupported')

    def test_snapshot_is_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            work, stage = Path(tmp) / 'work', Path(tmp) / 'snapshot'
            (work / 'tools/verify').mkdir(parents=True)
            v.save(work / 'tests/acceptance/fixtures.json', {})
            for path in (*v.cases.APKS, v.NATIVE / 'libffmpeg.so'):
                (work / path).parent.mkdir(parents=True, exist_ok=True)
                (work / path).write_bytes(b'fixture')
            v.save(work / v.NATIVE / 'manifest.json',
                   dict(profile='default', androidApi=26, abi=v.ABI, assembly='off',
                        compactJni=False, thinLto=False, cache={}, timings={}, sizeBytes=7,
                        sha256=v.cases.sha(work / v.NATIVE / 'libffmpeg.so')))
            with self.assertRaises(ValueError):
                v.snapshot(work, stage, 'lto', 'default', 26)
            snap = v.snapshot(work, stage, 'baseline', 'default', 26)
            self.assertEqual(snap['sizeBytes'], 7)
            for path in (*v.cases.APKS, v.NATIVE / 'libffmpeg.so'):
                (work / path).write_bytes(b'changed')
                self.assertEqual((stage / path).read_bytes(), b'fixture')

    def test_measure_fresh_rounds(self):
        device = {'abi': v.ABI}
        def invoke(stage, cmd, log):
            rows = [dict(id=name, reused=False, status='PASS', metrics={'ms': int(cmd)})
                    for name in v.cases.expand('benchmark', 'default')]
            v.save(stage / 'stats/verification' / cmd / 'results.json',
                   dict(complete=True, environment=dict(device=device), run_id=cmd, results=rows))
            return 1.0

        with tempfile.TemporaryDirectory() as tmp, patch.object(v, 'invoke', invoke), \
                patch.object(v, 'conditions', return_value={}):
            rounds = [v.measure(Path(tmp), str(i), i, device) for i in (3, 9, 4)]
            self.assertEqual(v.summarize(rounds)['device.benchmark']['ms'], 4)
            with self.assertRaises(ValueError):
                v.measure(Path(tmp), '5', 5, {'abi': 'x86'})

    def test_failed_command(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(subprocess.CalledProcessError):
            v.invoke(Path(tmp), [sys.executable, '-c', 'raise SystemExit(1)'], Path(tmp) / 'log')


if __name__ == '__main__':
    unittest.main()
