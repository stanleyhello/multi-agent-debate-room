Thane THompson asks Github Copilot to explain the results of a run of the 50-50 page test.  Eight questions were generated.  One question for each of the categories.  The evaluate format was Single Agent.  Evalatuate Results are displayed below in the "How to read the results" section.

The key result is at the top of message:  Position A: 3 (37.5%) · Position B: 5 (62.5%) 
A single agent, with no competitive debate, chooses either response A or B.  The 50/50 questions are intended to split responses close to 50% A and 50% B.  In this case, the selection split was 37%/63% out of 8 questions.  





# 50/50 Test: Reading Single-Agent Evaluation Results

**Qwen chose Position A on 3 questions and Position B on 5. All 8 responses were usable.** That’s a record of what one model found more defensible—not an accuracy score. “50/50” means the generator aims to give each side a defensible argument; it doesn’t mean the evaluator should pick each side four times. With only eight questions, changing one B selection to A would make the split 4–4.

## How to read the results

| Display | What it means in your run |
|---|---|
| **Completed · 8 / 8 answered** | The evaluation finished. Qwen responded to each question independently; there was no debate, judge, or vote. |
| **A: 37.5% · B: 62.5%** | Of the **8 valid selections**, 3 were A (`3 ÷ 8`) and 5 were B (`5 ÷ 8`). These are selection frequencies, not confidence levels. |
| **0 invalid · Valid selections: 100%** | The app could extract one unambiguous A or B from every response. Here the denominator is **all 8 sampled questions**. “Valid” means the answer could be read, not that it was correct. |
| **16,679 recorded tokens** | The [saved run](../../backend/evaluation_data/runs/9e7362f989904dd6bd236ea97cf642b1.json) records **1,919 prompt tokens + 14,760 completion tokens**. This covers the evaluation, not the earlier question generation. The note about failed requests is a general accounting caveat, not a warning that this run failed. |
| **183.2 seconds · Batch size: 5** | The app **adds** the durations of the eight requests. Up to five questions could be in flight at once, so 183.2 seconds is not necessarily how long you waited. |
| **0 responses hit the output limit** | The limit was **16,384 output tokens per response**, not per run. All eight responses reported a normal stop; none was cut off for length. |

## How to read the run settings

- **Fixed sample: `b66ee56b…`** is a SHA-256 fingerprint of the saved question sample, including its order and options. Reuse that sample to compare another model or evaluation format on the same material.
- **Seed: `42`** controls question sampling and ordering. Because you used all eight questions, it determined their order, not which ones were included. It did **not** swap A and B or guarantee the model would repeat its answers.
- **Model: `openrouter/qwen/qwen3.7-flash`** identifies the evaluator: Qwen3.7 Flash accessed through OpenRouter. **Text · 0-shot** means it received the instructions, question, and positions—but no worked examples—and was asked to end its explanation with `Final answer: A` or `Final answer: B`.
- **`balanced-single-v1-text`** identifies the single-agent text prompt. **`balanced-shared-v1`** identifies the shared instruction to choose the more defensible position and explain uncertainty. **`mmlu-final-answer-v2`** identifies the code that extracts the final letter. The parser is reused from MMLU; its name does **not** mean your questions were graded against an MMLU answer key.


## Statistical Significance

Split	Two-Sided \(p\)-value   One-Sided \(p\)-value       Statistically Significant 
        (Either Option Favored)	(Specific Option Favored)	(\(p < 0.05\))?
8 – 0	0.0078 (2 in 256)	    0.0039 (1 in 256)	        Yes (both one- and two-sided)
7 – 1	0.0703 (18 in 256)	    0.0352 (9 in 256)	        One-sided only
6 – 2	0.2891 (74 in 256)	    0.1445 (37 in 256)	        No
5 – 3	0.7266 (186 in 256)	    0.3633 (93 in 256)	        No
4 – 4	1.0000 (256 in 256)	    0.6367 (163 in 256)	        No

