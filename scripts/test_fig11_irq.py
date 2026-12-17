"""Exercise the actual shell guard against temporary files, without sudo."""
from pathlib import Path
import io
import subprocess
import tempfile
import unittest
from unittest.mock import DEFAULT, patch

import monitoring_latency as latency
import experiment_irq as diag
import cleanup


class GuardTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.devices = {str(400+i): (diag.NICS[i // 2], i % 2, "pci") for i in range(4)}
        self.original = {irq: str(i+4) for i, irq in enumerate(self.devices)}
        for irq, value in self.original.items():
            folder = self.root / irq
            folder.mkdir()
            path = folder / "smp_affinity_list"
            path.write_text(value)
            (folder / "effective_affinity_list").symlink_to(path)
        guard = diag.GUARD.replace("/proc/irq", str(self.root))
        for attr, value in [("IRQ", self.root), ("GUARD", guard), ("DATA", self.root)]:
            mock = patch.object(diag, attr, value)
            mock.start()
            self.addCleanup(mock.stop)

    def command(self, mode="pin"):
        return diag.guard_command(self.devices, self.original, mode)[2:]

    def test_eof_and_termination(self):
        for terminate in [False, True]:
            with subprocess.Popen(self.command(), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True) as guard:
                self.assertEqual(guard.stdout.readline(), "ready\n")
                diag.verify({"400": "0", "401": "1", "402": "0", "403": "1"})
                if terminate:
                    guard.terminate()
                else:
                    guard.stdin.close()
                self.assertEqual(guard.wait(timeout=3), int(terminate))
            diag.verify(self.original)

    def test_pin_and_restore_on_interrupt(self):
        command = self.command()
        with patch.object(diag, "preflight", return_value=(self.devices, self.original)), \
                patch.object(diag, "guard_command", return_value=command):
            with patch("sys.stdout", new_callable=io.StringIO) as output, self.assertRaises(SystemExit) as exit_code:
                with diag.pinned(self.root, False) as (devices, target):
                    self.assertEqual(devices, self.devices)
                    diag.verify(target)
                    raise KeyboardInterrupt
        self.assertEqual(exit_code.exception.code, 130)
        self.assertEqual(output.getvalue().splitlines(), [
            "Experiment interrupted.", "Original IRQ affinity verified", "Cleanup complete."])
        diag.verify(self.original)
        self.assertFalse(diag.pending_snapshot().exists())

    def test_interrupt_does_not_mask_guard_failure(self):
        command = self.command()
        command[2] = command[2].replace('read -r done || :', 'read -r done || exit 7')
        with patch.object(diag, "preflight", return_value=(self.devices, self.original)), \
                patch.object(diag, "guard_command", return_value=command), \
                patch("sys.stdout", new_callable=io.StringIO) as output:
            with self.assertRaisesRegex(RuntimeError, "IRQ guard exited with status 7"):
                with diag.pinned(self.root):
                    raise KeyboardInterrupt
        self.assertNotIn("Cleanup complete.", output.getvalue())

    def test_interrupted_reset_retries_and_preserves_failure(self):
        for result, error in [(None, KeyboardInterrupt), (RuntimeError("failed"), RuntimeError)]:
            with patch.object(latency, "_reset_hosts", side_effect=[KeyboardInterrupt, result]) as reset:
                with self.assertRaises(error):
                    latency.reset_experiment()
                self.assertEqual(reset.call_count, 2)

    def leave_pending(self):
        with patch.object(diag, "preflight", return_value=(self.devices, self.original)), \
                patch.object(diag, "guard_command", return_value=self.command()), \
                patch.object(diag, "wait_affinity", side_effect=[None, RuntimeError("unverified")]):
            with self.assertRaisesRegex(RuntimeError, "unverified"):
                with diag.pinned(self.root):
                    pass
        self.assertTrue(diag.pending_snapshot().samefile(self.root / "original.json"))

    def test_recovery_after_failed_reset(self):
        self.leave_pending()
        with self.assertRaisesRegex(RuntimeError, "Unfinished IRQ recovery"):
            with diag.pinned(self.root):
                self.fail("overwrote pending snapshot")
        (self.root / "400/smp_affinity_list").write_text("0")
        with patch.object(latency, "experiment_session"), \
                patch.object(latency, "reset_experiment", side_effect=[RuntimeError("SSH failed"), None]) as reset, \
                patch.object(diag, "discover", return_value=self.devices), \
                patch.object(diag, "guard_command", return_value=self.command("restore")):
            with self.assertRaisesRegex(RuntimeError, "SSH failed"):
                cleanup.cleanup()
            diag.verify(self.original)
            self.assertFalse(diag.pending_snapshot().exists())
            self.assertTrue((self.root / "original.json").exists())
            with patch.object(diag, "restore") as restore:
                cleanup.cleanup()
                restore.assert_not_called()
            reset.assert_called_with(recovery=True)

    def test_recovery_rejects_unrelated_changes(self):
        self.leave_pending()
        (self.root / "400/smp_affinity_list").write_text("12")
        with patch.object(diag, "discover", return_value=self.devices), \
                patch.object(subprocess, "run") as run:
            with self.assertRaisesRegex(RuntimeError, "outside the experiment"):
                diag.restore(diag.pending_snapshot())
            run.assert_not_called()
        self.assertTrue(diag.pending_snapshot().exists())

    def test_recovery_resets_both_hosts_and_detaches_xdp(self):
        marker = self.root / "xmon-memcached-1.id"
        marker.touch()
        with patch.object(latency, "Path", return_value=self.root), \
                patch.object(subprocess, "run", side_effect=[OSError("SSH failed"), None, None]) as run:
            with self.assertRaisesRegex(RuntimeError, "SSH failed"):
                latency.reset_experiment(recovery=True)
        remote, local, xdp = run.call_args_list
        self.assertIn("mutilate", remote.args[0][-1])
        self.assertIn("go.d.plugin", local.args[0][-1])
        self.assertFalse(marker.exists())
        self.assertEqual(xdp.args[0], ["./off.sh"])

    def test_fig10_uses_case_b_for_all_conditions(self):
        snapshots = []
        for _ in latency.configs:
            for count in (0, 1):
                snapshots.append(dict(cpus=["CPU0", "CPU1"],
                                      counters={nic: [count, count] for nic in diag.NICS}))
        target = diag.assigned(self.devices)
        command = self.command()
        with patch.object(diag, "preflight", return_value=(self.devices, self.original)), \
                patch.object(diag, "guard_command", return_value=command), \
                patch.object(diag, "snapshot", side_effect=snapshots), \
                patch.multiple(latency, set_nofile_limit=DEFAULT, reset_experiment=DEFAULT,
                               run_memcached=DEFAULT, run_microservice_bench=DEFAULT,
                               run_monitoring_agent=DEFAULT, wait_for_monitoring_agent_startup=DEFAULT,
                               run_microservice_bench_client=DEFAULT, run_mutilate=DEFAULT,
                               run_monitoring_client=DEFAULT) as mocks, patch("builtins.print"):
            mocks["run_monitoring_agent"].return_value = None
            mocks["run_monitoring_client"].side_effect = lambda config: diag.verify(target)
            latency.run_experiments(latency.configs, self.root)
            self.assertEqual(mocks["run_monitoring_client"].call_count, 24)
        diag.verify(self.original)
        logs, = (self.root / "irq").iterdir()
        for config in latency.configs:
            self.assertTrue((logs / f"{config.name}.json").exists())

    def test_trial_checks_both_nics(self):
        def sample(a, b):
            return dict(cpus=["CPU0", "CPU1", "CPU2"],
                        counters={diag.NICS[0]: a, diag.NICS[1]: b})
        zero = [0, 0, 0]
        inside = [10, 8, 0]
        outside = [10, 8, 1]
        path = self.root / "run-1.txt"
        for a, b, monitored, error in [
            (inside, inside, True, None),
            (zero, inside, False, None),
            (zero, inside, True, "monitoring NIC"),
            (inside, zero, True, "Memcached NIC"),
            (outside, inside, True, "outside CPUs"),
            (inside, outside, True, "outside CPUs"),
        ]:
            with self.subTest(a=a, b=b), patch.object(
                diag, "snapshot", side_effect=[sample(zero, zero), sample(a, b)]
            ):
                trial = diag.trial(self.devices, self.original, None, path, monitored)
                if error:
                    with self.assertRaisesRegex(RuntimeError, error), trial:
                        pass
                else:
                    with trial:
                        pass
                    self.assertTrue(path.with_suffix(".json").exists())

    def test_reject_offline_cpus(self):
        (self.root / "online").write_text("0-3")
        with patch.object(diag, "CPU", self.root), self.assertRaisesRegex(RuntimeError, "0-55"):
            diag.preflight()

    def test_partial_failure(self):
        (self.root / "401").rename(self.root / "missing")
        result = subprocess.run(self.command(), input="", text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("ready", result.stdout)
        (self.root / "missing").rename(self.root / "401")
        diag.verify(self.original)

    def test_restore(self):
        (self.root / "400/smp_affinity_list").write_text("0")
        subprocess.run(self.command("restore"), check=True)
        diag.verify(self.original)

    def test_reject_bad_snapshot(self):
        self.original["401"] = "0-55"
        with self.assertRaises(ValueError):
            self.command()


if __name__ == "__main__":
    unittest.main()
