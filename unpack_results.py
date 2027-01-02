import hashlib
import os
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVES = {
    "RQ1/results/rq1_effectiveness.tar.gz":
        "2663c4e0c45b53d15443cce81e7432ac83ded885a02f817060b0df8619a18f46",
    "RQ2/results/repeated_runs/rq2_assertmate_run_0.tar.gz":
        "093b34310d50e4adb406fd59a3e9f3caab16c60b2b4cc50df3820d7a821ab840",
    "RQ2/results/repeated_runs/rq2_assertmate_run_1.tar.gz":
        "3b1eb031171a584211f02ba7a0ccf5e758c340d1f47c209c400314de4fb4620e",
    "RQ2/results/repeated_runs/rq2_assertmate_run_2.tar.gz":
        "add719fd265b3cc5772f3b14d725a4c35e032d3fcd8cfd901a53aad9ba34708d",
    "RQ2/results/repeated_runs/rq2_assertmate_run_3.tar.gz":
        "d514834648ecb8fe13a3a47b82847573997c58a3f45ab7d6fc91f28532ce743a",
    "RQ2/results/repeated_runs/rq2_assertmate_run_4.tar.gz":
        "0e4032b680dabed945236b4cabedf94207b7d0eee37111ff5fcffe48f077943e",
    "RQ2/results/repeated_runs/rq2_assertmate_run_5.tar.gz":
        "f223b00bb9731b82f84416f44e3280d9fde4883f0264e43332b064e7e5fcb64d",
    "RQ2/results/rq2_evosuite_baselines.tar.gz":
        "41c6010db826d8133a0c347dd36c147d23649af1aeface7c91176dcc2bd6d020",
    "RQ3/results/rq3_single_agents_and_voting.tar.gz":
        "6867a7bf2e88a93295b771ffeffdb7701f2e0ef07ee7aa009a4a32e322bd08aa",
}


def restore(archive, checksum):
    source = ROOT / archive
    if hashlib.sha256(source.read_bytes()).hexdigest() != checksum:
        raise SystemExit(f"Checksum mismatch: {archive}")
    output = source.parent
    with tarfile.open(source) as data:
        for member in data:
            target = output / member.name
            if not target.resolve().is_relative_to(output) or target.is_symlink():
                raise SystemExit(f"Invalid result path: {target}")
            if member.islnk():
                original = output / member.linkname
                if not original.resolve().is_relative_to(output) or not original.is_file():
                    raise SystemExit(f"Invalid link source: {original}")
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    os.link(original, target)
                    continue
                if target.samefile(original):
                    continue
                payload = original.read_bytes()
            elif member.isfile():
                payload = data.extractfile(member).read()
            else:
                raise SystemExit(f"Unexpected entry: {member.name}")
            if target.exists():
                if target.read_bytes() != payload:
                    raise SystemExit(f"Refusing to overwrite a different file: {target}")
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(payload)
    print(f"[ok]     {archive}")


if __name__ == "__main__":
    for archive, checksum in ARCHIVES.items():
        restore(archive, checksum)
