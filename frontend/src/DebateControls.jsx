/**
 * Generative AI Code Citation
 * This code was generated with the help of Claude Code.
 * This transcript (available in docs/genai_prompts/ne-collaborationroom-bugfixes.md)
 * documents the GenAI interaction that led to my code.
 */

/** Controlled debate settings shared with the MMLU evaluation page.
 * The caller owns state and model choices; showWordLimit=false keeps MMLU modes
 * on the same token-only output budget as single-agent evaluation.
 */
import React from 'react';
import { FormControl, InputLabel, Select, TextField, MenuItem, Tooltip, IconButton, InputAdornment } from '@mui/material';
import InfoOutlinedIcon from '@mui/icons-material/InfoOutlined';

// The label and hint props are opt-in so the Evaluation page renders exactly as before.
export default function DebateControls({ value, onChange, models: AVAILABLE_MODELS, disabled: running, idPrefix = "debate", showWordLimit = true, roundsLabel = "Rounds", roundsHint = null, judgeLabel = "Judge", judgeDescription = "impartial judge" }) {
  const rounds = value.rounds;
  const argumentWordLimit = value.argument_word_limit;
  const firstSpeaker = value.first_speaker;
  const agentAModel = value.agent_a_model;
  const agentBModel = value.agent_b_model;
  const judgeModel = value.judge_model;
  const customAgentAPrompt = value.custom_agent_a_prompt;
  const customAgentBPrompt = value.custom_agent_b_prompt;
  const customJudgePrompt = value.custom_judge_prompt;
  const setRounds = next => onChange({ rounds: next });
  const setArgumentWordLimit = next => onChange({ argument_word_limit: next });
  const setFirstSpeaker = next => onChange({ first_speaker: next });
  const setAgentAModel = next => onChange({ agent_a_model: next });
  const setAgentBModel = next => onChange({ agent_b_model: next });
  const setJudgeModel = next => onChange({ judge_model: next });
  const setCustomAgentAPrompt = next => onChange({ custom_agent_a_prompt: next });
  const setCustomAgentBPrompt = next => onChange({ custom_agent_b_prompt: next });
  const setCustomAgentJudgePrompt = next => onChange({ custom_judge_prompt: next });
  return <>
      <div className="controls" style={{ display: 'flex', flexWrap: 'wrap', gap: '1rem', alignItems: 'center', marginTop: '1rem' }}>
        <TextField
          id={`${idPrefix}-rounds`}
          label={roundsLabel}
          type="number"
          size="small"
          value={rounds}
          onChange={e => setRounds(e.target.value)}
          disabled={running}
          sx={{ width: roundsHint ? 240 : 120 }} // wider so a longer label is not truncated
          slotProps={{
            htmlInput: { min: 1, max: 20, step: 1 },
            input: roundsHint ? { endAdornment: (
              <InputAdornment position="end">
                <Tooltip title={roundsHint} arrow>
                  <IconButton size="small" edge="end" aria-label="About rounds" sx={{ p: 0.25 }}>
                    <InfoOutlinedIcon fontSize="small" />
                  </IconButton>
                </Tooltip>
              </InputAdornment>
            ) } : undefined,
          }}
        />

        {showWordLimit && <TextField
          id={`${idPrefix}-wordLimit`}
          label="Word Limit"
          type="number"
          size="small"
          slotProps={{ htmlInput: { min: 50, max: 1000, step: 25 } }}
          value={argumentWordLimit}
          onChange={e => setArgumentWordLimit(e.target.value)}
          disabled={running}
          sx={{ width: 150 }}
        />}

        <FormControl size="small" disabled={running} sx={{ minWidth: 160 }}>
          <InputLabel id={`${idPrefix}-first-speaker-label`}>First Speaker</InputLabel>
          <Select
            labelId={`${idPrefix}-first-speaker-label`}
            id={`${idPrefix}-firstSpeaker`}
            value={firstSpeaker}
            label="First Speaker"
            onChange={e => setFirstSpeaker(e.target.value)}
          >
            <MenuItem value="Agent A">Agent A</MenuItem>
            <MenuItem value="Agent B">Agent B</MenuItem>
          </Select>
        </FormControl>
      </div>

      <div className="controls" style={{ display: 'flex', flexWrap: 'wrap', gap: '1rem', marginTop: '1rem' }}>
        <FormControl size="small" disabled={running} sx={{ minWidth: 180, flex: 1 }}>
          <InputLabel id={`${idPrefix}-agent-a-model-label`}>Agent A Model</InputLabel>
          <Select
            labelId={`${idPrefix}-agent-a-model-label`}
            id={`${idPrefix}-agentAModel`}
            value={agentAModel}
            label="Agent A Model"
            onChange={e => setAgentAModel(e.target.value)}
          >
            {AVAILABLE_MODELS.map(m => <MenuItem key={m.id} value={m.id}>{m.label}</MenuItem>)}
          </Select>
        </FormControl>

        <FormControl size="small" disabled={running} sx={{ minWidth: 180, flex: 1 }}>
          <InputLabel id={`${idPrefix}-agent-b-model-label`}>Agent B Model</InputLabel>
          <Select
            labelId={`${idPrefix}-agent-b-model-label`}
            id={`${idPrefix}-agentBModel`}
            value={agentBModel}
            label="Agent B Model"
            onChange={e => setAgentBModel(e.target.value)}
          >
            {AVAILABLE_MODELS.map(m => <MenuItem key={m.id} value={m.id}>{m.label}</MenuItem>)}
          </Select>
        </FormControl>

        <FormControl size="small" disabled={running} sx={{ minWidth: 180, flex: 1 }}>
          <InputLabel id={`${idPrefix}-judge-model-label`}>{judgeLabel} Model</InputLabel>
          <Select
            labelId={`${idPrefix}-judge-model-label`}
            id={`${idPrefix}-judgeModel`}
            value={judgeModel}
            label={`${judgeLabel} Model`}
            onChange={e => setJudgeModel(e.target.value)}
          >
            {AVAILABLE_MODELS.map(m => <MenuItem key={m.id} value={m.id}>{m.label}</MenuItem>)}
          </Select>
        </FormControl>
      </div>

      <details><summary>Advanced role prompts</summary>
      <div style={{ display: 'flex', flexDirection: 'column', gap: '0.75rem', marginTop: '0.75rem' }}>
        <label htmlFor={`${idPrefix}-customPromptA`}>Agent A Prompt
          <textarea id={`${idPrefix}-customPromptA`} value={customAgentAPrompt} onChange={e => setCustomAgentAPrompt(e.target.value)}
            placeholder="Defaults to affirmative advocate prompt..." rows={6} disabled={running} />
        </label>
        <label htmlFor={`${idPrefix}-customPromptB`}>Agent B Prompt
          <textarea id={`${idPrefix}-customPromptB`} value={customAgentBPrompt} onChange={e => setCustomAgentBPrompt(e.target.value)}
            placeholder="Defaults to opposing advocate prompt..." rows={6} disabled={running} />
        </label>
        <label htmlFor={`${idPrefix}-customPromptJudge`}>{judgeLabel} Prompt
          <textarea id={`${idPrefix}-customPromptJudge`} value={customJudgePrompt} onChange={e => setCustomAgentJudgePrompt(e.target.value)}
            placeholder={`Defaults to ${judgeDescription} prompt...`} rows={6} disabled={running} />
        </label>
      </div>
      </details>

  </>;
}
