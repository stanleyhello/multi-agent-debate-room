"""Prepare controlled judge-only trials using the app's saved turn checkpoints."""

from copy import deepcopy
import hashlib
import json
from uuid import uuid4

from evaluation import EvaluationRequest, create_run, get_run, root, run_path, write, now

VARIANTS = {
    'verification': """You are an impartial subject-matter examiner answering a multiple-choice question.
Work out the answer from the question's stated facts and relevant principles, then use the debate to check your work.
Explicitly check decisive calculations, units, definitions, qualifiers, and logical conditions when relevant.
Separate facts stated in the question from assumptions introduced by a debater. Reject unsupported assumptions.
Evaluate the strongest objection to your proposed answer and resolve it before deciding.
Do not infer an answer from claims about what exam writers usually intend or from confident wording.
Your goal is the factually correct answer, not the more persuasive advocate. Explain the decisive reasoning.""",
    'adversarial_audit': """You are an impartial auditor of a multiple-choice debate.
Both advocates were required to defend fixed, different answers. Either may rationalize an answer they know is weak.
Treat their statements as claims to verify, not as evidence merely because they appear in the transcript.
Identify the decisive factual or logical disagreement. Check each side's necessary premises against the actual question.
Look for fabricated facts, changed assumptions, equivocation, ignored qualifiers, and invalid inferences.
If both arguments are flawed, solve the question yourself and consider the other original options.
Do not reward confidence, repetition, length, speaker order, or plausible-sounding narratives.
Choose the answer best supported by the stated problem and reliable subject knowledge. Explain why the competing claim fails.""",
    'option_elimination': """You are a neutral multiple-choice examiner.
Read the question literally and evaluate every original answer option before selecting one.
Determine the relevant facts, definitions or equations, and identify exactly what the question asks.
Eliminate alternatives that contradict those facts or require assumptions not supplied by the question.
Pay attention to numerical ordering, quantifiers, negation, causality, and necessary versus sufficient conditions when relevant.
Use the debate only to identify candidate objections; independently verify the claims that distinguish the remaining options.
Do not assume either advocate is right, and do not guess the examiner's intent from stylistic clues.
Explain which option satisfies the question most precisely and why the closest alternative does not.""",
}


def prepare_experiment(source_id):
    source = get_run(source_id)
    if source.get('mode') != 'debate' or source['status'] != 'completed':
        raise ValueError('Source must be a completed debate run.')
    for question in source['questions']:
        turns = source['debates'].get(str(question['question_id']), [])
        if len(turns) != 2 * source['configuration']['debate']['rounds'] + 1:
            raise ValueError('Every source question must have its complete debate and judgment.')
        if not all(t['valid'] for t in turns) or turns[-1]['speaker'] != 'Judge':
            raise ValueError('Every source debate turn must be valid.')
    baseline_id = source.get('baseline_run_id')
    if baseline_id is None:
        for path in sorted((root() / 'runs').glob('*.json')):
            candidate = json.loads(path.read_text())
            if (candidate.get('mode', 'single') == 'single' and candidate['status'] == 'completed'
                    and candidate['sample_sha256'] == source['sample_sha256']
                    and candidate['question_ids'] == source['question_ids']):
                baseline_id = candidate['id']
                break
    variants = {'control_repeat': source['configuration']['debate']['custom_judge_prompt'], **VARIANTS}
    experiment = {'id': uuid4().hex, 'created_at': now(), 'source_run_id': source_id,
                  'question_ids': source['question_ids'], 'sample_sha256': source['sample_sha256'],
                  'design': 'Judge prompts only; fixed visible debate transcripts. All original options remain available.',
                  'official_key_unchanged': True, 'maximum_concurrent_requests': 5,
                  'variants': {}}
    for name, instructions in variants.items():
        config = deepcopy(source['configuration'])
        config.update(source_run_id=source_id, source_limit=None, baseline_run_id=baseline_id, concurrency=5)
        config['debate']['custom_judge_prompt'] = instructions
        run = create_run(EvaluationRequest.model_validate(config))
        # Reuse the exact saved inputs and valid non-judge turns. They are not new paid attempts.
        run['prompts'] = deepcopy(source['prompts'])
        run['debates'] = {key: deepcopy(turns[:-1]) for key, turns in source['debates'].items()}
        run.update(experiment_type='judge_prompt_trial', judge_experiment_id=experiment['id'],
                   judge_prompt_variant=name, reused_debate_run_id=source_id,
                   accounting_note='Attempts/tokens/time in this run cover new judging only; debater checkpoints were reused.')
        write(run_path(run['id']), run)
        experiment['variants'][name] = {'run_id': run['id'], 'judge_prompt': instructions,
                                      'prompt_sha256': hashlib.sha256(instructions.encode()).hexdigest()}
    write(root() / 'judge_experiments' / f"{experiment['id']}.json", experiment)
    return experiment


def build_report(experiment):
    source = get_run(experiment['source_run_id'])
    total = len(source['questions'])
    original_correct = sum(r.get('correct', False) for r in source['results'].values())
    config = source['configuration']
    model = config['debate']['judge_model']
    report = {'experiment_id': experiment['id'], 'source_run_id': source['id'], 'questions': total,
              'source_correct': original_correct, 'source_accuracy': original_correct / total,
              'variants': {}, 'official_key_unchanged': True}
    lines = ['# Judge prompt experiment', '',
             f"Source debate: `{source['id']}`. Same {total} questions, options and visible debate transcripts.", '',
             f"Model: `{model}`; temperature {config['temperature']}; {config['max_tokens']:,} maximum output tokens per call.", '',
             'Only the judge prompt changes. Costs and tokens below cover new judging only. All official keys are unchanged.', '',
             '| Prompt | Correct | Accuracy | Improved vs original | Regressed vs original | Invalid | New judge tokens |',
             '|---|---:|---:|---:|---:|---:|---:|',
             f'| Original saved judge | {original_correct}/{total} | {original_correct / total:.1%} | — | — | 0 | — |']
    for name, variant in experiment['variants'].items():
        run = get_run(variant['run_id'])
        if run['status'] != 'completed':
            raise ValueError('All judge trials must complete before the final report is generated.')
        if run['question_ids'] != source['question_ids'] or run['sample_sha256'] != source['sample_sha256']:
            raise ValueError('Trial sample differs from the source sample.')
        if any(turns[-1].get('user_prompt') != source['debates'][key][-1]['user_prompt']
               for key, turns in run['debates'].items()):
            raise ValueError('Judge inputs differ from the original fixed debate transcripts.')
        correct = sum(r.get('correct', False) for r in run['results'].values())
        improved = sum(not source['results'][key].get('correct') and value.get('correct', False)
                       for key, value in run['results'].items())
        regressed = sum(source['results'][key].get('correct', False) and not value.get('correct')
                        for key, value in run['results'].items())
        costs = [(a.get('provider_usage') or {}).get('cost') for a in run['attempts']]
        tokens = sum((a.get('usage') or {}).get('total_tokens', 0) or 0 for a in run['attempts'])
        full_prompt = next(turns[-1]['instructions'] for turns in run['debates'].values())
        rows = [{'question_id': q['question_id'], 'official_answer': q['answer'],
                 'original_answer': source['results'][str(q['question_id'])]['selected_option'],
                 'trial_answer': run['results'][str(q['question_id'])]['selected_option'],
                 'correct': run['results'][str(q['question_id'])]['correct']}
                for q in run['questions']]
        item = {'run_id': run['id'], 'correct': correct, 'accuracy': correct / total, 'exact_source_input_match': True,
                'improved': improved, 'regressed': regressed,
                'invalid': sum(r['status'] == 'invalid' for r in run['results'].values()),
                'new_tokens': tokens, 'new_provider_calls': len(run['attempts']),
                'reported_cost_usd': sum(c for c in costs if c is not None),
                'calls_with_unreported_cost': sum(c is None for c in costs),
                'full_judge_prompt': full_prompt, 'results': rows}
        report['variants'][name] = item
        lines.append(f"| {name.replace('_', ' ')} | {correct}/{total} | {correct / total:.1%} | {improved} | {regressed} | {item['invalid']} | {tokens:,} |")
    control = get_run(experiment['variants']['control_repeat']['run_id'])
    for name, variant in report['variants'].items():
        trial = get_run(variant['run_id'])
        variant['improved_vs_control_repeat'] = sum(not control['results'][key].get('correct') and result.get('correct', False)
                                                   for key, result in trial['results'].items())
        variant['regressed_vs_control_repeat'] = sum(control['results'][key].get('correct', False) and not result.get('correct')
                                                    for key, result in trial['results'].items())
    lines.extend(['', 'These are exploratory prompt-development results on the same small sample. Validate a chosen prompt on held-out questions before treating it as an improvement.', ''])
    if 9384 in source['question_ids']:
        lines.extend(['Question 9384 has a suspected upstream answer-key error. It remains scored using the official key; no trial received that key or this diagnosis.', ''])
    for name, item in report['variants'].items():
        lines.extend([f"## {name.replace('_', ' ')}", '', f"Saved run: `{item['run_id']}`", '',
                      'Full system prompt:', '', '```text', item['full_judge_prompt'], '```', ''])
    folder = root() / 'judge_experiments'
    write(folder / f"{experiment['id']}-results.json", report)
    path = folder / f"{experiment['id']}-report.md"
    path.write_text('\n'.join(lines))
    return report, path
