"""Offline checks for the Fig. 11 workflow. No SSH, sudo or XDP."""
import csv
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import monitoring_latency as latency
import monitoring_interference as interference

SAMPLE = """#type       avg     std     min     5th    10th    90th    95th    99th
read      121.6   324.1    19.2    32.6    36.0   118.2   433.0  1713.7
update      0.0     0.0     0.0     0.0     0.0     0.0     0.0     0.0
Total QPS = 197115.4 (7884618 / 40.0s)
Misses = 0 (0.0%)
Skipped TXs = 0 (0.0%)
"""


class ClaimTest(unittest.TestCase):
    def test_latency_claims(self):
        with patch.object(latency, "experiment_session"), patch.object(latency, "result_dir"), \
                patch.object(latency, "run_experiments") as run, \
                patch.object(latency, "sync_results_to_local") as sync:
            for claim, directory in [(1, "claim1/monitoring-latency"), (2, "claim2")]:
                with patch("sys.argv", ["monitoring_latency.py", "--claim", str(claim)]):
                    latency.main()
                configs, output = run.call_args.args
                self.assertEqual(output, latency.root_dir / "data" / directory)
                sync.assert_called_with(output)
                self.assertEqual(latency.result_dir, f"test-ae-claim{claim}")
                if claim == 1:
                    self.assertEqual([c.name for c in configs], ["netdata-default-2000-user"])
                else:
                    self.assertEqual(configs, latency.configs)

    def test_interference_claims(self):
        for claim, directory in [(1, "claim1/monitoring-interference"), (3, "claim3")]:
            with tempfile.TemporaryDirectory() as tmp, patch.object(interference, "latency") as hosts, \
                    patch.object(interference.irq, "pinned"), patch.object(interference, "check_hosts"), \
                    patch.object(interference, "check_client_builds"), patch.object(interference, "run_config") as run, \
                    patch("sys.argv", ["monitoring_interference.py", "--claim", str(claim)]), patch("builtins.print"):
                hosts.root_dir = Path(tmp)
                interference.main()
                expected = (["baseline", "netdata-default-100ms-user"] if claim == 1 else
                            [c.name for c in interference.configurations()])
                self.assertEqual([c.args[0].name for c in run.call_args_list], expected)
                for call in run.call_args_list:
                    self.assertEqual(call.args[1].parent, Path(tmp) / "data" / directory)
                    self.assertEqual(call.args[2], 5)


class Fig11Test(unittest.TestCase):
    def setUp(self):
        trial = patch.object(interference.irq, "trial")
        self.trial = trial.start()
        self.addCleanup(trial.stop)

    def test_default_uses_case_b(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(interference, "latency") as hosts, \
                patch.object(interference.irq, "pinned") as pinned, patch("sys.argv", ["monitoring_interference.py"]), \
                patch.object(interference, "check_hosts"), patch.object(interference, "check_client_builds"), \
                patch.object(interference, "run_config") as run, patch("builtins.print"):
            hosts.root_dir = Path(tmp)
            interference.main()
            self.assertEqual(run.call_count, 11)
            pinned.assert_called_once_with(run.call_args.args[1], False)
            for call in run.call_args_list:
                self.assertEqual(call.args[2], 5)
                self.assertIs(call.args[4], pinned.return_value.__enter__.return_value)
                self.assertFalse(call.kwargs["restart_memcached"])

    def test_parse(self):
        result = interference.parse_mutilate(SAMPLE)
        self.assertEqual(result["qps"], 197115.4)
        self.assertEqual(result["read_avg_us"], 121.6)
        self.assertEqual(result["read_p99_us"], 1713.7)
        for invalid in ("", SAMPLE * 2, SAMPLE.replace("40.0s", "2.0s")):
            with self.assertRaises(ValueError):
                interference.parse_mutilate(invalid)

    def test_workflow(self):
        def benchmark(cmd, path):
            path.write_text(SAMPLE)

        with tempfile.TemporaryDirectory() as tmp, patch.object(interference, "latency") as hosts, \
                patch.object(interference.socket, "create_connection"), \
                patch.object(interference, "start_client") as client, \
                patch.object(interference, "start_xdp") as xdp, \
                patch.object(interference, "wait_for_response"), \
                patch.object(interference, "mutilate", side_effect=benchmark) as mutilate:
            hosts.run_memcached.return_value.poll.return_value = None
            hosts.run_netdata.return_value.poll.return_value = None
            client.return_value.poll.return_value = None
            summary = io.StringIO()
            configs = list(interference.configurations())
            self.assertEqual(len(configs), 11)
            self.assertFalse(any(c.mode == "directcopy" for c in configs))
            with patch("builtins.print"):
                for config in configs:
                    interference.run_config(config, Path(tmp), 5, summary, ({}, {}))
            self.assertEqual(len(list(csv.DictReader(io.StringIO(summary.getvalue())))),
                             5 * len(configs))
            self.assertEqual(mutilate.call_count, 6 * len(configs))
            self.assertEqual(self.trial.call_count, 55)
            self.assertEqual(hosts.reset_experiment.call_count, 2 * len(configs))
            self.assertEqual(client.call_count, len(configs) - 1)
            self.assertEqual(xdp.call_count, sum(c.agent == "xmonitor" for c in configs))
            hosts.run_microservice_bench.assert_not_called()

    def test_restart_each_trial(self):
        def benchmark(cmd, path):
            path.write_text(SAMPLE)

        for config in interference.configurations():
            with self.subTest(config=config), tempfile.TemporaryDirectory() as tmp, \
                    patch.object(interference, "latency") as hosts, \
                    patch.object(interference.socket, "create_connection"), \
                    patch.object(interference, "start_client") as client, \
                    patch.object(interference, "start_xdp") as xdp, \
                    patch.object(interference, "wait_for_response"), \
                    patch.object(interference, "mutilate", side_effect=benchmark) as mutilate, \
                    patch("builtins.print"):
                processes = [Mock(pid=i, **{"poll.return_value": None}) for i in range(5)]
                hosts.run_memcached.side_effect = processes
                hosts.run_netdata.return_value.poll.return_value = None
                client.return_value.poll.return_value = None
                summary = io.StringIO()
                interference.run_config(config, Path(tmp), 5, summary, ({}, {}), restart_memcached=True)
                self.assertEqual([c.args[0] for c in mutilate.call_args_list],
                                 [interference.PRELOAD, interference.BENCH] * 5)
                self.assertEqual(len(list(csv.DictReader(io.StringIO(summary.getvalue())))), 5)
                self.assertEqual(hosts.run_netdata.call_count, int(config.agent == "netdata"))
                if config.agent == "xmonitor" and config.metric_type == "user":
                    self.assertEqual([c.args[1] for c in xdp.call_args_list], list(range(5)))
                    self.assertEqual(client.call_count, 5)
                else:
                    self.assertEqual(client.call_count, int(config.agent != "baseline"))
                    for proc in processes[:-1]:
                        proc.terminate.assert_called_once()
                        proc.wait.assert_called_once()

    def test_failed_load_resets(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(interference, "latency") as hosts, \
                patch.object(interference.socket, "create_connection"), \
                patch.object(interference, "mutilate", side_effect=RuntimeError("load failed")):
            hosts.run_memcached.return_value.poll.return_value = None
            with self.assertRaisesRegex(RuntimeError, "load failed"):
                interference.run_config(interference.Config("baseline"), Path(tmp), 5, io.StringIO(), ({}, {}))
            self.assertEqual(hosts.reset_experiment.call_count, 2)


if __name__ == "__main__":
    unittest.main()
