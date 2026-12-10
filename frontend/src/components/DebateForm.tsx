import React from 'react';
import { FormControl, InputLabel, Select, TextField, MenuItem } from '@mui/material';
import { AVAILABLE_MODELS, DebateConfiguration } from '../debate';

type DebateFormProps = {
  configuration: DebateConfiguration;
  onChange: (configuration: DebateConfiguration) => void;
  onStart: () => void;
  running: boolean;
  submitLabel?: string;
  collapsiblePrompts?: boolean;
};

const modelFields: { field: keyof DebateConfiguration; id: string; label: string }[] = [
  { field: 'agentAModel', id: 'agentAModel', label: 'Agent A Model' },
  { field: 'agentBModel', id: 'agentBModel', label: 'Agent B Model' },
  { field: 'judgeModel', id: 'judgeModel', label: 'Judge Model' },
];

const promptFields: { field: keyof DebateConfiguration; id: string; label: string; placeholder: string }[] = [
  { field: 'customAgentAPrompt', id: 'customPromptA', label: 'Agent A Prompt', placeholder: 'Defaults to affirmative advocate prompt...' },
  { field: 'customAgentBPrompt', id: 'customPromptB', label: 'Agent B Prompt', placeholder: 'Defaults to opposing advocate prompt...' },
  { field: 'customJudgePrompt', id: 'customPromptJudge', label: 'Judge Prompt', placeholder: 'Defaults to impartial judge prompt...' },
];

export default function DebateForm({
  configuration, onChange, onStart, running, submitLabel = 'Start debate', collapsiblePrompts = false,
}: DebateFormProps) {
  const update = (field: keyof DebateConfiguration, value: string) => onChange({ ...configuration, [field]: value });
  const prompts = (
    <div className="debate-prompts">
      {promptFields.map(({ field, id, label, placeholder }) => (
        <label key={field} htmlFor={id}>{label}
          <textarea id={id} value={configuration[field]} onChange={event => update(field, event.target.value)}
            placeholder={placeholder} rows={6} disabled={running} />
        </label>
      ))}
    </div>
  );

  return (
    <form onSubmit={event => { event.preventDefault(); onStart(); }}>
      <label htmlFor="question">Question or proposition</label>
      <textarea id="question" value={configuration.question} onChange={event => update('question', event.target.value)}
        placeholder="Should cities make public transport free?" rows={4} maxLength={10000} required disabled={running} />

      <div className="controls debate-controls">
        <TextField id="rounds" label="Rounds" type="number" size="small"
          slotProps={{ htmlInput: { min: 1, max: 20, step: 1 } }} required
          value={configuration.rounds} onChange={event => update('rounds', event.target.value)}
          disabled={running} sx={{ width: 120 }} />
        <TextField id="wordLimit" label="Word Limit" type="number" size="small"
          slotProps={{ htmlInput: { min: 50, max: 1000, step: 25 } }} required
          value={configuration.argumentWordLimit} onChange={event => update('argumentWordLimit', event.target.value)}
          disabled={running} sx={{ width: 150 }} />
        <FormControl size="small" disabled={running} sx={{ minWidth: 160 }}>
          <InputLabel id="first-speaker-label">First Speaker</InputLabel>
          <Select labelId="first-speaker-label" id="firstSpeaker" value={configuration.firstSpeaker}
            label="First Speaker" onChange={event => update('firstSpeaker', event.target.value)}>
            <MenuItem value="Agent A">Agent A</MenuItem>
            <MenuItem value="Agent B">Agent B</MenuItem>
          </Select>
        </FormControl>
      </div>

      <div className="controls debate-controls">
        {modelFields.map(({ field, id, label }) => (
          <FormControl key={field} size="small" disabled={running} sx={{ minWidth: 180, flex: 1 }}>
            <InputLabel id={`${id}-label`}>{label}</InputLabel>
            <Select labelId={`${id}-label`} id={id} value={configuration[field]} label={label}
              onChange={event => update(field, event.target.value)}>
              {AVAILABLE_MODELS.map(model => <MenuItem key={model.id} value={model.id}>{model.label}</MenuItem>)}
            </Select>
          </FormControl>
        ))}
      </div>

      {collapsiblePrompts ? (
        <details className="debate-prompt-settings">
          <summary>Custom prompts</summary>
          {prompts}
        </details>
      ) : prompts}

      <div className="debate-submit">
        <button type="submit" disabled={running || !configuration.question.trim()}>
          {running ? 'Debating…' : submitLabel}
        </button>
      </div>
    </form>
  );
}
