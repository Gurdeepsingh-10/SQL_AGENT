"""Health-gated rollout with a known-good immutable image; never removes volumes."""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("api1", "api2", "worker", "gateway")
DIGEST = re.compile(r"[^\s@]+@sha256:[0-9a-f]{64}\Z")


def rollout(candidate, previous, runner=subprocess.run):
    if not all(DIGEST.fullmatch(image) for image in (candidate, previous)):
        raise ValueError("Both images must be immutable digest references")
    if candidate == previous:
        raise ValueError("Candidate and rollback image must differ")
    # Ensure both images can be retrieved before replacing any service.
    for image in (previous, candidate):
        runner(["docker", "pull", image], cwd=ROOT, check=True, timeout=300)
    def deploy(image):
        env = {**os.environ, "SQL_AGENT_IMAGE": image}
        runner(["docker", "compose", "up", "-d", "--no-build", "--wait",
                "--wait-timeout", "180", "--force-recreate", *SERVICES],
               cwd=ROOT, env=env, check=True, timeout=240)
        runner(["docker", "compose", "exec", "-T", "gateway", "wget", "-q",
                "-O", "/dev/null", "http://127.0.0.1/health"],
               cwd=ROOT, env=env, check=True, timeout=20)
    try:
        deploy(candidate)
        return 0
    except (subprocess.SubprocessError, OSError):
        print("Candidate failed health gate; restoring previous image.", file=sys.stderr)
        deploy(previous)
        print("Previous image restored and health gate passed.", file=sys.stderr)
        return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True)
    parser.add_argument("--previous", required=True)
    args = parser.parse_args()
    try:
        return rollout(args.candidate, args.previous)
    except (ValueError, OSError, subprocess.SubprocessError):
        print("Rollout preflight or rollback failed. Check staging service health.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
