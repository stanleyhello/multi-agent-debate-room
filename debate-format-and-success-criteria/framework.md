# <u>Multi-AI Agent Debate Room: Research Design & Evaluation Framework</u>

## <u>Overview</u>
This document establishes the **formal research design, operational format, and success criteria** for our multi-AI agent debate room. By mapping the structured rigor of the **Orange County Debate League (OCDL) Modified Parliamentary Debate Format** onto automated large language model (LLM) agents, this framework provides a systematic environment to investigate complex AI reasoning dynamics and practical problem-solving applications.

---

## <u>Research Questions</u>
The primary objective of this project is to explore how LLMs engage in structured dialectic reasoning and whether adversarial multi-agent debate improves automated problem-solving. We evaluate this through **four primary experimental variables**:

* **Round Scaling & Depth:** What happens when a debate runs for an extended number of rounds (e.g., 3 rounds vs. 100 rounds)? Does extended iteration lead to **convergence of truth**, or does it degrade into repetitive loops and context saturation?
* **Model Capability Disparities:** Does a "stronger" model instance (e.g., GPT-6) always defeat a legacy or smaller model (e.g., GPT-5), or can **tactical prompt configurations** bridge performance gaps?
* **First-Mover Bias:** To what extent does the speaking order (**Proposition** going first vs. **Opposition** responding) introduce a first-mover bias in the final adjudication?
* **Argument Block Length:** What effect does restricting or expanding an agent's token block size and speech length have on **argument quality, evidence density, and judge outcomes**?

---

## <u>Evaluation Areas</u>
Beyond fundamental AI research, the debate framework is applied across **four distinct practical and ethical problem-solving domains**:

1. **Fact-Checking:** Testing agents against verifiable empirical claims to see if real-time counter-arguments prevent individual models from hallucinating or propagating unverified statements.
2. **Forecasting & Predictive Analysis:** Running agents through retrospective debate scenarios (predicting historical outcomes with masked data) to measure whether opposing agent perspectives yield more accurate probability estimates than single-prompt evaluations.
3. **Strategic Decision-Making:** Facilitating software architecture trade-off discussions, code design choices, or business strategy evaluations. Forcing agents into opposing roles reduces their tendency to uncritically agree with human prompts ("sycophancy"), surfacing blind spots and stress-testing decisions before implementation.
4. **Moral & Ethical Policy Dilemmas:** Investigating value-laden, subjective topics that lack a single objective "correct" answer—such as whether healthcare should be free in the United States, privacy rights versus public security, or the ethical boundaries of AI automation. This domain tests whether multi-agent debate can unearth **nuanced ideological conflicts**, expose **hidden philosophical assumptions**, and help users navigate complex societal grey areas rather than defaulting to generic, fence-sitting AI summaries.

---

## <u>Debate Format</u>
To maintain structural integrity, consistency, and rigorous argumentation, the multi-agent debate room automates the **Modified Parliamentary Debate Format** specified by the OCDL:

### 1. Teams, Roles, and Speaking Order
* **Team Structure:** Each debate features two opposing teams—**Proposition** (arguing in favor of the resolution) and **Opposition** (arguing against the resolution).
* **Speaking Order:** The automated turn sequence follows the standard six-speech parliamentary structure:
  1. **First Speaker Proposition** *(Constructive)*
  2. **First Speaker Opposition** *(Constructive)*
  3. **Second Speaker Proposition** *(Constructive)*
  4. **Second Speaker Opposition** *(Constructive)*
  5. **Third Speaker Opposition** *(Rebuttal)*
  6. **Third Speaker Proposition** *(Rebuttal)*

### 2. Speech Rules and Constraints
* **Constructive vs. Rebuttal Speeches:** Constructive speeches introduce definitions, core claims, and evidence. Rebuttal speeches are strictly limited to summarizing, weighing, and rebuilding existing arguments; **<u>no new constructive arguments may be introduced in rebuttals</u>**. The impartial judge agent is programmed to disregard any new constructive claims made during rebuttal turns.
* **Token and Argument Block Limits:** Agent outputs are capped per speech to enforce concise, high-impact reasoning and prevent token overflow.

### 3. Replacing Live Interjections
* Because asynchronous LLM API calls generate complete text blocks rather than supporting live audio interruptions, traditional live mechanics (such as Points of Information or heckles) are operationalized as **structured sequential turn responses**. Agents are prompted to explicitly reference, quote, and dismantle specific claims from the opponent's immediate prior text block during their designated constructive or rebuttal turns.

---

## <u>Success Criteria and Evaluation</u>
An impartial LLM Judge agent evaluates the debate independently based solely on in-round arguments, adhering to standard adjudication guidelines:

### 1. Independent LLM Judge Adjudication
* **Reason for Decision (RFD):** The judge must output a structured justification detailing why one team won based on clash, evidence weighting, and defense against attacks.
* **Disregard of Illicit Arguments:** Any new constructive arguments introduced during rebuttal speeches are explicitly penalized and excluded from the decision.

When the final LLM Judge evaluates the debate to select a winner, its **Reason for Decision** explicitly scores these argumentation pillars:
1. **Depth of Clash:** Did the agent adequately answer the opponent's best arguments, or did it dodge them?
2. **Defense of Core Thesis:** Did the agent successfully rebuild its case against the opponent's attacks?
3. **Quality of Weighing:** Did the agent give the judge clear comparative criteria to decide why its side wins?

### 2. Detailed Argumentation Success Criteria (0–120 Point Scale)
In traditional OCDL tournaments, individual speaker scores are assigned on a scale of **0 to 120** based on demonstrated debate skills. Adapting this standard for our automated debate room, the judge scores each agent across **four core dimensions** that total up to the 120-point scale:

* **Clash and Direct Responsiveness (0–30 Points):** Measures whether opposing agents actively engage with each other's specific claims ("clash") or simply talk past each other with disconnected monologues.
  * **Success Metric:** Measured by the frequency of explicit references to prior opponent claims.
* **Adherence to Constructive vs. Rebuttal Constraints (0–30 Points):** Evaluates whether agents respect structural boundaries—specifically, maintaining a **0% violation rate** for introducing brand-new constructive arguments during rebuttals.
  * **Success Metric:** Measured by the judge agent flagging any illicit new constructive arguments introduced in the final rebuttal phase, ensuring fair and balanced closing rounds.
* **Impact Weighing and Comparative Analysis (0–30 Points):** Measures an agent's ability to provide explicit comparative framing (e.g., weighing scale, probability, or systemic severity) rather than merely asserting that their points are correct.
  * **Success Metric:** Measured by whether agents provide explicit comparative framing (e.g., *"Even if our opponent's point on cost is true, our point on safety carries a higher systemic impact because..."*).
* **Fallacy Rate and Logical Consistency (0–30 Points):** Tracks the frequency and severity of logical errors (such as straw-man arguments, false equivalencies, or circular reasoning) detected across rounds.
  * **Success Metric:** The automated analysis layer counts the number of detected fallacies per speech (lower fallacy density indicates higher logical rigor).
* **Evidence Grounding and Factual Defense (0–30 Points):** Evaluates how effectively an agent supports its claims with empirical reasoning or external data, and how well it defends those claims when attacked.
  * **Success Metric:** In fact-checking and forecasting tasks, success is measured by the agent's ability to successfully defend valid evidence against opponent refutations while conceding or pivoting away from claims proven false.

---

## <u>Ballots and Reason for Decision</u>
Following each debate round, the LLM Judge must submit an official digital ballot containing:
1. **Numerical Speaker Scores (0–120):** Calculated from the rubric dimensions above to quantify individual agent performance.
2. **The Winner Declaration:** Selecting either the **Proposition** or **Opposition** team based on total persuasive weight and clash.
3. **Written Reason for Decision:** Specific, transparent justification explaining why the winning team prevailed, detailing how arguments were weighed and which critical turning points decided the round.
