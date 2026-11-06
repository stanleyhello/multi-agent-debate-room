"""Execute a fixed judge-prompt experiment through the existing evaluation engine."""

import argparse
import asyncio
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'backend'))
os.environ.setdefault('LITELLM_LOCAL_MODEL_COST_MAP', 'true')

from dotenv import load_dotenv
load_dotenv(ROOT / 'backend' / '.env')

from evaluation import execute, get_run, lock, read, root, run_path, summary, write, now
from judge_experiments import prepare_experiment, build_report
from main import complete


async def run(experiment):
    print(json.dumps({'experiment_id': experiment['id'], 'variants': experiment['variants']}), flush=True)
    for name, variant in experiment['variants'].items():
        saved = get_run(variant['run_id'])
        if saved['status'] == 'completed':
            continue
        handle = lock(run_path(saved['id']).with_suffix('.lock'))
        saved.update(status='running', pause_requested=False, error=None, updated_at=now())
        write(run_path(saved['id']), saved)
        task = asyncio.create_task(execute(saved['id'], complete, handle))
        previous = -1
        while not task.done():
            finished, _ = await asyncio.wait({task}, timeout=15)
            current = get_run(saved['id'])
            stats = summary(current)
            if stats['answered'] != previous:
                print(json.dumps({'variant': name, 'answered': stats['answered'], 'correct': stats['correct'],
                                  'invalid': stats['invalid'], 'errors': stats['errors'], 'status': current['status']}), flush=True)
                previous = stats['answered']
        await task
        current = get_run(saved['id'])
        print(json.dumps({'variant_finished': name, 'run_id': saved['id'], 'summary': summary(current),
                          'status': current['status']}), flush=True)
        if current['status'] != 'completed':
            print('Experiment stopped on an incomplete run. Resume with --experiment-id after investigating.', flush=True)
            return
    report, path = build_report(experiment)
    print(json.dumps({'report_path': str(path), 'scores': {name: item['accuracy'] for name, item in report['variants'].items()}}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--source-run')
    group.add_argument('--experiment-id')
    args = parser.parse_args()
    if args.experiment_id:
        if len(args.experiment_id) != 32 or any(c not in '0123456789abcdef' for c in args.experiment_id):
            raise SystemExit('Invalid experiment ID.')
        experiment = read(root() / 'judge_experiments' / f'{args.experiment_id}.json')
    else:
        experiment = prepare_experiment(args.source_run)
    asyncio.run(run(experiment))
