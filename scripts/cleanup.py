"""Recover the dedicated Server and Client after an interrupted experiment."""
import argparse
import subprocess
import sys

import experiment_irq as irq
import monitoring_latency as latency


def cleanup():
    with latency.experiment_session():
        try:
            latency.reset_experiment(recovery=True)
        finally:
            pending = irq.pending_snapshot()
            if pending.exists():
                irq.restore(pending)
    print("Cleanup complete.")


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        cleanup()
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Cleanup failed: {exc}")
