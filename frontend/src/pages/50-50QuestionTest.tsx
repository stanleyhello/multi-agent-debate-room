/*
File Name:   50-50QuestionTest.tsx
Feature:  Unscored evaluations using generated balanced debate questions

Created On:   11/10/2026
Created By:  Thane Thompson
AI Use Citation:
Assistance Tool:  Github Copilot using GPT-6 Astra
Scope of Help:  Generate boilerplate for page and component consumption of the 50-50qs.tsx component.

Last Modified On: 11/12/2026
Last Modified By:  Thane Thompson
Assistance Tool:  Github Copilot using GPT-6 Astra
Modifications:  Added new page for 50-50 question test using DebateQuestionGenerator component.

*/


import { useState } from 'react';
import DebateQuestionGenerator from '../components/50-50qs';
import Evaluation from '../Evaluation';
import { AVAILABLE_MODELS } from '../debate';
import { QuestionSet } from '../questionSets';

export default function FiftyFiftyQuestionTest() {
  const [questionSet, setQuestionSet] = useState<QuestionSet | null>(null);
  const [generating, setGenerating] = useState(false);

  return <div className="app-page components-page mmlu-page">
    <Evaluation models={AVAILABLE_MODELS} unscored questionSet={questionSet} generating={generating}
      questionSource={(busy: boolean) => <DebateQuestionGenerator disabled={busy}
        onGenerated={setQuestionSet} onLoadingChange={setGenerating} />} />
  </div>;
}
