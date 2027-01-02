"""Run Defects4J mutation testing with a disposable copy of each project's suites."""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from multiprocessing import Pool
from pathlib import Path

PROJECTS = 'Chart Cli Closure Codec Collections Compress Csv Jsoup Lang Math Mockito Time'.split()
MUTATION_HEADER = ('project_id,version_id,test_suite_source,test_id,mut_generated,'
                   'mut_excluded,mut_covered,mut_killed\r\n')


def run_one(project, suite_dir, report_dir, temp_dir, max_retries):
    output = report_dir / project
    output.mkdir(parents=True, exist_ok=True)
    report = output / 'mutation'
    if report.exists() or (output / 'mutation.attempts').exists():
        raise FileExistsError(f'Choose a fresh mutation report directory: {output}')
    files = list(suite_dir.glob(f'{project}-*f-evosuite.*.tar.bz2'))
    if not files:
        print(f'No suites for {project}', file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(dir=temp_dir, prefix=f'{project}-') as work:
        copies = Path(work) / 'suites'
        copies.mkdir()
        for suite in files:
            shutil.copyfile(suite, copies / suite.name)
        cmd = ['run_mutation.pl', '-p', project, '-d', copies, '-o', output, '-t', work]
        remaining = {suite.name for suite in files}
        attempts = max_retries if max_retries is not None else len(files) + 1
        for attempt in range(1, attempts + 1):
            proc = subprocess.run(cmd, capture_output=True, text=True, errors='replace')
            if proc.returncode == 0:
                print(f'{project} finished on attempt {attempt}.')
                return 0

            log = proc.stdout + '\n' + proc.stderr
            names = re.findall(r'Executing test suite: (\S+)', log)
            failed = Path(names[-1]).name if names else ''
            if ('Tests do not compile' not in log or failed not in remaining
                    or not (copies / failed).is_file()):
                print(log, file=sys.stderr)
                return proc.returncode
            print(f'{project}: skipping non-compiling suite {failed} on retry.')
            (copies / failed).unlink()
            remaining.remove(failed)
            if not remaining:
                if report.exists():
                    report.rename(output / 'mutation.attempts')
                with report.open('x', encoding='utf-8', newline='') as stream:
                    stream.write(MUTATION_HEADER)
                print(f'{project}: none of {len(files)} suites compiled for mutation testing.')
                return 0
    print(f'{project}: exceeded {attempts} attempts.', file=sys.stderr)
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--suite_dir', type=Path, required=True)
    parser.add_argument('--report_dir', type=Path, required=True)
    parser.add_argument('--temp_dir', type=Path)
    parser.add_argument('--projects', default=' '.join(PROJECTS))
    parser.add_argument('--workers', type=int, default=1)
    parser.add_argument('--max_retries', type=int, help='Attempt limit per project (default: suite count + 1)')
    args = parser.parse_args()
    projects = args.projects.replace(',', ' ').split()
    if not projects or not set(projects) <= set(PROJECTS) or len(set(projects)) != len(projects):
        parser.error('Choose distinct Defects4J projects')
    if args.workers < 1 or (args.max_retries is not None and args.max_retries < 1):
        parser.error('Expected positive --workers and --max_retries')
    if args.report_dir.resolve().is_relative_to(Path(__file__).resolve().parents[3]):
        parser.error('Choose a new report directory outside RQ2/')
    jobs = [(p, args.suite_dir.resolve(), args.report_dir.resolve(), args.temp_dir, args.max_retries)
            for p in projects]
    with Pool(processes=min(args.workers, len(jobs))) as pool:
        statuses = pool.starmap(run_one, jobs)
    if any(statuses):
        sys.exit(f'Mutation statuses: {dict(zip(projects, statuses))}')


if __name__ == '__main__':
    main()
