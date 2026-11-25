"""Local, resumable zero-shot MMLU-Pro evaluations."""

import asyncio
import errno
import hashlib
import json
import math
import logging
import os
from pathlib import Path
import random
import re
import tempfile
import time
from datetime import datetime, timezone
from uuid import uuid4
from typing import Literal

try:
    import fcntl
except ImportError:
    import msvcrt
    fcntl = None

import asyncpg
import httpx

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator
from db import mmlu_history, mmlu_runs
from question_generator import QuestionSet, normalize as normalize_question
from providers import api_key_name
from answer_format import (STRUCTURED_VERSION, decode as decode_answer,
                           request_settings as answer_settings, visible as visible_answer)
from debate_engine import (DebateSettings, MultipleChoiceProtocol, debate_events, prediction,
                           mmlu_settings, MMLU_PROTOCOL_VERSION, ConvergenceProtocol, CollaborativeConvergenceProtocol, CONVERGENCE_PROTOCOL_VERSION,
                           ANSWER_PARSER_VERSION,
                           mmlu_instructions, MMLU_SHARED_PROMPT_VERSION,
                           balanced_instructions, balanced_settings)

MULTI_AGENT_MODES = ('debate', 'convergence', 'collaborative_convergence')
COMPARISON_MODES = (*MULTI_AGENT_MODES, 'voting')

DATASET = "TIGER-Lab/MMLU-Pro"
BALANCED_DATASET = "generated-50-50"
PROMPT_VERSION = "mmlu-pro-zero-shot-v3"
INSTRUCTIONS = mmlu_instructions(independent=True)
LETTERS = "ABCDEFGHIJ"
DEFAULT_MAX_TOKENS = 16384
REQUEST_TIMEOUT_SECONDS = 600
logger = logging.getLogger(__name__)


def now():
    return datetime.now(timezone.utc).isoformat()


def root():
    return Path(os.environ.get("EVALUATION_DATA_DIR", Path(__file__).parent / "evaluation_data"))


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, value):
    """Replace atomically so a crash cannot leave half a result document."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp_name = stream.name
    try:
        with stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        
        # The file is now fully closed after exiting the 'with' block, 
        # allowing Windows to safely replace it!
        os.replace(temp_name, path)
    except Exception:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a")
    try:
        if fcntl is not None:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            # Windows locks bytes from the current offset; all callers must use byte zero.
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError as error:
        handle.close()
        if isinstance(error, BlockingIOError) or (fcntl is None and error.errno == errno.EACCES):
            raise HTTPException(409, "This operation is already running.") from error
        raise
    return handle


def normalize(row):
    """Remove placeholder options and remap the hidden key while retaining original indices."""
    options = row["options"]
    index = row["answer_index"]
    if not isinstance(index, int) or not 0 <= index < len(options):
        raise ValueError("Invalid answer index")
    if row["answer"] != LETTERS[index]:
        raise ValueError("Answer letter and index disagree")
    kept = [(i, option.strip()) for i, option in enumerate(options) if option.strip() != "N/A"]
    original_indices = [i for i, _ in kept]
    if index not in original_indices or not 2 <= len(kept) <= 10 or any(not s for _, s in kept):
        raise ValueError("Invalid options or correct answer is a placeholder")
    new_index = original_indices.index(index)
    return {"question_id": row["question_id"], "question": row["question"].strip(),
            "options": [s for _, s in kept], "original_option_indices": original_indices,
            "answer": LETTERS[new_index], "answer_index": new_index,
            "category": row["category"], "src": row.get("src", ""),
            "explanation": row.get("cot_content", "")}


def ingest():
    """Pin the official dataset revision and atomically save normalized test/validation rows."""
    from datasets import load_dataset
    from huggingface_hub import HfApi

    revision = HfApi().dataset_info(DATASET).sha
    dataset = load_dataset(DATASET, revision=revision, cache_dir=str(root() / "hf_cache"))
    normalized = {}
    for split in ("test", "validation"):
        rows = [normalize(row) for row in dataset[split]]
        if len({r["question_id"] for r in rows}) != len(rows):
            raise ValueError("Duplicate question IDs")
        if not rows:
            raise ValueError("Empty split")
        normalized[split] = sorted(rows, key=lambda r: r["question_id"])
    bundle = {"dataset": DATASET, "revision": revision, "imported_at": now(), **normalized}
    write(root() / "dataset.json", bundle)
    return dataset_info(bundle)


def dataset_info(bundle):
    return {"ready": True, "dataset": DATASET, "revision": bundle["revision"],
            "test_count": len(bundle["test"]), "validation_count": len(bundle["validation"]),
            "subjects": sorted({r["category"] for r in bundle["test"]})}


def question_text(question):
    """Render only the question and valid options, excluding answer keys and explanations."""
    return question["question"] + "\n" + "\n".join(
        f"{LETTERS[i]}. {option}" for i, option in enumerate(question["options"]))


def prompt(question):
    # Explicit allowlist: never serialize the full dataset record into a model prompt.
    return f"Subject: {question['category']}\n\nQuestion:\n{question_text(question)}"


def run_path(run_id):
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise HTTPException(404, "Run not found.")
    return root() / "runs" / f"{run_id}.json"


def get_run(run_id):
    path = run_path(run_id)
    if not path.exists():
        raise HTTPException(404, "Run not found.")
    return read(path)


def is_unscored(run):
    return run.get("dataset") == BALANCED_DATASET


def correctness(run, question, selected):
    return None if is_unscored(run) else selected == question["answer"]


def selection_summary(questions, results):
    selected = [results.get(str(q["question_id"]), {}) for q in questions]
    counts = {option: sum(r.get("status") == "answered" and r.get("selected_option") == option
                          for r in selected) for option in "AB"}
    valid = sum(counts.values())
    return {"valid": valid, "selection_counts": counts,
            "selection_rates": {option: count / valid if valid else None for option, count in counts.items()},
            "valid_rate": valid / len(questions) if questions else None}


def summary(run):
    results = list(run["results"].values())
    answered = [r for r in results if r["status"] != "error"]
    correct = sum(bool(r.get("correct")) for r in answered)
    subjects = {}
    for question in run["questions"]:
        subject = subjects.setdefault(question["category"], {"total": 0, "answered": 0, "correct": 0, "errors": 0})
        subject["total"] += 1
        result = run["results"].get(str(question["question_id"]))
        if result:
            subject["errors"] += result["status"] == "error"
            subject["answered"] += result["status"] != "error"
            subject["correct"] += bool(result.get("correct"))
    for subject in subjects.values():
        subject["accuracy"] = subject["correct"] / subject["answered"] if subject["answered"] else None
    interval = None
    if answered:
        n = len(answered)
        p = correct / n
        z = 1.959963984540054
        denominator = 1 + z * z / n
        center = (p + z * z / (2 * n)) / denominator
        half_width = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
        interval = {"method": "wilson", "level": 0.95, "lower": max(0, center - half_width),
                    "upper": min(1, center + half_width)}
    output = {"total": len(run["questions"]), "answered": len(answered), "correct": correct,
            "invalid": sum(r["status"] == "invalid" for r in answered),
            "errors": sum(r["status"] == "error" for r in results),
            "accuracy": correct / len(answered) if answered else None,
            "sample_accuracy": correct / len(run['questions']) if run['questions'] else None,
            "accuracy_interval": interval,
            "truncated": (sum(v.get('finish_reason') == 'length' for votes in run.get('votes', {}).values() for v in votes)
                          if run.get('mode') == 'voting' else sum(r.get("finish_reason") == "length" for r in answered)),
            "agreement_count": sum(r.get('initial_agreement') is True for r in results),
            "disagreement_count": sum(r.get('initial_agreement') is False for r in results),
            "judge_completed": sum(r.get('judge_used') is True for r in answered),
            "tie_count": sum(r.get('tie_broken') is True for r in answered),
            "invalid_votes": sum(r.get('invalid_vote_count', 0) for r in answered),
            "subjects": subjects,
            "total_tokens": sum((r.get("usage") or {}).get("total_tokens", 0) or 0 for r in run["attempts"]),
            "latency_ms": sum(r["latency_ms"] for r in run["attempts"])}
    if is_unscored(run):
        for key in ("correct", "accuracy", "sample_accuracy", "accuracy_interval"):
            output.pop(key)
        output.update(selection_summary(run["questions"], run["results"]))
        for name, subject in subjects.items():
            subject.pop("correct")
            subject.pop("accuracy")
            subject.update(selection_summary(
                [q for q in run["questions"] if q["category"] == name], run["results"]))
    return output


def public_run(run):
    output = {k: v for k, v in run.items() if k not in {"questions", "prompts", "results", "attempts", "debates", "votes"}}
    # Files left 'running' after shutdown are resumable, never silently rerun.
    if run["status"] == "running" and run.get("storage") != "postgres":
        try:
            handle = lock(run_path(run["id"]).with_suffix(".lock"))
        except HTTPException:
            pass
        else:
            handle.close()
            output["status"] = "interrupted"
    output["summary"] = summary(run)
    output["results"] = [{**question, **run["results"][str(question["question_id"])]}
                         for question in run["questions"] if str(question["question_id"]) in run["results"]]
    if run.get('mode') in MULTI_AGENT_MODES:
        for result in output['results']:
            result['turns'] = run.get('debates', {}).get(str(result['question_id']), [])
        output['active_debates'] = {qid: turns for qid, turns in run.get('debates', {}).items()
                                    if int(qid) in run.get('active_question_ids', [])}
    if run.get('mode') == 'voting':
        for result in output['results']:
            result['votes'] = run.get('votes', {}).get(str(result['question_id']), [])
        output['active_votes'] = {qid: votes for qid, votes in run.get('votes', {}).items()
                                  if int(qid) in run.get('active_question_ids', [])}
    return output


class EvaluationRequest(BaseModel):
    mode: Literal['single', 'debate', 'convergence', 'collaborative_convergence','voting'] = 'single'
    agent_count: int = Field(default=3, ge=1, le=20, strict=True)
    model: str = "gpt-6-luna"
    count: int = Field(default=500, ge=1, le=12032, strict=True)
    seed: int = Field(default=42, ge=0, le=2**32 - 1, strict=True)
    subjects: list[str] = Field(default_factory=list)
    exclude_run_ids: list[str] = Field(default_factory=list, max_length=100)
    temperature: float = Field(default=0, ge=0, le=2)
    max_tokens: int = Field(default=DEFAULT_MAX_TOKENS, ge=128, le=32768, strict=True)
    concurrency: int = Field(default=5, ge=1, le=20, strict=True)
    output_format: Literal['text', 'structured'] = 'text'
    source_run_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    source_limit: int | None = Field(default=None, ge=1, le=12032, strict=True)
    baseline_run_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    debate: DebateSettings | None = None
    question_set: QuestionSet | None = None

    @model_validator(mode='after')
    def mode_settings(self):
        if self.mode in MULTI_AGENT_MODES and self.debate is None:
            self.debate = mmlu_settings(self.mode)
        if self.mode in MULTI_AGENT_MODES:
            self.debate.argument_word_limit = None
        if self.source_limit is not None and self.source_run_id is None:
            raise ValueError('A pilot subset requires a saved source sample.')
        if self.source_run_id and self.exclude_run_ids:
            raise ValueError('Choose either a saved source sample or exclusions.')
        return self


class EvaluationResumeRequest(BaseModel):
    retry_uncertain: bool = False


class BalancedEvaluationRequest(EvaluationRequest):
    count: int = Field(default=50, ge=1, le=50, strict=True)

    @model_validator(mode='after')
    def mode_settings(self):
        if self.mode in MULTI_AGENT_MODES and self.debate is None:
            self.debate = balanced_settings(self.mode)
        return super().mode_settings()


def create_run(request, unscored=False, *, load_run=get_run, save_files=True):
    """Freeze a reproducible sample and settings before starting any model requests."""
    config = request.model_dump()
    config.pop("question_set")
    dataset = BALANCED_DATASET if unscored else DATASET
    if request.question_set is not None and (not unscored or request.source_run_id):
        raise HTTPException(422, "Generated questions require a new 50/50 sample, not a saved source sample.")
    if unscored and request.exclude_run_ids:
        raise HTTPException(422, "Reuse a saved 50/50 sample instead of excluding runs.")
    baseline_id = request.baseline_run_id
    provenance = None
    if request.source_run_id:
        source = load_run(request.source_run_id)
        if is_unscored(source) != unscored:
            raise HTTPException(422, "Source sample belongs to a different evaluation dataset.")
        provenance = source.get("question_set")
        questions = source["questions"]
        if request.source_limit is not None:
            if request.source_limit > len(questions):
                raise HTTPException(422, 'Pilot subset exceeds the source sample size.')
            questions = questions[:request.source_limit]
        revision = source["revision"]
        config.update(count=len(questions), seed=source["configuration"]["seed"],
                      subjects=source["configuration"]["subjects"])
        if request.mode in COMPARISON_MODES and baseline_id is None:
            if source.get('mode', 'single') == 'single' and source['status'] == 'completed':
                baseline_id = source['id']
            else:
                baseline_id = source.get('baseline_run_id')
    elif unscored:
        if request.question_set is None:
            raise HTTPException(422, "Generate 50 questions or select a saved 50/50 sample first.")
        generated = request.question_set
        texts = [normalize_question(q.question) for q in generated.questions]
        if [q.id for q in generated.questions] != list(range(1, 51)) or len(set(texts)) != 50:
            raise HTTPException(422, "Generated questions must have unique text and consecutive IDs from 1 to 50.")
        if set(request.subjects) - {q.category for q in generated.questions}:
            raise HTTPException(422, "Unknown subject.")
        pool = [{"question_id": q.id, "question": q.question, "options": [q.position_a, q.position_b],
                 "category": q.category, "balance_rationale": q.balance_rationale}
                for q in generated.questions if not request.subjects or q.category in request.subjects]
        if request.count > len(pool):
            raise HTTPException(422, f"Only {len(pool)} questions match these subjects.")
        questions = random.Random(request.seed).sample(pool, request.count)
        provenance = generated.model_dump(mode="json", exclude={"questions"})
        revision = str(generated.question_set_id)
    else:
        if not (root() / "dataset.json").exists():
            raise HTTPException(409, "Import MMLU-Pro first.")
        bundle = read(root() / "dataset.json")
        subjects = dataset_info(bundle)["subjects"]
        if set(request.subjects) - set(subjects):
            raise HTTPException(422, "Unknown subject.")
        excluded = set()
        for source_id in request.exclude_run_ids:
            source = load_run(source_id)
            if is_unscored(source) or source['revision'] != bundle['revision']:
                raise HTTPException(422, 'Excluded runs must use the same dataset revision.')
            excluded.update(source['question_ids'])
        pool = [r for r in bundle["test"] if r['question_id'] not in excluded
                and (not request.subjects or r["category"] in request.subjects)]
        if request.count > len(pool):
            raise HTTPException(422, f"Only {len(pool)} questions match these subjects.")
        questions = random.Random(request.seed).sample(pool, request.count)
        revision = bundle["revision"]
    if baseline_id:
        baseline = load_run(baseline_id)
        if is_unscored(baseline) != unscored:
            raise HTTPException(422, "Baseline belongs to a different evaluation dataset.")
        reference = {q['question_id']: q for q in baseline['questions']}
        if baseline.get('mode', 'single') != 'single' or baseline['status'] != 'completed':
            raise HTTPException(422, 'Choose a completed single-agent baseline.')
        if revision != baseline['revision'] or any(reference.get(q['question_id']) != q for q in questions):
            raise HTTPException(422, 'The baseline must contain the exact same question snapshots.')
    config['baseline_run_id'] = baseline_id
    if len({q["question_id"] for q in questions}) != len(questions):
        raise HTTPException(422, "Question sample contains duplicate IDs.")
    sample = {"dataset": dataset, "revision": revision, "split": "test", "questions": questions}
    sample_id = hashlib.sha256(json.dumps(sample, sort_keys=True).encode()).hexdigest()
    sample_path = root() / "samples" / f"{sample_id}.json"
    if save_files and not sample_path.exists():
        write(sample_path, sample)
    run = {"id": uuid4().hex, "created_at": now(), "status": "pending", "error": None,
           "mode": request.mode, "baseline_run_id": baseline_id,
           "dataset": dataset, "revision": revision, "split": "test", "sample_id": sample_id,
           "prompt_version": PROMPT_VERSION, "instructions": INSTRUCTIONS, "shots": 0,
           "answer_parser_version": ANSWER_PARSER_VERSION,
           "configuration": config, "question_ids": [q["question_id"] for q in questions],
           "request_settings": {"num_retries": 0, "timeout": REQUEST_TIMEOUT_SECONDS},
           "questions": questions, "results": {}, "attempts": []}
    run["prompts"] = {str(q["question_id"]): prompt(q) for q in questions}
    if request.mode == 'voting':
        run['votes'] = {}
        config['tie_breaker'] = 'seeded-random-sha256-v1'
    if request.mode in MULTI_AGENT_MODES:
        run['debates'] = {}
        # The full customized role instructions are snapshotted in configuration.debate.
        run['instructions'] = None
    if request.output_format == 'structured':
        run['answer_parser_version'] = STRUCTURED_VERSION
    # Only newly created runs opt in. Resumes preserve historical instructions,
    # protocol behavior, prompts, and checkpoints.
    run['shared_prompt_version'] = MMLU_SHARED_PROMPT_VERSION
    run['prompt_version'] = {
        'single': PROMPT_VERSION, 
        'voting': 'mmlu-pro-voting-v2',
        'debate': 'mmlu-pro-debate-v4', 
        'convergence': 'mmlu-pro-convergence-v3',
        'collaborative_convergence': 'mmlu-pro-debate-v4',
    }[request.mode] + ('-structured' if request.output_format == 'structured' else '')
    if request.mode in ('single', 'voting'):
        run['instructions'] = mmlu_instructions(request.output_format, independent=True)
    if unscored:
        run["scoring"] = "unscored"
        run["question_set"] = provenance
        run["shared_prompt_version"] = "balanced-shared-v1"
        run["prompt_version"] = f"balanced-{request.mode}-v1-{request.output_format}"
        if request.mode in ('single', 'voting'):
            run["instructions"] = balanced_instructions(request.output_format, independent=True)
    run["sample_sha256"] = hashlib.sha256(json.dumps(questions, sort_keys=True).encode()).hexdigest()
    if save_files:
        write(run_path(run["id"]), run)
    return run


def error_details(error):
    """Keep diagnostic types/status, never exception text, headers, URLs, or keys."""
    types = []
    current = error
    seen = set()
    while current is not None and id(current) not in seen and len(types) < 6:
        seen.add(id(current))
        types.append(type(current).__name__)
        current = current.__cause__ or current.__context__
    names = ' '.join(types).lower()
    if isinstance(error, (TimeoutError, httpx.TimeoutException)) or 'timeout' in names:
        category = 'timeout'
    elif isinstance(error, httpx.RequestError) or any(name in names for name in ('connection', 'connecterror', 'sslerror', 'remoteprotocol')):
        category = 'connection'
    else:
        category = 'provider_error'
    status = getattr(error, 'status_code', None)
    return {'category': category, 'exception_types': types,
            'http_status': status if isinstance(status, int) and 100 <= status <= 599 else None}


def safe_error(error):
    # Provider exception text can include credentials, request headers or test answers.
    status = getattr(error, "status_code", None)
    if status in (401, 403):
        return "Provider rejected access. Check the model and API key in backend/.env."
    if status == 402 or getattr(error, "code", None) in {"insufficient_quota", "billing_hard_limit_reached"}:
        return "Provider credits or spending limit reached."
    if status == 429:
        return "Provider rate limit reached. Resume later."
    if status == 400:
        return "Provider rejected the request settings. Structured answers require a compatible JSON-schema endpoint."
    category = error_details(error)['category']
    if category == 'timeout':
        return "Timed out waiting for the model provider. Completed answers are saved; resume to retry unfinished questions."
    if category == 'connection':
        return "The backend connection to the model provider failed. Completed answers are saved; check the connection, then resume."
    return "Model request failed. Check model availability and connection, then resume."


async def request_question(run, question, complete, record_retry=None, before_attempt=None):
    started = time.perf_counter()
    result = {"question_id": question["question_id"], "started_at": now(), "status": "error",
              "selected_option": None, "correct": None if is_unscored(run) else False, "usage": {}, "response": ""}
    try:
        structured = run['configuration'].get('output_format') == 'structured'
        output_settings = answer_settings(run['configuration']['model'], LETTERS[:len(question['options'])]) if structured else {}
        if structured:
            result['output_settings'] = output_settings
        call = dict(
            model=run["configuration"]["model"], instructions=run["instructions"],
            transcript=run["prompts"][str(question["question_id"])],
            temperature=run["configuration"]["temperature"],
            max_tokens=run["configuration"]["max_tokens"], include_metadata=True,
            num_retries=0, timeout=run.get("request_settings", {}).get("timeout", 180),
            **output_settings,
        )
        for attempt in range(3):
            if before_attempt is not None:
                result["started_at"] = now()
                await before_attempt(call)
                started = time.perf_counter()
            try:
                content, usage, metadata = await complete(**call)
                break
            except Exception as error:
                code = getattr(error, "status_code", None)
                quota = getattr(error, "code", None) in {"insufficient_quota", "billing_hard_limit_reached"}
                if quota or code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise
                if record_retry is not None:
                    await record_retry({**result, "error": safe_error(error), "error_details": error_details(error),
                                        "latency_ms": round((time.perf_counter() - started) * 1000)})
                headers = getattr(getattr(error, "response", None), "headers", {})
                delay = 2 ** (attempt + 1)
                retry_after = headers.get("retry-after")
                if retry_after:
                    try:
                        delay = max(delay, float(retry_after))
                    except (TypeError, ValueError):
                        try:
                            from email.utils import parsedate_to_datetime
                            retry_time = parsedate_to_datetime(retry_after)
                            delay = max(delay, (retry_time - datetime.now(timezone.utc)).total_seconds())
                        except (TypeError, ValueError, OverflowError):
                            pass
                await asyncio.sleep(delay)
        result.update(response=content, usage=usage, **metadata)
        if structured:
            result['raw_response'] = content
            value = decode_answer(content, LETTERS[:len(question['options'])])
            selected = value['answer'] if value else None
            if value:
                result.update(response=visible_answer(value), structured_response=value)
        else:
            selected = prediction(content, len(question["options"]))
        if metadata.get("finish_reason") != "stop":
            selected = None
        result.update(selected_option=selected, correct=correctness(run, question, selected),
                      status="answered" if selected else "invalid",
                      answer_parser_version=STRUCTURED_VERSION if structured else ANSWER_PARSER_VERSION)
        if not selected:
            result['error'] = (
                'Output token limit reached before a complete usable response. Inspect for repetitive looping before increasing the budget.'
                if metadata.get('finish_reason') == 'length' else
                'The model did not finish normally.' if metadata.get('finish_reason') != 'stop' else
                'The model returned no visible answer.' if not content.strip() else
                'No unambiguous single-option answer was found. Multiple selections remain invalid.'
            )
    except mmlu_runs.CheckpointError:
        raise
    except Exception as error:
        result["error"] = safe_error(error)
        result["error_details"] = error_details(error)
        logger.warning("Evaluation %s question %s failed: category=%s types=%s status=%s",
                       run['id'], question['question_id'], result['error_details']['category'],
                       ','.join(result['error_details']['exception_types']), result['error_details']['http_status'])
    result["latency_ms"] = round((time.perf_counter() - started) * 1000)
    return result


async def request_voting(run, question, complete, save, *, persist=None, begin=None):
    """Reuse single-agent prompting/parsing, checkpointing each independent vote.

    Voters are sequential within a question so question concurrency also bounds
    provider requests. Resume preserves completed votes, including invalid ones.
    """
    qid = str(question['question_id'])
    votes = run.setdefault('votes', {}).setdefault(qid, [])
    for index in range(len(votes), run['configuration']['agent_count']):
        agent = index + 1
        model = run['configuration']['model']

        async def begin_vote(call):
            await begin(call, agent_index=agent)

        async def record_retry(attempt):
            entry = {**attempt, "agent_index": agent, "model": model}
            await persist(entry)
            run["attempts"].append(entry)

        try:
            vote = await request_question(
                run, question, complete, record_retry=record_retry if persist else None,
                before_attempt=begin_vote if begin else None,
            )
        except mmlu_runs.PauseRequested:
            return None
        vote.update(agent_index=agent, model=model)
        if persist is not None:
            await persist(vote, checkpoint={"next_voter": agent + 1} if vote["status"] != "error" else None)
        run['attempts'].append(dict(vote))
        if vote['status'] != 'error':
            votes.append(vote)
        if save is not None:
            save()
        if vote['status'] == 'error':
            return {**vote, 'failed_agent': index + 1}
    tally = {}
    for vote in votes:
        if vote['status'] == 'answered':
            option = vote['selected_option']
            tally[option] = tally.get(option, 0) + 1
    tied = sorted(option for option, count in tally.items() if count == max(tally.values())) if tally else []
    # Stable per-question randomness, independent of run ID, ordering, and workers.
    material = json.dumps(['mmlu-voting-tie-v1', run['configuration']['seed'],
                           run['revision'], question['question_id'], tied], separators=(',', ':'))
    tie_seed = int(hashlib.sha256(material.encode()).hexdigest(), 16)
    selected = random.Random(tie_seed).choice(tied) if tied else None
    return {'question_id': question['question_id'], 'status': 'answered' if selected else 'invalid',
            'selected_option': selected, 'correct': correctness(run, question, selected),
            'response': f'Vote totals: {tally}. Selected: {selected or "none"}.',
            'vote_counts': tally, 'tied_options': tied if len(tied) > 1 else [],
            'tie_broken': len(tied) > 1, 'valid_vote_count': sum(tally.values()),
            'invalid_vote_count': sum(v['status'] == 'invalid' for v in votes),
            'error': None if selected else 'No valid votes remained.',
            'usage': {'total_tokens': sum((v.get('usage') or {}).get('total_tokens', 0) or 0 for v in votes)},
            'latency_ms': sum(v['latency_ms'] for v in votes)}


async def request_debate(run, question, complete, save, *, persist=None, begin=None):
    """Adapt the shared Debate Room engine to a persisted, scored question."""
    qid = str(question['question_id'])
    history = run.setdefault('debates', {}).get(qid, [])
    config = DebateSettings.model_validate(run['configuration']['debate'])

    def checkpoint(turns):
        run['debates'][qid] = list(turns)
        save()

    def record_attempt(attempt):
        run['attempts'].append({**attempt, 'question_id': question['question_id'], 'started_at': now()})
        save()

    async def begin_turn(call, stage):
        await begin(call, **stage, stage_position=len(run['debates'].get(qid, [])))

    async def persist_turn(attempt):
        entry = {**attempt, 'question_id': question['question_id'], 'started_at': now(),
                 'stage_position': len(run['debates'].get(qid, []))}
        is_turn = entry.get("type") == "message"
        await persist(entry, checkpoint={"last_stage": entry["stage_id"]} if is_turn else None)
        run["attempts"].append(entry)

    def remember_turn(turns):
        run['debates'][qid] = list(turns)

    result = {'question_id': question['question_id'], 'status': 'error', 'correct': None if is_unscored(run) else False,
              'selected_option': None, 'response': '', 'usage': {}}

    # Initiate protocol instance based on mode
    protocol_cls = (
        CollaborativeConvergenceProtocol if run.get('mode') == 'collaborative_convergence'
        else ConvergenceProtocol if run.get('mode') == 'convergence'
        else MultipleChoiceProtocol
    )
    protocol_instance = protocol_cls(
        run['prompts'][qid],
        len(question['options']),
        single_choice=run['prompt_version'] in (MMLU_PROTOCOL_VERSION, CONVERGENCE_PROTOCOL_VERSION),
        output_format=run['configuration'].get('output_format', 'text'),
        unified=run.get('shared_prompt_version') == MMLU_SHARED_PROMPT_VERSION or is_unscored(run),
        unscored=is_unscored(run)
    )

    async for item in debate_events(
        config,
        complete,
        protocol=protocol_instance,
        history=history,
        checkpoint=remember_turn if persist else checkpoint,
        record_attempt=None if persist else record_attempt,
        persist_attempt=persist_turn if persist else None,
        before_attempt=begin_turn if begin else None,
        generation_settings={
            'temperature': run['configuration']['temperature'],
            'max_tokens': run['configuration']['max_tokens'],
            **run['request_settings']
        }
    ):

        if item['type'] == 'message':
            result['finish_reason'] = item.get('finish_reason')
            if item['speaker'] == 'Judge' and item['valid']:
                result.update(selected_option=item['selected_option'], response=item['content'],
                              correct=correctness(run, question, item['selected_option']))
        elif item['type'] == 'invalid':
            result.update(status='invalid', error=item['message'], failed_stage=item.get('stage_id'))
        elif item['type'] == 'error':
            result.update(error=item['message'], failed_stage=item.get('stage_id'),
                          error_details={'exception_type': item.get('exception_type')})
        elif item['type'] == 'done':
            result['status'] = 'answered'
    turns = run.get('debates', {}).get(qid, [])
    initial_valid = len(turns) >= 2 and all(t['valid'] for t in turns[:2])
    agreed = initial_valid and turns[0]['selected_option'] == turns[1]['selected_option']
    result['initial_agreement'] = agreed if run.get('mode') in ('convergence', 'collaborative_convergence') and initial_valid else None
    result['judge_used'] = False
    if result['status'] == 'answered':
        if run.get('mode') == 'collaborative_convergence':
            # Check if they agreed in the final round
            valid_turns = [t for t in reversed(turns) if t.get('valid')]
            # Find latest round turns for A and B
            latest_rounds = [t for t in turns if t.get('round') == max(r['round'] for r in turns if 'round' in r)]
            agent_a_final = next((t['selected_option'] for t in latest_rounds if t['speaker'] == 'Agent A' and t['valid']), None)
            agent_b_final = next((t['selected_option'] for t in latest_rounds if t['speaker'] == 'Agent B' and t['valid']), None)
            
            # If they match, use it. If they disagree, default safely to Agent A's independent baseline (which inherits the high single-agent accuracy).
            selected = agent_a_final if (agent_a_final and agent_a_final == agent_b_final) else (agent_a_final or (valid_turns[0].get('selected_option') if valid_turns else None))
            
            final_turn = valid_turns[0] if valid_turns else (turns[-1] if turns else None)
            result.update(selected_option=selected, response=final_turn.get('content', '') if final_turn else '',
                          finish_reason=final_turn.get('finish_reason') if final_turn else 'stop',
                          correct=correctness(run, question, selected),
                          resolution='collaborative_consensus' if (agent_a_final == agent_b_final) else 'fallback_to_agent_a')
        # A shutdown can happen after the judge checkpoint but before the batch
        # coordinator writes the question result. Rebuild it without another call.
        elif run.get('mode') == 'convergence' and agreed:
            selected = turns[0]['selected_option']
            result.update(selected_option=selected, response=f'Independent agreement: {selected}',
                          finish_reason=turns[1].get('finish_reason'), correct=correctness(run, question, selected),
                          resolution='agreement')
        else:
            judge = next(t for t in turns if t['speaker'] == 'Judge' and t['valid'])
            result.update(selected_option=judge['selected_option'], response=judge['content'],
                          finish_reason=judge.get('finish_reason'), correct=correctness(run, question, judge['selected_option']),
                          resolution='judge', judge_used=True)
    result['agent_a_answer'] = next((t['selected_option'] for t in turns if t['speaker'] == 'Agent A' and t['valid']), None)
    result['agent_b_answer'] = next((t['selected_option'] for t in turns if t['speaker'] == 'Agent B' and t['valid']), None)
    attempts = [a for a in run['attempts'] if a['question_id'] == question['question_id']]
    result['usage'] = {'total_tokens': sum((a.get('usage') or {}).get('total_tokens', 0) or 0 for a in attempts)}
    result['latency_ms'] = sum(a['latency_ms'] for a in attempts)
    return result


def compare_runs(run, baseline):
    if run.get('mode') not in COMPARISON_MODES or baseline.get('mode', 'single') != 'single' or baseline['status'] != 'completed':
        raise HTTPException(422, 'Compare a multi-agent run with a completed single-agent baseline.')
    reference = {q['question_id']: q for q in baseline['questions']}
    if baseline['revision'] != run['revision'] or any(reference.get(q['question_id']) != q for q in run['questions']):
        raise HTTPException(422, 'Runs do not share the same question snapshots.')
    if is_unscored(run) != is_unscored(baseline):
        raise HTTPException(422, 'Runs belong to different evaluation datasets.')
    if is_unscored(run):
        return compare_selections(run, baseline)
    rows = []
    counts = {'improved': 0, 'regressed': 0, 'stayed_correct': 0, 'stayed_wrong': 0, 'pending': 0}
    for question in run['questions']:
        key = str(question['question_id'])
        before = baseline['results'].get(key, {})
        after = run['results'].get(key, {})
        if not after or after.get('status') == 'error':
            outcome = 'pending'
        elif before.get('correct'):
            outcome = 'stayed_correct' if after.get('correct') else 'regressed'
        else:
            outcome = 'improved' if after.get('correct') else 'stayed_wrong'
        counts[outcome] += 1
        rows.append({'question_id': question['question_id'], 'category': question['category'],
                     'baseline_answer': before.get('selected_option'), 'baseline_correct': bool(before.get('correct')),
                     'baseline_response': before.get('response', ''), 'baseline_status': before.get('status', 'pending'),
                     'debate_answer': after.get('selected_option'), 'debate_correct': bool(after.get('correct')),
                     'debate_status': after.get('status', 'pending'), 'outcome': outcome})
    n = len(rows)
    baseline_correct = sum(row['baseline_correct'] for row in rows)
    debate_correct = sum(row['debate_correct'] for row in rows)
    ids = {q['question_id'] for q in run['questions']}
    baseline_attempts = [a for a in baseline['attempts'] if a['question_id'] in ids]
    return {'baseline_run_id': baseline['id'], 'debate_run_id': run['id'], 'total': n,
            'provisional': run['status'] != 'completed' or counts['pending'] > 0,
            'baseline_accuracy': baseline_correct / n, 'debate_accuracy': debate_correct / n,
            'baseline_valid_rate': sum(baseline['results'].get(str(q['question_id']), {}).get('status') == 'answered' for q in run['questions']) / n,
            'debate_valid_rate': sum(run['results'].get(str(q['question_id']), {}).get('status') == 'answered' for q in run['questions']) / n,
            'accuracy_change': (debate_correct - baseline_correct) / n, **counts,
            'baseline_tokens': sum((a.get('usage') or {}).get('total_tokens', 0) or 0 for a in baseline_attempts),
            'debate_tokens': summary(run)['total_tokens'], 'rows': rows,
            'baseline_latency_ms': sum(a['latency_ms'] for a in baseline_attempts),
            'debate_latency_ms': summary(run)['latency_ms']}


def compare_selections(run, baseline):
    counts = {'unchanged': 0, 'changed': 0, 'invalid': 0, 'pending': 0}
    rows = []
    for question in run['questions']:
        key = str(question['question_id'])
        before = baseline['results'].get(key, {})
        after = run['results'].get(key, {})
        if not after or after.get('status') == 'error':
            outcome = 'pending'
        elif before.get('status') != 'answered' or after.get('status') != 'answered':
            outcome = 'invalid'
        else:
            outcome = 'unchanged' if before['selected_option'] == after['selected_option'] else 'changed'
        counts[outcome] += 1
        rows.append({'question_id': question['question_id'], 'category': question['category'],
                     'baseline_answer': before.get('selected_option'),
                     'baseline_response': before.get('response', ''), 'baseline_status': before.get('status', 'pending'),
                     'debate_answer': after.get('selected_option'), 'debate_status': after.get('status', 'pending'),
                     'outcome': outcome})
    paired = counts['unchanged'] + counts['changed']
    ids = set(run['question_ids'])
    attempts = [a for a in baseline['attempts'] if a['question_id'] in ids]
    metrics = summary(run)
    return {'baseline_run_id': baseline['id'], 'debate_run_id': run['id'], 'total': len(rows),
            'scoring': 'unscored', 'provisional': run['status'] != 'completed' or counts['pending'] > 0,
            **counts, 'paired_valid': paired, 'agreement_rate': counts['unchanged'] / paired if paired else None,
            'baseline_valid_rate': selection_summary(run['questions'], baseline['results'])['valid_rate'],
            'debate_valid_rate': metrics['valid_rate'],
            'baseline_tokens': sum((a.get('usage') or {}).get('total_tokens', 0) or 0 for a in attempts),
            'debate_tokens': metrics['total_tokens'], 'baseline_latency_ms': sum(a['latency_ms'] for a in attempts),
            'debate_latency_ms': metrics['latency_ms'], 'rows': rows}


async def execute(run_id, complete, handle=None, *, database=None, run=None):
    """Run bounded concurrent questions with file or PostgreSQL checkpoints."""
    path = None if database else run_path(run_id)
    run = run if database else get_run(run_id)
    pending = iter(q for q in run["questions"]
                   if run["results"].get(str(q["question_id"]), {}).get("status", "error") == "error")
    concurrency = run["configuration"].get("concurrency", 1)
    active = {}
    exhausted = False
    failed = False

    def save_file():
        run["pause_requested"] = get_run(run_id).get("pause_requested", False)
        run["active_question_ids"] = list(active.values())
        run["updated_at"] = now()
        write(path, run)

    async def paused():
        return await database.paused() if database else get_run(run_id).get("pause_requested", False)

    async def save(finish=False):
        if database:
            run["active_question_ids"] = list(active.values())
            await database.progress(run, summary(run), finish=finish)
        else:
            save_file()

    async def work(question):
        mode = run.get("mode")
        if not database:
            if mode == "voting":
                return await request_voting(run, question, complete, save_file)
            if mode in MULTI_AGENT_MODES:
                return await request_debate(run, question, complete, save_file)
            return await request_question(run, question, complete)

        qid = question["question_id"]
        attempt_id = None
        started_at = None

        async def begin(call, **stage):
            nonlocal attempt_id, started_at
            started_at = now()
            entry = {"question_id": qid, "model": call["model"], "request": call,
                     "status": "in_flight", "usage": {}, "latency_ms": 0, "started_at": started_at, **stage}
            attempt_id = await database.begin_attempt(qid, entry, respect_pause=mode == "voting")

        async def persist(attempt, **updates):
            await database.step(qid, attempt_id=attempt_id,
                                attempt={**attempt, "started_at": started_at}, **updates)

        if mode == "voting":
            return await request_voting(run, question, complete, None, persist=persist, begin=begin)
        if mode in MULTI_AGENT_MODES:
            return await request_debate(run, question, complete, None, persist=persist, begin=begin)

        async def retry(attempt):
            await persist(attempt)
            run["attempts"].append(attempt)

        result = await request_question(run, question, complete, record_retry=retry, before_attempt=begin)
        # A completed answer and its result must become visible together.
        await persist(result, result=result)
        return result

    owner_task = asyncio.current_task()

    async def heartbeat():
        try:
            while True:
                await asyncio.sleep(mmlu_runs.LEASE_SECONDS / 4)
                await database.renew()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.warning("MMLU lease renewal stopped (%s).", type(error).__name__)
            owner_task.cancel()

    lease_task = asyncio.create_task(heartbeat()) if database else None
    try:
        while True:
            pause_requested = await paused()
            while not failed and not pause_requested and not exhausted and len(active) < concurrency:
                question = next(pending, None)
                if question is None:
                    exhausted = True
                    break
                task = asyncio.create_task(work(question))
                active[task] = question["question_id"]
            await save()
            if not active:
                break
            finished, _ = await asyncio.wait(active, return_when=asyncio.FIRST_COMPLETED)
            for task in finished:
                active.pop(task)
                result = task.result()
                if result is None:  # PostgreSQL voting pause between votes
                    continue
                qid = str(result["question_id"])
                if database and run.get("mode") in COMPARISON_MODES:
                    await database.step(qid, result=result)
                run["results"][qid] = result
                if run.get("mode") not in COMPARISON_MODES:
                    run["attempts"].append(result)
                if result["status"] == "error":
                    failed = True
                    run["error"] = result["error"]
                await save()
        answered = sum(r["status"] != "error" for r in run["results"].values())
        run["status"] = "failed" if failed else "completed" if answered == len(run["questions"]) else "paused"
    except asyncio.CancelledError:
        run["status"] = "interrupted"
        raise
    except Exception as error:
        logger.warning("MMLU run %s stopped (%s).", run_id, type(error).__name__)
        storage = "PostgreSQL" if database else "local storage"
        run.update(status="failed", error=f"Could not save or process this run. Check {storage}.")
    finally:
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
        active.clear()
        if lease_task:
            lease_task.cancel()
            await asyncio.gather(lease_task, return_exceptions=True)
        try:
            await save(finish=True)
        except Exception:
            if not database:
                raise
            logger.warning("Could not finalize MMLU run %s; its worker lease will expire.", run_id)
        finally:
            if handle is not None:
                handle.close()


def router(complete, allowed_models, unscored=False):
    """Expose dataset, sample, run, resume, export and comparison APIs to the SPA."""
    api = APIRouter(prefix="/question-evaluations" if unscored else "/evaluations")
    tasks = set()

    def scoped_run(run_id):
        run = get_run(run_id)
        if is_unscored(run) != unscored:
            raise HTTPException(404, "Run not found.")
        return run

    def postgres_writes_enabled():
        return not unscored and os.getenv("MMLU_POSTGRES_WRITES") == "1"

    def postgres_history_enabled():
        return postgres_writes_enabled() or (not unscored and os.getenv("MMLU_POSTGRES_READS") == "1")

    async def read_postgres(request, fetch, *args):
        pool = getattr(request.app.state, "pool", None)
        if pool is not None:
            try:
                async with asyncio.timeout(10):
                    async with pool.acquire() as conn:
                        return await fetch(conn, *args)
            except (asyncpg.PostgresError, OSError, TimeoutError) as error:
                logger.warning("MMLU PostgreSQL operation failed (%s).", type(error).__name__)
        raise HTTPException(503, "MMLU database storage is unavailable.")

    async def read_saved_run(request, run_id):
        try:
            return scoped_run(run_id)
        except HTTPException as error:
            if error.status_code != 404 or not postgres_history_enabled():
                raise
        # Validate the identifier even if there are no local run files.
        run_path(run_id)
        run = await read_postgres(request, mmlu_runs.get_saved, run_id)
        if run is not None:
            return run
        run = await read_postgres(request, mmlu_history.get_completed, run_id)
        if run is None:
            raise HTTPException(404, "Run not found.")
        return {**run, "archive_only": True}

    def check_model(model):
        if model not in allowed_models:
            raise HTTPException(422, "Unsupported model.")
        key_name = api_key_name(model)
        key = os.getenv(key_name, "").strip()
        if not key or key.startswith("put_your_"):
            raise HTTPException(503, f"Add {key_name} to backend/.env, then restart the backend.")

    def models_for(config):
        if config.get('mode') in MULTI_AGENT_MODES:
            return {config['debate'][key] for key in ('agent_a_model', 'agent_b_model', 'judge_model')}
        return {config['model']}

    def start(run):
        handle = lock(run_path(run["id"]).with_suffix(".lock"))
        try:
            run.update(status="running", pause_requested=False, error=None, updated_at=now())
            write(run_path(run["id"]), run)
            task = asyncio.create_task(execute(run["id"], complete, handle))
        except BaseException:
            handle.close()
            raise
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        return public_run(run)

    async def build_postgres_run(payload, request):
        refs = {run_id: await read_saved_run(request, run_id)
                for run_id in [payload.source_run_id, payload.baseline_run_id, *payload.exclude_run_ids]
                if run_id}
        if payload.source_run_id and not payload.baseline_run_id and payload.mode in COMPARISON_MODES:
            source = refs[payload.source_run_id]
            if source.get("mode", "single") != "single" or source["status"] != "completed":
                baseline = source.get("baseline_run_id")
                if baseline and baseline not in refs:
                    refs[baseline] = await read_saved_run(request, baseline)
        run = create_run(payload, load_run=refs.__getitem__, save_files=False)
        try:
            await read_postgres(request, mmlu_runs.create, run, summary(run))
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return {**run, "storage": "postgres"}

    async def start_postgres(run, request, retry_uncertain=False):
        if not postgres_writes_enabled():
            raise HTTPException(409, "PostgreSQL execution is disabled on this backend.")
        if run["status"] == "needs_explicit_retry" and not retry_uncertain:
            raise HTTPException(409, mmlu_runs.UNCERTAIN_MESSAGE)
        worker = mmlu_runs.Worker(request.app.state.pool, run["id"], uuid4().hex)
        try:
            async with asyncio.timeout(10):
                claimed = await worker.claim(retry_uncertain=retry_uncertain)
        except (asyncpg.PostgresError, OSError, TimeoutError):
            raise HTTPException(503, "Could not start the PostgreSQL evaluation.") from None
        if not claimed:
            raise HTTPException(409, "Run is already active, completed, or has an unresolved call. Refresh its status.")
        # Read after claiming. A prior owner may have committed more results since the route read it.
        current = await read_postgres(request, mmlu_runs.get_saved, run["id"])
        active_tasks = getattr(request.app.state, "mmlu_database_tasks", None)
        if active_tasks is None:
            active_tasks = request.app.state.mmlu_database_tasks = set()
        task = asyncio.create_task(execute(run["id"], complete, database=worker, run=current))
        active_tasks.add(task)
        task.add_done_callback(active_tasks.discard)
        return public_run(current)

    @api.get("/dataset")
    async def dataset_status():
        if unscored:
            return {"ready": False, "dataset": BALANCED_DATASET}
        path = root() / "dataset.json"
        return dataset_info(await asyncio.to_thread(read, path)) if path.exists() else {"ready": False}

    @api.get('/debate-config')
    async def default_debate_config(
        mode: Literal['debate', 'convergence', 'collaborative_convergence'] = 'debate'
    ):
        return (balanced_settings if unscored else mmlu_settings)(mode).model_dump()

    @api.post("/dataset")
    async def import_dataset():
        if unscored:
            raise HTTPException(422, "Generate questions on the 50/50 page instead of importing MMLU-Pro.")
        handle = lock(root() / "dataset.lock")
        try:
            if (root() / "dataset.json").exists():
                return dataset_info(read(root() / "dataset.json"))
            return await asyncio.to_thread(ingest)
        except HTTPException:
            raise
        except Exception as e:
            import traceback
            traceback.print_exc()  # This prints the real error to your terminal
            raise HTTPException(502, "Dataset import failed. Check internet access and installed evaluation dependencies, then retry.")
        finally:
            handle.close()

    @api.get("")
    async def list_runs(request: Request):
        stored = [read(p) for p in (root() / "runs").glob("*.json")]
        runs = [public_run(run) for run in stored if is_unscored(run) == unscored]
        if postgres_history_enabled():
            local_ids = {run["id"] for run in runs}
            archived = await read_postgres(request, mmlu_history.list_completed)
            persisted = await read_postgres(request, mmlu_runs.list_saved)
            runs.extend(run for run in archived + persisted if run["id"] not in local_ids)
        return [{k: v for k, v in run.items() if k != "results"}
                for run in sorted(runs, key=lambda r: r["created_at"], reverse=True)]

    def new_run(request):
        for model in models_for(request.model_dump()):
            check_model(model)
        return start(create_run(request, unscored=unscored))

    def prepare_run(request):
        if not models_for(request.model_dump()) <= set(allowed_models):
            raise HTTPException(422, "Unsupported model.")
        return public_run(create_run(request, unscored=unscored))

    if unscored:
        @api.post("", status_code=201)
        async def new_balanced_run(request: BalancedEvaluationRequest):
            return new_run(request)

        @api.post("/prepare", status_code=201)
        async def prepare_balanced_run(request: BalancedEvaluationRequest):
            return prepare_run(request)
    else:
        @api.post("", status_code=201)
        async def new_mmlu_run(payload: EvaluationRequest, request: Request):
            if not postgres_writes_enabled():
                return new_run(payload)
            for model in models_for(payload.model_dump()):
                check_model(model)
            run = await build_postgres_run(payload, request)
            return await start_postgres(run, request)

        @api.post("/prepare", status_code=201)
        async def prepare_mmlu_run(payload: EvaluationRequest, request: Request):
            if not postgres_writes_enabled():
                return prepare_run(payload)
            if not models_for(payload.model_dump()) <= set(allowed_models):
                raise HTTPException(422, "Unsupported model.")
            return public_run(await build_postgres_run(payload, request))

    @api.get("/{run_id}")
    async def run_detail(run_id: str, request: Request):
        return public_run(await read_saved_run(request, run_id))

    @api.post("/{run_id}/resume")
    async def resume_run(run_id: str, request: Request, payload: EvaluationResumeRequest | None = None):
        run = await read_saved_run(request, run_id)
        if run["status"] == "completed":
            raise HTTPException(409, "This run is already complete.")
        for model in models_for(run['configuration']):
            check_model(model)
        if run.get("storage") == "postgres":
            return await start_postgres(run, request, retry_uncertain=bool(payload and payload.retry_uncertain))
        return start(run)

    @api.post("/{run_id}/pause")
    async def pause_run(run_id: str, request: Request):
        run = await read_saved_run(request, run_id)
        if run.get("archive_only"):
            raise HTTPException(409, "This is a completed archive run.")
        if run.get("storage") == "postgres":
            if not postgres_writes_enabled():
                raise HTTPException(409, "PostgreSQL execution is disabled on this backend.")
            if not await read_postgres(request, mmlu_runs.mark_paused, run_id):
                raise HTTPException(409, "This run is not running.")
            unit = "votes" if run["mode"] == "voting" else "questions"
            return {"message": f"Pause requested. Active {unit} will finish first."}
        run["pause_requested"] = True
        write(run_path(run_id), run)
        return {"message": "Pause requested. Active questions will finish first; no new questions will start."}

    @api.get("/{run_id}/export")
    async def export_run(run_id: str, request: Request):
        run = await read_saved_run(request, run_id)
        output = public_run(run)
        output["attempts"] = run["attempts"]
        output["prompts"] = run["prompts"]
        if run.get('mode') in MULTI_AGENT_MODES:
            output['debates'] = run.get('debates', {})
        if run.get('mode') == 'voting':
            output['votes'] = run.get('votes', {})
        if run.get('mode') in COMPARISON_MODES and run.get('baseline_run_id'):
            try:
                baseline = await read_saved_run(request, run['baseline_run_id'])
            except HTTPException as error:
                if not run.get("archive_only") or error.status_code != 404:
                    raise
            else:
                output['comparison'] = compare_runs(run, baseline)
        prefix = "50-50" if unscored else "mmlu-pro"
        return JSONResponse(output, headers={"Content-Disposition": f'attachment; filename="{prefix}-{run_id}.json"'})

    @api.get('/{run_id}/comparison')
    async def comparison(run_id: str, request: Request):
        run = await read_saved_run(request, run_id)
        if not run.get('baseline_run_id'):
            raise HTTPException(409, 'This run has no linked baseline.')
        return compare_runs(run, await read_saved_run(request, run['baseline_run_id']))

    @api.get("/{run_id}/sample")
    async def export_sample(run_id: str, request: Request):
        run = await read_saved_run(request, run_id)
        output = {k: run[k] for k in ("dataset", "revision", "split", "question_ids", "sample_sha256")}
        output["sample_id"] = run.get("sample_id")
        output["questions"] = [{k: q[k] for k in ("question_id", "question", "options", "category")}
                               for q in run["questions"]]
        if unscored:
            output.update(scoring="unscored", question_set=run["question_set"], questions=run["questions"])
        prefix = "50-50" if unscored else "mmlu"
        return JSONResponse(output, headers={"Content-Disposition": f'attachment; filename="{prefix}-sample-{run_id}.json"'})

    return api
